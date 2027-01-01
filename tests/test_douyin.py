import json
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from urllib.parse import parse_qs, urlsplit

import pytest
from buyin_fixture import (
    APP_KEY,
    CODE,
    PID,
    REFRESH,
    ROTATED,
    SECRET,
    SKU,
    TITLE,
    TOKEN,
    Platform,
    configured,
)
from conftest import approve, launch, ok, prepared, run, save, url
from fastapi.testclient import TestClient

import run as commands
from studio.access import Access
from studio.app import create_app
from studio.buyin import DETAIL, SEARCH, Buyin, sku_variants
from studio.config import Problem, Settings
from studio.douyin import DouyinClient, signed_request
from studio.products import alliance

SELECT = {"source": "alliance", "product_id": PID, "sku_id": SKU}
ORIGIN = "https://studio.example.org"


def lookup(c):
    return c.get("/api/products", params={"q": PID, "mode": "id"})


def check_private(value):
    for s in (SECRET, TOKEN, REFRESH, CODE, ROTATED, "demo-temporary", "https://example.invalid/private"):
        assert s not in value


def connect(c, code):
    return ok(c.post("/api/login", json={"code": code}))


def callback(c, state, code=CODE):
    return c.get("/auth/douyin/callback", params={"code": code, "state": state}, follow_redirects=False)


def test_official_hmac_input_and_utf8_json():
    params, body = signed_request(
        APP_KEY,
        SECRET,
        SEARCH,
        {"title": "咖啡&零食<折>", "page_size": "10", "page": "1"},
        "2027-01-01 08:01:03",
    )
    assert body.decode() == r'{"page":"1","page_size":"10","title":"咖啡\u0026零食\u003c折\u003e"}'
    assert params["sign"] == "f2a1084a9c84c1a7b260e983d30f29d824d827537d1943e819c90b548160c792"
    assert params["sign_method"] == "hmac-sha256"
    assert "access_token" not in params and "param_json" not in params


def test_signature_escapes_backspace_without_mutating_literal_backslashes():
    data = {"title": "季节\b", "key": r"分类\b", "other": "\\\b"}
    _, body = signed_request(APP_KEY, SECRET, SEARCH, data, "2027-01-01 08:01:03")
    assert json.loads(body) == data
    assert body.count(rb"\u0008") == 2


def test_official_disabled_credentials_never_fall_back(cfg, fake):
    cfg = replace(cfg, alliance="douyin")
    assert isinstance(alliance(cfg), Buyin)
    with TestClient(create_app(cfg, fake)) as c:
        state = ok(c.get("/api/health"))
        assert state["catalog"] == "alliance" and not state["mock"]
        assert state["douyin"]["auth"] == "unconfigured" and not state["douyin"]["materials"]
        assert lookup(c).status_code == 403
        assert c.post("/api/tasks", json={"source": "mock"}).status_code == 422
        assert ok(c.get("/api/tasks")) == []
        assert ok(c.post("/api/example"))["product"]["source"] == "sample"
        assert not fake.calls


def test_gateway_to_review_and_corrections(cfg, fake, caplog, capsys):
    platform = Platform()
    cfg = configured(cfg, ai=True)
    with TestClient(create_app(cfg, fake, platform.provider)) as c:
        row = c.get("/api/products", params={"q": "随行&咖啡<杯>", "mode": "search"})
        check_private(row.text)
        p = ok(row)
        assert len(p) == 2 and p[0]["inspect"] and p[0]["shop_name"] == "验证样品店"
        assert platform.actions == [SEARCH] and not platform.images
        assert ok(c.get("/api/tasks")) == []
        rows = ok(lookup(c))
        assert rows[0]["product_id"] == PID and rows[0]["title"] == TITLE
        assert rows[0]["skus"][1] == {"sku_id": SKU, "variant": "日落橙 · 380毫升"}
        assert platform.actions == [SEARCH, DETAIL, "buyin.productSkus.v2"] and not platform.images
        assert c.post("/api/tasks", json=SELECT | {"sku_id": None}).status_code == 409
        assert c.post("/api/tasks", json=SELECT | {"sku_id": "12345"}).status_code == 409
        assert not platform.images
        t = ok(c.post("/api/tasks", json=SELECT))
        assert t["product"]["source"] == "alliance" and t["product"]["sku_id"] == SKU
        assert t["product"]["ai_allowed"] and not t["draft"]["licensed"] and not t["draft"]["verified"]
        assert platform.images == ["/fixture.jpg"] and not t["product"]["shared_gallery"]
        assert t["product"]["facts"][1]["text"] == "容量为380毫升"
        assert not fake.calls
        t["draft"].update(short_name="随行咖啡杯", verified=["f2"], fact="f2")
        t = save(c, t)
        t["draft"]["licensed"] = True
        t = save(c, t)
        t["draft"].update(ok(c.get(url(t) + "/template")))
        t = save(c, t)
        assert launch(c, t).status_code == 422 and not fake.calls
        t["draft"]["ai_licensed"] = True
        t = run(c, save(c, t))
        assert len(fake.calls) == 1 and not t["result"]["real_h3"] and t["package"] == "仅供测试"
        t = approve(c, t)
        base = url(t) + "/export?version=1"
        exported = c.get(base + "&kind=text").text
        assert all(item in exported for item in ("仅供测试", "精选联盟", PID, SKU, "容量为380毫升"))
        check_private(exported)
        assert c.get(base + "&kind=video").status_code == 200
        commands.report(cfg, False)
        record, totals = map(json.loads, capsys.readouterr().out.splitlines())
        assert record["works"]["example"] == 0
        assert totals["alliance_imported"] == 1
        assert totals["alliance_downloaded"] == totals["imported"] == totals["downloaded"] == 0
        check_private(json.dumps(t))
        check_private(caplog.text)
        with sqlite3.connect(cfg.data / "studio.sqlite3") as db:
            check_private(db.execute("SELECT data FROM tasks").fetchone()[0])


