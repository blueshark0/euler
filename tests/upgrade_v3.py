import os
import shutil
import sqlite3
import sys
import tempfile
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from studio.app import create_app
from studio.config import Settings, checksum
from studio.store import Store

source = Path(sys.argv[1])
uid = "312ea437d0c4"
with tempfile.TemporaryDirectory() as temp:
    backup = Path(temp) / "backup"
    backup.mkdir()
    with sqlite3.connect(f"file:{source}/studio.sqlite3?mode=ro", uri=True) as old:
        with sqlite3.connect(backup / "studio.sqlite3") as new:
            old.backup(new)
    shutil.copytree(source / uid, backup / uid)
    root = Path(temp) / "test"
    shutil.copytree(backup, root)
    cfg = replace(Settings.load(), data=root, key="", invite_only=False, origin="", alliance="mock")

    def state(folder):
        with sqlite3.connect(folder / "studio.sqlite3") as db:
            return db.execute("select * from tasks order by id").fetchall(), {
                p.name: checksum(p) for p in (folder / uid).iterdir()
            }

    before = state(backup)
    for run in range(2):
        with TestClient(create_app(cfg)) as client:
            assert client.get("/").is_success
            task = client.get("/api/tasks/" + uid).json()
            assert task["state"] == "approved"
            for name in before[1]:
                if name.endswith(".mp4"):
                    assert client.get(f"/api/tasks/{uid}/media/{name}").is_success
            assert client.get(f"/api/tasks/{uid}/export?version=2").is_success
        assert state(root) == before
        print("start", run + 1, len(before[0]), "unchanged", before[1][task["result"]["video"]])
    with TestClient(create_app(replace(cfg, invite_only=True, data=root / "pilot"))) as client:
        assert client.get("/").is_success and client.get("/api/session").json()["invited"]
        assert client.get("/api/tasks").status_code == 401
        print("invite root ok, guest 401")
    for field, options in [
        ("font", dict(font="/missing")),
        ("media", {}),
        ("h3", dict(key="")),
    ]:
        with patch.dict(os.environ, {"PATH": ""} if field == "media" else {}):
            missing = replace(cfg, **options)
            print(field, missing.checks()["errors"][field])
            assert Store(root, missing).get(uid)["state"] == "approved"
    root.rename(Path(temp) / "upgraded")
    shutil.copytree(backup, root)
    assert state(root) == before
    print("restored", len(before[1]), "files")
