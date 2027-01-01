set -euo pipefail
assets=$(realpath "$1")
stage=$(mktemp -d)
printf 'stage %s\n' "$stage"
(cd "$assets" && sha256sum -c wheels-cp312-linux-x86_64.tar.sha256)
tar -xf "$assets/wheels-cp312-linux-x86_64.tar" -C "$stage"
cp -a web studio sample static deploy run.py requirements.txt .env.example "$stage"
cd "$stage"
python3 -m venv .venv
export PIP_NO_INDEX=1 PIP_FIND_LINKS="$stage/wheels" H3_API_KEY= EULER_DATA="$stage/data"
unset EULER_PUBLIC_ORIGIN
bash deploy/prepare.sh staging.invalid
export EULER_PUBLIC_ORIGIN= EULER_INVITE_ONLY=0
.venv/bin/python -m pip check
.venv/bin/python run.py --check
.venv/bin/python run.py --pilot --check
.venv/bin/python - <<'PY'
from dataclasses import replace
from fastapi.testclient import TestClient
from studio.app import create_app
from studio.config import Settings
cfg=Settings.load()
for settings in (cfg,replace(cfg,data=cfg.data/"pilot",invite_only=True)):
    with TestClient(create_app(settings)) as c:
        assert c.get("/studio.html").is_success and c.get("/").is_success
        assert c.get("/api/drafts").status_code==(401 if settings.invite_only else 200)
        print("startup",settings.invite_only,"ok")
PY
