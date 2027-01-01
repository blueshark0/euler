import os
import secrets
import shutil
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import RLock

from .config import ELMAX, VIDEO, Problem, checksum, digest
from .h3 import Elmax, RemoteFailed, Unknown, job_id
from .media import probe
from .planning import Scene, validate, video_prompt
from .store import Stale, day


def asset_valid(folder, asset):
    if not asset:
        return False
    path = folder / asset["file"]
    return path.is_file() and checksum(path) == asset["sha"]


def original(v, s):
    return next(i for i in v["product"]["images"] if i["id"] == s["image_id"])


def visual(cfg, v, s):
    return digest(
        [
            v["product"]["sku_id"],
            v["product"]["variant"],
            original(v, s)["sha"],
            video_prompt(s),
            cfg.h3_model,
            cfg.base,
            VIDEO,
        ]
    )


def check_script(cfg, v):
    validate(
        cfg,
        v["product"],
        dict(title=v["title"], shots=[{k: s[k] for k in Scene.model_fields} for s in v["shots"]]),
    )


def previous(d, s):
    return next((a for a in reversed(d["attempts"]) if a["id"] == s.get("attempt")), None)


def reserve(store, db, uid, kind, event, limit):
    if db.execute(
        "SELECT 1 FROM events WHERE kind=? AND event=? AND (kind!='h3_reserve' OR day=?)",
        (kind, event, day()),
    ).fetchone():
        return
    used = store.h3_used(db) if kind == "h3_reserve" else store.count(db, kind)
    if store.limits and used >= limit:
        raise Problem("今日制作或 AI 运镜额度不足，已暂停", 429)
    store.event(db, kind, uid, event)


