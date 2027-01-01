import json
from dataclasses import replace
from types import SimpleNamespace

import httpx
import pytest
from buyin_fixture import IMAGE, PID, SKU, TITLE, Platform, configured, response
from fastapi.testclient import TestClient
from test_douyin import check_private

from run import query_alliance
from studio.app import create_app
from studio.buyin import DETAIL, SEARCH, Buyin
from studio.config import Problem
from studio.douyin import DouyinClient

URL = "/api/products/search"


def test_search_page(cfg):
    calls = []

    def handle(req):
        assert req.url.params["method"] == SEARCH
        calls.append(json.loads(req.content))
        return response(
            {
                "total": "5",
                "products": [
                    {
                        "product_id": int(PID),
                        "title": TITLE,
                        "cover": IMAGE,
                        "price": "1001",
                        "coupon_price": "0",
                        "cos_ratio": "12.50",
                        "kol_cos_ratio": "3",
                        "in_stock": "false",
                        "sales": 0,
                        "sharable": "true",
                    },
                    {"product_id": "5", "title": "已下架", "sharable": False},
                ],
            }
        )

    def factory(settings):
        return Buyin(settings, httpx.MockTransport(handle))

    with TestClient(create_app(configured(cfg, materials=False), catalog_factory=factory)) as client:
        r = client.get(URL, params={"q": "咖啡", "page": 2, "page_size": 2, "sort": "sales"})
        check_private(r.text)
        assert r.status_code == 200
        assert r.json() == {
            "page": 2,
            "page_size": 2,
            "total": 5,
            "has_more": True,
            "items": [
                {
                    "product_id": PID,
                    "title": TITLE,
                    "price": 1001,
                    "coupon_price": 0,
                    "cos_ratio": "12.50",
                    "kol_cos_ratio": "3",
                    "sales": 0,
                    "in_stock": False,
                    "shop_name": "",
                    "inspect": True,
                }
            ],
        }
        assert calls == [
            {
                "title": "咖啡",
                "page": "2",
                "page_size": "2",
                "search_type": "1",
                "sort_type": "1",
                "share_status": "1",
            }
        ]
        for extra in ({"page": 0}, {"page_size": 0}, {"page_size": 21}, {"sort": "other"}, {"q": "  "}):
            assert client.get(URL, params={"q": "咖啡"} | extra).status_code == 422
        assert len(calls) == 1
        assert client.get("/api/drafts").json()["count"] == 0


def test_query_without_image_license(cfg):
    fixture = Platform()
    fixture.detail["shop_info"] = {"success": True, "shop_name": "咖啡店"}
    fixture.detail["base_info"].update(price="8000", in_stock=True)
    fixture.variants["skus"]["822,925"].update(effective_price="7999", stock_num="0")
    with TestClient(create_app(configured(cfg, materials=False), catalog_factory=fixture.provider)) as client:
        r = client.get("/api/products", params={"q": PID})
        check_private(r.text)
        item = r.json()[0]
        assert item["shop_name"] == "咖啡店" and item["price"] == 8000 and item["in_stock"]
        assert item["skus"][1] == {
            "sku_id": SKU,
            "variant": "日落橙 · 380毫升",
            "effective_price": 7999,
            "stock_num": 0,
        }
        assert not fixture.images and fixture.actions == [DETAIL, "buyin.productSkus.v2"]


@pytest.mark.parametrize(
    "data,more",
    [
        ({"total": "0"}, False),
        ({"total": "10", "products": []}, False),
        ({"products": [{"title": TITLE, "product_id": PID}]}, True),
    ],
)
def test_last_page(cfg, data, more):
    client = Buyin(configured(cfg), httpx.MockTransport(lambda r: response(data)))
    assert client.search_page("咖啡", 10, 1)["has_more"] is more


def test_catalog_boundaries(cfg):
    with TestClient(create_app(cfg)) as client:
        assert client.get(URL, params={"q": "杯"}).status_code == 503
    with TestClient(create_app(replace(configured(cfg), invite_only=True))) as client:
        assert client.get(URL, params={"q": "杯"}).status_code == 401
    client = Buyin(configured(cfg), httpx.MockTransport(lambda r: response({"total": "3"})))
    with pytest.raises(Problem) as exc:
        client.search_page("咖啡")
    assert exc.value.code == 502


def test_query_cli(cfg, monkeypatch, capsys):
    fixture = Platform()
    original = DouyinClient.__init__

    def init(self, settings, transport=None):
        original(self, settings, httpx.MockTransport(fixture.handle))

    monkeypatch.setattr(DouyinClient, "__init__", init)
    args = SimpleNamespace(douyin_product=None, douyin_search="咖啡", page=1, page_size=10, sort="default")
    with pytest.raises(Problem):
        query_alliance(cfg, args)
    query_alliance(configured(cfg), args)
    assert json.loads(capsys.readouterr().out)["items"][0]["product_id"] == PID
    args.douyin_product = PID
    query_alliance(configured(cfg), args)
    result = capsys.readouterr().out
    check_private(result)
    assert json.loads(result)["skus"][1]["sku_id"] == SKU
