import os
import time
from zipfile import ZipFile

from .config import Problem, checksum, digest
from .shoot import asset_valid, check_script


def official(v):
    return (
        v["product"]["source"] == "alliance"
        and v["product"]["official"]
        and v["planning"]["real"]
        and all(s["asset"]["real"] for s in v["shots"])
    )


def validate_files(folder, v):
    r = v["result"]
    if not r or any(
        not (folder / r[k]).is_file() or checksum(folder / r[k]) != sha
        for k, sha in (("video", r["check"]["sha256"]), ("cover", r["cover_sha"]))
    ):
        raise Problem("当前成片或封面已失效，请重新合成", 409)


def approve(p, d, db):
    if d["state"] != "待审核":
        raise Problem("当前版本尚不可审核", 409)
    v = d["current"]
    folder = p.cfg.data / d["id"]
    check_script(p.cfg, v)
    validate_files(folder, v)
    if any(not asset_valid(folder, s.get("asset")) for s in v["shots"]):
        raise Problem("请先恢复失效镜头", 409)
    v["approved"] = dict(
        time=time.time(),
        version=v["version"],
        task=d["id"],
        signature=digest(v["result"]),
        official=official(v),
    )
    p.store.event(db, "approved", d["id"])
    d.update(state="已通过")


def publish(v):
    p = v["product"]
    return "\n".join(
        [
            "精选联盟" if official(v) else "仅供测试，请勿发布",
            v["title"],
            p["title"],
            "商品 ID " + p["product_id"],
            "款式 " + p["variant"],
            "SKU " + (p["sku_id"] or "未提供"),
            "发布前请核对商品挂车、AI 生成内容声明及适用的广告标识。",
        ]
    )


def export(p, uid, number):
    with p.store.transaction() as db:
        d = p.drafts.read(db, uid)
        v = d["current"]
        a = v["approved"]
        if (
            d["state"] != "已通过"
            or not a
            or number != v["version"]
            or number != a["version"]
            or uid != a["task"]
            or digest(v["result"]) != a["signature"]
            or official(v) != a["official"]
        ):
            raise Problem("只允许下载当前人工审核通过的版本", 403)
        folder = p.cfg.data / uid
        validate_files(folder, v)
        prefix = "精选联盟" if official(v) else "仅供测试"
        target = folder / f"{prefix}-{uid}-v{number}.zip"
        if a.get("zip_sha"):
            if not target.exists() or checksum(target) != a["zip_sha"]:
                raise Problem("已审核作品包缺失或损坏，请重新核对", 409)
        else:
            tmp = target.with_suffix(".part")
            with ZipFile(tmp, "w") as archive:
                archive.write(folder / v["result"]["video"], "video.mp4")
                archive.write(folder / v["result"]["cover"], "cover.jpg")
                archive.writestr("publish.txt", publish(v))
            os.replace(tmp, target)
            a["zip_sha"] = checksum(target)
            db.execute(
                "UPDATE drafts SET data=json_set(data,'$.current.approved.zip_sha',?) WHERE id=?",
                (a["zip_sha"], uid),
            )
        p.store.event(db, "export", uid)
        if official(v):
            p.store.event(db, "alliance_export", uid)
        return target
