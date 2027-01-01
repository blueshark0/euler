import re
import time
from urllib.parse import urlencode, urlsplit

import httpx

from .config import Problem
from .douyin import DouyinClient, NoSku
from .products import clean

SEARCH = "buyin.kolMaterialsProductsSearch"
DETAIL = "buyin.kolProductsDetail"
IMAGE_DOMAINS = ("pstatp.com", "ecombdimg.com", "byteimg.com", "douyinpic.com")
LIMIT = 20 * 1024 * 1024
SORTS = {
    "default": ("0", "0"),
    "sales": ("1", "1"),
    "price_asc": ("2", "0"),
    "price_desc": ("2", "1"),
    "commission": ("3", "1"),
    "rate": ("4", "1"),
}


def number(value):
    if re.fullmatch(r"[0-9]{1,15}", str(value)):
        return int(value)
    return None


def metrics(row, fields):
    return {key: n for key in fields if (n := number(row.get(key))) is not None}


def summary(row):
    item = {
        "product_id": identifier(row.get("product_id")),
        "title": product_name(row),
        "shop_name": clean(row.get("shop_name") or "", 100, "店铺名称", True),
        **metrics(row, ("price", "coupon_price", "sales", "cos_fee", "kol_cos_fee")),
    }
    if str(row.get("in_stock")).lower() in ("true", "false", "1", "0"):
        item["in_stock"] = available(row["in_stock"])
    for key in ("cos_ratio", "kol_cos_ratio"):
        value = str(row.get(key))
        if re.fullmatch(r"[0-9]{1,3}(?:\.[0-9]{1,6})?", value) and float(value) <= 100:
            item[key] = value
    return item


def identifier(value, title="商品编号"):
    if isinstance(value, (str, int)) and re.fullmatch(r"[0-9]{1,50}", str(value)) and int(value) > 0:
        return str(value)
    raise Problem(f"{title}须为完整数字，请不要粘贴商品链接或小数")


def available(value):
    return str(value).lower() in ("1", "true")


def product_name(row):
    return clean(row.get("title"), 100, "联盟商品名称")


def indexed(rows):
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise Problem("联盟商品数据格式不完整，请稍后重试", 502)
    return rows


def sku_variants(data):
    specs = indexed(data.get("specs") or [])
    choices = {}
    for pos, spec in enumerate(specs):
        for choice in indexed(spec.get("spec_items") or []):
            choice_id = identifier(choice.get("id"), "规格项编号")
            if choice_id in choices:
                raise Problem("联盟返回了重复的规格项编号，请重新查询", 502)
            label = clean(choice.get("name"), 50, "规格项")
            field = clean(spec.get("name", ""), 30, "规格名称", True)
            choices[choice_id] = (pos, field, label)
    skus, pictures = data.get("skus") or {}, data.get("pictures") or {}
    if not isinstance(skus, dict) or not isinstance(pictures, dict):
        raise Problem("无法核对商品款式，请稍后重试", 502)
    results = {}
    for key, entry in skus.items():
        if not isinstance(entry, dict):
            raise Problem("联盟款式信息不完整，请重新选择", 502)
        sku_id = identifier(entry.get("sku_id"), "款式编号")
        if sku_id in results:
            raise Problem("联盟返回了重复的款式编号，请重新查询", 502)
        ids = re.findall(r"\d+", key) if re.fullmatch(r"\d+(?:[,;:_|/\-]\d+)*", key) else []
        parts = [choices[field] for field in ids if field in choices]
        if len(ids) != len(specs) or len(parts) != len(specs) or len({p[0] for p in parts}) != len(specs):
            ids, parts = [], []
        facts = [
            {"text": f"{name}为{label}", "source": "精选联盟 · 款式规格"}
            for _, name, label in sorted(parts)
            if name and len(name + label) < 50
        ]
        label = " · ".join(text for _, _, text in sorted(parts))
        picture = next((pictures[k] for k in (key, sku_id, *ids) if isinstance(pictures.get(k), dict)), {})
        results[sku_id] = {
            "sku_id": sku_id,
            "variant": label if len(label) <= 50 else "",
            "image": picture.get("big_picture") or picture.get("little_picture"),
            "facts": facts,
            **metrics(entry, ("effective_price", "stock_num")),
        }
    return list(results.values())