@pytest.mark.parametrize(
    "fault,status",
    [
        ("gone", 404),
        ("role", 403),
        ("limit", 429),
        ("bad-sign", 502),
        ("timeout", 502),
        ("not-json", 502),
        ("blocked", 403),
    ],
)
def test_official_errors_are_sanitized(cfg, fake, fault, status):
    platform = Platform()
    platform.failure = fault
    with TestClient(create_app(configured(cfg), fake, platform.provider)) as c:
        r = lookup(c)
        assert r.status_code == status
        check_private(r.text)
        assert not platform.images and not fake.calls and ok(c.get("/api/tasks")) == []


def test_manual_sku_and_title_evidence(cfg, fake):
    platform = Platform()
    platform.failure = "none"
    with TestClient(create_app(configured(cfg), fake, platform.provider)) as c:
        assert ok(lookup(c))[0]["skus"] == [{"sku_id": None, "variant": ""}]
        t = ok(c.post("/api/tasks", json=SELECT | {"sku_id": None}))
        assert t["product"]["shared_gallery"] and not t["product"]["ai_allowed"]
        assert t["product"]["facts"] == [] and t["draft"]["main"] == ""
        assert not t["draft"]["variant"]
        assert c.post(url(t) + "/facts", json={"rev": t["rev"], "text": "500毫升"}).status_code == 422
        t = ok(c.post(url(t) + "/facts", json={"rev": t["rev"], "text": "容量380毫升"}))
        assert not t["draft"]["verified"]
        t["draft"].update(main="img01", variant="日落橙", short_name="咖啡杯")
        t = save(c, t)
        t["draft"].update(licensed=True, verified=["f1"])
        t = save(c, t)
        assert not t["material_issues"]
        assert not fake.calls
    platform.actions.clear()
    assert len(platform.provider(configured(cfg, sku=False)).search(PID, "id")) == 1
    assert platform.actions == [DETAIL]


def test_sku_key_is_not_assumed_to_match_by_order(cfg, fake):
    platform = Platform()
    platform.variants["skus"] = {"unknown": {"sku_id": SKU}}
    variants = sku_variants(platform.variants)
    assert variants == [{"sku_id": SKU, "variant": "", "image": None, "facts": []}]
    with TestClient(
        create_app(configured(cfg, sku_method="buyin.productSkus/v2"), fake, platform.provider)
    ) as c:
        t = ok(c.post("/api/tasks", json=SELECT))
        assert not t["draft"]["variant"] and t["product"]["shared_gallery"]
        t["draft"]["variant"] = "核对过的橙色款"
        assert save(c, t)["draft"]["variant"] == "核对过的橙色款"
        assert platform.actions[-1] == "buyin.productSkus/v2"


def test_materials_gate_and_product_status(cfg, fake):
    platform = Platform()
    with TestClient(create_app(configured(cfg, materials=False), fake, platform.provider)) as c:
        assert ok(lookup(c))[0]["product_id"] == PID
        assert c.post("/api/tasks", json=SELECT).status_code == 403
        assert not platform.images
    provider = platform.provider(configured(cfg))
    for field, value in (
        ("base_info", {"product_id": 123, "title": "错配", "success": True}),
        ("share_info", {"success": True, "sharable": False}),
        ("base_info", {"success": False}),
    ):
        prev = platform.detail[field]
        platform.detail[field] = value
        with pytest.raises(Problem):
            provider.fetch(PID, SKU)
        platform.detail[field] = prev
    assert not platform.images and not fake.calls


