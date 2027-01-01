import base64
import json
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Event
from types import SimpleNamespace
from zipfile import ZipFile

import httpx
import pytest
from conftest import recording
from fastapi.testclient import TestClient
from PIL import Image
from studio_fixture import CHOICE as SELECT
from studio_fixture import Director, Goods, picture, proposal

from studio.access import Access
from studio.app import create_app
from studio.audio import convert_audio
from studio.config import Problem, checksum, command, digest
from studio.creation import Action, transition
from studio.delivery import export, official, publish
from studio.drafts import FILTERS, Drafts, revision, version
from studio.materials import recheck, require_inputs, snapshot
from studio.planning import Vision, propose, validate
from studio.production import Production
from studio.products import matches
from studio.shoot import Shoot
from studio.store import Store

PID = "3680291754062810351"
SKU = "123456789012345678901"
CHOICE = dict(product_id=PID, sku_id=SKU, source="mock", variant="日落橙")


def test_t02(cfg):
    drafts = Drafts(Store(cfg.data, cfg))
    for key in ("a", "b"):
        d, created = drafts.create(key, CHOICE, False)
        assert created
        with drafts.edit(d["id"], 1) as (d, db):
            d["current"].update(
                shots=[dict(shot_id=f"S{i}", image_id=f"I{i}") for i in (2, 1)], approved=True
            )
            d["attempts"].append(dict(remote=key, number=1, elapsed=50, error="超时"))
            revision(d)
            d["current"]["title"] = "新版"
        with pytest.raises(Problem, match="刷新"), drafts.edit(d["id"], 1):
            pass
        got = json.loads(
            subprocess.check_output(
                [
                    sys.executable,
                    "-c",
                    "import sys,json,pathlib;from studio.drafts import Drafts;from studio.store import Store;print(json.dumps(Drafts(Store(pathlib.Path(sys.argv[1]))).get(sys.argv[2])))",
                    cfg.data,
                    d["id"],
                ]
            )
        )
        assert version(got, 1)["approved"] and not got["current"]["approved"]
        assert got == d and got["current"]["version"] == 2


def test_t03(cfg):
    entered, release = Event(), Event()
    calls = []

    class Probe(Production):
        def fetch(self, d):
            entered.set()
            assert release.wait(4)
            calls.append(d["id"])
            d.update(state="策划中")

        def plan(self, d):
            d["current"]["title"] = "plan"
            d.update(state="生成中")

        def generate(self, d):
            assert d["current"]["title"] == "plan"
            d.update(state="合成中")

        def compose(self, d):
            d.update(state="待审核")

    space = SimpleNamespace(store=Store(cfg.data, cfg), cfg=cfg)
    with ThreadPoolExecutor(3) as pool:
        p = Probe(space, pool)
        a, b = list(pool.map(lambda k: p.create(k, CHOICE, False), ["op", "op"]))
        assert a["id"] == b["id"] and entered.wait(2)
        assert p.drafts.get(a["id"])["state"] == "取数中"
        p.schedule(a)
        c = p.create("another", CHOICE, False)
        assert c["id"] != a["id"]
        release.set()
    assert sorted(calls) == sorted([a["id"], c["id"]])
    for i, state in enumerate(["取数中", "生成中", "合成中"]):
        d, _ = p.drafts.create(str(i), CHOICE, False)
        with p.drafts.edit(d["id"], 1) as (x, db):
            x.update(state=state, worker="interrupted" if i else None)
            x["current"]["title"] = "plan"
        with ThreadPoolExecutor(2) as pool:
            Probe(space, pool).recover()
        assert p.drafts.get(d["id"])["state"] == "待审核"
    assert len(calls) == 3


SELECT = SELECT | dict(source="mock")


def test_t04(cfg):
    catalog = Goods()
    for q, mode in [(PID, "id"), ("音箱", "search")]:
        assert matches(catalog, q, mode)[0]["skus"][1]["sku_id"] == SKU
    with pytest.raises(Problem):
        snapshot(catalog, SELECT | dict(sku_id=None), cfg.data)
    catalog.skus = [dict(sku_id=None, variant="")]
    p = snapshot(catalog, SELECT | dict(sku_id=None), cfg.data)
    assert p["sku_id"] is None and p["variant"] == "日落橙"
    assert not p["images"][0]["plan"]
    p = snapshot(catalog, SELECT | dict(sku_id=None, shared=[p["images"][0]["sha"]]), cfg.data)
    assert p["images"][0]["plan"]


