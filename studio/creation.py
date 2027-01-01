from pydantic import Field

from .config import Problem
from .delivery import approve, export
from .materials import preview
from .products import clean
from .revisions import change_title, decide, remove_fact, visual_change
from .script import Input


class Choice(Input):
    product_id: str = Field(pattern=r"^[0-9]{1,50}$")
    sku_id: str | None = Field(None, pattern=r"^[0-9]{1,50}$")
    variant: str = ""
    shared: list[str] = Field(default_factory=list, max_length=100)
    excerpt: str = ""
    planning: bool = False
    video: bool = False

    def selection(self, space):
        if not space.catalog:
            raise Problem("请先连接精选联盟", 403)
        variant = clean(self.variant, 50, "款式", self.sku_id is not None)
        return dict(
            self.model_dump(),
            variant=variant,
            source=space.catalog.source,
            shared=[clean(i, 64, "图片编号") for i in self.shared],
            excerpt=clean(self.excerpt, 80, "商品原文", True),
        )


class Start(Choice):
    operation: str = Field(pattern=r"^[a-zA-Z0-9_-]{8,80}$")
    preview: bool = False


def routes(app, Space):
    @app.post("/api/gallery")
    def gallery(space: Space, body: Choice):
        space.store.allow("catalog", 120)
        return preview(space.catalog, body.selection(space))

    @app.get("/api/drafts")
    def listing(space: Space, status: str = "全部", page: int = 1, limit: int = 20):
        return space.production.drafts.page(status, page, limit)

    @app.get("/api/drafts/{uid}/export")
    def download(space: Space, uid: str, version: int):
        from fastapi.responses import FileResponse

        path = export(space.production, uid, version)
        return FileResponse(path, media_type="application/zip", filename=path.name)

    @app.get("/api/drafts/{uid}/media/{name}")
    def media(space: Space, uid: str, name: str):
        from fastapi.responses import FileResponse

        from .drafts import files

        d = space.production.drafts.get(uid)
        path = space.cfg.data / uid / name
        if name not in files(d) or not path.is_file():
            raise Problem("资源失效或已移除，请刷新或重取", 404)
        return FileResponse(path)

    @app.post("/api/drafts")
    def start(space: Space, body: Start):
        selection = body.selection(space)
        selection.pop("operation")
        selection.pop("preview")
        return space.production.create(body.operation, selection, body.preview)

    @app.get("/api/drafts/{uid}")
    def detail(space: Space, uid: str):
        return space.production.drafts.get(uid)

    @app.delete("/api/drafts/{uid}")
    def delete(space: Space, uid: str, rev: int):
        space.production.drafts.delete(uid, rev)
        return {"removed": True}

    @app.post("/api/drafts/{uid}/recording")
    def record(space: Space, uid: str):
        space.production.drafts.get(uid)
        raise Problem("H3 视频保留原声，无法替换录音")

    @app.post("/api/drafts/{uid}/estimate")
    def estimate(space: Space, uid: str, body: Action):
        p = space.production
        d = p.drafts.get(uid)
        if d["rev"] != body.rev:
            raise Problem("版本已更新，请刷新", 409)
        return visual_change(p, d, body.shot_id, body.changes, False)

    @app.post("/api/drafts/{uid}")
    def act(space: Space, uid: str, body: Action):
        p = space.production
        with p.drafts.edit(uid, body.rev) as (d, db):
            transition(p, d, db, body)
        p.schedule(d)
        return d


class Action(Input):
    rev: int
    action: str
    shot_id: str = ""
    remote: str = ""
    confirmed: bool = False
    choice: Choice | None = None
    changes: dict = Field(default_factory=dict)