@pytest.mark.parametrize("fault", ["image", "redirect", "corrupt"])
def test_picture_response_failure_aborts_import(cfg, fake, fault):
    platform = Platform()
    platform.failure = fault
    with TestClient(create_app(configured(cfg), fake, platform.provider)) as c:
        r = c.post("/api/tasks", json=SELECT)
        assert r.status_code in (422, 502)
        check_private(r.text)
        assert platform.images == ["/fixture.jpg"]
        assert ok(c.get("/api/tasks")) == [] and not fake.calls


def test_external_images_require_registered_https_hosts(cfg):
    platform = Platform()
    provider = platform.provider(configured(cfg))
    for address in (
        "http://sf1-ttcdn-tos.pstatp.com/abc",
        "https://photo.example.org/x",
        "https://127.0.0.1/fixture",
        "https://other@sf1-ttcdn-tos.pstatp.com/x",
    ):
        with pytest.raises(Problem):
            provider.image(address)
    assert not platform.images


def test_credentials_rotation_is_single_and_saved(cfg):
    platform = Platform()
    cfg = configured(cfg, expires_at=int(time.time()) + 30)
    with ThreadPoolExecutor(max_workers=3) as pool:
        assert list(pool.map(lambda _: platform.provider(cfg).client.token(), range(3))) == [ROTATED] * 3
    assert platform.actions == ["token.refresh"]
    assert platform.provider(cfg).client.token() == ROTATED
    path = cfg.data / ".douyin.json"
    assert path.stat().st_mode & 0o777 == 0o600
    assert "unused" not in path.read_text() and REFRESH not in path.read_text()
    check_private(repr(cfg))
    assert DouyinClient(replace(cfg, douyin=replace(cfg.douyin, app_key="other"))).status() == "unauthorized"


@pytest.mark.parametrize(
    "failure,methods",
    [
        ("refresh", [DETAIL, "token.refresh", DETAIL, "buyin.productSkus.v2"]),
        ("expired", [DETAIL, "token.refresh", DETAIL]),
        ("invalid-refresh", [DETAIL, "token.refresh"]),
    ],
)
def test_expired_token_never_retries_forever(cfg, fake, failure, methods):
    platform = Platform()
    platform.failure = failure
    with TestClient(create_app(configured(cfg), fake, platform.provider)) as c:
        r = lookup(c)
        assert r.status_code == (200 if failure == "refresh" else 403)
        assert platform.actions == methods
        check_private(r.text)


def test_visitor_authorization_is_bound_to_session_and_one_time(cfg, fake):
    cfg = replace(configured(cfg), origin=ORIGIN)
    platform = Platform()
    access = Access(cfg.data)
    uid, first = access.issue()
    _, second = access.issue()
    with TestClient(create_app(cfg, fake, platform.provider), base_url=ORIGIN) as c:
        assert c.post("/api/douyin/authorize").status_code == 401
        connect(c, first)
        original = dict(c.cookies)
        assert ok(c.get("/api/health"))["douyin"]["auth"] == "unauthorized"
        assert lookup(c).status_code == 403 and not platform.actions
        location = ok(c.post("/api/douyin/authorize"))["url"]
        parsed = urlsplit(location)
        params = parse_qs(parsed.query)
        assert (
            parsed.netloc == "buyin.jinritemai.com" and parsed.path == "/dashboard/institution/through-power"
        )
        assert params["service_id"] == ["321"] and "app_id" not in params
        state = params["state"][0]
        assert state.encode() not in (access.root / "access.sqlite3").read_bytes()
        assert callback(c, "not-matching").headers["location"] == "/#alliance-expired"
        connect(c, second)
        assert callback(c, state).headers["location"] == "/#alliance-expired"
        assert not platform.actions
        c.cookies.clear()
        c.cookies.update(original)
        result = callback(c, state)
        assert result.status_code == 303 and result.headers["location"] == "/#alliance-connected"
        check_private(result.text + str(result.headers))
        assert (access.root / uid / ".douyin.json").exists()
        assert callback(c, state).headers["location"] == "/#alliance-expired"
        assert platform.actions == ["token.create"]
        assert ok(lookup(c))[0]["product_id"] == PID
        connect(c, second)
        assert lookup(c).status_code == 403
        connect(c, first)
        assert ok(c.post("/api/douyin/disconnect"))["removed"]
        assert lookup(c).status_code == 403
        assert not (access.root / uid / ".douyin.json").exists()
        assert not fake.calls


