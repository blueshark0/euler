import os
import re
import time

import httpx

from .config import VIDEO, Problem


class Unknown(Problem):
    pass


class Pending(Problem):
    pass


class RemoteFailed(Problem):
    pass


def job_id(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,120}", value) or value.startswith("emk_"):
        raise Problem("S1 · 任务编号格式不正确")
    return value


class Elmax:
    def __init__(self, cfg):
        self.cfg = cfg

    def client(self):
        if not self.cfg.h3_ready:
            raise Problem("S1 · 请配置欧拉 Max 地址和 Key")
        return httpx.Client(base_url=self.cfg.base, headers={"Authorization": f"Bearer {self.cfg.key}"},
                            timeout=httpx.Timeout(90, connect=15), trust_env=False, follow_redirects=False)

    def submit(self, image, prompt, on_send=None):
        try:
            with self.client() as client, image.open("rb") as src:
                sent = False

                def observe(event, info):
                    nonlocal sent
                    if not sent and event.endswith("send_request_body.complete"):
                        sent = True
                        on_send()

                r = client.post("/sol/i2v", data={**VIDEO, "prompt": prompt},
                                extensions={"trace": observe} if on_send else {},
                                files={"images": ("frame.jpg", src, "image/jpeg")})
                if on_send and not sent:
                    on_send()
            rejects = {401: "Key 无效或已失效", 403: "账号无权限", 413: "图片过大",
                       422: "首帧或提示词不符合要求", 429: "队列已满或账号已达并发上限，请稍后再试"}
            if r.status_code in rejects:
                raise RemoteFailed("S1 · " + rejects[r.status_code])
            r.raise_for_status()
            return job_id(r.json()["id"])
        except RemoteFailed:
            raise
        except (httpx.HTTPError, ValueError, TypeError, KeyError, Problem, OSError):
            raise Unknown("S1 · 无法确定提交是否受理，请先核对欧拉 Max 作品库。再次提交可能重复消耗算力") from None

    def wait(self, remote, progress):
        end = time.monotonic() + self.cfg.poll_timeout
        with self.client() as client:
            while True:
                try:
                    r = client.get(f"/sol/jobs/{job_id(remote)}")
                    r.raise_for_status()
                    body = r.json()
                    if body["id"] != remote:
                        raise ValueError
                    status = body["status"]
                    if status == "done":
                        return
                    if status in ("failed", "cancelled", "canceled"):
                        raise RemoteFailed("S1 · 远端已明确失败或取消，可确认重试")
                    if status not in ("running", "pending"):
                        raise ValueError
                    pos = body.get("queue_pos")
                    progress("生成中" if status == "running" else f"前方 {pos} 个任务" if isinstance(pos, int) else "排队中")
                except (httpx.HTTPError, ValueError, TypeError, KeyError):
                    raise Pending("S1 · 查询未完成，请检查网络或鉴权，继续查询原任务") from None
                if time.monotonic() >= end:
                    raise Pending("S1 · 轮询超时，远端结果尚未确定，请继续查询原任务")
                time.sleep(self.cfg.poll_interval)

    def download(self, remote, path):
        try:
            with self.client() as client, client.stream("GET", f"/sol/jobs/{job_id(remote)}/result") as r:
                r.raise_for_status()
                with path.open("wb") as out:
                    for chunk in r.iter_bytes(1024 * 256):
                        if out.tell() + len(chunk) > 512 * 1024 * 1024:
                            raise ValueError
                        out.write(chunk)
                    out.flush()
                    os.fsync(out.fileno())
        except (httpx.HTTPError, OSError, ValueError):
            raise Pending("S1 · 结果取回失败，请检查网络、磁盘或授权后重新获取结果，不会重投") from None
