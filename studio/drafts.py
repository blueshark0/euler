import json
import secrets
import shutil
import time
from contextlib import contextmanager
from copy import deepcopy

from .config import Problem
from .store import Stale

ACTIVE = ("取数中", "策划中", "生成中", "合成中")
WAITING = ("待比较", "待确认分镜", "待补充", "部分失败", "失败可重试", "结果待确认")
FILTERS = {"全部": (), "进行中": ACTIVE, "待处理": WAITING, "待审核": ("待审核",), "已通过": ("已通过",)}


def revision(d):
    v = d["current"]
    d["history"].append(deepcopy(v))
    v.update(version=v["version"] + 1, approved=None, result=None, created=time.time())


def version(d, number):
    for v in [d["current"], *d["history"]]:
        if v["version"] == number:
            return v
    raise Problem("找不到该版本", 404)


class Drafts:
    def __init__(self, store):
        self.store = store

    @staticmethod
    def read(db, uid):
        row = db.execute("SELECT data FROM drafts WHERE id=?", (uid,)).fetchone()
        if not row:
            raise Problem("未找到该草稿", 404)
        return json.loads(row[0])

    def get(self, uid):
        with self.store.transaction() as db:
            return self.read(db, uid)

    @staticmethod
    def save(db, d):
        d["rev"] += 1
        d["updated"] = time.time()
        db.execute(
            "UPDATE drafts SET data=?, updated=? WHERE id=?",
            (json.dumps(d, ensure_ascii=False), d["updated"], d["id"]),
        )

    def create(self, operation, selection, preview):
        with self.store.transaction() as db:
            row = db.execute("SELECT data FROM drafts WHERE operation=?", (operation,)).fetchone()
            if row:
                old = json.loads(row[0])
                if old["selection"] != selection or old["preview"] != preview:
                    raise Problem("操作编号已使用，请重新选择", 409)
                return old, False
            self.store.ensure_space()
            limits = self.store.limits
            if limits and self.store.task_count(db) >= limits.max_tasks:
                raise Problem("作品数量已达上限", 409)
            uid = secrets.token_hex(8)
            v = dict(
                version=1, created=time.time(), product=None, title="", shots=[], result=None, approved=None
            )
            d = dict(
                id=uid,
                selection=selection,
                rev=0,
                preview=preview,
                state="取数中",
                error="",
                current=v,
                history=[],
                attempts=[],
                submissions=0,
                playable=None,
                worker=None,
            )
            db.execute("INSERT INTO drafts VALUES(?,?,?,?)", (uid, operation, "{}", 0))
            self.save(db, d)
            (self.store.folder / uid).mkdir(mode=0o700)
            return d, True

    @contextmanager
    def edit(self, uid, rev, worker=None):
        with self.store.transaction() as db:
            d = self.read(db, uid)
            if rev != d["rev"] or worker != d["worker"]:
                if worker:
                    raise Stale
                raise Problem("草稿已更新，请刷新后核对", 409)
            yield d, db
            self.save(db, d)

    def delete(self, uid, rev):
        with self.store.transaction() as db:
            d = self.read(db, uid)
            if (
                d["rev"] != rev
                or d["state"] in ACTIVE
                or any(a["status"] in ("unknown", "pending", "sending") for a in d["attempts"])
            ):
                raise Problem("状态已变化或有未核实的尝试，请先处理", 409)
            db.execute("DELETE FROM drafts WHERE id=?", (uid,))
        shutil.rmtree(self.store.folder / uid, ignore_errors=True)

    def page(self, status, page, limit):
        if status not in FILTERS or not 1 <= page <= 1000000000 or not 1 <= limit <= 100:
            raise Problem("请核对筛选和页码")
        states = FILTERS[status]
        where = (
            " WHERE json_extract(data,'$.state') IN (" + ",".join("?" for _ in states) + ")"
            if states
            else ""
        )
        with self.store.transaction() as db:
            count = db.execute("SELECT count(*) FROM drafts" + where, states).fetchone()[0]
            rows = db.execute(
                "SELECT data FROM drafts" + where + " ORDER BY updated DESC,id DESC LIMIT ? OFFSET ?",
                (*states, limit, limit * (page - 1)),
            )
            items = []
            for (raw,) in rows:
                d = json.loads(raw)
                v = d["current"]
                p = v["product"] or d["selection"]
                thumb = next((i.get("file") for i in p.get("images", []) if i.get("file")), None)
                items.append(
                    dict(
                        id=d["id"],
                        rev=d["rev"],
                        title=p.get("title", p["product_id"]),
                        variant=p.get("variant", ""),
                        product_id=p["product_id"],
                        sku_id=p.get("sku_id"),
                        state=d["state"],
                        error=d["error"],
                        done=sum(bool(s.get("asset")) for s in v["shots"]),
                        total=len(v["shots"]),
                        updated=d["updated"],
                        thumb=thumb,
                        version=v["version"],
                    )
                )
        return dict(items=items, count=count)


def files(d):
    for v in [d["current"], *d["history"]]:
        if v["product"]:
            for i in v["product"]["images"]:
                if i.get("file"):
                    yield i["file"]
        for s in v["shots"]:
            if s.get("asset"):
                yield s["asset"]["file"]
            if s.get("recording"):
                yield s["recording"]["file"]
        if v["result"]:
            yield v["result"]["video"]
            yield v["result"]["cover"]
            for item in v["result"]["timeline"]:
                yield item["audio"]["file"]
