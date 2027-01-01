from copy import deepcopy
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from conftest import done, launch, ok, prepared, read, recording, run, save, upload, url
from studio import media
from studio.app import create_app
from studio.config import Problem
from studio.store import Stale, Store


def test_ac08_unknown_never_resubmits(cfg,fake):
    fake.fail="submit"
    with TestClient(create_app(cfg,fake)) as c:
        t=run(c,prepared(c),expected="unknown")
        assert t["submissions"]==1 and t["runs"][0]["remote"] is None
        assert launch(c,t,"generate").status_code==409
        assert launch(c,t,"resume").status_code==409
        assert launch(c,t,"retry").status_code==409
        assert c.put(url(t)+"/draft",json={"rev":t["rev"],"draft":t["draft"]}).status_code==409
    fake.fail=""
    with TestClient(create_app(cfg,fake)) as c:
        assert read(c,t)["state"]=="unknown"
        assert launch(c,t,"attach",remote="../other").status_code==422
        t=run(c,t,"attach",remote="checked-id")
        assert fake.polls==["checked-id"] and fake.downloads==["checked-id"]
        assert len(fake.calls)==t["submissions"]==1


def test_ac08_explicit_retry_and_remote_reject(client,fake):
    fake.fail="submit"
    t=run(client,prepared(client),expected="unknown")
    fake.fail="reject"
    t=run(client,t,"retry_checked",expected="failed")
    assert t["runs"][0]["checked"] and len(fake.calls)==2
    fake.fail=""
    t=run(client,t,"retry")
    assert len(fake.calls)==3 and t["runs"][-1]["attempt"]==3


def test_ac08_render_failure_reuses_clip(client,fake,monkeypatch):
    def fail(*args):
        raise Problem("S2 · 模拟合成故障")
    t=prepared(client)
    with monkeypatch.context() as ctx:
        ctx.setattr(media,"render",fail)
        t=run(client,t,expected="failed")
        assert t["stage"]=="合成" and "S2" in t["message"]
    asset=t["runs"][0]["asset"]
    t=run(client,t,"retry")
    assert t["result"]["timeline"][0]["clip"]==asset["file"]
    assert len(fake.calls)==len(fake.downloads)==1 and t["runs"][-1]["submitted"]==0
    t=run(client,t,"compose")
    assert t["version"]==2 and len(fake.calls)==1


def test_ac11_pending_download_corruption_and_late_write(cfg, fake):
    fake.fail="poll"
    with TestClient(create_app(cfg,fake)) as c:
        t=run(c,prepared(c),expected="waiting")
        stale=deepcopy(t)
        assert fake.polls==["remote-1"] and not fake.downloads
        assert launch(c,t,"retry").status_code==409
        assert launch(c,t,"generate").status_code==409
        other=ok(c.post("/api/tasks",json={"source":"sample"}))
        assert not other["submissions"]
    with TestClient(create_app(cfg,fake)) as c:
        for fault in ("missing","broken"):
            fake.fail=fault
            t=run(c,t,"resume",expected="waiting")
            assert t["stage"]=="取回文件" and t["runs"][-1]["phase"]=="download"
            assert not list((cfg.data/t["id"]).glob("clip-*"))
        fake.fail=""
        t=run(c,t,"resume")
        assert len(fake.calls)==1 and t["submissions"]==1
        assert fake.downloads==["remote-1"]*3 and fake.polls==["remote-1"]*2
        assert t["result"]["timeline"][0]["remote"]=="remote-1"
        assert read(c,other)==other
        t["draft"]["title"]="晚到任务不能覆盖这个标题"
        t=save(c,t)
        stale.update(state="review",rev=t["rev"])
        with pytest.raises(Stale):
            Store(cfg.data).checkpoint(stale)
        assert read(c,t)["draft"]["title"]==t["draft"]["title"]


def test_ac11_restart_in_flight(cfg,fake):
    fake.fail="poll"
    with TestClient(create_app(cfg,fake)) as c:
        t=run(c,prepared(c),expected="waiting")
    db=Store(cfg.data)
    with db.transaction() as con:
        t=db.fetch(con,t["id"])
        t["state"]="running"
        db.save(con,t)
    fake.fail=""
    with TestClient(create_app(cfg,fake)) as c:
        t=done(c,t)
        assert t["submissions"]==1 and len(fake.calls)==1 and fake.polls==["remote-1"]*2
        assert len(fake.downloads)==1
    with db.transaction() as con:
        t=db.fetch(con,t["id"])
        t.update(state="running",result=None)
        db.save(con,t)
    with TestClient(create_app(cfg,fake)) as c:
        t=done(c,t)
        assert len(fake.calls)==len(fake.downloads)==1


def test_ac08_restart_during_post(cfg,fake):
    fake.fail="submit"
    with TestClient(create_app(cfg,fake)) as c:
        t=run(c,prepared(c),expected="unknown")
    db=Store(cfg.data)
    with db.transaction() as con:
        t=db.fetch(con,t["id"])
        t["state"]="running"
        db.save(con,t)
    with TestClient(create_app(cfg,fake)) as c:
        assert read(c,t)["state"]=="unknown" and len(fake.calls)==1
        assert not fake.polls and not fake.downloads


def test_ac13_dependencies_and_duration(cfg,fake):
    bad=replace(cfg,font="/no/font.ttc")
    with TestClient(create_app(bad,fake)) as c:
        health=ok(c.get("/api/health"))
        assert "font" in health["errors"] and "voice" not in health["errors"]
        t=prepared(c)
        response=launch(c,t)
        assert "EULER_FONT" in response.text and "espeak-ng" not in response.text
    with TestClient(create_app(replace(cfg),fake)) as c:
        t["draft"]["voice"]="recording"
        t["draft"]["shots"][1]["target_ms"]=11000
        t=save(c,t)
        for sid in ("S1","S2","S3"):
            t=ok(upload(c,t,sid,recording(2)))
        t=run(c,t,expected="length")
        assert "21.00" in t["message"] and not fake.calls
        t["draft"]["shots"][1]["target_ms"]=12000
        t=run(c,save(c,t),expected="length")
        assert "22.00" in t["message"] and not fake.calls
        t=run(c,t,"resume")
        assert t["result"]["check"]["frames"]==528 and len(fake.calls)==1
        assert [i["audio"]["source"] for i in t["result"]["timeline"]]==["H3 原声","人工录音","人工录音"]


def test_ac13_missing_h3_fallback(cfg, fake):
    with TestClient(create_app(replace(cfg,key=""),fake)) as c:
        t=prepared(c)
        assert "H3_API_KEY" in launch(c,t).text
        t["draft"]["shots"][0]["mode"]="image"
        t=run(c,save(c,t))
        assert not t["result"]["real_h3"] and not fake.calls

def test_ac11_damaged_cached_clip_only_redownloads(client,cfg,fake):
    t=run(client,prepared(client))
    first=t["result"]["timeline"][0]
    original=cfg.data/t["id"]/first["clip"]
    original.write_bytes(b"broken after success")
    t["draft"]["title"]="先确认收纳盒大小"
    t=run(client,save(client,t))
    assert t["runs"][-1]["submitted"]==0
    assert len(fake.calls)==1 and fake.downloads==["remote-1","remote-1"]
    assert original.read_bytes()==fake.clip.read_bytes()
    assert t["result"]["timeline"][0]["clip"]==first["clip"]
    assert t["runs"][-1]["reuse_video"]
    original.unlink()
    t=run(client,t,"compose")
    assert len(fake.calls)==1 and len(fake.downloads)==3
    assert original.read_bytes()==fake.clip.read_bytes()