def test_t05(cfg):
    g = Goods()
    g.rows.extend(
        [
            dict(file="0"),
            dict(file="bad"),
            dict(file="2", sku_id="other"),
            dict(file="missing"),
            dict(file="2", allowed=False),
            dict(file="3", ai_allowed=False),
            dict(file="4", plan_allowed=False),
        ]
    )
    g.files["bad"] = b"broken"
    g.facts.append(dict(text="防水", verified=False))
    p = snapshot(g, SELECT, cfg.data)
    assert [r["reason"].split(" ")[0] for r in p["images"]] == [
        "",
        "",
        "重复",
        "图片损坏",
        "其他款式",
        "链接失效或无法取回，请重新取数",
        "无素材许可",
        "仅可策划",
        "仅可视频",
    ]
    assert len(p["facts"]) == 3
    for key, val in [("variant", ""), ("facts", []), ("images", [])]:
        with pytest.raises(Problem):
            require_inputs(p | {key: val})
    require_inputs(p)
    g.rows[0]["ai_allowed"] = False
    with pytest.raises(Problem):
        recheck(g, SELECT, cfg.data, p, ["I1"], "video")
    g.rows[0]["ai_allowed"] = True
    g.files["0"] = picture(5)
    with pytest.raises(Problem):
        recheck(g, SELECT, cfg.data, p, ["I1"], "video")


def ready(cfg, **options):
    return replace(
        cfg,
        batch_images=2,
        batch_bytes=2000000,
        vision_key="test",
        vision_url="https://test.invalid/vision",
        **options,
    )


def test_t06_deepseek_protocol(cfg):
    cfg = replace(ready(cfg), vision_url="https://api.deepseek.com/chat/completions", vision_model="deepseek-flash")
    models = iter(["deepseek-flash", "deepseek-v4.1-flash-1214"])

    def handle(request):
        body = json.loads(request.content)
        assert body["model"] == "deepseek-flash"
        assert body["response_format"] == {"type": "json_object"}
        assert body["thinking"] == {"type": "disabled"}
        return httpx.Response(200, json={
            "model": next(models),
            "choices": [{"message": {"content": "{}"}}],
            "usage": {"total_tokens": 123},
        })

    client = Vision(cfg, httpx.MockTransport(handle))
    assert client.ask("JSON", [("I1", picture(1))]) == {}
    assert client.calls == [{"model": "deepseek-flash", "images": ["I1"], "tokens": 123}]
    with pytest.raises(Problem, match="发生变化"):
        client.ask("JSON", [])


@pytest.mark.parametrize("fault", ["", "limit", "unsupported", "bad", "partial", "wrong"])
def test_t06(cfg, fault):
    cfg = ready(cfg)
    g = Goods()
    g.rows = [dict(file=str(i)) for i in range(5)]
    p = snapshot(g, SELECT, cfg.data)
    calls = []

    def handle(request):
        body = json.loads(request.content)
        content = body["messages"][0]["content"]
        images = content[1:]
        calls.append(images)
        if fault == "limit":
            return httpx.Response(429)
        if fault == "unsupported" or fault == "partial" and len(calls) == 2:
            return httpx.Response(400)
        obs = {}
        for a, b in zip(images[::2], images[1::2]):
            iid = a["text"]
            assert (
                base64.b64decode(b["image_url"]["url"].split(",")[1])
                == (cfg.data / p["images"][int(iid[1:]) - 1]["file"]).read_bytes()
            )
            obs[iid] = "按键"
        output = proposal()
        output["shots"][0]["image_id"] = "I5"
        data = {"observations": obs} if images else output
        return httpx.Response(
            200,
            json=dict(
                model="bad" if fault == "wrong" else cfg.vision_model,
                choices=[dict(message=dict(content="x" if fault == "bad" else json.dumps(data)))],
            ),
        )

    def request():
        return propose(cfg, Vision(cfg, httpx.MockTransport(handle)), p, cfg.data, lambda ids: None)

    if fault:
        with pytest.raises(Problem):
            request()
    else:
        out, trace = request()
        assert trace["batches"] == [["I1", "I2"], ["I3", "I4"], ["I5"]]
        assert validate(cfg, p, out)["shots"][0]["image_id"] == "I5"


@pytest.mark.parametrize(
    "change",
    [
        dict(shot_id="S1"),
        dict(image_id="I8"),
        dict(fact_ids=["x"]),
        dict(narration="顶部按键能防水"),
        dict(prompt=""),
        dict(narration=""),
        dict(target_ms=-1),
        dict(target_ms=999999),
    ],
)
def test_t07(cfg, change):
    p = snapshot(Goods(), SELECT, cfg.data)
    for n in [2, 3, 5]:
        assert len(validate(cfg, p, proposal(n))["shots"]) == n
    with pytest.raises(Problem):
        validate(cfg, p, proposal(1))
    data = proposal()
    data["shots"][1].update(change)
    with pytest.raises(Problem):
        validate(cfg, p, data)


class Pipeline(Production):
    def compose(self, d):
        d.update(state="待审核")


