import io
import shutil
import threading
import time
import wave
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from studio.app import create_app
from studio.config import Problem, Settings, command
from studio.h3 import Pending, RemoteFailed, Unknown


class FakeH3:
    def __init__(self, clip):
        self.clip = clip
        self.calls = []
        self.polls = []
        self.downloads = []
        self.fail = ""
        self.hold = threading.Event()
        self.hold.set()

    def submit(self, image, prompt):
        self.calls.append((image.name, prompt))
        if self.fail == "submit":
            raise Unknown("S1 · 受理状态未知")
        return f"remote-{len(self.calls)}"

    def wait(self, remote, progress):
        self.polls.append(remote)
        progress("生成中")
        self.hold.wait(timeout=8)
        if self.fail == "poll":
            raise Pending("S1 · 超时")
        if self.fail == "reject":
            raise RemoteFailed("S1 · 远端失败")

    def download(self, remote, path):
        self.downloads.append(remote)
        if self.fail == "missing":
            raise Pending("S1 · 结果待取回")
        if self.fail == "broken":
            path.write_bytes(b"bad file")
        else:
            shutil.copyfile(self.clip, path)


@pytest.fixture(scope="session")
def clip(tmp_path_factory):
    p = tmp_path_factory.mktemp("source") / "four.mp4"
    command(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=red:s=360x640:r=24:d=4",
             "-f", "lavfi", "-i", "anullsrc=r=48000:cl=mono:d=4", "-c:v", "libx264", "-pix_fmt", "yuv420p",
             "-c:a", "aac", "-shortest", p])
    return p


@pytest.fixture
def cfg(tmp_path):
    base = Settings.load()
    return replace(base, data=tmp_path, key="test-key", base="http://127.0.0.1:1", alliance="mock",
                   origin="", invite_only=False, daily_h3=2, operator="", contact="", retention="")


@pytest.fixture
def fake(clip):
    return FakeH3(clip)


@pytest.fixture
def client(cfg, fake):
    with TestClient(create_app(cfg, fake)) as c:
        yield c


def ok(response):
    assert response.status_code == 200, (response.status_code, response.text[:500])
    return response.json()


def url(task):
    return "/api/tasks/" + task["id"]


def read(client, task):
    return ok(client.get(url(task)))


def save(client, task):
    return ok(client.put(url(task) + "/draft", json={"rev": task["rev"], "draft": task["draft"]}))


def prepared(client, selected=None):
    task = selected or ok(client.post("/api/tasks", json={"source": "sample"}))
    if not task["draft"]["main"]:
        task["draft"]["main"] = "img01"
        task = save(client, task)
    d = task["draft"]
    d.update(licensed=True, ai_licensed=True, verified=["f1"], main="img01")
    task = save(client, task)
    task["draft"].update(ok(client.get(url(task) + "/template")))
    return save(client, task)


def launch(client, task, action="generate", **extra):
    return client.post(url(task) + "/run", json={"action": action, "rev": task["rev"], "confirmed": True, **extra})


def done(client, task, expected="review"):
    deadline = time.monotonic() + 100
    while time.monotonic() < deadline:
        task = read(client, task)
        if task["state"] != "running":
            assert task["state"] == expected, (task["state"], task["stage"], task["message"])
            return task
        time.sleep(.08)
    pytest.fail("task timeout")


def run(client, task, action="generate", expected="review", **extra):
    ok(launch(client, task, action, **extra))
    return done(client, task, expected)


def approve(client, task):
    return ok(client.post(url(task) + "/approve", json={
        "rev": task["rev"], "product": True, "voice": True, "subtitle": True, "labels": True}))


def recording(seconds, silent=False):
    target = io.BytesIO()
    with wave.open(target, "wb") as f:
        f.setparams((1, 2, 48000, 0, "NONE", ""))
        n = int(seconds * 48000)
        if silent:
            f.writeframes(bytes(n * 2))
        else:
            pulse = b"\x00\x20" * 60 + b"\x00\xe0" * 60
            f.writeframes((pulse * (n // 120 + 1))[:2*n])
    return target.getvalue()


def upload(client, task, sid, raw, name="part.wav"):
    return client.post(url(task) + "/recordings/" + sid, params={"rev": task["rev"]},
                       files={"file": (name, raw, "audio/wav")})