class Shoot:
    def __init__(self, owner, d):
        self.owner = owner
        self.d = d
        self.v = d["current"]
        self.cfg = owner.cfg
        self.folder = self.cfg.data / d["id"]
        self.client = owner.space.jobs.h3
        self.lock = RLock()

    def checkpoint(self, action=None):
        self.owner.checkpoint(self.d, action)

    def new_attempt(self, s, save=True):
        d = self.d
        sid = s["shot_id"]
        a = dict(
            id=secrets.token_hex(12),
            version=self.v["version"],
            shot_id=sid,
            image_id=s["image_id"],
            number=1 + sum(i["shot_id"] == sid for i in d["attempts"]),
            key=visual(self.cfg, self.v, s),
            prompt=video_prompt(s),
            model=self.cfg.h3_model,
            params=VIDEO,
            status="intent",
            started=time.time(),
            sent=False,
            remote=None,
            error="",
            downloaded=False,
        )
        d["attempts"].append(a)
        s.update(attempt=a["id"], status="等待中")
        if save:
            self.checkpoint()
        return a

    def mark_sent(self, a):
        with self.lock:
            if not a["sent"]:
                a.update(sent=True, sent_at=time.time())
                self.d["submissions"] += 1
                self.checkpoint(lambda db: self.owner.store.event(db, "h3", self.d["id"], a["id"]))

    def one(self, s):
        d = self.d
        sid = s["shot_id"]
        with self.lock:
            a = previous(d, s)
            if a and a["status"] in ("sending", "unknown"):
                a.update(status="unknown", error="受理不明，请核对原任务，重试可能重复扣费")
                s.update(status="结果待确认", error=a["error"])
                self.checkpoint()
                return
            if a and a["status"] == "failed":
                return
            if not a:
                a = self.new_attempt(s)
            if a["status"] == "intent" and a["key"] != visual(self.cfg, self.v, s):
                raise Problem(f"{sid} 模型或输入已变化，请核对原任务")
            source = self.folder / original(self.v, s)["file"]
            if a["status"] == "intent":
                self.owner.verify_images(d, [s["image_id"]], "video")
                self.owner.guard()
                s.update(status="生成中", error="")
                self.checkpoint(
                    lambda db: reserve(
                        self.owner.store, db, d["id"], "h3_reserve", a["id"], self.cfg.daily_h3
                    )
                )
                self.owner.guard()
                a.update(status="sending")
                self.checkpoint()
        try:
            if a["status"] == "sending":
                if type(self.client) is Elmax:
                    ref = self.client.submit(source, a["prompt"], lambda: self.mark_sent(a))
                else:
                    self.mark_sent(a)
                    ref = self.client.submit(source, a["prompt"])
                with self.lock:
                    if isinstance(ref, Path):
                        a["sync"] = True
                        self.owner.local_results[a["id"]] = ref
                    else:
                        a["remote"] = job_id(ref)
                    a.update(status="pending", accepted=time.time())
                    self.checkpoint()
            with tempfile.TemporaryDirectory(dir=self.folder) as tmp:
                path = Path(tmp) / "download.mp4"
                if a["remote"]:
                    self.client.wait(a["remote"], lambda value: None)
                    self.client.download(a["remote"], path)
                elif a.get("sync") and a["id"] in self.owner.local_results:
                    shutil.copyfile(self.owner.local_results[a["id"]], path)
                else:
                    raise Problem("同步服务无法重新取回，请检查原文件挂载或确认重做")
                _, _, seconds = probe(path)
                sha = checksum(path)
                name = "shot-" + a["id"] + ".mp4"
                os.replace(path, self.folder / name)
            with self.lock:
                asset = dict(
                    file=name,
                    sha=sha,
                    seconds=seconds,
                    key=a["key"],
                    real=type(self.client) is Elmax
                    and self.cfg.base.startswith("https://")
                    and not a.get("manual"),
                    attempt=a["id"],
                )
                self.owner.local_results.pop(a["id"], None)
                a.update(status="done", downloaded=True, asset=asset, error="")
                s.update(status="已完成", asset=asset, error="")
        except Stale:
            raise
        except Exception as e:
            with self.lock:
                if isinstance(e, RemoteFailed):
                    status, label = "failed", "生成失败"
                elif a["status"] == "sending" or isinstance(e, Unknown):
                    status, label = "unknown", "结果待确认"
                else:
                    status, label = "pending", "取回失败"
                msg = (
                    e.message.removeprefix("S1 · ")
                    if isinstance(e, Problem)
                    else "请检查结果下载或共享挂载"
                )
                if status == "unknown":
                    msg += "，重新提交可能重复扣费"
                a.setdefault("failures", []).append(dict(status=status, error=msg, time=time.time()))
                a.update(status=status, error=msg)
                s.update(status=label, error=msg)
        with self.lock:
            a.update(elapsed=round(time.time() - a["started"], 3))
            self.checkpoint()

    def run(self):
        d, v = self.d, self.v
        check_script(self.cfg, v)
        shots = v["shots"]
        if v.get("compare") or any(
            previous(d, s) is None or previous(d, s)["status"] == "intent" for s in shots
        ):
            self.owner.verify_images(d, [s["image_id"] for s in shots], "video")
        todo = []
        for s in shots:
            if s.get("asset") and s["asset"]["key"] != visual(self.cfg, v, s):
                raise Problem("已保存的生成参数已变化，请重新核对后再制作")
            if not asset_valid(self.folder, s.get("asset")):
                s.pop("asset", None)
                if s["status"] not in ("取回失败", "生成失败", "结果待确认"):
                    todo.append(s)
        fresh = sum(previous(d, s) is None for s in todo)
        if fresh and type(self.client) is Elmax and not self.cfg.h3_ready:
            raise Problem("请检查 H3 服务配置", 403)

        new = [self.new_attempt(s, save=False) for s in todo if previous(d, s) is None]

        def preflight(db):
            store = self.owner.store
            if store.limits and fresh and fresh + store.h3_used(db) > self.cfg.daily_h3:
                raise Problem("今日 AI 运镜额度不足，未发送新请求", 429)
            for row in todo:
                a = previous(d, row)
                if a["status"] == "intent":
                    reserve(store, db, d["id"], "h3_reserve", a["id"], self.cfg.daily_h3)
            reserve(store, db, d["id"], "video", d["id"] + "-" + str(v["version"]), self.cfg.daily_videos)

        try:
            self.checkpoint(preflight)
        except Problem:
            for a in new:
                d["attempts"].remove(a)
                next(s for s in todo if s.get("attempt") == a["id"]).pop("attempt")
            raise
        workers = self.cfg.parallel
        if isinstance(self.client, Elmax) and self.cfg.base == ELMAX:
            workers = min(workers, 2)
        if workers == 1:
            for s in todo:
                self.one(s)
        else:
            with ThreadPoolExecutor(workers) as pool:
                list(pool.map(self.one, todo))
        bad = [s for s in shots if not s.get("asset")]
        if bad:
            state = (
                "结果待确认"
                if any(s["status"] == "结果待确认" for s in bad)
                else "部分失败"
                if len(bad) < len(shots)
                else "失败可重试"
            )
            d.update(
                state=state,
                error="，".join(s["shot_id"] + " " + s.get("error", s["status"]) for s in bad),
                resume="生成中",
            )
        else:
            d.update(state="待比较" if v.get("compare") else "合成中", error="")