def build(cfg, fake, g=None, planner=None, cls=Pipeline):
    space = SimpleNamespace(
        store=Store(cfg.data, cfg),
        cfg=cfg,
        catalog=g or Goods(),
        jobs=SimpleNamespace(h3=fake),
        planner=planner or Director(),
    )
    return cls(space, SimpleNamespace(submit=lambda f, *args: f(*args)))


def start(p, preview=False, key="op"):
    d = p.create(key, SELECT, preview)
    return p.drafts.get(d["id"])


def act(p, d, action, shot_id="", **more):
    with p.drafts.edit(d["id"], d["rev"]) as (saved, db):
        transition(p, saved, db, Action(rev=d["rev"], action=action, shot_id=shot_id, **more))
    p.schedule(saved)
    return p.drafts.get(d["id"])


@pytest.mark.parametrize("n", [1, 2, 3, 5])
def test_t07_auto(cfg, fake, n):
    p = build(ready(cfg), fake, planner=Director(n))
    d = start(p)
    assert len(fake.calls) == (n if n > 1 else 0), d["error"]
    assert d["state"] == ("待审核" if n > 1 else "待补充")


def test_t07_confirm(cfg, fake):
    p = build(ready(cfg), fake)
    d = start(p, True)
    assert not fake.calls and d["state"] == "待确认分镜"
    p = build(ready(cfg), fake)
    edit = act(p, d, "edit", "S2", changes=dict(narration="请看顶部按键。"))
    with pytest.raises(Problem):
        act(p, d, "confirm")
    assert not fake.calls
    done = act(p, edit, "confirm")
    with pytest.raises(Problem):
        act(p, edit, "confirm")
    assert done["current"]["shots"][1]["narration"] == "请看顶部按键。"
    assert "请看顶部按键。" in fake.calls[1][1] and "普通话画外人声" in fake.calls[1][1]
    assert fake.calls[1][1] == done["attempts"][1]["prompt"]
    assert len(fake.calls) == 3


@pytest.mark.parametrize("fault", ["submit", "missing", "broken", "reject", "poll"])
def test_t08_t09(cfg, fake, fault):
    p = build(ready(cfg), fake)
    old = fake.submit

    def submit(img, prompt):
        fake.fail = fault if "镜头2" in prompt else ""
        return old(img, prompt)

    fake.submit = submit
    d = start(p)
    assert d["submissions"] == 3 and d["state"] in ("部分失败", "结果待确认"), d["error"]
    assert d["current"]["shots"][2]["asset"]
    p.recover()
    assert len(fake.calls) == 3
    fake.submit = old
    fake.fail = ""
    if fault == "submit":
        with pytest.raises(Problem):
            act(p, d, "retry", "S2")
        done = act(p, d, "attach", "S2", confirmed=True, remote="verified")
    elif fault == "reject":
        done = act(p, d, "retry", "S2", confirmed=True)
    else:
        done = act(p, d, "retrieve", "S2")
    assert done["state"] == "待审核", done["error"]
    assert done["submissions"] == len(fake.calls) == 3 + (fault == "reject")
    for i in (0, 2):
        assert done["current"]["shots"][i]["asset"] == d["current"]["shots"][i]["asset"]


def test_t08_sync_parallel_quota(cfg, fake):
    cfg = ready(replace(cfg, invite_only=True, daily_h3=4), parallel=2)
    order = []
    running = []

    def sync(image, prompt):
        assert image.exists()
        fake.calls.append(prompt)
        running.append(prompt)
        assert len(running) <= 2
        if "镜头1" in prompt:
            time.sleep(0.35)
        order.append(prompt)
        running.remove(prompt)
        return fake.clip

    fake.submit = sync
    p = build(cfg, fake)
    a = start(p)
    b = start(p, key="more")
    assert len(fake.calls) == 3 and "镜头2" in order[0]
    assert a["state"] == "待审核" and b["state"] == "待补充"
    assert [s["shot_id"] for s in a["current"]["shots"]] == ["S1", "S2", "S3"]
    assert p.store.capacity()["h3"]["remaining"] == 1


@pytest.mark.parametrize("phase", ["intent", "sending", "pending"])
def test_t09_restart(cfg, fake, phase):
    p = build(ready(cfg), fake)
    d = start(p, True)
    uid = d["id"]
    with p.drafts.edit(uid, d["rev"]) as (x, db):
        x.update(state="生成中", worker="dead")
    a = Shoot(p, x).new_attempt(x["current"]["shots"][0])
    a.update(status=phase, remote="original" if phase == "pending" else None)
    p.checkpoint(x)
    p.recover()
    result = p.drafts.get(uid)
    if phase == "sending":
        assert result["state"] == "结果待确认" and len(fake.calls) == 2
        result = act(p, result, "retry", "S1", confirmed=True)
    assert result["state"] == "待审核"
    assert len(fake.calls) == 3 - (phase == "pending")
    if phase == "pending":
        assert fake.downloads[0] == "original"


