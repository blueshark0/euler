import httpx
import pytest

from studio.h3 import Elmax, RemoteFailed, Unknown


def test_sol_upload_and_recovery_protocol(cfg, monkeypatch):
    seen=[]
    def handle(req):
        assert req.headers["authorization"]=="Bearer test-key"
        seen.append((req.method,req.url.path))
        if req.method=="POST":
            data=req.read()
            for field in ("images","mode","duration","ratio","prompt","seed"):
                assert ('name="'+field+'"').encode() in data
            assert b"frame.jpg" in data and b"9:16" in data and b"i2v" in data
            assert b"fictitious-image" in data and b"test-key" not in data
            return httpx.Response(200,json={"id":"local-id","prompt_id":"internal-id","status":"pending"})
        if req.url.path.endswith("/result"):
            return httpx.Response(200,content=b"received")
        return httpx.Response(200,json={"id":"local-id","status":"done"})
    real=httpx.Client
    monkeypatch.setattr(httpx,"Client",lambda **kwargs:real(transport=httpx.MockTransport(handle),**kwargs))
    image=cfg.data/"input.jpg"
    image.write_bytes(b"fictitious-image")
    client=Elmax(cfg)
    remote=client.submit(image,"保持静止")
    assert remote=="local-id"
    client.wait(remote,lambda text: None)
    target=cfg.data/"raw.mp4"
    client.download(remote,target)
    assert target.read_bytes()==b"received"
    assert seen==[("POST","/sol/i2v"),("GET","/sol/jobs/local-id"),("GET","/sol/jobs/local-id/result")]


@pytest.mark.parametrize("status,exc",[(401,RemoteFailed),(429,RemoteFailed),(503,Unknown),(504,Unknown),(200,Unknown)])
def test_sol_no_implicit_retry_and_redaction(cfg,monkeypatch,status,exc):
    calls=[]
    def handle(req):
        calls.append(req)
        return httpx.Response(status,json={"error":"secret response https://example.invalid?token=private"})
    real=httpx.Client
    monkeypatch.setattr(httpx,"Client",lambda **kwargs:real(transport=httpx.MockTransport(handle),**kwargs))
    image=cfg.data/"input.jpg"
    image.write_bytes(b"fictitious-image")
    with pytest.raises(exc) as error:
        Elmax(cfg).submit(image,"保持静止")
    assert len(calls)==1 and "private" not in str(error.value) and "test-key" not in str(error.value)


def test_official_parallel_limit(cfg, fake, monkeypatch):
    from dataclasses import replace
    from threading import Lock
    from time import sleep

    from test_v3 import build, ready, start
    from studio.config import ELMAX

    client = Elmax(replace(ready(cfg, parallel=6), base=ELMAX))
    active = peak = 0
    lock = Lock()

    def submit(image, prompt, on_send):
        nonlocal active, peak
        on_send()
        with lock:
            active += 1
            peak = max(peak, active)
        sleep(0.2)
        with lock:
            active -= 1
        return fake.clip

    monkeypatch.setattr(client, "submit", submit)
    task = start(build(client.cfg, client))
    assert task["state"] == "待审核"
    assert task["submissions"] == 3 and peak == 2
