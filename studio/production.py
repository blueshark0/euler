import json
import secrets
from concurrent.futures import ThreadPoolExecutor

from .config import Problem
from .drafts import ACTIVE, Drafts
from .shoot import Shoot
from .store import Stale


class Production:
    def __init__(self, space, pool: ThreadPoolExecutor, active=lambda: True):
        self.space = space
        self.cfg = space.cfg
        self.store = space.store
        self.drafts = Drafts(self.store)
        self.pool = pool
        self.active = active
        self.local_results = {}

    def create(self, operation, selection, preview):
        d, fresh = self.drafts.create(operation, selection, preview)
        if fresh:
            self.schedule(d)
        return d

    def recover(self):
        with self.store.transaction() as db:
            rows = db.execute("SELECT data FROM drafts ORDER BY updated").fetchall()
            pending = []
            for (row,) in rows:
                d = json.loads(row)
                if d["state"] in ACTIVE:
                    d["worker"] = None
                    self.drafts.save(db, d)
                    pending.append(d)
        for d in pending:
            self.schedule(d)

    def schedule(self, d):
        if d["state"] in ACTIVE:
            self.pool.submit(self.run, d["id"], d["rev"])

    def checkpoint(self, d, mutate=None):
        with self.drafts.edit(d["id"], d["rev"], d["worker"]) as (saved, db):
            if mutate:
                mutate(db)
            if saved["state"] != d["state"] and d["state"] in (
                "失败可重试",
                "部分失败",
                "结果待确认",
                "待审核",
            ):
                self.store.event(
                    db,
                    "review" if d["state"] == "待审核" else "failed",
                    d["id"],
                    d["id"] + "-" + str(d["current"]["version"]),
                )
            saved.update(d)
            if d["state"] not in ACTIVE:
                saved["worker"] = None
                db.executemany(
                    "DELETE FROM events WHERE kind='h3_reserve' AND event=?",
                    [(a["id"],) for a in d["attempts"] if a["status"] == "intent"],
                )
        d.update(saved)

    def guard(self):
        if not self.active():
            raise Problem("此空间已停用，已停止制作", 403)
        self.store.ensure_space()

    def run(self, uid, rev):
        try:
            with self.drafts.edit(uid, rev) as (d, db):
                if d["state"] not in ACTIVE:
                    raise Stale
                d["worker"] = secrets.token_hex(8)
        except (Problem, Stale):
            return
        try:
            while d["state"] in ACTIVE:
                self.guard()
                stage = d["state"]
                step = dict(zip(ACTIVE, ("fetch", "plan", "generate", "compose")))[stage]
                getattr(self, step)(d)
                if stage == d["state"]:
                    raise Problem("阶段未完成，请检查配置后继续")
                self.checkpoint(d)
        except Stale:
            return
        except Exception as exc:
            message = exc.message if isinstance(exc, Problem) else "处理失败，请检查本地依赖和存储后重试"
            d.update(
                resume=d["state"],
                state="待补充"
                if isinstance(exc, Problem) and exc.code in (403, 422, 429)
                else "失败可重试",
                error=message,
            )
            try:
                self.checkpoint(d)
            except Stale:
                return

    def fetch(self, d):
        from .materials import require_inputs, snapshot

        v = d["current"]
        p = snapshot(self.space.catalog, d["selection"], self.cfg.data / d["id"])
        v.update(product=p, title=p["title"])
        with self.store.transaction() as db:
            self.store.event(db, "alliance" if p["official"] else "example", d["id"])
        require_inputs(p)
        d.update(state="策划中")

    def verify_images(self, d, ids, purpose):
        from .materials import recheck

        self.guard()
        recheck(
            self.space.catalog,
            d["selection"],
            self.cfg.data / d["id"],
            d["current"]["product"],
            ids,
            purpose,
        )
        self.guard()

    def plan(self, d):
        from .planning import direct_sound, propose, validate

        v = d["current"]
        output, trace = propose(
            self.cfg,
            self.space.planner,
            v["product"],
            self.cfg.data / d["id"],
            lambda ids: self.verify_images(d, ids, "plan"),
        )
        v["planning"] = trace
        v.update(validate(self.cfg, v["product"], output))
        from .shoot import asset_valid, visual

        pool = v.pop("reuse_candidates", [])
        for row in v["shots"]:
            direct_sound(row)
            row.update(status="等待中", sync=row["subtitle"] == row["narration"])
            key = visual(self.cfg, v, row)
            hit = next(
                (a for a in pool if a["key"] == key and asset_valid(self.cfg.data / d["id"], a)), None
            )
            if hit:
                pool.remove(hit)
                row.update(status="已完成", asset=hit, attempt=hit["attempt"])
        d.update(state="待确认分镜" if d["preview"] else "生成中")

    def generate(self, d):
        Shoot(self, d).run()

    def compose(self, d):
        from . import audio, media
        from .config import checksum
        from .shoot import asset_valid

        v = d["current"]
        folder = self.cfg.data / d["id"]
        from .shoot import check_script, reserve

        check_script(self.cfg, v)
        if self.store.limits:
            with self.store.transaction() as db:
                reserve(
                    self.store,
                    db,
                    d["id"],
                    "video",
                    d["id"] + "-" + str(v["version"]),
                    self.cfg.daily_videos,
                )
        voices = []
        for s in v["shots"]:
            if not asset_valid(folder, s.get("asset")):
                s.pop("asset", None)
                s.update(status="取回失败", error="片段缓存已失效，请重新获取")
                a = next(a for a in d["attempts"] if a["id"] == s["attempt"])
                a.update(status="pending", error=s["error"])
                d.update(state="部分失败", resume="生成中", error=s["shot_id"] + " " + s["error"])
                return
            s["voice"] = "original"
            voices.append(audio.original_audio(folder, s, s["asset"]["file"]))
        line = audio.timeline(self.cfg, [s | dict(mode="scene") for s in v["shots"]], voices)
        frames = sum(i["frames"] for i in line)
        if frames > self.cfg.max_seconds * audio.FPS:
            raise Problem("镜头超过总时长预算，请缩短分镜")
        for item, s in zip(line, v["shots"], strict=True):
            asset = s["asset"]
            original_frames = round(asset["seconds"] * audio.FPS)
            item.update(
                clip=asset["file"],
                padded=max(0, item["frames"] - original_frames),
                trimmed=max(0, original_frames - item["frames"]),
            )
        name = f"movie-{v['version']}-{secrets.token_hex(5)}.mp4"
        media.render(self.cfg, folder, v["product"], v, line, folder / name)
        check = media.verify(folder / name, frames)
        cover = media.portrait(self.cfg, folder, v)
        v["result"] = dict(
            video=name, check=check, cover=cover, cover_sha=checksum(folder / cover), timeline=line
        )
        d.update(state="待审核", playable=v["version"], error="")
