import io
import json
import sqlite3
import zipfile
from dataclasses import replace

import pytest
from conftest import approve, done, launch, ok, read, recording, run, save, upload, url
from fastapi.testclient import TestClient
from PIL import Image, ImageChops

from run import report
from studio.access import COOKIE, Access
from studio.app import create_app
from studio.audio import original_audio
from studio.planning import grounded
from studio.config import SAMPLE, Settings, command


def create(c, count=3, **data):
    params = {
        "title": "随行咖啡杯",
        "variant": "橙色款",
        "fact": "这款杯子的容量是380毫升",
        "rights": "true",
        "product_id": "85742676453993468321111",
    }
    files = [
        ("files", ("IMG_0001.jpg", (SAMPLE / f"cup{i % 3 + 1}.jpg").read_bytes(), "image/jpeg"))
        for i in range(count)
    ]
    return c.post("/api/manual", data=params | data, files=files)


def login(c, code):
    return ok(c.post("/api/login", json={"code": code}))


def test_own_goods_do_not_need_alliance_or_ai(client, cfg, fake, capsys):
    t = ok(create(client, source="alliance", approved=True))
    p = t["product"]
    d = t["draft"]
    assert not t["issues"] and p["source"] == "manual" and p["product_id"] == "85742676453993468321111"
    assert t["state"] == "draft" and not t["approved"] and not d["ai_licensed"]
    assert d["verified"] == ["f1"] and d["theme"] == "warm"
    assert [v["image_id"] for v in d["shots"]] == ["img01", "img02", "img03"]
    assert "380毫升" in d["shots"][1]["narration"]
    assert d["shots"][0]["mode"] == "motion"
    assert not fake.calls
    pics = []
    for part in ("cover", "S1", "S2", "S3"):
        r = client.get(url(t) + "/preview/" + part, params={"rev": t["rev"]})
        assert r.headers["content-type"] == "image/jpeg"
        im = Image.open(io.BytesIO(r.content))
        assert im.size == (540, 960)
        pics.append(r.content)
    assert len(set(pics)) == 4
    t = run(client, t)
    file = url(t) + "/export?version=1"
    assert t["result"]["check"]["seconds"] == 15 and not t["result"]["real_h3"]
    for kind in ("zip", "video", "cover", "text"):
        assert client.get(file + "&kind=" + kind).status_code == 403
    t = approve(client, t)
    assert t["package"] == "自有素材"
    assert client.get(file + "&kind=cover").status_code == 200
    assert client.get(file + "&kind=text").status_code == 200
    report(cfg, False)
    assert json.loads(capsys.readouterr().out.splitlines()[-1])["downloaded"] == 0
    zip_bytes = client.get(file).content
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zipped:
        for kind, name in (("video", "video.mp4"), ("cover", "cover.jpg"), ("text", "publish.txt")):
            assert client.get(file + "&kind=" + kind).content == zipped.read(name)
        text = zipped.read("publish.txt").decode()
        assert all(
            u in text
            for u in ("自有素材", "未通过精选联盟核验", "380毫升", "85742676453993468321111", "照片静音")
        )
        assert "仅供测试" not in text
    report(cfg, False)
    counts = json.loads(capsys.readouterr().out.splitlines()[-1])
    assert counts["downloaded"] == counts["imported"] == 1 and counts["repeat"] == 0
    assert counts["median_seconds"] >= 0
    report(cfg, False, True)
    assert "从上传到下载的比例　100.0%" in capsys.readouterr().out
    path = cfg.data / t["id"] / t["result"]["video"]
    frames = command(
        [
            "ffmpeg",
            "-v",
            "error",
            "-i",
            path,
            "-vf",
            "select=eq(n\\,0)+eq(n\\,72),crop=800:800:140:550,scale=100:100",
            "-fps_mode",
            "passthrough",
            "-pix_fmt",
            "rgb24",
            "-f",
            "rawvideo",
            "-",
        ]
    )
    assert len(frames) == 60000
    f0, f1 = (Image.frombytes("RGB", (100, 100), part) for part in (frames[:30000], frames[30000:]))
    assert ImageChops.difference(f0, f1).getbbox()
    t["draft"]["theme"] = "ink"
    t = save(client, t)
    assert t["version"] == 2 and client.get(file + "&kind=video").status_code == 403
    assert client.get(url(t) + "/preview/cover?rev=1").status_code == 409
    assert not fake.calls


