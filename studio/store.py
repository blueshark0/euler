import json
import secrets
import shutil
import sqlite3
import time
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timedelta, timezone

from .config import Problem
from .products import snapshot
from .script import errors, initial, ready_draft


def day():
    return str(datetime.now(timezone(timedelta(hours=8))).date())


def new_version(task):
    if task["result"]:
        task["versions"].append({k: deepcopy(task[k]) for k in ("version", "result", "draft", "approved")})
    if task["frozen"]:
        task["version"] += 1
    task.update(result=None, frozen=False, approved=None, message="", state="draft", stage="")


def display(task):
    data = deepcopy(task)
    data["issues"] = errors(task) if task["draft"]["shots"] else errors(task, True)
    data["material_issues"] = errors(task, True)
    data["status"] = {
        "draft": "待确认素材" if data["material_issues"] else "待确认分镜",
        "running": "处理中",
        "failed": "失败可重试",
        "unknown": "结果待确认",
        "waiting": "结果待确认",
        "length": "待确认时长",
        "review": "待审核",
        "approved": "已通过",
    }[data["state"]]
    return data


class Store:
    def __init__(self, folder, cfg=None):
        self.folder = folder
        self.limits = cfg if cfg and cfg.invite_only else None
        folder.mkdir(exist_ok=True, parents=True, mode=0o700)
        with self.transaction() as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS tasks(id TEXT PRIMARY KEY, data TEXT NOT NULL, updated REAL NOT NULL)"
            )
            db.execute("""CREATE TABLE IF NOT EXISTS drafts(
                          id TEXT PRIMARY KEY, operation TEXT UNIQUE NOT NULL, data TEXT NOT NULL,
                          updated REAL NOT NULL)""")
            db.execute("""CREATE TABLE IF NOT EXISTS events(
                          day TEXT, kind TEXT, uid TEXT, event TEXT, stamp INTEGER,
                          PRIMARY KEY(day,kind,event))""")
            db.execute("""CREATE TABLE IF NOT EXISTS feedback(
                          stamp INTEGER, score TEXT, body TEXT)""")

    @contextmanager
    def transaction(self):
        db = sqlite3.connect(self.folder / "studio.sqlite3", timeout=15)
        try:
            with db:
                db.execute("BEGIN IMMEDIATE")
                yield db
        finally:
            db.close()

    @staticmethod
    def ensure_idle(db):
        if db.execute(
            "SELECT 1 FROM tasks WHERE json_extract(data, '$.state')='running' LIMIT 1"
        ).fetchone():
            raise Problem("已有任务正在处理，请完成或暂停后再操作", 409)

    @staticmethod
    def fetch(db, uid):
        row = db.execute("SELECT data FROM tasks WHERE id=?", (uid,)).fetchone()
        if not row:
            raise Problem("未找到该任务", 404)
        return json.loads(row[0])

    def get(self, uid):
        with self.transaction() as db:
            return self.fetch(db, uid)

    def recent(self):
        with self.transaction() as db:
            rows = db.execute("""SELECT id,json_extract(data,'$.product.title'),json_extract(data,'$.version'),
                                 json_extract(data,'$.state'),json_extract(data,'$.product.source'),updated,
                                 json_extract(data,'$.result.cover'),json_extract(data,'$.draft.main'),
                                 json_extract(data,'$.draft.title'),json_extract(data,'$.result.check.seconds')
                                 FROM tasks ORDER BY updated DESC""")
            return [
                {
                    "id": uid,
                    "title": title,
                    "version": version,
                    "state": state,
                    "source": source,
                    "updated": stamp,
                    "thumb": cover or (main or "img01") + ".jpg",
                    "headline": headline,
                    "duration": duration,
                }
                for uid, title, version, state, source, stamp, cover, main, headline, duration in rows
            ]

    @staticmethod
    def count(db, kind):
        return db.execute("SELECT count(*) FROM events WHERE day=? AND kind=?", (day(), kind)).fetchone()[0]

    @staticmethod
    def task_count(db):
        return db.execute("SELECT (SELECT count(*) FROM tasks)+(SELECT count(*) FROM drafts)").fetchone()[0]

    @staticmethod
    def h3_used(db):
        return db.execute(
            "SELECT count(DISTINCT event) FROM events WHERE day=? AND kind IN ('h3','h3_reserve')", (day(),)
        ).fetchone()[0]

    def capacity(self):
        if not self.limits:
            return None
        with self.transaction() as db:
            return {
                kind: {
                    "remaining": max(
                        0, total - (self.h3_used(db) if kind == "h3" else self.count(db, kind))
                    ),
                    "total": total,
                }
                for kind, total in (("h3", self.limits.daily_h3), ("video", self.limits.daily_videos))
            }

    def ensure_space(self):
        if self.limits:
            used = 0
            for p in self.folder.glob("*/*"):
                try:
                    if p.is_file():
                        used += p.stat().st_size
                except FileNotFoundError:
                    continue
            if used > self.limits.space_mb * 1024 * 1024:
                raise Problem("作品空间已满，请下载并删除不再需要的作品", 409)
        if shutil.disk_usage(self.folder).free < 1024**3:
            raise Problem("工作台存储空间不足，请联系管理员清理空间", 507)

    def event(self, db, kind, uid, key=None):
        db.execute(
            "INSERT OR IGNORE INTO events VALUES(?,?,?,?,?)",
            (day(), kind, uid, key or uid, int(time.time())),
        )

    def allow(self, kind, limit):
        if self.limits:
            with self.transaction() as db:
                if self.count(db, kind) >= limit:
                    raise Problem("今天的操作次数已用完，请明天再试", 429)
                self.event(db, kind, "", secrets.token_hex(8))

    def feedback(self, score, body):
        self.allow("feedback", 8)
        with self.transaction() as db:
            db.execute("INSERT INTO feedback VALUES(?,?,?)", (int(time.time()), score, body))

    def delete(self, uid, rev):
        with self.transaction() as db:
            task = self.fetch(db, uid)
            if rev != task["rev"] or task["state"] in ("running", "waiting", "unknown"):
                raise Problem("作品状态有变化或仍在处理，请重新打开后再操作", 409)
            db.execute("DELETE FROM tasks WHERE id=?", (uid,))
        shutil.rmtree(self.folder / uid, ignore_errors=True)

    @staticmethod
    def save(db, task):
        task["rev"] += 1
        db.execute(
            "INSERT OR REPLACE INTO tasks VALUES(?,?,?)",
            (task["id"], json.dumps(task, ensure_ascii=False), time.time()),
        )

    def create(self, raw, uploads=None, source="sample", ready=False):
        self.ensure_space()
        self.allow("import", 60)
        uid = secrets.token_hex(6)
        folder = self.folder / uid
        folder.mkdir(mode=0o700)
        try:
            product = snapshot(folder, raw, uploads, source)
            task = {
                "id": uid,
                "rev": 0,
                "product": product,
                "draft": initial(product),
                "recordings": {},
                "runs": [],
                "versions": [],
                "version": 1,
                "result": None,
                "approved": None,
                "state": "draft",
                "stage": "",
                "message": "",
                "frozen": False,
                "submissions": 0,
            }
            if ready:
                task["draft"] = ready_draft(task)
            with self.transaction() as db:
                self.ensure_idle(db)
                if self.limits and self.task_count(db) >= self.limits.max_tasks:
                    raise Problem("作品数量已达上限，请先下载并删除旧作品", 409)
                self.event(db, source if source in ("manual", "alliance") else "example", uid)
                self.save(db, task)
            return task
        except Exception:
            shutil.rmtree(folder, ignore_errors=True)
            raise

    @contextmanager
    def edit(self, uid, rev, allow_pending=False):
        with self.transaction() as db:
            task = self.fetch(db, uid)
            self.ensure_idle(db)
            if task["rev"] != rev:
                raise Problem("任务已更新，请刷新后核对当前版本", 409)
            if task["state"] in ("waiting", "unknown") and not allow_pending:
                raise Problem("请先查询原任务或人工核对受理结果", 409)
            yield task
            if task["state"] == "running":
                run = task["runs"][-1]
                if self.limits:
                    if (
                        run["key"]
                        and not run.get("asset")
                        and not run.get("remote")
                        and self.h3_used(db) >= self.limits.daily_h3
                    ):
                        raise Problem("今天的 AI 运镜次数已用完，请选照片动效，或明天再试", 429)
                    if not run["resumes"] and self.count(db, "video") >= self.limits.daily_videos:
                        raise Problem("今天的成片次数已用完，请明天再试", 429)
                if not run["resumes"]:
                    self.event(db, "video", uid, run["id"])
            if task["state"] == "approved":
                self.event(db, "approved", uid)
            self.save(db, task)

    def checkpoint(self, task):
        with self.transaction() as db:
            old = self.fetch(db, task["id"])
            if (
                old["rev"] != task["rev"]
                or old["state"] != "running"
                or old["version"] != task["version"]
                or old["runs"][-1]["id"] != task["runs"][-1]["id"]
            ):
                raise Stale
            if old["submissions"] < task["submissions"]:
                self.event(db, "h3", task["id"], task["runs"][-1]["id"])
            if task["state"] in ("review", "failed", "unknown", "waiting"):
                self.event(db, task["state"], task["id"], task["runs"][-1]["id"])
            self.save(db, task)


class Stale(Exception):
    pass
