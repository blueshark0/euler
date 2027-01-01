import os
import secrets
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import media
from .audio import FPS, original_audio, recording_audio, timeline
from .config import VIDEO, Problem, checksum, digest
from .h3 import Elmax, Pending, RemoteFailed, Unknown, job_id
from .script import validate
from .store import Stale, new_version


def visual_key(task, cfg):
    d = task["draft"]
    first = d["shots"][0] if d["shots"] else None
    if not first or first["mode"] != "h3":
        return None
    picture = next((img["sha256"] for img in task["product"]["images"] if img["id"] == first["image_id"]), "")
    return digest(
        [task["product"]["sku_id"], d["variant"], picture, first["prompt"], "oula-h3", cfg.base, VIDEO]
    )


def cached_clip(task, key):
    if key:
        for run in reversed(task["runs"]):
            asset = run.get("asset")
            if asset and run["key"] == key:
                return asset
    return None


def finish_stage(task):
    run = task["runs"][-1]
    stage = task["stage"]
    if stage and run.get("stage_start"):
        diff = max(0, time.time() - run["stage_start"])
        run["timings"][stage] = round(run["timings"].get(stage, 0) + diff, 3)
        run["stage_start"] = None
        run["elapsed"] = round(sum(run["timings"].values()), 3)


class Jobs:
    def __init__(self, store, cfg, client=None, pool=None):
        self.store, self.cfg = store, cfg
        self.h3 = client or Elmax(cfg)
        self.pool = pool or ThreadPoolExecutor(max_workers=1, thread_name_prefix="euler")

    def recover(self):
        for row in self.store.recent():
            if row["state"] != "running":
                continue
            task = self.store.get(row["id"])
            run = task["runs"][-1]
            if run["phase"] == "sending":
                self.stop(task, "unknown", "S1 · 提交期间服务中断，请人工核对是否已受理，切勿重复提交")
            elif run.get("remote") or run.get("asset") or not run["key"]:
                self.pool.submit(self.execute, task["id"], run["id"])
            else:
                self.stop(task, "failed", "本机处理被中断，尚未提交 H3，请确认重试")

    def start(self, uid, rev, action, confirmed, remote=""):
        self.store.ensure_space()
        if self.cfg.invite_only and action in ("attach", "retry_checked"):
            raise Problem("请联系邀请人核对原来的生成记录", 403)
        with self.store.edit(uid, rev, allow_pending=True) as task:
            folder = self.cfg.data / uid
            state = task["state"]
            run = task["runs"][-1] if task["runs"] else None
            if not confirmed:
                raise Problem("请先核对标题、依据、画面、脚本和音源")
            if state == "unknown" and action in ("attach", "retry_checked"):
                if action == "attach":
                    run.update(remote=job_id(remote), phase="poll")
                    action = "resume"
                else:
                    run["checked"] = True
                    action = "retry"
                    state = "failed"
            elif state in ("waiting", "unknown") and (state == "unknown" or action != "resume"):
                raise Problem("请先核对受理结果或继续查询，禁止重复提交", 409)
            if action == "resume":
                if state not in ("length", "waiting", "unknown"):
                    raise Problem("当前没有可继续的步骤", 409)
                if state == "length":
                    run["length_ok"] = True
                elif not run.get("remote"):
                    raise Problem("请先核对原远端任务编号", 409)
                validate(self.cfg, folder, task, bool(run["key"] and not run.get("asset")))
                run["resumes"] += 1
            else:
                if not (
                    (state == "draft" and action == "generate")
                    or (state == "failed" and action == "retry")
                    or (state in ("review", "approved") and action in ("redo", "compose"))
                ):
                    raise Problem("当前步骤不允许该操作，请刷新后检查", 409)
                key = visual_key(task, self.cfg)
                redo = action == "redo" or action == "retry" and run["redo"] and not run.get("asset")
                if redo and not key:
                    raise Problem("原图模式无需重做 H3")
                asset = None if redo else cached_clip(task, key)
                if key and not asset and (action == "compose" or action == "retry" and run.get("asset")):
                    raise Problem("原镜头文件不可用，请先恢复本地素材，不会自动提交 H3")
                validate(self.cfg, folder, task, bool(key and not asset))
                if action in ("redo", "compose"):
                    new_version(task)
                run = {
                    "id": secrets.token_hex(6),
                    "version": task["version"],
                    "action": action,
                    "script": "template",
                    "voice": task["draft"]["voice"],
                    "source": task["product"]["source"],
                    "attempt": 1 + sum(r["version"] == task["version"] for r in task["runs"]),
                    "started": time.time(),
                    "redo": redo,
                    "key": key,
                    "asset": asset,
                    "phase": "cached" if asset else "ready",
                    "remote": None,
                    "submitted": 0,
                    "timings": {},
                    "elapsed": 0,
                    "resumes": 0,
                    "status": "running",
                    "draft_hash": digest(task["draft"]),
                    "length_ok": False,
                }
                task["runs"].append(run)
            run.update(status="running", error="", stage_start=time.time())
            task.update(
                frozen=True, state="running", message="", stage="等待制作" if self.cfg.invite_only else "准备"
            )
        self.pool.submit(self.execute, uid, run["id"])
        return task

    def stage(self, task, name):
        finish_stage(task)
        task.update(stage=name, message="")
        task["runs"][-1]["stage_start"] = time.time()
        self.store.checkpoint(task)

    def stop(self, task, state, message=""):
        finish_stage(task)
        task.update(state=state, message=message)
        run = task["runs"][-1]
        run.update(status=state, error=message, ended=time.time())
        self.store.checkpoint(task)

    def execute(self, uid, run_id):
        task = self.store.get(uid)
        if task["state"] != "running" or task["runs"][-1]["id"] != run_id:
            return
        try:
            try:
                self.pipeline(task)
            except Unknown as e:
                self.stop(task, "unknown", e.message)
            except Pending as e:
                self.stop(task, "waiting", e.message)
            except RemoteFailed as e:
                task["runs"][-1]["phase"] = "rejected"
                self.stop(task, "failed", e.message)
            except Exception as e:
                phase = task["runs"][-1]["phase"]
                if phase == "sending":
                    self.stop(task, "unknown", "S1 · 接收结果不明，请核对远端任务")
                elif phase in ("poll", "download"):
                    self.stop(task, "waiting", "S1 · 原任务仍可查询，请检查网络、结果文件和配置")
                else:
                    message = (
                        e.message if isinstance(e, Problem) else "本机处理失败，请检查依赖、磁盘与输入文件"
                    )
                    self.stop(task, "failed", message)
        except Stale:
            return

    def pipeline(self, task):
        folder = self.cfg.data / task["id"]
        run = task["runs"][-1]
        d, product = task["draft"], task["product"]
        self.stage(task, "准备音轨")
        if d["voice"] == "local":
            d["voice"] = "original"
        run["voice"] = d["voice"]
        tracks = []
        for s in d["shots"]:
            if d["voice"] == "recording" and s["mode"] != "h3":
                tracks.append(recording_audio(folder, s, task["recordings"].get(s["shot_id"])))
            else:
                tracks.append(original_audio(folder, s))
        run["timeline"] = timeline(self.cfg, d["shots"], tracks)
        tl = run["timeline"]
        frames = sum(item["frames"] for item in tl)
        seconds = frames / FPS
        if self.cfg.invite_only and seconds > 60:
            raise Problem("这条视频超过试用版 60 秒上限，请缩短口播或录音再试")
        if not 12 <= seconds <= 20 and not run["length_ok"]:
            self.stop(task, "length", f"预计全片 {seconds:.2f} 秒，超出 12–20 秒，请改稿或按实际时长继续")
            return
        if run["key"]:
            self.first_shot(task, folder)
            asset = run["asset"]
            tl[0].update(
                audio=original_audio(folder, d["shots"][0], asset["file"]),
                clip=asset["file"],
                asset_id=asset["id"],
                remote=asset["remote"],
                clip_frames=min(asset["frames"], tl[0]["frames"]),
                still_frames=max(0, tl[0]["frames"] - asset["frames"]),
            )
        self.stage(task, "合成")
        name = f"v{task['version']}-{run['id']}"
        render_key = digest(
            [
                tl,
                [s["overlay"] or d["short_name"] for s in d["shots"]],
                checksum(Path(self.cfg.font)),
                d.get("theme", "classic"),
                "layout-v4" if run["key"] else "layout-v3",
            ]
        )
        old = next(
            (v["result"] for v in reversed(task["versions"]) if v["result"]["render_key"] == render_key), None
        )
        video = folder / f"{name}.mp4"
        poster = folder / f"{name}.jpg"
        with tempfile.TemporaryDirectory(dir=folder) as work:
            tmp = Path(work)
            media.cover(self.cfg, folder, product, d, tmp / "poster.jpg")
            if (
                old
                and run["action"] != "compose"
                and (folder / old["video"]).is_file()
                and checksum(folder / old["video"]) == old["check"]["sha256"]
            ):
                run["reuse_video"] = True
                video = folder / old["video"]
                source = video
            else:
                source = tmp / "render.mp4"
                media.render(self.cfg, folder, product, d, tl, source)
            self.stage(task, "校验")
            check = media.verify(source, frames)
            if source != video:
                os.replace(source, video)
            os.replace(tmp / "poster.jpg", poster)
        task["result"] = {
            "video": video.name,
            "cover": poster.name,
            "check": check,
            "render_key": render_key,
            "run_id": run["id"],
            "timeline": tl,
            "cover_sha256": checksum(poster),
            "real_h3": bool(run["asset"] and run["asset"]["real"]),
        }
        self.stop(task, "review")

    def first_shot(self, task, folder):
        run = task["runs"][-1]
        if run["asset"]:
            asset = run["asset"]
            file = folder / asset["file"]
            if file.is_file() and checksum(file) == asset["sha256"]:
                return
            run.update(phase="download", remote=asset["remote"], asset=None, repair=asset)
        if run["phase"] == "ready":
            first = task["draft"]["shots"][0]
            image = next(i for i in task["product"]["images"] if i["id"] == first["image_id"])
            validate(self.cfg, folder, task, True)
            run.update(
                phase="sending",
                submitted=1,
                parameters=VIDEO,
                image_sha256=image["sha256"],
                prompt=first["prompt"],
                shot_id="S1",
            )
            task["submissions"] += 1
            self.stage(task, "提交 S1")
            remote = self.h3.submit(folder / image["file"], first["prompt"])
            run.update(remote=remote, phase="poll")
            self.store.checkpoint(task)
        if run["phase"] == "poll":
            self.stage(task, "镜头生成")

            def progress(message):
                if task["message"] != message:
                    task["message"] = message
                    self.store.checkpoint(task)

            self.h3.wait(run["remote"], progress)
            run["phase"] = "download"
        if run["phase"] != "download" or not run["remote"]:
            raise Unknown("S1 · 未能确定任务状态，请先人工核对")
        self.stage(task, "取回文件")
        local_id = "clip-" + run["id"]
        path = folder / f"{local_id}.mp4"
        repair = run.get("repair")
        if repair or not path.is_file():
            temp = folder / f"{local_id}.part"
            try:
                self.h3.download(run["remote"], temp)
                media.probe(temp)
                if repair and checksum(temp) == repair["sha256"]:
                    local_id, path = repair["id"], folder / repair["file"]
                os.replace(temp, path)
            except Problem:
                raise Pending("S1 · 视频暂时不可用或损坏，请重新获取结果，原任务不会重新提交") from None
            finally:
                temp.unlink(missing_ok=True)
        _, _, duration = media.probe(path, decode=False)
        run.pop("repair", None)
        run.update(
            phase="saved",
            asset={
                "id": local_id,
                "file": path.name,
                "remote": run["remote"],
                "real": isinstance(self.h3, Elmax),
                "sha256": checksum(path),
                "frames": round(duration * FPS),
            },
        )
        self.store.checkpoint(task)
