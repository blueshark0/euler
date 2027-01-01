import base64
import io
import json
import os
from dataclasses import replace

import uvicorn
from PIL import Image, ImageOps
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .app import create_app
from .config import DEEPSEEK_URL, ELMAX, ROOT, SAMPLE, Problem, Settings

ALL_PRODUCTS = "全部商品"


def thumbnail(filename):
    with Image.open(SAMPLE / filename) as img:
        square = ImageOps.fit(img, (256, 256), method=Image.Resampling.LANCZOS)
        buffer = io.BytesIO()
        square.save(buffer, "JPEG", quality=88)
    return "data:image/jpeg;base64," + base64.b64encode(buffer.getvalue()).decode()


class DemoCatalog:
    source = "mock"

    def __init__(self, cfg):
        self.products = {}
        self.variants = {}
        self.terms = {}
        for entry in json.loads((SAMPLE / "demo/catalog.json").read_text(encoding="utf-8")):
            variants = entry.pop("variants")
            pid = entry["product_id"]
            ref = entry.get("reference", {})
            terms = [entry.pop("keywords"), entry["title"], entry["category"], ref.get("shop", ""), ref.get("label", "")]
            skus = []
            for row in variants:
                terms.append(row["variant"])
                self.variants[pid, row["sku_id"]] = row
                skus.append(dict(sku_id=row["sku_id"], variant=row["variant"], preview=thumbnail(row["images"][0])))
            self.terms[pid] = " ".join(terms).casefold()
            self.products[pid] = dict(entry, preview=skus[0]["preview"], skus=skus)

    def search(self, query, mode):
        if mode == "id":
            return [self.products[query]] if query in self.products else []
        words = query.casefold().split()
        return [
            item for pid, item in self.products.items()
            if query == ALL_PRODUCTS or all(word in self.terms[pid] for word in words)
        ]

    def fetch(self, product_id, sku_id):
        row = self.variants.get((product_id, sku_id))
        if not row:
            raise Problem("请选择当前演示商品的有效款式")
        facts = row["facts"]
        files = {str(i): (SAMPLE / name).read_bytes() for i, name in enumerate(row["images"])}
        return {
            "product_id": product_id,
            "sku_id": sku_id,
            "title": self.products[product_id]["title"],
            "variant": row["variant"],
            "description": "。".join(facts) + "。",
            "facts": [{"text": s, "source": "自制样品规格"} for s in facts],
            "images": [{"file": name} for name in files],
            "plan_allowed": True,
            "ai_allowed": True,
        }, files


def live_app():
    cfg = Settings.load()
    if cfg.vision_url != DEEPSEEK_URL or not cfg.vision_model.startswith("deepseek-") or cfg.h3_model != "oula-h3":
        raise RuntimeError("样片入口仅支持 DeepSeek 官方接口与欧拉 Max oula-h3")
    if cfg.origin or cfg.invite_only or cfg.base != ELMAX or not cfg.h3_ready or not cfg.vision_ready:
        raise RuntimeError("请核实个人模式、图文模型和欧拉 Max 配置")
    cfg = replace(cfg, data=ROOT / ".local/live-speaker", alliance="mock", parallel=1, max_seconds=15)
    app = create_app(cfg, catalog_factory=DemoCatalog)
    app.state.demo_keyword = ALL_PRODUCTS
    app.state.live_models = True
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
    return app


if __name__ == "__main__":
    os.umask(0o077)
    uvicorn.run(live_app(), host="127.0.0.1", port=18108, ws="none", access_log=False, proxy_headers=False)