def test_t04_t05_restore(cfg, fake):
    g = Goods()
    g.fail = True
    p = build(ready(cfg), fake, g)
    d = start(p)
    assert not fake.calls and d["state"] == "失败可重试"
    g.fail = False
    g.rows = []
    d = act(p, d, "resume")
    assert not fake.calls and d["state"] == "待补充"
    g.rows = Goods().rows
    g.facts = []
    d = act(p, d, "refresh")
    assert not fake.calls and d["state"] == "待补充"
    g.facts = Goods().facts
    d = act(p, d, "refresh")
    assert d["state"] == "待审核" and d["submissions"] == 3


def test_t05_revoked(cfg, fake):
    g = Goods()
    p = build(ready(cfg), fake, g)
    d = start(p, True)
    g.rows[1]["ai_allowed"] = False
    d = act(p, d, "confirm")
    assert not fake.calls and "撤权" in d["error"]


def test_t10(cfg, fake):
    cfg = ready(cfg)
    p = build(cfg, fake)
    d = start(p)
    folder = cfg.data / d["id"]
    v = d["current"]
    for i, (s, sound, duration) in enumerate(zip(v["shots"], [3, 6.25, 4], [6, 4, 4])):
        path = folder / f"voice{i}.wav"
        path.write_bytes(recording(sound))
        s.update(
            target_ms=[5000, 5000, 4000][i],
            voice="recording",
            recording=dict(text=digest(s["narration"]), file=path.name, sha256=checksum(path)),
        )
        clip = folder / s["asset"]["file"]
        command(
            [
                "ffmpeg",
                "-v",
                "error",
                "-y",
                "-f",
                "lavfi",
                "-i",
                f"color=c={['red', 'green', 'blue'][i]}:s=360x640:r=24:d={duration}",
                "-f",
                "lavfi",
                "-i",
                f"aevalsrc=0.25*sin(2*PI*{400+i*200}*t)|0.25*sin(2*PI*{500+i*200}*t):d={duration}",
                "-c:v",
                "libx264",
                "-threads",
                "2",
                "-c:a",
                "aac",
                clip,
            ]
        )
        s["asset"].update(sha=checksum(clip), seconds=duration)
    silent = folder / "silent.wav"
    silent.write_bytes(recording(1, True))
    with pytest.raises(Problem):
        convert_audio(silent, folder / "unused.wav")
    Production.compose(p, d)
    result = v["result"]
    line = result["timeline"]
    assert [i["frames"] for i in line] == [120, 120, 96]
    assert [i["padded"] for i in line] == [0, 24, 0]
    assert result["check"]["frames"] == 336 and result["check"]["seconds"] == 14
    assert len(fake.calls) == 3
    path = folder / result["video"]
    with Image.open(folder / result["cover"]) as cover:
        assert max(hi - lo for lo, hi in cover.crop((0, 0, 370, 140)).getextrema()) < 8
    for i, pos in enumerate([4.9, 8.9, 13.9]):
        frame = command([
            "ffmpeg", "-v", "error", "-ss", str(pos), "-i", path,
            "-frames:v", "1", "-pix_fmt", "gray", "-f", "rawvideo", "-"
        ])
        gray = Image.frombytes("L", (1080, 1920), frame)
        lo, hi = gray.crop((0, 0, 370, 140)).getextrema()
        assert hi - lo < 8
        lo, hi = gray.crop((0, 1440, 1080, 1670)).getextrema()
        assert hi - lo > 100
        pixel = command(
            [
                "ffmpeg",
                "-v",
                "error",
                "-ss",
                str(pos),
                "-i",
                path,
                "-frames:v",
                "1",
                "-vf",
                "crop=2:2:520:700,scale=1:1",
                "-pix_fmt",
                "rgb24",
                "-f",
                "rawvideo",
                "-",
            ]
        )
        assert pixel[i] == max(pixel)
    import array

    assert all(t["audio"]["source"] == "H3 原声" for t in line)
    pcm = array.array("h", command(["ffmpeg", "-v", "error", "-i", path, "-f", "s16le", "-"]))
    for i in range(3):
        offset = (5*i+1)*96000
        for channel in (0, 1):
            samples = pcm[offset+channel:offset+96000:2]
            cycles = sum(a <= 0 < b for a, b in zip(samples, samples[1:]))
            assert abs(cycles - (400+i*200+channel*100)) <= 2
    assert max(map(abs, pcm[920000:940000])) < 10


