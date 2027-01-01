from pathlib import Path

import pytest

from studio.config import Problem
from studio.live import ALL_PRODUCTS, DemoCatalog
from studio.materials import recheck, require_inputs, snapshot
from studio.products import matches


def test_demo_catalog(tmp_path: Path):
    catalog = DemoCatalog(None)
    rows = matches(catalog, ALL_PRODUCTS, "search")
    assert len(rows) == 11
    assert len({r["reference"]["url"] for r in rows if "reference" in r}) == 10
    hashes = set()
    for row in rows:
        pid = row["product_id"]
        assert matches(catalog, pid, "id") == [row]
        assert row in matches(catalog, row["category"], "search")
        assert row["price"] >= row["coupon_price"] > 0
        assert row["preview"].startswith("data:image/jpeg;base64,")
        for sku in row["skus"]:
            choice = dict(product_id=pid, sku_id=sku["sku_id"], variant=sku["variant"], source="mock",
                          planning=True, video=True)
            p = snapshot(catalog, choice, tmp_path)
            require_inputs(p)
            assert not p["official"] and "reference" not in p and len(p["facts"]) == 3
            assert p["variant"] == sku["variant"] and p["title"] == row["title"]
            assert len(p["images"]) == 2 and all(i["plan"] and i["video"] for i in p["images"])
            hashes.update(i["sha"] for i in p["images"])
            recheck(catalog, choice, tmp_path, p, ["I1", "I2"], "video")
    assert len(hashes) == 28


def test_demo_lookup():
    catalog = DemoCatalog(None)
    item = matches(catalog, "音箱", "search")[0]
    assert item["product_id"] == "3680291754062810351"
    assert item["skus"][0]["sku_id"] == "123456789012345678901"
    assert matches(catalog, "晨光 文具", "search") == matches(catalog, "按动", "search")
    with pytest.raises(Problem):
        catalog.fetch(item["product_id"], matches(catalog, "黄桃", "search")[0]["skus"][0]["sku_id"])
    with pytest.raises(Problem):
        matches(catalog, "368029175406281035", "id")
    with pytest.raises(Problem):
        matches(catalog, "没有的商品", "search")
