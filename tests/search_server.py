import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import uvicorn
from buyin_fixture import PID, Platform, configured, response

from studio.app import create_app
from studio.buyin import DETAIL, SEARCH
from studio.config import Settings

STYLES = ["通勤", "露营", "简约", "轻量", "旅行", "复古", "运动", "日常", "办公", "户外", "随行"]


class SearchFixture(Platform):
    def __init__(self):
        super().__init__()
        self.rows = {}
        for i, style in enumerate(STYLES):
            pid = str(int(PID) + 10 - i)
            price = 6900 + (i * 7 % 10) * 300
            rate = 1250 + (i * 3 % 10) * 50
            self.rows[pid] = {
                "product_id": pid,
                "title": f"{style}咖啡杯 · 380 毫升",
                "shop_name": "联调测试店",
                "price": price,
                "sales": 360 - i,
                "sharable": True,
                "kol_cos_ratio": f"{rate / 100:.2f}",
                "cos_ratio": f"{rate / 100:.2f}",
                "cos_fee": price * rate // 10000,
                "in_stock": True,
            }

    def handle(self, request):
        method = request.url.params.get("method")
        if method not in (SEARCH, DETAIL, "buyin.productSkus.v2", "buyin.productSkus/v2"):
            return super().handle(request)
        body = json.loads(request.content)
        if method == SEARCH:
            rows = [row for row in self.rows.values() if body["title"] in row["title"]]
            field = {"1": "sales", "2": "price", "3": "cos_fee", "4": "cos_ratio"}.get(body["search_type"])
            if field:
                rows.sort(key=lambda row: float(row[field]), reverse=body["sort_type"] == "1")
            size = int(body["page_size"])
            start = (int(body["page"]) - 1) * size
            return response({"total": len(rows), "products": rows[start : start + size]})
        if method == DETAIL:
            products = [
                {
                    "base_info": self.rows[pid] | {"success": True},
                    "share_info": {"success": True, "sharable": True},
                    "shop_info": {"success": True, "shop_name": self.rows[pid]["shop_name"]},
                }
                for pid in body["product_ids"]
                if pid in self.rows
            ]
            return response({"products": products})
        pid = body["product_id"]
        row = self.rows[pid]
        skus = {
            "811,925": {"sku_id": pid + "01", "effective_price": row["price"], "stock_num": 16},
            "822,925": {"sku_id": pid + "02", "effective_price": row["price"] - 400, "stock_num": 30},
        }
        return response(self.variants | {"skus": skus})


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=18146)
    args = parser.parse_args()
    with TemporaryDirectory() as temp:
        fixture = SearchFixture()
        settings = configured(Settings(data=Path(temp)), materials=False)
        app = create_app(settings, catalog_factory=fixture.provider)
        app.state.demo_keyword = "咖啡"
        uvicorn.run(app, host="127.0.0.1", port=args.port, access_log=False)