def test_own_goods_rights_and_images(client, fake):
    assert create(client, rights="false").status_code == 422
    assert create(client, 4).status_code == 422
    assert create(client, fact=" ").status_code == 422
    assert create(client, fact="https://not-a-real-link.invalid").status_code == 422
    assert create(client, product_id="25&key=test").status_code == 422
    assert ok(client.get("/api/tasks")) == []
    bad = client.post(
        "/api/manual",
        data={"title": "杯", "fact": "300ml", "rights": "true"},
        files={"files": ("cup.png", b"bad")},
    )
    assert bad.status_code == 422 and "第 1 张" in bad.text
    t = ok(create(client, 1, variant="", product_id=""))
    assert t["product"]["variant"] == "图示款" and not t["product"]["product_id"]
    assert all(a["image_id"] == "img01" for a in t["draft"]["shots"])
    t["draft"]["shots"][0]["mode"] = "h3"
    t = save(client, t)
    assert launch(client, t).status_code == 422 and not fake.calls
    assert client.delete(url(t) + "?rev=0").status_code == 409
    assert ok(client.delete(url(t) + "?rev=" + str(t["rev"])))["removed"]
    assert client.get(url(t)).status_code == 404
    assert client.get(url(t) + "/media/img01.jpg").status_code == 404


def test_rewrite_and_fact_correction(client, fake):
    t = ok(create(client))
    scripts = []
    for angle in ("guide", "direct", "scene"):
        draft = ok(client.get(url(t) + "/template?mode=motion&angle=" + angle))
        scripts.append(draft["shots"][0]["narration"])
        assert draft["shots"][1]["narration"] == t["product"]["facts"][0]["text"]
    assert len(set(scripts)) == 3 and read(client, t) == t
    t = ok(upload(client, t, "S2", recording(1)))
    body = {"rev": t["rev"], "text": "杯子的容量是360毫升", "verified": False}
    assert client.put(url(t) + "/fact", json=body).status_code == 422
    t = ok(client.put(url(t) + "/fact", json=body | {"verified": True}))
    assert t["draft"]["verified"] == ["f2"] and t["draft"]["shots"][1]["subtitle"] == body["text"]
    assert "S2" not in t["recordings"] and not t["issues"]
    t = ok(client.post("/api/example"))
    assert t["product"]["source"] == "sample" and not t["issues"] and t["draft"]["licensed"]
    assert client.put(url(t) + "/fact", json=body | {"rev": t["rev"], "verified": True}).status_code == 422
    assert not fake.calls


def test_manual_ai_reuse_and_revocation(client, fake):
    t = ok(create(client))
    d = t["draft"]
    d["shots"][0]["mode"] = "h3"
    d["ai_licensed"] = True
    t = run(client, save(client, t))
    assert len(fake.calls) == 1 and t["reuse"]
    assert t["result"]["timeline"][0]["clip_frames"] == 96
    assert t["package"] == "仅供测试"
    t["draft"]["shots"][0]["image_id"] = "img03"
    t = save(client, t)
    assert not t["draft"]["ai_licensed"] and not t["reuse"]
    assert launch(client, t).status_code == 422 and len(fake.calls) == 1


def test_invitation_separation_and_expiry(cfg, fake):
    cfg = replace(cfg, invite_only=True, max_tasks=2)
    access = Access(cfg.data)
    a, code_a = access.issue()
    b, code_b = access.issue()
    with TestClient(create_app(cfg, fake)) as c:
        assert ok(c.get("/api/session")) == {"active": False, "invited": True, "space": None, "ready": True}
        assert c.get("/api/tasks").status_code == 401 and c.post("/api/example").status_code == 401
        assert c.get("/api/examples/box.jpg").status_code == 401
        assert c.post("/api/login", json={"code": "invalid"}).status_code == 401
        assert login(c, code_a.lower())["space"] == a
        token = c.cookies.get(COOKIE)
        t = ok(create(c))
        assert c.get(url(t) + "/media/img01.jpg").status_code == 200
        assert c.get(url(t) + "/preview/cover?rev=1").status_code == 200
        assert c.post("/api/example").status_code == 200
        assert c.post("/api/example").status_code == 409
        ok(c.post("/api/feedback", json={"score": "hard", "body": "测试反馈"}))
        assert c.post("/api/feedback", json={"score": "useful", "body": "api_key=test"}).status_code == 422
        ok(c.post("/api/logout"))
        assert not access.identify(token)
        assert login(c, code_b)["space"] == b and ok(c.get("/api/tasks")) == []
        for path in (
            "",
            "/media/img01.jpg",
            "/export?version=1",
            "/listen/S1",
            "/preview/cover?rev=1",
            "/template",
        ):
            assert c.get(url(t) + path).status_code == 404
        assert c.put(url(t) + "/draft", json={"rev": 1, "draft": t["draft"]}).status_code == 404
        assert launch(c, t).status_code == 404
        assert c.delete(url(t) + "?rev=1").status_code == 404
        assert ok(create(c, 1))["id"] != t["id"]
        access.revoke(b)
        assert (
            c.get("/api/tasks").status_code == 401
            and c.post("/api/login", json={"code": code_b}).status_code == 401
        )
        login(c, code_a)
        assert len(ok(c.get("/api/tasks"))) == 2
        assert code_a not in c.get("/api/session").text
        assert (
            c.post(
                "/api/login", headers={"origin": "https://evil.invalid"}, json={"code": code_a}
            ).status_code
            == 403
        )
    assert code_a.encode() not in (access.root / "access.sqlite3").read_bytes()
    with sqlite3.connect(access.root / a / "studio.sqlite3") as db:
        assert db.execute("select count(*) from feedback").fetchone()[0] == 1
    assert not fake.calls


