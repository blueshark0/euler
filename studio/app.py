import fcntl
import json
import os
import re
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from dataclasses import replace
from pathlib import Path
from threading import Lock
from typing import Annotated, Literal
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, File, Form, Request, Response, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import Field
from starlette.concurrency import run_in_threadpool
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import creation, design, media
from .production import Production
from .access import COOKIE, LIFETIME, Access
from .audio import recording_audio, convert_audio
from .buyin import Buyin
from .config import ROOT, SAMPLE, SHOTS, Problem, Settings, checksum, digest
from .jobs import Jobs, cached_clip, visual_key
from .products import CUP, EXAMPLE, alliance, clean, manual_product, matches, selection
from .script import Draft, Input, candidate, edited, errors
from .store import Store, display, new_version


class Invitation(Input):
    code: str = Field(min_length=1, max_length=80)


class Feedback(Input):
    score: Literal["useful", "unsure", "hard"]
    body: str = Field(default="", max_length=500)


class Selection(Input):
    source: Literal["sample", "mock", "alliance"]
    product_id: str = ""
    sku_id: str | None = None


class Revision(Input):
    rev: int


class Update(Revision):
    draft: Draft


class Excerpt(Revision):
    text: str


class Correction(Excerpt):
    verified: bool


class Generate(Revision):
    action: Literal["generate", "retry", "resume", "redo", "compose", "retry_checked", "attach"]
    confirmed: bool = False
    remote: str = Field("", max_length=120)


class Approval(Revision):
    product: bool
    voice: bool
    subtitle: bool
    labels: bool


def read_upload(upload, limit):
    data = upload.file.read(limit + 1)
    if not data or len(data) > limit:
        raise Problem("文件为空或超出上传限制")
    return data


def check_result(task, folder):
    result = task["result"]
    if not result:
        raise Problem("当前版本尚未生成", 409)
    for name, sha in (("video", result["check"]["sha256"]), ("cover", result["cover_sha256"])):
        path = folder / result[name]
        if not path.is_file() or checksum(path) != sha:
            raise Problem("审核文件已丢失或被改动，请重新合成", 409)


class Workspace:
    def __init__(self, cfg, client, pool, catalog):
        self.cfg = cfg
        self.catalog = catalog
        self.store = Store(cfg.data, cfg)
        self.jobs = Jobs(self.store, cfg, client, pool)
        self.jobs.recover()

    def present(self, task):
        data = display(task)
        data["reuse"] = bool(cached_clip(task, visual_key(task, self.cfg)))
        data["package"] = media.package_kind(task) if task["result"] else None
        return data