def test_t11(cfg):
    repo = Drafts(Store(cfg.data, cfg))
    for state in sum(FILTERS.values(), ()):
        d, _ = repo.create(state, SELECT, False)
        with repo.edit(d["id"], 1) as (x, db):
            x.update(state=state)
    with repo.store.transaction() as db:
        db.execute("UPDATE drafts SET updated=0")
    rows = repo.page("全部", 1, 100)["items"]
    assert [i["id"] for i in rows] == sorted((i["id"] for i in rows), reverse=True)
    for label, states in FILTERS.items():
        assert repo.page(label, 1, 2)["count"] == (len(states) or len(rows))
    assert repo.page("全部", 2, 2)["items"] == rows[2:4]


def test_t13(cfg, fake):
    p = build(ready(cfg), fake)
    d = start(p)
    with p.drafts.edit(d["id"], d["rev"]) as (d, db):
        d["current"].update(result={"video": "v1"}, approved=True)
        d.update(state="已通过", playable=1)
    first = d
    d = act(p, d, "visual", "S2", confirmed=True, changes={"prompt": "按键近景"})
    assert d["state"] == "待比较" and d["submissions"] == 4 and not d["current"]["approved"]
    with pytest.raises(Problem):
        act(p, first, "visual", "S2", confirmed=True, changes={"prompt": "按键近景"})
    for i in [0, 2]:
        assert first["current"]["shots"][i] == d["current"]["shots"][i]
    d = act(p, d, "keep")
    assert not d["current"]["approved"] and d["current"]["result"] == first["current"]["result"]
    d = act(p, d, "visual", "S1", confirmed=True, changes={"image_id": "I2", "shared": True})
    assert d["current"]["affected"] == ["S1", "S3"] and len(fake.calls) == 6
    d = act(p, d, "keep")
    d = act(p, d, "visual", "S2", confirmed=True, changes={"force": True})
    assert len(fake.calls) == 7
    d = act(p, d, "adopt")
    assert d["state"] == "待审核"


def test_t14(cfg, fake):
    p = build(ready(cfg), fake, cls=Production)
    d = start(p)
    assert d["state"] == "待审核", d["error"]

    def audio(d):
        return [t["audio"]["sha256"] for t in d["current"]["result"]["timeline"]]

    before = audio(d)
    d = act(p, d, "text", "S2", changes=dict(narration="请看顶部按键，看看顶部按键，再看顶部按键。"))
    assert d["state"] == "待审核", d["error"]
    after = audio(d)
    assert before == after
    assert d["current"]["result"]["check"]["seconds"] == 15
    d = act(p, d, "text", "S2", changes=dict(sync=False, subtitle="顶部按键。"))
    assert audio(d) == after and not d["current"]["shots"][1]["sync"]
    d = act(p, d, "text", "S2", changes=dict(sync=True))
    assert (
        audio(d) == after and d["current"]["shots"][1]["subtitle"] == d["current"]["shots"][1]["narration"]
    )
    result = d["current"]["result"]
    d = act(p, d, "title", changes=dict(title="随行音箱的橙色编织网面和顶部按键展示" * 3))
    assert (
        result["check"] == d["current"]["result"]["check"]
        and result["cover_sha"] != d["current"]["result"]["cover_sha"]
    )
    with pytest.raises(Problem, match="保留原声"):
        act(p, d, "text", "S2", changes=dict(voice="recording"))
    assert len(fake.calls) == 3


def test_t14_fact(cfg, fake):
    p = build(ready(cfg), fake, planner=Director(5))
    d = start(p)
    with p.drafts.edit(d["id"], d["rev"]) as (d, db):
        d["current"]["result"] = {"video": "test"}
    d = act(p, d, "remove", confirmed=True, changes={"id": "F1"})
    assert d["state"] == "待补充" and not d["current"]["result"]
    assert [s["shot_id"] for s in d["current"]["shots"] if s.get("needs_review")] == ["S1", "S4"]
    assert len(fake.calls) == 5


def test_t15(cfg, fake):
    p = build(ready(cfg), fake, cls=Production)
    d = start(p)
    uid = d["id"]
    with pytest.raises(Problem):
        export(p, uid, 1)
    d = act(p, d, "approve", confirmed=True)
    path = export(p, uid, 1)
    sha = checksum(path)
    assert "仅供测试" in path.name and uid in path.name
    assert sha == checksum(export(p, uid, 1)) == checksum(export(build(ready(cfg), fake), uid, 1))
    d = p.drafts.get(uid)
    v = d["current"]
    with ZipFile(path) as z:
        assert sorted(z.namelist()) == ["cover.jpg", "publish.txt", "video.mp4"]
        assert z.read("video.mp4") == (path.parent / v["result"]["video"]).read_bytes()
        assert Image.open(z.open("cover.jpg")).size == (1080, 1920)
        assert all(
            x in z.read("publish.txt").decode() for x in [PID, SKU, "挂车", "AI", "广告", "仅供测试"]
        )
    d = act(p, d, "title", changes=dict(title="核对新版本"))
    with pytest.raises(Problem):
        export(p, uid, 1)
    assert len(fake.calls) == 3
    v["product"].update(source="alliance", official=True, sku_id=None)
    assert "未提供" in publish(v) and not official(v)
    v["planning"]["real"] = True
    assert not official(v)
    for s in v["shots"]:
        s["asset"]["real"] = True
    assert official(v)
    v["product"]["source"] = "mock"
    assert not official(v)


