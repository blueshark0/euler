import base64
import io
import os
import tempfile
import time
from pathlib import Path

from PIL import Image

from .buyin import Buyin
from .config import SAMPLE, Problem, checksum
from .products import clean, read_image


def acquire(catalog, choice):
    if not catalog or catalog.source != choice["source"]:
        raise Problem("联盟来源已变化，请重新连接原账号", 403)
    pid, sku = choice["product_id"], choice["sku_id"]
    if isinstance(catalog, Buyin):
        raw, files = catalog.gallery(pid, sku)
    else:
        raw, files = catalog.fetch(pid, sku)
    if raw.get("product_id") != pid or raw.get("sku_id") != sku:
        raise Problem("商品或款式编号不符，请重新查询", 409)
    if raw.get("processing_allowed", catalog.source == "mock") is not True:
        raise Problem("缺少素材处理许可", 403)
    variant = clean(raw.get("variant", ""), 50, "款式", True)
    if variant and choice.get("variant") and variant != choice["variant"]:
        raise Problem("款式已变化，请重新核实", 409)
    return raw, files


def snapshot(catalog, choice, folder):
    raw, files = acquire(catalog, choice)
    sku = choice["sku_id"]
    product = dict(
        source=catalog.source,
        product_id=choice["product_id"],
        sku_id=sku,
        title=clean(raw["title"], 100, "商品名"),
        variant=raw.get("variant") or choice.get("variant", ""),
        description=clean(raw.get("description", ""), 4000, "商品描述", True),
        fetched=time.time(),
        images=[],
        facts=[],
        official=type(catalog) is Buyin and catalog.client.transport is None,
    )
    for fact in raw.get("facts", []):
        if fact.get("sku_id", sku) != sku or fact.get("verified", True) is not True:
            continue
        product["facts"].append(
            dict(
                id="F" + str(len(product["facts"]) + 1),
                text=clean(fact["text"], 120, "事实"),
                source=clean(fact.get("source", "原始规格"), 100, "事实来源"),
            )
        )
    excerpt = choice.get("excerpt")
    if excerpt:
        if excerpt not in product["description"]:
            raise Problem("请逐字摘录当前商品描述")
        product["facts"].append(
            dict(id="F" + str(len(product["facts"]) + 1), text=excerpt, source="人工核实 · 商品描述原文")
        )
    seen = {}
    for index, src in enumerate(raw["images"], 1):
        iid = f"I{index}"
        row = dict(
            id=iid,
            original=clean(src.get("id", iid), 80, "原图编号"),
            sku_id=src.get("sku_id", sku),
            plan=False,
            video=False,
            reason="",
            shared=src.get("shared", raw.get("shared_gallery", False)) or not sku,
        )
        product["images"].append(row)
        if row["sku_id"] != sku:
            row["reason"] = "其他款式"
            continue
        if src.get("allowed", True) is not True:
            row["reason"] = "无素材许可"
            continue
        name = src["file"]
        data = (
            (SAMPLE / name).read_bytes()
            if files is None and catalog.source == "mock"
            else (files or {}).get(name)
        )
        if not data:
            row["reason"] = src.get("unavailable", "链接失效或无法取回，请重新取数")
            continue
        try:
            with tempfile.TemporaryDirectory(dir=folder) as tmp:
                path = Path(tmp) / "original.jpg"
                read_image(data, path)
                sha = checksum(path)
                filename = f"image-{sha}.jpg"
                os.replace(path, folder / filename)
        except Problem:
            row["reason"] = "图片损坏"
            continue
        row.update(sha=sha, file=filename)
        if row["shared"] and sha not in choice.get("shared", []):
            row["reason"] = "请确认通用图属于本款"
            continue
        if sha in seen:
            row["reason"] = "重复 " + seen[sha]
            continue
        for field, key, permission in [
            ("plan", "planning", "plan_allowed"),
            ("video", "video", "ai_allowed"),
        ]:
            row[field] = bool(
                choice.get(key) and raw.get(permission) is True and src.get(permission, True) is True
            )
        if not row["plan"] or not row["video"]:
            row["reason"] = (
                "仅可策划" if row["plan"] else "仅可视频" if row["video"] else "未获模型处理许可"
            )
        if row["plan"] or row["video"]:
            seen[sha] = iid
    return product


def preview(catalog, choice):
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp)
        p = snapshot(catalog, choice, folder)
        for row in p["images"]:
            if row.get("file"):
                buffer = io.BytesIO()
                with Image.open(folder / row.pop("file")) as img:
                    img.thumbnail((480, 480))
                    img.save(buffer, "JPEG", quality=85)
                row["thumb"] = "data:image/jpeg;base64," + base64.b64encode(buffer.getvalue()).decode()
        return p


def require_inputs(p):
    if not p["variant"]:
        raise Problem("请核实所选款式")
    if not p["facts"]:
        raise Problem("请核实商品事实或从商品描述摘录")
    if not any(i["plan"] and i["video"] for i in p["images"]):
        raise Problem("缺少可用同款图片，请核实款式、图文策划和视频许可")


def recheck(catalog, choice, folder, product, ids, purpose):
    fresh = snapshot(catalog, choice, folder)
    if any(fresh[k] != product[k] for k in ("title", "variant", "description")) or any(
        f not in fresh["facts"] for f in product["facts"]
    ):
        raise Problem("商品信息变化，请重新核对")
    images = {i["id"]: i for i in fresh["images"]}
    for item in product["images"]:
        iid = item["id"]
        if iid in ids:
            now = images.get(iid, {})
            if not now.get(purpose) or now.get("sha") != item.get("sha"):
                raise Problem(f"{iid} 内容变化、过期或已撤权，请重核受影响镜头", 403)