def create_app(cfg=None, client=None, catalog_factory=alliance, planner=None):
    cfg = cfg or Settings.load()
    spaces = {}
    gate = Lock()
    pool = access = None

    def workspace(uid):
        with gate:
            if not pool:
                raise Problem("暂时无法写入作品，请联系管理员检查存储", 503)
            if uid not in spaces:
                settings = replace(cfg, data=access.root / uid) if access else cfg
                spaces[uid] = Workspace(settings, client, pool, catalog_factory(settings))
                space = spaces[uid]
                space.planner = planner
                space.production = Production(
                    space,
                    pool,
                    lambda: (
                        not access or any(key == uid and not revoked for key, _, revoked in access.guests())
                    ),
                )
                space.production.recover()
            return spaces[uid]

    @asynccontextmanager
    async def lifespan(app):
        nonlocal pool, access
        checks = cfg.checks()
        if "disk" in checks["errors"]:
            yield
            return
        with (cfg.data / ".worker.lock").open("w") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise RuntimeError("工作目录已有一个工作台进程，请复用它或设置其他 EULER_DATA") from None
            pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="euler")
            try:
                if cfg.invite_only:
                    access = Access(cfg.data)
                    for uid, _, revoked in access.guests():
                        if not revoked and (access.root / uid / "studio.sqlite3").is_file():
                            workspace(uid)
                else:
                    workspace("local")
                yield
            finally:
                pool.shutdown(wait=True)
                spaces.clear()
                pool = access = None

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    hosts = [urlsplit(cfg.origin).hostname] if cfg.origin else ["localhost", "127.0.0.1", "testserver"]
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=hosts)

    @app.middleware("http")
    async def boundary(request, call_next):
        origin = request.headers.get("origin")
        allowed = cfg.origin or str(request.base_url).rstrip("/")
        write = request.method not in ("GET", "HEAD", "OPTIONS")
        callback = (
            request.method == "GET"
            and request.url.path == "/auth/douyin/callback"
            and origin == "https://buyin.jinritemai.com"
        )
        if (origin and origin != allowed and not callback) or (
            write and request.headers.get("sec-fetch-site") == "cross-site"
        ):
            return JSONResponse({"error": "请从工作台页面发起操作"}, status_code=403)
        size = request.headers.get("content-length", "0")
        limit = (
            70 * 1024 * 1024
            if request.headers.get("content-type", "").startswith("multipart/form-data")
            else 1024 * 1024
        )
        if (
            "transfer-encoding" in request.headers
            or len(size) > 10
            or not size.isdecimal()
            or int(size) > limit
        ):
            return JSONResponse({"error": "请求体太大或长度未知，请减小文件后再试"}, status_code=413)
        if (
            cfg.invite_only
            and write
            and request.url.path.startswith("/api/")
            and request.url.path not in ("/api/login", "/api/logout")
        ):
            uid = await run_in_threadpool(visitor, request)
            if not uid:
                return JSONResponse({"error": "请重新输入邀请码"}, status_code=401)
            request.state.uid = uid
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cache-Control"] = "no-store"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cross-Origin-Resource-Policy"] = "same-origin"
        response.headers["Permissions-Policy"] = "camera=(), geolocation=(), microphone=(self)"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self' data: blob:; media-src 'self' blob:; "
            "style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; object-src 'none'; "
            "base-uri 'none'; form-action 'self'"
        )
        return response

    def visitor(request: Request):
        if not cfg.invite_only:
            return "local"
        uid = access.identify(request.cookies.get(COOKIE)) if access else None
        expected = request.headers.get("x-euler-space")
        return uid if not expected or uid == expected else None

    def current(request: Request):
        uid = getattr(request.state, "uid", None) or visitor(request)
        if not uid:
            raise Problem("请用自己的邀请码重新进入工作台", 401)
        return workspace(uid)

    Space = Annotated[Workspace, Depends(current)]

    @app.get("/api/session")
    def session(request: Request):
        uid = visitor(request)
        data = {"invited": cfg.invite_only, "active": bool(uid), "space": uid, "ready": bool(pool)}
        if cfg.invite_only and (cfg.operator or cfg.contact or cfg.retention):
            data["notice"] = {"operator": cfg.operator, "contact": cfg.contact, "retention": cfg.retention}
        return data

    @app.post("/api/login")
    def login(body: Invitation, request: Request, response: Response):
        if not access:
            raise Problem("此工作台未开启邀请访问", 404)
        uid, token = access.login(body.code, request.client.host if request.client else "unknown")
        response.set_cookie(
            COOKIE, token, max_age=LIFETIME, httponly=True, secure=bool(cfg.origin), samesite="lax"
        )
        return {"active": True, "space": uid}

    @app.post("/api/logout")
    def logout(request: Request, response: Response):
        if access:
            access.logout(request.cookies.get(COOKIE, ""))
        response.delete_cookie(COOKIE, httponly=True, secure=bool(cfg.origin), samesite="lax")
        return {"active": False}

    @app.post("/api/feedback")
    def feedback(space: Space, body: Feedback):
        message = clean(" ".join(body.body.split()), 500, "反馈内容", True)
        space.store.feedback(body.score, message)
        return {"saved": True}

    @app.exception_handler(Problem)
    async def problem(request: Request, exc: Problem):
        return JSONResponse({"error": exc.message}, status_code=exc.code)

    @app.exception_handler(RequestValidationError)
    async def invalid(request: Request, exc: RequestValidationError):
        parts = [v for v in exc.errors()[0]["loc"] if isinstance(v, (int, str))]
        point = ""
        if "shots" in parts and len(parts) > parts.index("shots") + 1:
            index = parts[parts.index("shots") + 1]
            if isinstance(index, int):
                point = f"S{index + 1} · "
        return JSONResponse(
            {"error": point + "输入格式或长度不正确，请核对字段、ID 和文件"}, status_code=422
        )

    @app.get("/api/health")
    def health(request: Request):
        if not pool:
            return cfg.checks() if not cfg.invite_only else {"errors": {"disk": "工作台存储暂不可用"}}
        space = current(request)
        data = space.cfg.checks()
        if keyword := getattr(app.state, "demo_keyword", None):
            data["demo_keyword"] = keyword
            data["live_models"] = getattr(app.state, "live_models", False)
        data["catalog"] = space.catalog.source if space.catalog else None
        data["mock"] = data["catalog"] == "mock"
        if isinstance(space.catalog, Buyin):
            data["douyin"] = space.catalog.status()
        elif space.catalog:
            data["errors"].pop("alliance", None)
        return data | {"quota": space.store.capacity()}

    @app.post("/api/douyin/authorize")
    def authorize(request: Request, space: Space):
        if not access or not isinstance(space.catalog, Buyin) or not space.catalog.interactive:
            raise Problem("此站点暂未配置百应网页授权，请联系邀请人", 503)
        space.store.allow("authorize", 20)
        state = access.start_authorization(request.cookies[COOKIE])
        return {"url": space.catalog.authorize(state)}

    @app.get("/auth/douyin/callback")
    def receive(request: Request):
        invalid = RedirectResponse("/#alliance-expired", 303)
        uid = visitor(request)
        if not uid or not access or not cfg.origin:
            return invalid
        code = request.query_params.get("code", "")
        state = request.query_params.get("state", "")
        if (
            not state
            or len(state) > 100
            or not access.consume_authorization(request.cookies[COOKIE], state)
        ):
            return invalid
        space = workspace(uid)
        if not isinstance(space.catalog, Buyin) or not space.catalog.interactive:
            return invalid
        if not code:
            return RedirectResponse("/#alliance-cancel", 303)
        try:
            space.catalog.client.connect(code)
        except (Problem, OSError):
            return RedirectResponse("/#alliance-error", 303)
        return RedirectResponse("/#alliance-connected", 303)

    @app.post("/api/douyin/disconnect")
    def disconnect(request: Request, space: Space):
        if not access or not isinstance(space.catalog, Buyin):
            raise Problem("请由管理员在服务端移除授权", 403)
        with space.catalog.client.lock():
            space.catalog.client.path.unlink(missing_ok=True)
        access.cancel_authorization(request.state.uid)
        return {"removed": True}

    @app.get("/api/products/search")
    def search_products(space: Space, q: str, page: int = 1, page_size: int = 10, sort: str = "default"):
        if not isinstance(space.catalog, Buyin):
            raise Problem("此空间尚未启用真实精选联盟，请核对 EULER_ALLIANCE 配置", 503)
        space.store.allow("catalog", 120)
        return space.catalog.search_page(q, page, page_size, sort)

    @app.get("/api/products")
    def products(space: Space, q: str, mode: str = "id"):
        space.store.allow("catalog", 120)
        try:
            return matches(space.catalog, q, mode)
        except Problem as exc:
            if exc.code == 401:
                return JSONResponse({"error": exc.message, "catalog": True}, status_code=401)
            raise

    @app.get("/api/examples/{filename}")
    def examples(space: Space, filename: str):
        if filename not in (
            "box.jpg",
            "orange.jpg",
            "detail.jpg",
            "blue.jpg",
            "product.json",
            "cup1.jpg",
            "cup2.jpg",
            "cup3.jpg",
        ):
            raise Problem("无此样本", 404)
        return FileResponse(SAMPLE / filename)

    @app.get("/api/tasks")
    def tasks(space: Space):
        return space.store.recent()

    @app.post("/api/tasks")
    def select(space: Space, body: Selection):
        if body.source == "sample":
            return space.present(space.store.create(EXAMPLE))
        space.store.allow("catalog", 120)
        product = selection(space.catalog, body.source, body.product_id, body.sku_id)
        return space.present(space.store.create(*product))

    @app.post("/api/example")
    def quick_start(space: Space):
        return space.present(space.store.create(CUP, ready=True))

    @app.post("/api/manual")
    def manual(
        space: Space,
        files: Annotated[list[UploadFile], File()],
        title: str = Form(),
        fact: str = Form(),
        variant: str = Form(""),
        product_id: str = Form(""),
        rights: bool = Form(False),
    ):
        if not rights:
            raise Problem("请确认有权使用这些同款商品图，且填写的商品信息真实")
        raw = manual_product(title, variant, fact, product_id, len(files))
        uploads = {
            item["file"]: read_upload(file, 20 * 1024 * 1024)
            for item, file in zip(raw["images"], files, strict=True)
        }
        return space.present(space.store.create(raw, uploads, "manual", ready=True))

    @app.post("/api/samples")
    def samples(space: Space, files: Annotated[list[UploadFile], File()]):
        meta = [f for f in files if f.filename and f.filename.lower().endswith(".json")]
        if len(meta) != 1 or len(files) > 13 or len({f.filename for f in files}) != len(files):
            raise Problem("请同时选择一份 JSON 和对应图片，文件名不能重复")
        try:
            raw = json.loads(read_upload(meta[0], 512 * 1024))
        except (ValueError, RecursionError):
            raise Problem("样本 JSON 无法解析") from None
        uploads = {f.filename: read_upload(f, 20 * 1024 * 1024) for f in files if f is not meta[0]}
        return space.present(space.store.create(raw, uploads))

    @app.get("/api/tasks/{uid}")
    def detail(space: Space, uid: str):
        return space.present(space.store.get(uid))

    @app.delete("/api/tasks/{uid}")
    def remove(space: Space, uid: str, rev: int):
        space.store.delete(uid, rev)
        return {"removed": True}

    @app.get("/api/tasks/{uid}/preview/{part}")
    def preview(space: Space, uid: str, part: Literal["cover", "S1", "S2", "S3"], rev: int):
        task = space.store.get(uid)
        if task["rev"] != rev:
            raise Problem("文案刚刚有更新，请刷新后再看", 409)
        space.store.allow("preview", 800)
        frame = design.preview(
            space.cfg, space.cfg.data / uid, task, None if part == "cover" else SHOTS.index(part)
        )
        return Response(frame, media_type="image/jpeg")

    @app.put("/api/tasks/{uid}/draft")
    def draft(space: Space, uid: str, body: Update):
        with space.store.edit(uid, body.rev) as task:
            proposed = edited(task, body.draft.model_dump())
            if proposed != task["draft"]:
                new_version(task)
                task["draft"] = proposed
        return space.present(task)

    @app.post("/api/tasks/{uid}/facts")
    def excerpt(space: Space, uid: str, body: Excerpt):
        text = clean(body.text, 50, "摘录")
        with space.store.edit(uid, body.rev) as task:
            p = task["product"]
            if text not in p["description"] or len(p["facts"]) >= 30:
                raise Problem("请逐字摘录当前商品描述，最多保留 30 条事实")
            if any(f["text"] == text for f in p["facts"]):
                raise Problem("该事实已经在列表中")
            new_version(task)
            fid = f"f{len(p['facts']) + 1}"
            p["facts"].append(
                {"id": fid, "text": text, "source": "商品描述 · 原文摘录", "sku_id": p["sku_id"]}
            )
            task["draft"]["fact"] = fid
        return space.present(task)

    @app.put("/api/tasks/{uid}/fact")
    def correction(space: Space, uid: str, body: Correction):
        text = clean(body.text, 50, "商品信息")
        with space.store.edit(uid, body.rev) as task:
            d, p = task["draft"], task["product"]
            if not body.verified or p["source"] != "manual":
                raise Problem("请重新核实自有商品的信息")
            if not any(c.isalnum() for c in text) or len(p["facts"]) >= 30:
                raise Problem("请填写有效的商品信息，单个作品最多保留 30 条依据")
            if not d["shots"] or not d["licensed"]:
                raise Problem("请先核实商品和图片")
            new_version(task)
            fact_id = "f" + str(len(p["facts"]) + 1)
            p["facts"].append({"id": fact_id, "text": text, "source": "本人更正并确认", "sku_id": None})
            d.update(fact=fact_id, verified=[fact_id])
            second = d["shots"][1]
            second.update(fact_ids=[fact_id], narration=text, subtitle=text, overlay=text)
            task["recordings"].pop("S2", None)
        return space.present(task)

    @app.get("/api/tasks/{uid}/template")
    def template(
        space: Space,
        uid: str,
        angle: Literal["classic", "guide", "direct", "scene"] = "classic",
        mode: Literal["motion", "h3", "image"] = "h3",
    ):
        return candidate(space.store.get(uid), angle, mode)

    @app.post("/api/tasks/{uid}/recordings/{sid}")
    def record(space: Space, uid: str, sid: str, rev: int, file: UploadFile):
        space.store.allow("record", 60)
        space.store.ensure_space()
        if sid not in SHOTS:
            raise Problem("镜头不存在")
        if not (file.filename or "").lower().endswith((".wav", ".mp3")):
            raise Problem(f"{sid} · 请选择 WAV 或 MP3")
        task = space.store.get(uid)
        folder = space.cfg.data / uid
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            src, out = Path(tmp) / "input", Path(tmp) / "take.wav"
            try:
                src.write_bytes(read_upload(file, 30 * 1024 * 1024))
                samples = convert_audio(src, out)
                if cfg.invite_only and samples > 60 * 48000:
                    raise Problem("试用版单段录音请控制在 60 秒内")
            except Problem as e:
                raise Problem(f"{sid} · {e.message}") from None
            sha = checksum(out)
            with space.store.edit(uid, rev) as task:
                s = next((s for s in task["draft"]["shots"] if s["shot_id"] == sid), None)
                if not s or not s["narration"].strip():
                    raise Problem(f"{sid} · 请先填写口播")
                new_version(task)
                name = f"take-{sha}.wav"
                os.replace(out, folder / name)
                task["recordings"][sid] = {
                    "file": name,
                    "text": digest(s["narration"]),
                    "sha256": sha,
                    "samples": samples,
                }
        return space.present(task)

    @app.get("/api/tasks/{uid}/listen/{sid}")
    def listen(space: Space, uid: str, sid: str):
        task = space.store.get(uid)
        d = task["draft"]
        s = next((s for s in d["shots"] if s["shot_id"] == sid), None)
        if not s or sid not in SHOTS or not s["narration"].strip():
            raise Problem("请先填写该段口播")
        if d["voice"] != "recording" or s["mode"] == "h3":
            raise Problem("请在成片中听原声，照片镜头可上传自己的录音")
        recording = task["recordings"].get(sid)
        space.store.allow("listen", 150)
        space.store.ensure_space()
        if cfg.invite_only and len(s["narration"]) > 100:
            raise Problem("试用版单段口播最多 100 字")
        return recording_audio(space.cfg.data / uid, s, recording)

    @app.post("/api/tasks/{uid}/run")
    def run(space: Space, uid: str, body: Generate):
        return space.present(space.jobs.start(uid, body.rev, body.action, body.confirmed, body.remote))

    @app.post("/api/tasks/{uid}/approve")
    def review(space: Space, uid: str, body: Approval):
        if not all((body.product, body.voice, body.subtitle, body.labels)):
            raise Problem("请逐项完成商品、口播、字幕和标识核对")
        with space.store.edit(uid, body.rev) as task:
            if task["state"] != "review" or errors(task):
                raise Problem("请先完成当前版本的生成和核对", 409)
            check_result(task, space.cfg.data / uid)
            task.update(state="approved", approved={"time": time.time(), "version": task["version"]})
        return space.present(task)

    @app.get("/api/tasks/{uid}/export")
    def export(
        space: Space, uid: str, version: int, kind: Literal["zip", "video", "cover", "text"] = "zip"
    ):
        with space.store.transaction() as db:
            task = space.store.fetch(db, uid)
            if (
                task["state"] != "approved"
                or version != task["version"]
                or task["approved"]["version"] != version
            ):
                raise Problem("只允许导出当前已通过审核的版本", 403)
            folder = space.cfg.data / uid
            check_result(task, folder)
            prefix = f"{media.package_kind(task)}-{uid}-v{version}"
            space.store.event(db, "export", uid)
            if kind in ("video", "zip") and media.package_kind(task) != "仅供测试":
                space.store.event(db, task["product"]["source"] + "_export", uid)
            if kind == "text":
                return Response(media.publish_info(task), media_type="text/plain")
            if kind in ("video", "cover"):
                path = folder / task["result"][kind]
                return FileResponse(path, filename=prefix + path.suffix)
            path = media.pack(folder, task)
        return FileResponse(path, filename=path.name, media_type="application/zip")

    @app.get("/api/tasks/{uid}/media/{name}")
    def asset(space: Space, uid: str, name: str):
        space.store.get(uid)
        if not re.fullmatch(
            r"img\d{2}\.jpg|(?:voice|take|track)-[0-9a-f]{64}\.wav|clip-[a-f0-9]{12}\.mp4|v\d+-[a-f0-9]{12}\.(?:mp4|jpg)",
            name,
        ):
            raise Problem("素材不存在", 404)
        path = space.cfg.data / uid / name
        if not path.is_file():
            raise Problem("素材不存在", 404)
        return FileResponse(path)

    creation.routes(app, Space)
    app.mount("/", StaticFiles(directory=ROOT / "web", html=True))
    return app


app = create_app()