def finish(c, uid):
    for _ in range(1200):
        r = c.get("/api/drafts/" + uid)
        assert r.is_success
        d = r.json()
        if d["state"] not in ("取数中", "策划中", "生成中", "合成中"):
            return d
        time.sleep(0.05)
    pytest.fail("timeout")


def test_t16(cfg, fake):
    cfg = ready(replace(cfg, invite_only=True, daily_h3=3, daily_videos=1))
    access = Access(cfg.data)
    a, code = access.issue()
    b, second = access.issue()
    with TestClient(create_app(cfg, fake, Goods, Director())) as c:
        base = "/api/drafts"
        assert c.get(base).status_code == 401
        assert c.post("/api/login", json={"code": code}).is_success
        cookie = dict(c.cookies)
        body = SELECT | dict(operation="isolation")
        body.pop("source")
        r = c.post(base, json=body)
        uid = r.json()["id"]
        path = base + "/" + uid
        assert c.get(path + "/export?version=1").status_code == 403
        d = finish(c, uid)
        assert d["state"] == "待审核", d["error"]
        assert "test-key" not in json.dumps(d)
        approved = c.post(path, json=dict(action="approve", rev=d["rev"], confirmed=True))
        assert approved.is_success
        assert c.post(path, json=dict(action="approve", rev=d["rev"], confirmed=True)).status_code == 409
        assert c.get(path + "/export?version=1").is_success
        v = d["current"]
        resources = [
            path + "/media/" + f
            for f in [
                v["shots"][0]["asset"]["file"],
                v["product"]["images"][0]["file"],
                v["result"]["video"],
            ]
        ]
        assert c.get(resources[-1], headers={"Range": "bytes=0-99"}).status_code == 206
        next_id = c.post(base, json=body | dict(operation="isolation2")).json()["id"]
        assert finish(c, next_id)["state"] == "待补充" and len(fake.calls) == 3
        assert c.post("/api/login", json={"code": second}).is_success
        assert c.get(base).json()["count"] == 0
        for item in [path, path + "/export?version=1", *resources]:
            assert c.get(item).status_code == 404
        for action in ["approve", "retry", "confirm"]:
            assert c.post(path, json=dict(action=action, rev=1)).status_code == 404
        access.revoke(b)
        assert c.get(path).status_code == 401
        c.cookies.clear()
        c.cookies.update(cookie)
        assert c.get(path).is_success
        access.revoke(a)
        assert c.post(path, json=dict(action="approve", rev=1)).status_code == 401
    with TestClient(
        create_app(replace(cfg, data=cfg.data / "personal", invite_only=False), fake, Goods, Director())
    ) as c:
        assert c.get(path).status_code == 404


@pytest.mark.parametrize("videos,h3", [(1, 0), (1, 9)])
def test_t16_limits(cfg, fake, videos, h3):
    p = build(ready(replace(cfg, invite_only=True, daily_h3=h3, daily_videos=videos)), fake)
    if h3:
        with p.store.transaction() as db:
            p.store.event(db, "video", "existing")
    assert start(p)["state"] == "待补充"
    assert not fake.calls


def test_t05_mixed_delivery(cfg, fake):
    g = Goods()
    g.rows.extend(
        [
            dict(file="0"),
            dict(file="bad"),
            dict(file="2", sku_id="other"),
            dict(file="missing"),
            dict(file="2", allowed=False),
            dict(file="3", ai_allowed=False),
            dict(file="4", plan_allowed=False),
        ]
    )
    g.files["bad"] = b"bad"
    planner = Director()
    p = build(ready(cfg), fake, g, planner)
    d = start(p)
    assert [i for batch in planner.calls for i, data in batch] == ["I1", "I2", "I8"]
    images = d["current"]["product"]["images"]
    assert [name for name, prompt in fake.calls] == [images[i]["file"] for i in [0, 1, 0]]
    assert d["state"] == "待审核"


def test_t08_mount(cfg, fake):
    delayed = cfg.data / "unmounted.mp4"

    def submit(img, prompt):
        fake.calls.append(prompt)
        return delayed if "镜头2" in prompt else fake.clip

    fake.submit = submit
    p = build(ready(cfg), fake)
    d = start(p)
    assert d["state"] == "部分失败" and "挂载" in d["error"]
    delayed.write_bytes(fake.clip.read_bytes())
    d = act(p, d, "retrieve", "S2")
    assert d["state"] == "待审核" and len(fake.calls) == 3


