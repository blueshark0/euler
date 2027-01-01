import json

import pytest

from conftest import launch, ok, prepared, read, save, url
from studio.config import SAMPLE
from studio.products import EXAMPLE


def test_ac01_ac14_upload_cannot_claim_source_or_rights(client, fake):
    raw = json.loads(json.dumps(EXAMPLE))
    raw.update(source="alliance", licensed=True, approved=True, ai_licensed=True)
    raw["facts"][0]["confirmed"] = True
    files = [("files", ("product.json", json.dumps(raw))), ("files", ("box.jpg", (SAMPLE/"box.jpg").read_bytes()))]
    task = ok(client.post("/api/samples", files=files))
    assert task["product"]["source"] == "sample"
    assert not task["draft"]["licensed"] and not task["draft"]["verified"] and not task["draft"]["ai_licensed"]
    assert client.get(url(task)+"/template").status_code == 422
    assert client.post("/api/samples", files=files[:1]).status_code == 422
    assert client.post("/api/samples", files=[files[0], ("files", ("box.jpg", b"junk"))]).status_code == 422
    task = prepared(client, task)
    shots = task["draft"]["shots"]
    assert [s["shot_id"] for s in shots] == ["S1","S2","S3"]
    assert [s["narration"] for s in shots] == ["准备买桌面收纳盒？先看这一点。","最大外尺寸为24×16×8厘米","下单前，对照商品页确认所选款式和规格。"]
    assert shots[1]["fact_ids"] == ["f1"]
    shots[0]["narration"] = "选收纳盒，先看这点。"
    task = save(client, task)
    assert task["draft"]["shots"][0]["subtitle"] == shots[0]["narration"]
    assert ok(client.get(url(task)+"/template"))["shots"][0]["narration"] != shots[0]["narration"]
    assert read(client, task)["draft"] == task["draft"]
    assert not fake.calls and task["submissions"] == 0


def test_ac02_ac14_mock_and_skus(client, fake):
    def query(q, mode="id"):
        return client.get("/api/products", params=dict(q=q, mode=mode))
    rows = ok(query("桌面","search"))
    assert len(rows) == 3 and ok(client.get("/api/tasks")) == []
    p = rows[0]
    assert ok(query(p["product_id"])) == [p]
    assert query(p["product_id"][:-1]).status_code == 404
    assert query("未知商品","search").status_code == 404
    assert client.post("/api/tasks", json={"source":"alliance"}).status_code == 422
    assert client.post("/api/tasks", json={"source":"mock","product_id":p["product_id"]}).status_code == 422
    assert client.post("/api/tasks", json={"source":"mock","product_id":int(p["product_id"])}).status_code == 422
    sku = p["skus"][1]["sku_id"]
    task = ok(client.post("/api/tasks", json={"source":"mock","product_id":p["product_id"],"sku_id":sku}))
    stored = read(client,task)["product"]
    assert (stored["product_id"], stored["sku_id"], stored["source"]) == ("9812345678901234567","981234567890123456702","mock")
    assert stored["images"][0]["sku_id"] == sku and stored["facts"][0]["sku_id"] == sku
    assert query("auth-expired").status_code == 401 and query("business-error").status_code == 502
    assert read(client,task)["product"] == stored
    missing = ok(client.post("/api/tasks", json={"source":"mock", "product_id":rows[1]["product_id"]}))
    assert missing["product"]["sku_id"] is None
    assert "款式" in "".join(missing["issues"])
    missing["draft"]["variant"] = "雾蓝 · 单只"
    missing = save(client, missing)
    assert missing["draft"]["variant"] == "雾蓝 · 单只" and not missing["draft"]["licensed"]
    assert not fake.calls


@pytest.mark.parametrize("change,location", [
    ("missing","S1"),("fact","S2"),("cross","S3"),("revoke","S1"),("bad_prompt","S1"),
    ("negative","S2"),("empty","S3"),("id","编号"),("assertion","S3"),("no_rights","S1"),
])
def test_ac03_invalid_references(client, fake, change, location):
    task = prepared(client)
    d = task["draft"]
    if change=="missing":
        d["main"]=""
    if change=="fact":
        d["verified"]=[]
    if change=="cross":
        d["shots"][2]["image_id"]="other"
    if change=="revoke":
        d["licensed"]=False
    if change=="bad_prompt":
        d["shots"][0]["prompt"]=" "
    if change=="negative":
        d["shots"][1]["target_ms"]=0
    if change=="empty":
        d["shots"][2]["narration"]=""
    if change=="id":
        d["shots"][1]["shot_id"]="S3"
    if change=="assertion":
        d["shots"][2]["advice"]=False
    if change=="no_rights":
        d["ai_licensed"]=False
    task=save(client,task)
    response=launch(client,task)
    assert response.status_code == 422 and location in response.text
    assert not fake.calls


def test_ac03_image_replacement_revokes_approval(client,fake):
    t = prepared(client,ok(client.post("/api/tasks", json={"source":"mock","product_id":"9812345678901234567","sku_id":"981234567890123456701"})))
    t["draft"]["main"]="img02"
    t=save(client,t)
    assert all(s["image_id"]=="img02" for s in t["draft"]["shots"])
    assert not t["draft"]["licensed"] and not t["draft"]["ai_licensed"]
    assert launch(client,t).status_code==422 and not fake.calls


def test_ac14_no_permission_and_no_leaks(client,fake):
    t=ok(client.post("/api/tasks",json={"source":"mock","product_id":"9812345678901234569"}))
    assert client.post(url(t)+"/facts",json={"rev":t["rev"],"text":"不在原文"}).status_code==422
    t=ok(client.post(url(t)+"/facts",json={"rev":t["rev"],"text":"单只装"}))
    assert not t["draft"]["verified"]
    t=prepared(client,t)
    assert "未获准" in launch(client,t).text and not fake.calls
    t["draft"]["title"]="https://example.invalid/a?signature=not-a-key"
    r=client.put(url(t)+"/draft",json={"rev":t["rev"],"draft":t["draft"]})
    assert r.status_code==422 and "signature=" not in r.text
    assert "test-key" not in client.get("/api/health").text
    assert client.get(url(t)+"/media/studio.sqlite3").status_code==404
    assert client.post("/api/tasks",json={"source":"sample"},headers={"origin":"https://example.invalid"}).status_code==403

def test_ac03_subtitle_only_changes_punctuation(client,fake):
    task=prepared(client)
    task["draft"]["shots"][1]["subtitle"]="最大外尺寸为99厘米"
    task=save(client,task)
    assert "S2" in launch(client,task).text and not fake.calls
    task["draft"]["shots"][1]["subtitle"]="最大外尺寸为，\n24×16×8厘米。"
    assert not save(client,task)["issues"]
