import hmac
import json
import re
from dataclasses import replace
from datetime import datetime
from pathlib import Path

import httpx

from studio.app import create_app
from studio.buyin import DETAIL, SEARCH, Buyin
from studio.config import SAMPLE, DouyinSettings, Settings
from studio.douyin import CHINA, PATHS

PID = "9812345678901234567"
SKU = "981234567890123456702"
COS = "https://sf1-ttcdn-tos.pstatp.com/"
IMAGE = COS + "fixture.jpg?signature=demo-temporary"
TITLE = "联调咖啡杯 容量380毫升"
APP_KEY = "1234567890123456789"
SECRET = "sample-gateway-key"
TOKEN = "sample-personal-token"
REFRESH = "sample-private-refresh"
CODE = "test-authorization-code"
ROTATED = "sample-rotated-token"


def configured(cfg, **changes):
    opt = DouyinSettings(
        app_key=APP_KEY, secret=SECRET, token=TOKEN, refresh=REFRESH, materials=True, service_id="321"
    )
    return replace(cfg, alliance="douyin", douyin=replace(opt, **changes))


def response(data):
    return httpx.Response(
        200, json={"code": 10000, "msg": "success", "sub_code": "", "sub_msg": "", "data": data}
    )


def denied(code, sub=""):
    return httpx.Response(200, json={"code": code, "sub_code": sub, "sub_msg": SECRET + IMAGE + TOKEN})


class Platform:
    def __init__(self):
        self.actions = []
        self.failure = ""
        self.images = []
        self.variants = {
            "specs": [
                {
                    "name": "颜色",
                    "spec_items": [{"id": "811", "name": "象牙白"}, {"id": "822", "name": "日落橙"}],
                },
                {"name": "容量", "spec_items": [{"id": "925", "name": "380毫升"}]},
            ],
            "pictures": {"822": {"big_picture": IMAGE}, "811": {"big_picture": COS + "white.jpg"}},
            "skus": {"811,925": {"sku_id": 981234567890123456701}, "822,925": {"sku_id": int(SKU)}},
        }
        self.detail = {
            "base_info": {
                "success": True,
                "product_id": int(PID),
                "title": TITLE,
                "cover": COS + "cover.jpg",
                "imgs": [COS + "detail.jpg"],
                "detail_url": "https://example.invalid/private",
                "sales": 12000,
            },
            "share_info": {"success": True, "sharable": True},
        }

    def handle(self, req):
        if req.url.host == "sf1-ttcdn-tos.pstatp.com":
            assert req.method == "GET" and not req.headers.get("authorization")
            assert "access_token" not in req.url.params
            self.images.append(req.url.path)
            if self.failure == "image":
                return httpx.Response(403)
            if self.failure == "redirect":
                return httpx.Response(302, headers={"location": "https://example.invalid/private"})
            if self.failure == "corrupt":
                return httpx.Response(200, content=b"invalid")
            return httpx.Response(
                200, headers={"content-type": "image/jpeg"}, content=(SAMPLE / "cup1.jpg").read_bytes()
            )
        assert req.url.host == "openapi-fxg.jinritemai.com" and req.method == "POST"
        params = dict(req.url.params)
        method = params["method"]
        assert params["app_key"] == APP_KEY and params["v"] == "2" and params["sign_method"] == "hmac-sha256"
        assert req.url.path == PATHS[method] and "param_json" not in params
        stamp = datetime.strptime(params["timestamp"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=CHINA)
        assert abs((datetime.now(CHINA) - stamp).total_seconds()) < 60
        body = req.content.decode()
        assert req.headers["content-type"] == "application/json" and "<" not in body and "&" not in body
        assert not re.search(r'": |", "', body)
        raw = (
            SECRET
            + "app_key"
            + APP_KEY
            + "method"
            + method
            + "param_json"
            + body
            + "timestamp"
            + params["timestamp"]
            + "v2"
            + SECRET
        )
        assert hmac.digest(SECRET.encode(), raw.encode(), "sha256").hex() == params["sign"]
        fields = json.loads(body)
        self.actions.append(method)
        if method.startswith("token."):
            assert "access_token" not in params
            if method == "token.create":
                assert fields == {"code": CODE, "grant_type": "authorization_code"}
            else:
                assert fields == {"grant_type": "refresh_token", "refresh_token": REFRESH}
            if self.failure == "invalid-refresh":
                return denied(50002, "isv.business-failed:31008")
            return response(
                {
                    "access_token": ROTATED,
                    "refresh_token": "sample-rotated-refresh",
                    "expires_in": 604800,
                    "shop_name": "unused",
                }
            )
        assert params["access_token"] in (TOKEN, ROTATED)
        if (
            self.failure == "expired"
            or self.failure in ("refresh", "invalid-refresh")
            and params["access_token"] == TOKEN
        ):
            return denied(30002)
        if self.failure == "role":
            return denied(50002, "isv.business-failed:4348")
        if self.failure == "limit":
            return denied(50002, "isv.business-failed:4195")
        if self.failure == "timeout":
            raise httpx.ConnectTimeout("test-only " + TOKEN)
        if self.failure == "not-json":
            return httpx.Response(200, text="<html>test proxy</html>")
        if self.failure == "bad-sign":
            return denied(11)
        if method == SEARCH:
            assert {k: v for k, v in fields.items() if k != "title"} == {
                "page": "1",
                "page_size": "10",
                "search_type": "0",
                "share_status": "1",
                "sort_type": "0",
            }
            return response(
                {
                    "total": 3,
                    "products": [
                        {
                            "product_id": int(PID),
                            "title": TITLE,
                            "sharable": "true",
                            "shop_name": "验证样品店",
                            "cover": IMAGE,
                        },
                        {"product_id": "9801", "title": "第二件演示商品", "sharable": True},
                        {"product_id": "9802", "title": "不可推广商品", "sharable": False},
                    ],
                }
            )
        if method == DETAIL:
            assert fields["product_ids"] == [PID]
            assert fields["fields"] in ("base_info,share_info", "base_info,share_info,shop_info")
            return response({"products": [] if self.failure == "gone" else [self.detail]})
        assert method in ("buyin.productSkus.v2", "buyin.productSkus/v2")
        assert fields == {"product_id": PID}
        if self.failure == "none":
            return denied(50002, "isv.business-failed:4134")
        if self.failure == "blocked":
            return denied(2)
        return response(self.variants)

    def provider(self, cfg):
        return Buyin(cfg, httpx.MockTransport(self.handle))


if __name__ == "__main__":
    import uvicorn

    cfg = Settings.load()
    if cfg.data != Path("/tmp/euler-buypilot") or cfg.origin != "https://127.0.0.1:8191" or cfg.key:
        raise SystemExit("仅允许在指定的隔离环境中运行")
    app = create_app(configured(cfg), catalog_factory=Platform().provider)
    uvicorn.run(app, host="127.0.0.1", port=8098, access_log=False, ws="none", proxy_headers=True)