def test_t09_stale(cfg, fake):
    from copy import deepcopy

    from studio.store import Stale

    p = build(ready(cfg), fake)
    fake.fail = "reject"
    d = start(p)
    late = deepcopy(d)
    late.update(worker="late", state="待审核")
    fake.fail = ""
    d = act(p, d, "retry", "S2", confirmed=True)
    with pytest.raises(Stale):
        p.checkpoint(late)
    assert p.drafts.get(d["id"]) == d and d["state"] == "部分失败" and len(fake.calls) == 4


def test_t09_lost(cfg, fake):
    p = build(ready(cfg), fake)
    d = start(p)
    folder = cfg.data / d["id"]
    with p.drafts.edit(d["id"], d["rev"]) as (d, db):
        d["current"]["result"] = {"video": "test"}
    (folder / d["current"]["shots"][1]["asset"]["file"]).unlink()
    d = act(p, d, "restore")
    assert d["state"] == "待审核" and len(fake.calls) == 3 and len(fake.downloads) == 4


def test_t13_boundaries(cfg, fake):
    from studio.revisions import visual_change

    p = build(ready(cfg), fake)
    d = start(p)
    with p.drafts.edit(d["id"], d["rev"]) as (d, db):
        d["current"]["result"] = {"video": "test"}
    image = d["current"]["product"]["images"][0]
    image["url"] = "changed"
    assert visual_change(p, d, "S1", {}, False)["calls"] == 0
    assert visual_change(p, d, "S1", dict(image_id="I2"), False)["calls"] == 1
    image["sha"] = "changed"
    assert visual_change(p, d, "S1", {}, False)["calls"] == 2
    p.cfg = replace(p.cfg, h3_model="other")
    assert visual_change(p, d, "S1", {}, False)["calls"] == 3
    p.cfg = ready(cfg)
    fake.fail = "reject"
    d = act(p, d, "visual", "S1", confirmed=True, changes={"image_id": "I2"})
    assert d["state"] == "部分失败"
    d = act(p, d, "keep")
    assert d["current"]["result"] == {"video": "test"}


def test_t10_compose_retry(cfg, fake, monkeypatch):
    import studio.media as media

    p = build(ready(cfg), fake, cls=Production)
    with monkeypatch.context() as m:

        def fail(*args):
            raise Problem("模拟合成故障", 500)

        m.setattr(media, "render", fail)
        d = start(p)
    assert d["resume"] == "合成中"
    d = act(p, d, "resume")
    assert d["state"] == "待审核" and len(fake.calls) == 3


def test_t14_recording(cfg, fake):
    with TestClient(create_app(ready(cfg), fake, Goods, Director())) as c:
        from studio_fixture import CHOICE as data

        uid = c.post("/api/drafts", json=data | dict(operation="recording")).json()["id"]
        first = finish(c, uid)
        api = "/api/drafts/" + uid + "/recording"
        body = dict(
            action="text",
            shot_id="S2",
            rev=first["rev"],
            changes=dict(voice="recording", narration="请看顶部按键。"),
        )
        for silent, code in [(True, 422), (False, 422)]:
            r = c.post(
                api,
                data={"body": json.dumps(body)},
                files={"file": ("clip.wav", recording(6.25, silent), "audio/wav")},
            )
            assert r.status_code == code, r.text[:250]
        second = finish(c, uid)
        assert second == first and len(fake.calls) == 3


def test_t15_concurrent(cfg, fake):
    p = build(ready(cfg), fake, cls=Production)
    d = act(p, start(p), "approve", confirmed=True)

    def download():
        try:
            path = export(p, d["id"], 1)
            with ZipFile(path) as z:
                assert "标题二" not in z.read("publish.txt").decode()
        except Problem as e:
            assert e.code == 403

    with ThreadPoolExecutor(2) as pool:
        f = pool.submit(download)
        d2 = act(p, d, "title", changes=dict(title="标题二"))
        f.result()
    assert d2["state"] == "待审核"
    with pytest.raises(Problem):
        export(p, d["id"], 1)


def test_t04_real_client_refresh(cfg):
    from buyin_fixture import PID as real_pid
    from buyin_fixture import SKU as real_sku
    from buyin_fixture import Platform, configured

    from studio.buyin import Buyin

    fixture = Platform()
    hits = []

    def handle(request):
        if request.url.host.endswith("pstatp.com") and not hits:
            hits.append("expired")
            return httpx.Response(403)
        return fixture.handle(request)

    catalog = Buyin(configured(cfg, planning=True, ai=True), httpx.MockTransport(handle))
    selection = dict(source="alliance", product_id=real_pid, sku_id=real_sku, planning=True, video=True)
    p = snapshot(catalog, selection, cfg.data)
    assert hits and p["images"][0]["plan"] and p["images"][0]["video"]
    assert len(p["images"]) == 3 and p["images"][1]["shared"]
    assert "signature" not in json.dumps(p) and not p["official"]


