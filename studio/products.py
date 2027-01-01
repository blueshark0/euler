import io
import json
import re
from datetime import UTC, datetime
from typing import Literal, Protocol

from PIL import Image, ImageOps, UnidentifiedImageError

from .config import SAMPLE, SECRET, Problem, checksum

EXAMPLE = json.loads((SAMPLE / "product.json").read_text())
CUP = {
    "product_id": "demo-cup",
    "sku_id": "demo-cup-orange",
    "title": "随行咖啡杯",
    "variant": "日落橙 · 380 毫升",
    "images": [{"file": f"cup{i}.jpg"} for i in range(1, 4)],
    "facts": [{"text": "这款杯子的容量是380毫升", "source": "虚构商品 · 示例规格"}],
}
CATALOG = [
    {
        "product_id": "9812345678901234567",
        "title": "桌面收纳盒",
        "description": "单只装，最大外尺寸为24×16×8厘米。提供薄荷绿和杏橙色两款。",
        "skus": [
            ("981234567890123456701", "薄荷绿 · 单只装", ["box.jpg", "detail.jpg"]),
            ("981234567890123456702", "杏橙色 · 单只装", ["orange.jpg"]),
        ],
    },
    {
        "product_id": "9812345678901234568",
        "title": "雾蓝桌面收纳盒",
        "description": "雾蓝色，单只装，最大外尺寸为24×16×8厘米。",
        "skus": [(None, "", ["blue.jpg"])],
    },
    {
        "product_id": "9812345678901234569",
        "title": "桌面收纳盒 · 授权演示",
        "description": "演示商品，单只装。仅允许在本机查看和试剪。",
        "skus": [(None, "单只装", ["orange.jpg"])],
        "ai_allowed": False,
    },
]


def clean(text, limit, field, optional=False):
    if not isinstance(text, str) or (not optional and not text.strip()) or len(text) > limit:
        raise Problem(f"{field} 须为{limit}字以内的文本")
    if SECRET.search(text) or any(ord(c) < 32 for c in text):
        raise Problem(f"{field} 不能含链接、凭据或控制字符")
    return text.strip()


def manual_product(title, variant, fact, product_id, count):
    title = clean(title, 24, "商品名")
    variant = clean(variant, 30, "款式", True) or "图示款"
    fact = clean(fact, 50, "商品信息")
    product_id = clean(product_id, 50, "商品编号", True)
    if product_id and not re.fullmatch(r"[a-zA-Z0-9_-]+", product_id):
        raise Problem("商品编号仅支持数字、字母、横线和下划线")
    if not 1 <= count <= 3:
        raise Problem("请上传 1 至 3 张同款商品图")
    if not any(c.isalnum() for c in title) or not any(c.isalnum() for c in fact):
        raise Problem("请写下真实的商品名称和一条可以核实的信息")
    return {
        "product_id": product_id,
        "title": title,
        "variant": variant,
        "ai_allowed": True,
        "images": [{"file": f"photo{i}.jpg"} for i in range(count)],
        "facts": [{"text": fact, "source": "本人填写并确认"}],
    }


class Catalog(Protocol):
    source: Literal["mock", "alliance"]

    def search(self, query: str, mode: str) -> list[dict]: ...

    def fetch(self, product_id: str, sku_id: str | None) -> tuple[dict, dict[str, bytes] | None]: ...


class MockAlliance:
    source = "mock"

    def search(self, query, mode):
        query = clean(query, 120, "商品 ID 或关键词")
        if query == "auth-expired":
            raise Problem("Mock 联盟授权已失效，请重新授权后再试", 401)
        if query == "business-error":
            raise Problem("Mock 联盟业务失败，本次未返回可用商品", 502)
        if mode not in ("id", "search"):
            raise Problem("请选择商品 ID 或关键词检索")
        result = []
        for p in CATALOG:
            if query == p["product_id"] if mode == "id" else query in p["title"]:
                result.append(
                    {
                        "product_id": p["product_id"],
                        "title": p["title"],
                        "skus": [
                            {"sku_id": sid, "variant": name, "thumb": imgs[0]}
                            for sid, name, imgs in p["skus"]
                        ],
                    }
                )
        if not result:
            raise Problem("未找到匹配商品，请核对商品 ID 或关键词", 404)
        return result

    def fetch(self, product_id, sku_id):
        self.search(product_id, "id")
        p = next(p for p in CATALOG if p["product_id"] == product_id)
        sku = next((s for s in p["skus"] if s[0] == sku_id), None)
        if not sku:
            raise Problem("请明确选择该商品的一款规格")
        images = [{"id": f"img{i:02d}", "file": name} for i, name in enumerate(sku[2], 1)]
        facts = [{"id": "f1", "text": "最大外尺寸为24×16×8厘米", "source": "Mock 规格表 · 最大外尺寸"}]
        return {
            "product_id": product_id,
            "sku_id": sku[0],
            "variant": sku[1],
            "title": p["title"],
            "description": p["description"],
            "images": images,
            "facts": facts if p.get("ai_allowed", True) else [],
            "ai_allowed": p.get("ai_allowed", True),
        }, None


def alliance(cfg) -> Catalog | None:
    if cfg.alliance == "douyin":
        from .buyin import Buyin

        return Buyin(cfg)
    if cfg.alliance == "mock":
        return MockAlliance()
    return None


