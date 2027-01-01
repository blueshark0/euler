import hashlib
import json
import os
import re
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from PIL import ImageFont

ROOT = Path(__file__).resolve().parent.parent
SAMPLE = ROOT / "sample"
ELMAX = "https://elmax.eulerouter.com"
DEEPSEEK_URL = "https://api.deepseek.com/chat/completions"
DEEPSEEK_MODEL = "deepseek-flash"
FONT = "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"
SHOTS = ("S1", "S2", "S3")
VIDEO = {"mode": "i2v", "ratio": "9:16", "duration": 5, "seed": 42}
SECRET = re.compile(
    r"(?i)https?://|emk_[\w-]+|sk-[a-z0-9_-]{24,}|bearer\s+\S+|(?:token|signature|access_key|api[_-]?key|x-amz-\w+)\s*[=:]"
)


class Problem(Exception):
    def __init__(self, message, code=422):
        self.message = message
        self.code = code
        super().__init__(message)


def read_env():
    data = {}
    path = ROOT / ".env"
    if path.is_file():
        for line in path.read_text().splitlines():
            name, sep, value = line.partition("=")
            if sep:
                data[name.strip()] = value.strip().strip("'\"")
    return data | os.environ


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def checksum(path):
    with path.open("rb") as src:
        return hashlib.file_digest(src, "sha256").hexdigest()


def command(args, content=None, timeout=180):
    try:
        return subprocess.run(args, input=content, capture_output=True, timeout=timeout, check=True).stdout
    except (OSError, subprocess.SubprocessError):
        raise Problem(f"{Path(args[0]).name} 执行失败，请检查文件格式、磁盘及依赖") from None


@dataclass(frozen=True, repr=False)
class DouyinSettings:
    app_key: str = ""
    secret: str = ""
    token: str = ""
    refresh: str = ""
    expires_at: int = 0
    materials: bool = False
    ai: bool = False
    planning: bool = False
    sku: bool = True
    sku_method: str = "buyin.productSkus.v2"
    image_hosts: tuple[str, ...] = ()
    service_id: str = ""
    unlisted: bool = False

    @classmethod
    def load(cls, env):
        method = env.get("DY_SKU_METHOD", "buyin.productSkus.v2")
        if method not in ("buyin.productSkus.v2", "buyin.productSkus/v2"):
            raise ValueError("DY_SKU_METHOD 请使用接口文档中的方法名")
        hosts = tuple(h.strip().lower() for h in env.get("DY_IMAGE_HOSTS", "").split(",") if h.strip())
        service_id = env.get("DY_SERVICE_ID", "").strip()
        if service_id and not re.fullmatch(r"[0-9]{1,30}", service_id):
            raise ValueError("DY_SERVICE_ID 应为服务市场的数字编号")
        if any(not re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,}", h) for h in hosts):
            raise ValueError("DY_IMAGE_HOSTS 仅接受逗号分隔的图片域名")
        return cls(
            app_key=env.get("DY_APP_KEY", "").strip(),
            secret=env.get("DY_APP_SECRET", "").strip(),
            token=env.get("DY_ACCESS_TOKEN", "").strip(),
            refresh=env.get("DY_REFRESH_TOKEN", "").strip(),
            expires_at=int(env.get("DY_EXPIRES_AT") or 0),
            materials=env.get("DY_MATERIALS_ALLOWED") == "1",
            planning=env.get("DY_PLANNING_ALLOWED") == "1",
            ai=env.get("DY_H3_ALLOWED") == "1",
            sku=env.get("DY_SKU_ENABLED", "1") != "0",
            sku_method=method,
            image_hosts=hosts,
            service_id=service_id,
            unlisted=env.get("DY_UNLISTED") == "1",
        )