def transition(p, d, db, body):
    from .drafts import ACTIVE, revision
    from .h3 import job_id
    from .shoot import check_script, previous

    state = d["state"]
    v = d["current"]
    action = body.action
    s = next((x for x in v["shots"] if x["shot_id"] == body.shot_id), None)
    if state in ACTIVE:
        raise Problem("后台正在处理，请稍后刷新", 409)
    d["error"] = ""
    if action == "approve" and body.confirmed:
        approve(p, d, db)
    elif action == "visual" and body.confirmed:
        visual_change(p, d, body.shot_id, body.changes, True)
    elif action in ("adopt", "keep"):
        decide(d, action == "keep")
    elif action == "title" and v["result"]:
        change_title(p, d, body.changes.get("title"))
    elif action == "remove" and v["result"] and body.confirmed:
        remove_fact(d, body.changes.get("id"))
    elif action == "text" and s and (v["result"] or state == "待补充" and d.get("resume") == "合成中"):
        revision(d)
        edit_text(s, body.changes)
        s.pop("needs_review", None)
        s["status"] = "已完成"
        missing = [x["shot_id"] for x in v["shots"] if x.get("needs_review")]
        from pydantic import ValidationError

        from .planning import Scene

        try:
            Scene.model_validate({k: s[k] for k in Scene.model_fields})
        except ValidationError:
            raise Problem("请核对该镜头格式及事实") from None
        if missing:
            d.update(state="待补充", error="仍需核实：" + "、".join(missing))
        else:
            check_script(p.cfg, v)
            d.update(state="合成中")
    elif action == "restore" and v["result"]:
        from .shoot import asset_valid

        missing = [x for x in v["shots"] if not asset_valid(p.cfg.data / d["id"], x["asset"])]
        revision(d)
        if missing:
            for x in missing:
                a = previous(d, x)
                a.update(status="pending", error="本地缓存丢失")
                x.pop("asset", None)
                x.update(status="等待中")
            d.update(state="生成中")
        else:
            d.update(state="合成中")
    elif action == "confirm" and state == "待确认分镜":
        from .planning import direct_sound

        for shot in v["shots"]:
            if not shot.get("asset"):
                direct_sound(shot)
        check_script(p.cfg, v)
        d.update(state="生成中")
    elif action == "edit" and state == "待确认分镜" and s:
        revision(d)
        edit_text(s, body.changes)
        from .planning import direct_sound
        from .shoot import visual

        direct_sound(s)
        if s.get("asset") and visual(p.cfg, v, s) != s["asset"]["key"]:
            s.pop("asset")
            s.pop("attempt", None)
            s.update(status="等待中")
        check_script(p.cfg, v)
    elif action == "resume" and state in ("失败可重试", "待补充"):
        if any(x.get("needs_review") for x in v["shots"]):
            raise Problem("请先复核所有受影响镜头")
        if d["resume"] == "生成中" and any(
            x["status"] in ("生成失败", "结果待确认", "取回失败") for x in v["shots"]
        ):
            raise Problem("请选择具体镜头处理")
        d.update(state=d["resume"])
    elif action in ("refresh", "replan") and state in ("待确认分镜", "失败可重试", "待补充"):
        if any(a["status"] in ("unknown", "sending", "pending") for a in d["attempts"]):
            raise Problem("请先处理未完成的远端任务")
        if body.choice:
            selected = body.choice.selection(p.space)
            if any(d["selection"][key] != selected[key] for key in ("source", "product_id", "sku_id")):
                raise Problem("请为其他款式新建作品")
            if not selected["sku_id"] and selected["variant"] != d["selection"]["variant"]:
                raise Problem("请为新款式另建作品")
            d.update(selection=selected)
        if v["product"]:
            revision(d)
            if v["shots"]:
                v["reuse_candidates"] = [s["asset"] for s in v["shots"] if s.get("asset")]
            v.pop("planning", None)
            v.update(shots=[], compare=None)
        d.update(state="取数中" if action == "refresh" or not v["product"] else "策划中")
    elif s and action in ("retrieve", "retry", "attach"):
        a = previous(d, s)
        if not a or state not in ("部分失败", "失败可重试", "结果待确认", "待补充"):
            raise Problem("没有需要恢复的尝试", 409)
        if action == "retrieve" and a["status"] == "pending":
            if not a.get("remote") and a["id"] not in p.local_results:
                raise Problem("服务未提供可重取的任务编号，请核实后重做")
        elif action == "attach" and a["status"] == "unknown" and body.confirmed and not p.cfg.invite_only:
            a.update(remote=job_id(body.remote), status="pending", manual=True)
        elif (
            action == "retry"
            and body.confirmed
            and (
                a["status"] == "failed"
                or (a["status"] == "unknown" and not p.cfg.invite_only)
                or (a.get("sync") and a["status"] == "pending")
            )
        ):
            a.update(superseded=True, status="replaced", prior=a["status"])
            s.pop("attempt", None)
        else:
            raise Problem("请先核实原结果，确认重试可能重复扣费。受邀用户请联系邀请人。", 409)
        s.update(status="等待中", error="")
        d.update(state="生成中")
    else:
        raise Problem("当前版本不可执行此操作，请刷新", 409)


def edit_text(s, changes):
    for name in ("narration", "subtitle", "sync", "voice", "fact_ids"):
        if name in changes:
            s[name] = changes[name]
    if not isinstance(s["fact_ids"], list) or not all(isinstance(i, str) for i in s["fact_ids"]):
        raise Problem("请核对事实编号")
    for name in ("narration", "subtitle"):
        clean(s[name], 300, name)
    if type(s["sync"]) != bool or changes.get("voice", "original") not in ("local", "original"):
        raise Problem("H3 视频保留原声，请检查字幕方式")
    s["voice"] = "original"
    if s["sync"]:
        s["subtitle"] = s["narration"]