def test_public_site_requires_secure_cookie_and_correct_host(cfg, fake):
    cfg = replace(cfg, origin="https://studio.example.org")
    assert cfg.invite_only
    with pytest.raises(ValueError):
        replace(cfg, origin="http://testserver")
    _, code = Access(cfg.data).issue()
    with TestClient(create_app(cfg, fake), base_url=cfg.origin) as c:
        assert c.get("/api/session", headers={"host": "localhost"}).status_code == 400
        r = c.post("/api/login", json={"code": code}, headers={"origin": cfg.origin})
        assert ok(r)["active"]
        cookies = r.headers["set-cookie"].lower()
        assert all(k in cookies for k in ("secure", "httponly", "samesite=lax"))
        assert c.post("/api/example", headers={"origin": "http://studio.example.org"}).status_code == 403
        assert ok(c.get("/api/tasks")) == []
        assert "test-key" not in c.get("/api/health").text
        assert (
            c.post(
                "/api/feedback",
                json={"score": "unsure", "body": "x"},
                headers={"sec-fetch-site": "cross-site"},
            ).status_code
            == 403
        )


def test_guest_quotas_survive_delete_restart_and_cannot_attach(cfg, fake):
    cfg = replace(cfg, invite_only=True, daily_h3=1, daily_videos=2)
    gate = Access(cfg.data)
    a, code = gate.issue()
    fake.fail = "reject"
    with TestClient(create_app(cfg, fake)) as c:
        login(c, code)
        t = ok(create(c, 1))
        t["draft"]["shots"][0]["mode"] = "h3"
        t["draft"]["ai_licensed"] = True
        t = run(c, save(c, t), expected="failed")
        assert launch(c, t, "retry").status_code == 429
        assert launch(c, t, "attach", remote="other-owner").status_code == 403
        assert ok(c.get("/api/health"))["quota"]["h3"]["remaining"] == 0
        ok(c.delete(url(t) + "?rev=" + str(t["rev"])))
    with TestClient(create_app(cfg, fake)) as c:
        login(c, code)
        t = ok(create(c, 1))
        t["draft"]["shots"][0]["mode"] = "h3"
        t["draft"]["ai_licensed"] = True
        t = save(c, t)
        assert launch(c, t).status_code == 429
        t["draft"]["shots"][0]["mode"] = "motion"
        t = run(c, save(c, t))
        assert launch(c, t, "compose").status_code == 429
        assert len(fake.calls) == 1
        assert ok(c.get("/api/health"))["quota"]["video"]["remaining"] == 0
        assert ok(c.get("/api/session"))["space"] == a


def test_visitor_queue_does_not_block_other_drafts(cfg, fake):
    cfg = replace(cfg, invite_only=True)
    gate = Access(cfg.data)
    _, code = gate.issue()
    _, other = gate.issue()
    with TestClient(create_app(cfg, fake)) as c:
        login(c, code)
        first = ok(create(c, 1))
        first["draft"]["shots"][0]["mode"] = "h3"
        first["draft"]["ai_licensed"] = True
        first = save(c, first)
        fake.hold.clear()
        ok(launch(c, first))
        login(c, other)
        second = ok(create(c, 1))
        second["draft"]["title"] = "另一条草稿"
        second = save(c, second)
        queued = ok(launch(c, second))
        assert queued["state"] == "running"
        assert launch(c, second).status_code == 409
        fake.hold.set()
        done(c, second)
        login(c, code)
        done(c, first)
        assert len(fake.calls) == 1


@pytest.mark.parametrize("value", ["380ml", "1.5L", "零点五毫米", "24×16×8 cm", "98.2%", "二百克"])
def test_product_units(value):
    product = dict(title="商品", variant="标准")
    assert grounded("这款规格是" + value + "。", ["规格是" + value], product)
    assert not grounded("这款规格是99公斤。", ["规格是" + value], product)


