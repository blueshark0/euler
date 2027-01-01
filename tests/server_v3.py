import argparse
import base64
import secrets
import tempfile
import time
from pathlib import Path

import uvicorn
from studio_fixture import Director, Goods

from studio.app import create_app
from studio.config import Settings, command
from studio.h3 import Pending


class DemoGoods(Goods):
    def search(self, query, mode):
        if mode == "search" and query.lower() in "随行 mini 蓝牙音箱":
            query = "音箱"
        rows = super().search(query, mode)
        rows[0]["preview"] = "data:image/jpeg;base64," + base64.b64encode(self.files["0"]).decode()
        return rows


class ControlledVideo:
    def __init__(self, fail, timeline):
        self.timeline = timeline
        self.pending = fail
        self.submitted = {}

    def submit(self, image, prompt):
        remote = secrets.token_hex(8)
        self.submitted[remote] = (image, prompt)
        return remote

    def wait(self, remote, progress):
        if self.timeline and "镜头3" not in self.submitted[remote][1]:
            time.sleep(1.1)
        else:
            time.sleep(0.15)

    def download(self, remote, path):
        image, prompt = self.submitted[remote]
        if self.pending and "镜头2" in prompt:
            self.pending = False
            raise Pending("受控第二镜下载中断，请重新获取结果")
        frames = (144 if "镜头1" in prompt else 96) if self.timeline else 120
        zoom = 1.25 if "近景" in prompt else 1.02
        command(
            [
                "ffmpeg",
                "-v",
                "error",
                "-i",
                image,
                "-vf",
                f"scale=960:-2,pad=960:1708:(ow-iw)/2:(oh-ih)/2:color=0xf9ebdc,zoompan=z='{zoom}+on*0.001':x='(iw-iw/zoom)/2':y='(ih-ih/zoom)/2':d={frames}:s=540x960:fps=24",
                "-an",
                "-c:v",
                "libx264",
                "-threads",
                "2",
                "-pix_fmt",
                "yuv420p",
                path,
            ]
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=18108)
    parser.add_argument("--fail", action="store_true")
    parser.add_argument("--shots", type=int, default=3)
    parser.add_argument("--timeline", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as temp:
        cfg = Settings(
            parallel=3 if args.timeline else 1,
            data=Path(temp),
            batch_images=2,
            batch_bytes=2000000,
        )
        planner = Director(args.shots)
        if args.timeline:
            planner.output["shots"][-1]["target_ms"] = 4000
        app = create_app(cfg, ControlledVideo(args.fail, args.timeline), DemoGoods, planner)
        app.state.demo_keyword = "音箱"
        uvicorn.run(app, host="127.0.0.1", port=args.port, access_log=False)