@dataclass(frozen=True)
class Settings:
    data: Path
    font: str = FONT
    base: str = ELMAX
    key: str = field(default="", repr=False)
    alliance: str = "mock"
    douyin: DouyinSettings = field(default_factory=DouyinSettings, repr=False)
    poll_interval: float = 5
    poll_timeout: float = 1200
    origin: str = ""
    invite_only: bool = False
    daily_h3: int = 0
    daily_videos: int = 15
    max_tasks: int = 25
    space_mb: int = 2048
    operator: str = ""
    contact: str = ""
    retention: str = ""
    vision_url: str = field(default="", repr=False)
    vision_key: str = field(default="", repr=False)
    vision_model: str = DEEPSEEK_MODEL
    batch_images: int = 0
    batch_bytes: int = 0
    max_seconds: int = 120
    parallel: int = 1
    h3_model: str = "oula-h3"

    def __post_init__(self):
        if any(
            not re.fullmatch(r"[A-Za-z0-9._:/-]{1,128}", value) or SECRET.search(value)
            for value in (self.vision_model, self.h3_model)
        ):
            raise ValueError("请检查图文和视频模型标识")
        if self.max_seconds <= 0 or self.parallel < 1:
            raise ValueError("请检查合成时长和并发限制")
        if self.origin:
            if not re.fullmatch(r"https://[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?(?::[0-9]{1,5})?", self.origin):
                raise ValueError("EULER_PUBLIC_ORIGIN 须为完整的 HTTPS 站点地址，不含路径")
            object.__setattr__(self, "invite_only", True)
        if self.daily_h3 < 0 or min(self.daily_videos, self.max_tasks, self.space_mb) < 1:
            raise ValueError("请检查每日生成次数、作品数量和空间上限")
        for detail in (self.operator, self.contact, self.retention):
            if len(detail) > 250 or SECRET.search(detail) or any(ord(c) < 32 for c in detail):
                raise ValueError("公开说明请填写 250 字内的纯文字，勿含网址或密钥")

    @classmethod
    def load(cls):
        env = read_env()
        access = env.get("EULER_INVITE_ONLY", "0").lower()
        if access not in ("1", "true", "0", "false"):
            raise ValueError("EULER_INVITE_ONLY 仅支持 0 或 1")
        return cls(
            data=(ROOT / env.get("EULER_DATA", "data")).resolve(),
            font=env.get("EULER_FONT", FONT),
            base=env.get("H3_BASE_URL", ELMAX).rstrip("/"),
            key=env.get("H3_API_KEY", ""),
            alliance=env.get("EULER_ALLIANCE", "mock"),
            douyin=DouyinSettings.load(env),
            origin=env.get("EULER_PUBLIC_ORIGIN", "").strip().rstrip("/").lower(),
            invite_only=access in ("1", "true"),
            daily_h3=int(env.get("EULER_DAILY_H3", "0")),
            daily_videos=int(env.get("EULER_DAILY_VIDEOS", "15")),
            max_tasks=int(env.get("EULER_MAX_TASKS", "25")),
            space_mb=int(env.get("EULER_SPACE_MB", "2048")),
            operator=env.get("EULER_OPERATOR", "").strip(),
            contact=env.get("EULER_CONTACT", "").strip(),
            vision_url=env.get("EULER_VISION_ENDPOINT", ""),
            vision_key=env.get("EULER_VISION_KEY", ""),
            vision_model=env.get("EULER_VISION_MODEL", DEEPSEEK_MODEL),
            batch_images=int(env.get("EULER_VISION_IMAGES") or 0),
            batch_bytes=int(env.get("EULER_VISION_BYTES") or 0),
            parallel=max(1, int(env.get("EULER_H3_PARALLEL") or 1)),
            max_seconds=int(env.get("EULER_MAX_SECONDS") or 120),
            h3_model=env.get("EULER_H3_MODEL") or "oula-h3",
            retention=env.get("EULER_RETENTION", "").strip(),
        )

    @property
    def vision_ready(self):
        u = urlsplit(self.vision_url)
        return bool(
            self.vision_key
            and self.vision_model
            and u.scheme == "https"
            and u.hostname
            and not (u.username or u.password or u.query or u.fragment)
            and min(self.batch_images, self.batch_bytes) > 0
        )

    @property
    def h3_ready(self):
        try:
            u = urlsplit(self.base)
            return bool(
                self.key
                and u.hostname
                and not (u.username or u.password or u.query or u.fragment)
                and (
                    u.scheme == "https"
                    or u.scheme == "http"
                    and u.hostname in {"127.0.0.1", "localhost", "::1"}
                )
            )
        except ValueError:
            return False

    def font_at(self, size):
        try:
            index = (
                2
                if Path(self.font).name.startswith("Noto")
                and self.font.endswith(".ttc")
                and "CJK" in self.font
                else 0
            )
            font = ImageFont.truetype(self.font, size, index=index)
            if bytes(font.getmask("商")) == bytes(font.getmask("品")):
                raise ValueError
            return font
        except (OSError, ValueError):
            raise Problem("缺少可用的中文字体，请安装 fonts-noto-cjk 或设置 EULER_FONT") from None

    def checks(self):
        errors = {}
        try:
            self.data.mkdir(parents=True, exist_ok=True, mode=0o700)
            with tempfile.NamedTemporaryFile(dir=self.data):
                pass
        except OSError:
            errors["disk"] = "工作目录不可写，请设置 EULER_DATA"
        try:
            enc = command(["ffmpeg", "-hide_banner", "-encoders"], timeout=10)
            command(["ffprobe", "-version"], timeout=10)
            if not all(re.search(rb"\s" + name + rb"\s", enc) for name in (b"libx264", b"aac")):
                raise Problem("编码器缺失")
        except Problem:
            errors["media"] = "请安装包含 ffprobe、libx264、AAC 的 FFmpeg"
        try:
            self.font_at(48)
        except Problem as e:
            errors["font"] = e.message
        if not self.h3_ready:
            errors["h3"] = "可直接使用照片动效。如需 AI 运镜，请配置 H3_BASE_URL 和 H3_API_KEY"
        if self.alliance == "douyin" and not (self.douyin.app_key and self.douyin.secret):
            errors["alliance"] = "精选联盟应用尚未配置，仍可上传自有商品"
        elif self.alliance not in ("mock", "douyin"):
            errors["alliance"] = "精选联盟暂未启用，可上传自有商品"
        return {
            "errors": errors,
            "voice": "H3 原声",
            "h3": self.h3_ready,
            "mock": self.alliance == "mock",
            "invited": self.invite_only,
            "speakers": False,
        }