def test_invite_notice_and_changed_session(cfg, fake):
    cfg = replace(cfg, invite_only=True, operator="试用运营方", contact="邀请人", retention="按试用说明保留")
    with pytest.raises(ValueError):
        replace(cfg, contact="api_key=forbidden")
    access = Access(cfg.data)
    a, first = access.issue()
    b, second = access.issue()
    with TestClient(create_app(cfg, fake)) as c:
        assert ok(c.get("/api/session"))["notice"] == {
            "operator": "试用运营方",
            "contact": "邀请人",
            "retention": "按试用说明保留",
        }
        login(c, first)
        login(c, second)
        assert c.post("/api/example", headers={"X-Euler-Space": a}).status_code == 401
        assert c.get("/api/session", headers={"X-Euler-Space": a}).json()["active"] is False
        assert ok(c.get("/api/tasks", headers={"X-Euler-Space": b})) == []
        assert c.post("/api/example", headers={"X-Euler-Space": b}).status_code == 200


def test_invitation_default_blocks_cloud_inference(tmp_path, fake):
    cfg = Settings(data=tmp_path, invite_only=True, key="test-key")
    assert cfg.daily_h3 == 0
    _, code = Access(cfg.data).issue()
    with TestClient(create_app(cfg, fake)) as c:
        login(c, code)
        task = ok(create(c, 1))
        task["draft"]["shots"][0]["mode"] = "h3"
        task["draft"]["ai_licensed"] = True
        task = save(c, task)
        assert launch(c, task).status_code == 429
        assert ok(c.get("/api/health"))["quota"]["video"]["remaining"] == 15
        assert not fake.calls


def test_no_offline_speech_even_with_old_config(tmp_path, monkeypatch):
    monkeypatch.setenv("EULER_VOICE_MODEL", "/missing")
    monkeypatch.setenv("EULER_ESPEAK", "/missing")
    health = replace(Settings.load(), data=tmp_path).checks()
    assert not health["speakers"] and "voice" not in health["errors"]
    shot = dict(shot_id="S2", target_ms=5000, narration="容量为380毫升。")
    track = original_audio(tmp_path, shot)
    assert track["source"] == "照片静音" and track["samples"] == 240000
    assert track == original_audio(tmp_path, shot | dict(narration="改变文案"))


def test_catalog_adapter_requires_matching_ids_and_authorization(cfg, fake):
    pid = "001962895555233333118"
    sku_id = "000061236548972163900"
    permitted = False
    calls = []

    class Stub:
        source = "alliance"

        def search(self, query, mode):
            assert mode == "id" and query == pid
            return [
                {
                    "product_id": pid,
                    "title": "接口模拟商品",
                    "provider_private": "hidden-field",
                    "skus": [
                        {"variant": "橙色", "sku_id": sku_id, "thumb": "https://example.invalid/picture"}
                    ],
                }
            ]

        def fetch(self, product_id, selected_id):
            calls.append((product_id, selected_id))
            return {
                "product_id": pid,
                "sku_id": sku_id,
                "variant": "橙色",
                "title": "接口模拟商品",
                "facts": [{"source": "模拟说明", "text": "容量为380毫升"}],
                "images": [{"file": "image.jpg"}],
                "processing_allowed": permitted,
                "provider_private": "hidden-field",
            }, {"image.jpg": (SAMPLE / "cup1.jpg").read_bytes()}

    cfg = replace(cfg, alliance="pending")
    selection = {"source": "alliance", "product_id": pid, "sku_id": sku_id}
    with TestClient(create_app(cfg, fake)) as c:
        assert ok(c.get("/api/health"))["catalog"] is None
        assert c.get("/api/products", params={"q": pid}).status_code == 503
        assert c.post("/api/tasks", json=selection).status_code == 503
        assert ok(c.get("/api/tasks")) == []

    with TestClient(create_app(cfg, fake, catalog_factory=lambda config: Stub())) as c:
        assert ok(c.get("/api/health"))["catalog"] == "alliance"
        result = c.get("/api/products", params={"q": pid})
        assert ok(result)[0]["skus"] == [{"variant": "橙色", "sku_id": sku_id}]
        assert "hidden-field" not in result.text and "https://" not in result.text
        assert c.post("/api/tasks", json=selection | {"source": "mock"}).status_code == 422
        assert calls == []
        assert c.post("/api/tasks", json=selection).status_code == 403
        permitted = True
        for change in ({"product_id": "other"}, {"sku_id": None}, {"sku_id": "another"}):
            assert c.post("/api/tasks", json=selection | change).status_code == 422
        assert ok(c.get("/api/tasks")) == []
        task = ok(c.post("/api/tasks", json=selection))
        assert calls[-1] == (pid, sku_id)
        assert task["product"]["source"] == "alliance"
        assert task["product"]["sku_id"] == sku_id
        assert not task["product"]["ai_allowed"] and not task["draft"]["licensed"]
        assert "hidden-field" not in json.dumps(task)
        assert c.get(url(task) + "/media/img01.jpg").status_code == 200
        assert not fake.calls