def test_visitor_authorization_rejects_expired_or_canceled_states(cfg, fake):
    cfg = replace(configured(cfg, service_id="", unlisted=True), origin=ORIGIN)
    access = Access(cfg.data)
    platform = Platform()
    _, code = access.issue()
    with TestClient(create_app(cfg, fake, platform.provider), base_url=ORIGIN) as c:
        connect(c, code)

        def start():
            parsed = urlsplit(ok(c.post("/api/douyin/authorize"))["url"])
            assert parse_qs(parsed.query)["app_id"] == [APP_KEY]
            return parse_qs(parsed.query)["state"][0]

        old = start()
        state = start()
        assert callback(c, old).headers["location"] == "/#alliance-expired"
        assert callback(c, state, "").headers["location"] == "/#alliance-cancel"
        state = start()
        with access.transaction() as db:
            db.execute("update authorizations set expires=1")
        assert callback(c, state).headers["location"] == "/#alliance-expired" and not platform.actions
        assert ok(c.get("/api/health"))["douyin"]["auth"] == "unauthorized"


def test_empty_config_never_treats_developer_tokens_as_visitor_credentials(tmp_path):
    cfg = configured(Settings(data=tmp_path, invite_only=True))
    client = DouyinClient(cfg)
    assert client.status() == "unauthorized"
    with pytest.raises(Problem):
        client.token()
    assert not cfg.key


def test_imported_alliance_assets_respect_new_limits_after_restart(cfg, fake):
    platform = Platform()
    cfg = configured(cfg, ai=True)
    with TestClient(create_app(cfg, fake, platform.provider)) as c:
        task = prepared(c, ok(c.post("/api/tasks", json=SELECT)))
    for updated in (
        configured(cfg, materials=False, ai=True),
        configured(cfg, ai=False),
        replace(cfg, alliance="mock"),
    ):
        with TestClient(create_app(updated, fake, alliance)) as c:
            assert launch(c, task).status_code == 422
            assert ok(c.get(url(task)))["submissions"] == 0
    assert not fake.calls


def test_stored_token_expiration_and_private_cli_entry(cfg, monkeypatch, capsys):
    cfg = configured(cfg, token="", refresh="")
    prompts = iter([TOKEN, REFRESH])
    monkeypatch.setattr(commands, "getpass", lambda _: next(prompts))
    commands.grant(cfg, "local", False)
    client = DouyinClient(cfg)
    assert client.token() == TOKEN and client.read()["refresh_token"] == REFRESH
    valid_until = int(time.time()) + 7200
    client.install(ROTATED, "", valid_until)
    assert client.read()["expires_at"] == valid_until
    assert client.token() == ROTATED
    with pytest.raises(Problem):
        client.install(TOKEN, "", int(time.time()) - 5)
    assert client.token() == ROTATED
    monkeypatch.setattr(time, "time", lambda: valid_until + 5)
    assert client.status() == "unauthorized"
    with pytest.raises(Problem):
        client.token()
    check_private(capsys.readouterr().out)


def test_private_cli_authorization_uses_only_target_space(cfg, monkeypatch, capsys):
    cfg = replace(configured(cfg), invite_only=True)
    platform = Platform()
    access = Access(cfg.data)
    first, _ = access.issue()
    other, _ = access.issue()
    monkeypatch.setattr(commands, "DouyinClient", lambda cfg: platform.provider(cfg).client)
    monkeypatch.setattr(commands, "getpass", lambda _: CODE)
    commands.grant(cfg, first, True)
    assert platform.actions == ["token.create"]
    assert not (access.root / other / ".douyin.json").exists()
    assert not (cfg.data / ".douyin.json").exists()
    assert DouyinClient(replace(cfg, data=access.root / first)).token() == ROTATED
    access.revoke(first)
    with pytest.raises(Problem):
        commands.grant(cfg, first, True)
    assert platform.actions == ["token.create"]
    check_private(capsys.readouterr().out)


def test_duplicate_specifications_are_not_matched_by_position(cfg):
    platform = Platform()
    provider = platform.provider(configured(cfg))
    platform.variants["specs"][1]["spec_items"][0]["id"] = "811"
    with pytest.raises(Problem):
        provider.fetch(PID, SKU)
    assert not platform.images


def test_partial_cdn_image_addresses_still_require_a_trusted_host(cfg):
    platform = Platform()
    provider = platform.provider(configured(cfg))
    for prefix in ("", "//"):
        assert provider.image(prefix + "sf1-ttcdn-tos.pstatp.com/fixture.jpg")
        with pytest.raises(Problem):
            provider.image(prefix + "pstatp.com.example.org/img.jpg")
    assert platform.images == ["/fixture.jpg", "/fixture.jpg"]