def test_t08_expiry(cfg, fake):
    from studio.h3 import Pending

    download = fake.download

    def once(remote, path):
        if remote == "remote-2":
            raise Pending("原链接过期")
        download(remote, path)

    fake.download = once
    p = build(ready(cfg), fake)
    d = start(p)
    assert d["state"] == "部分失败"
    fake.download = download
    d = act(p, d, "retrieve", "S2")
    assert d["state"] == "待审核" and len(fake.calls) == 3 and fake.downloads[-1] == "remote-2"


def test_t04_switch(cfg, fake):
    p = build(ready(cfg), fake)
    d = start(p)
    second = p.create("other", SELECT | dict(sku_id="100", variant="橘色"), True)
    e = p.drafts.get(second["id"])
    assert (
        e["id"] != d["id"]
        and not e["attempts"]
        and not e["current"]["approved"]
        and e["current"]["product"]["sku_id"] == "100"
    )
    assert not any(s.get("asset") for s in e["current"]["shots"])


@pytest.mark.parametrize("kind", ["poll", "submit", "reject", "missing"])
def test_t09_isolated(cfg, fake, kind):
    p = build(ready(cfg), fake)
    fake.fail = kind
    d = start(p)
    assert d["state"] in ("失败可重试", "结果待确认")
    p.recover()
    assert len(fake.calls) == 3


def test_t08_sent_after_body(cfg):
    from http.server import BaseHTTPRequestHandler, HTTPServer
    from threading import Thread

    from studio.h3 import Elmax, Unknown

    sent = []
    received = []

    class Endpoint(BaseHTTPRequestHandler):
        def do_POST(self):
            received.append(self.rfile.read(int(self.headers["Content-Length"])))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"id":"verified"}')

    image = cfg.data / "frame.jpg"
    image.write_bytes(picture(0))
    with HTTPServer(("127.0.0.1", 0), Endpoint) as server:
        t = Thread(target=server.handle_request, daemon=True)
        t.start()
        client = Elmax(replace(cfg, base="http://127.0.0.1:" + str(server.server_port)))
        assert client.submit(image, "展示", lambda: sent.append(1)) == "verified"
        t.join(3)
    assert image.read_bytes() in received[0]
    with pytest.raises(Unknown):
        client.submit(image, "展示", lambda: sent.append(1))
    assert sent == [1]


def test_t16_preflight_revocation(cfg, fake):
    p = build(ready(cfg), fake)
    d = start(p, True)
    p.active = lambda: False
    d = act(p, d, "confirm")
    assert d["state"] == "待补充" and len(fake.calls) == 0


def test_t08_budget_race(cfg, fake):
    p = build(ready(replace(cfg, invite_only=True, daily_h3=3)), fake)
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda key: start(p, key=key), ["job1", "job2"]))
    assert len(fake.calls) == 3 and {d["state"] for d in results} == {"待补充", "待审核"}


def test_natural_dialogue(cfg):
    from studio.planning import direct_sound, grounded, refine_dialogue, video_prompt

    p = snapshot(Goods(), SELECT, cfg.data)
    p["facts"][0]["text"] = "右边排着四颗彩色按键"
    out = proposal()
    out["shots"][0].update(narration="再看右边，四颗，彩色按键。", subtitle="再看右边，四颗，彩色按键。")
    out["shots"][1].update(narration="顶部按键能防水。")
    checks = []

    def repair(prompt, images):
        assert "顶部按键" in prompt and "四颗" not in prompt and not images
        return {"lines": {"1": "你看，顶部按键在这里。"}}

    refine_dialogue(SimpleNamespace(ask=repair), p, out, lambda: checks.append(True))
    shots = validate(cfg, p, out)["shots"]
    assert checks == [True]
    assert shots[0]["narration"] == shots[0]["subtitle"] == "再看右边，四颗彩色按键。"
    assert shots[1]["narration"] == shots[1]["subtitle"] == "你看，顶部按键在这里。"
    for text in ("右边排着五颗彩色按键", "右边排着四颗彩色按键，最好的", "右边没有彩色按键", "顶部按键能防水"):
        assert not grounded(text, [p["facts"][0]["text"]], p)
    assert not grounded("支持防水", ["不支持防水"], p)
    assert not grounded("不支持防水，但防水", ["不支持防水"], p)
    shot = shots[0] | dict(prompt="保持商品，不添加文字、标志、配乐和人声。")
    direct_sound(shot)
    assert "配乐和人声" not in video_prompt(shot)
    assert "普通话画外人声" in video_prompt(shot)
    assert video_prompt(shot).endswith("“" + shot["narration"] + "”")