def matches(catalog, query, mode):
    from .buyin import metrics, summary

    if not catalog:
        raise Problem("联盟暂未开通，可先上传自有商品", 503)
    if mode not in ("id", "search"):
        raise Problem("请选择按商品编号或关键词查找")
    rows = catalog.search(clean(query, 120, "商品编号或关键词"), mode)
    if not rows:
        raise Problem("没有匹配的商品，请检查输入", 404)
    if catalog.source == "mock":
        return rows
    results = []
    for row in rows:
        variants = []
        for sku in row.get("skus") or [{}]:
            sid = sku.get("sku_id")
            variants.append(
                {
                    "sku_id": clean(sid, 100, "款式编号") if sid is not None else None,
                    "variant": clean(sku.get("variant", ""), 50, "款式", True),
                    **metrics(sku, ("effective_price", "stock_num")),
                }
            )
        results.append(
            {
                **summary(row),
                "inspect": row.get("inspect") is True,
                "skus": variants,
            }
        )
    return results


def selection(catalog, source, product_id, sku_id):
    if not catalog:
        raise Problem("联盟暂未开通，可先上传自有商品", 503)
    if source != catalog.source:
        raise Problem("商品来源不一致，请重新搜索")
    product_id = clean(product_id, 100, "商品编号")
    if sku_id is not None:
        sku_id = clean(sku_id, 100, "款式编号")
    raw, files = catalog.fetch(product_id, sku_id)
    if raw.get("product_id") != product_id or raw.get("sku_id") != sku_id:
        raise Problem("商品或款式与选择不符，请重新选择")
    if catalog.source == "alliance":
        if raw.get("processing_allowed") is not True:
            raise Problem("没有获得商品素材的使用许可，已暂停导入", 403)
        if not files or not all(isinstance(data, bytes) for data in files.values()):
            raise Problem("未取得已授权的商品图片，请重试")
    return raw, files, catalog.source


def read_image(raw, path, manual=False):
    try:
        if len(raw) > 20 * 1024 * 1024:
            raise ValueError
        with Image.open(io.BytesIO(raw), formats=["JPEG", "PNG", "WEBP"]) as picture:
            if (
                picture.width * picture.height > 20_000_000
                or min(picture.size) < 16
                or getattr(picture, "is_animated", False)
            ):
                raise ValueError
            if manual and min(picture.size) < 240:
                raise Problem("图片太小，请选一张短边至少 240 像素的清晰商品图")
            picture.load()
            img = ImageOps.exif_transpose(picture)
            if "A" in img.getbands() or "transparency" in img.info:
                bg = Image.new("RGB", img.size, "white")
                rgba = img.convert("RGBA")
                bg.paste(rgba, mask=rgba.getchannel("A"))
                img = bg
            if manual:
                img.thumbnail((2880, 2880), Image.Resampling.LANCZOS)
            img.convert("RGB").save(path, quality=97, subsampling=0)
            if path.stat().st_size > 20 * 1024 * 1024:
                raise ValueError
    except (OSError, ValueError, UnidentifiedImageError, Image.DecompressionBombError, SyntaxError):
        raise Problem("图片无法解码或超过限制，请换用 20 MB、2000 万像素以内的 JPG、PNG 或 WEBP") from None


def snapshot(folder, raw, uploads=None, source="sample"):
    from hashlib import sha256

    if not isinstance(raw, dict):
        raise Problem("样本应为 JSON 对象")
    sku_id = raw.get("sku_id") or None
    if sku_id is not None:
        sku_id = clean(sku_id, 100, "SKU")
    product = {
        "product_id": clean(raw.get("product_id"), 100, "商品 ID", source == "manual"),
        "sku_id": sku_id,
        "variant": clean(raw.get("variant", ""), 50, "款式", optional=not sku_id or source == "alliance"),
        "title": clean(raw.get("title"), 100, "商品标题"),
        "description": clean(raw.get("description", ""), 1500, "商品描述", True),
        "source": source,
        "studio": uploads is None,
        "shared_gallery": source == "alliance" and raw.get("shared_gallery") is True,
        "ai_allowed": source == "sample" or raw.get("ai_allowed") is True,
        "fetched_at": datetime.now(UTC).isoformat(),
        "images": [],
        "facts": [],
    }
    images, facts = raw.get("images"), raw.get("facts", [])
    if not isinstance(images, list) or not 1 <= len(images) <= 12:
        raise Problem("请提供 1 至 12 张同款图片")
    if not isinstance(facts, list) or len(facts) > 30:
        raise Problem("事实列表格式不正确")
    for i, entry in enumerate(images, 1):
        name = entry.get("file") if isinstance(entry, dict) else None
        if not isinstance(name, str) or not re.fullmatch(
            r"[^/\\\x00]{1,180}\.(jpg|jpeg|png|webp)", name, re.IGNORECASE
        ):
            raise Problem(f"图片 {i} · 文件名无效，请填写同次上传的图片文件名")
        if uploads is not None and name not in uploads:
            raise Problem(f"图片 {i} · 同次上传中找不到对应图片，请核对文件名")
        if entry.get("sku_id", sku_id) != sku_id:
            raise Problem(f"图片 {i} · 不属于当前款式")
        img = uploads[name] if uploads is not None else (SAMPLE / name).read_bytes()
        uid = f"img{i:02d}"
        path = folder / f"{uid}.jpg"
        try:
            read_image(img, path, source == "manual")
        except Problem as e:
            raise Problem(f"第 {i} 张 · {e.message}") from None
        product["images"].append(
            {
                "id": uid,
                "file": path.name,
                "sku_id": sku_id,
                "original_sha256": sha256(img).hexdigest(),
                "sha256": checksum(path),
            }
        )
    for i, fact in enumerate(facts, 1):
        if not isinstance(fact, dict) or fact.get("sku_id", sku_id) != sku_id:
            raise Problem(f"事实 {i} · 格式或款式不正确")
        product["facts"].append(
            {
                "id": f"f{i}",
                "text": clean(fact.get("text"), 50, "事实"),
                "source": clean(fact.get("source"), 100, "事实来源"),
                "sku_id": sku_id,
            }
        )
    return product