class Buyin:
    source = "alliance"

    def __init__(self, cfg, transport=None):
        self.client = DouyinClient(cfg, transport)
        self.opt = cfg.douyin
        self.interactive = bool(
            cfg.origin
            and self.opt.app_key
            and self.opt.secret
            and (self.opt.service_id or self.opt.unlisted)
        )
        self.managed = cfg.invite_only

    def status(self):
        return {
            "auth": self.client.status(),
            "materials": self.opt.materials,
            "sku": self.opt.sku,
            "ai": self.opt.materials and self.opt.ai,
            "interactive": self.interactive,
            "managed": self.managed,
            "stored": self.managed and self.client.path.is_file(),
        }

    def authorize(self, state):
        args = {"service_id": self.opt.service_id} if self.opt.service_id else {"app_id": self.opt.app_key}
        return "https://buyin.jinritemai.com/dashboard/institution/through-power?" + urlencode(
            args | {"state": state}
        )

    def detail(self, pid, include_shop=False):
        fields = "base_info,share_info" + (",shop_info" if include_shop else "")
        data = self.client.call(DETAIL, {"fields": fields, "product_ids": [pid]})
        products = indexed(data.get("products") or [])
        if not products:
            raise Problem("未找到可推广商品，请核对编号、商品状态和授权账号", 404)
        if len(products) != 1:
            raise Problem("联盟商品编号与查询结果不一致，请重新查询", 502)
        base = products[0].get("base_info")
        if not isinstance(base, dict) or not available(base.get("success")):
            raise Problem("联盟暂未提供可用的商品详情，请稍后重试", 502)
        if identifier(base.get("product_id")) != pid:
            raise Problem("联盟返回的商品编号不一致，请重新查询", 502)
        share = products[0].get("share_info")
        if (
            not isinstance(share, dict)
            or not available(share.get("success"))
            or not available(share.get("sharable"))
        ):
            raise Problem("当前未确认该商品可分销，请核对商品状态和联盟权限", 403)
        product_name(base)
        shop = products[0].get("shop_info")
        if include_shop and isinstance(shop, dict) and available(shop.get("success")):
            return base | {"shop_name": shop.get("shop_name")}
        return base

    def variants(self, pid):
        if not self.opt.sku:
            return []
        try:
            data = self.client.call(self.opt.sku_method, {"product_id": pid})
        except NoSku:
            return []
        return sku_variants(data)

    def search(self, query, mode):
        if mode == "id":
            pid = identifier(query)
            item = summary(self.detail(pid, include_shop=True))
            return [item | {"skus": self.variants(pid)}]
        return self.search_page(query)["items"]

    def search_page(self, query, page=1, page_size=10, sort="default"):
        query = clean(query, 120, "商品关键词")
        if page < 1 or not 1 <= page_size <= 20 or sort not in SORTS:
            raise Problem("请核对页码、排序方式和每页数量（1 至 20）")
        order, direction = SORTS[sort]
        data = self.client.call(
            SEARCH,
            {
                "title": query,
                "search_type": order,
                "sort_type": direction,
                "page": str(page),
                "page_size": str(page_size),
                "share_status": "1",
            },
        )
        total = number(data.get("total"))
        products = data.get("products")
        if products is None and total == 0:
            products = []
        rows = []
        for p in indexed(products):
            if "sharable" in p and not available(p["sharable"]):
                continue
            rows.append(summary(p) | {"inspect": True})
        return {
            "items": rows,
            "page": page,
            "page_size": page_size,
            "total": total,
            "has_more": page * page_size < total if total is not None else len(products) == page_size,
        }

    def image(self, url):
        if not isinstance(url, str) or len(url) > 8192:
            raise Problem("商品图片地址不可用，请重新查询商品")
        if url.startswith("//"):
            url = "https:" + url
        elif re.match(r"^[a-zA-Z0-9.-]+/", url):
            url = "https://" + url
        try:
            parsed = urlsplit(url)
            host = parsed.hostname or ""
            trusted = host in self.opt.image_hosts or any(
                host.endswith("." + domain) for domain in IMAGE_DOMAINS
            )
            if (
                parsed.scheme != "https"
                or not trusted
                or parsed.port not in (443, None)
                or parsed.username is not None
                or parsed.fragment
                or not re.fullmatch(r"[a-z0-9.-]+", host)
                or "\\" in url
            ):
                raise Problem("商品图域名或地址未经确认，请联系管理员核实图片来源", 403)
            with httpx.Client(
                transport=self.client.transport,
                follow_redirects=False,
                timeout=httpx.Timeout(15, connect=5),
                trust_env=False,
            ) as client:
                with client.stream("GET", url, headers={"Accept": "image/jpeg,image/png,image/webp"}) as r:
                    r.raise_for_status()
                    if r.headers.get("content-type", "").split(";")[0].strip().lower() not in (
                        "image/jpeg",
                        "image/png",
                        "image/webp",
                        "application/octet-stream",
                        "",
                    ):
                        raise Problem("商品图未返回支持的图片格式，请重新选择")
                    buf = bytearray()
                    started = time.monotonic()
                    for chunk in r.iter_bytes(64 * 1024):
                        if time.monotonic() - started > 25 or len(buf) + len(chunk) > LIMIT:
                            raise Problem("商品图超过 20 MB 或下载超时，请重新选择")
                        buf.extend(chunk)
                    if not buf:
                        raise Problem("未下载到商品图，请重新查询")
                    return bytes(buf)
        except (ValueError, httpx.HTTPError):
            raise Problem("联盟商品图已过期或暂时无法下载，请重新查找该商品", 502) from None

    def fetch(self, product_id, sku_id, full=False, refresh=True):
        if not self.opt.materials:
            raise Problem("尚未确认联盟素材处理许可，请联系管理员，或改用自己的照片", 403)
        pid = identifier(product_id)
        if sku_id is not None:
            identifier(sku_id, "款式编号")
        base = self.detail(pid)
        variants = self.variants(pid)
        selected = next((s for s in variants if s["sku_id"] == sku_id), None)
        if (variants or sku_id is not None) and not selected:
            raise Problem("所选款式已变化，请重新查询并选择商品款式", 409)
        variant = selected or {}
        if full:
            urls = [variant.get("image"), base.get("cover")]
            if isinstance(base.get("imgs"), list):
                urls.extend(base["imgs"])
            images, files = [], {}
            for url in dict.fromkeys(u for u in urls if isinstance(u, str) and u):
                name = f"pic{len(images) + 1}.jpg"
                images.append({"file": name, "shared": url != variant.get("image")})
                try:
                    files[name] = self.image(url)
                except Problem as exc:
                    if exc.code == 502 and refresh:
                        return self.fetch(product_id, sku_id, full=True, refresh=False)
                    images[-1]["unavailable"] = exc.message
            return dict(
                product_id=pid,
                sku_id=sku_id,
                variant=variant.get("variant", ""),
                title=product_name(base),
                description=product_name(base),
                images=images,
                facts=variant.get("facts", []),
                processing_allowed=True,
                plan_allowed=self.opt.planning,
                ai_allowed=self.opt.ai,
            ), files
        urls = [variant["image"]] if variant.get("image") else [base.get("cover")]
        if not variant.get("image") and isinstance(base.get("imgs"), list):
            urls.extend(base["imgs"])
        links = list(dict.fromkeys(u for u in urls if isinstance(u, str) and u))[:3]
        if not links:
            raise Problem("该商品没有可用图片，请换一件商品")
        files = {f"pic{i}.jpg": self.image(link) for i, link in enumerate(links, 1)}
        return {
            "product_id": pid,
            "sku_id": sku_id,
            "variant": variant.get("variant", ""),
            "title": product_name(base),
            "description": product_name(base),
            "images": [{"file": name} for name in files],
            "facts": variant.get("facts", []),
            "processing_allowed": True,
            "ai_allowed": self.opt.ai,
            "shared_gallery": not bool(variant.get("image")),
        }, files

    def gallery(self, pid, sku):
        return self.fetch(pid, sku, full=True)
