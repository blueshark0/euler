import fcntl
import hashlib
import hmac
import json
import logging
import os
import re
import tempfile
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx

from .config import Problem

GATEWAY = "https://openapi-fxg.jinritemai.com"
CHINA = timezone(timedelta(hours=8))
PATHS = {
    "token.create": "/token/create",
    "token.refresh": "/token/refresh",
    "buyin.kolMaterialsProductsSearch": "/buyin/kolMaterialsProductsSearch",
    "buyin.kolProductsDetail": "/buyin/kolProductsDetail",
    "buyin.productSkus.v2": "/buyin/productSkus/v2",
    "buyin.productSkus/v2": "/buyin/productSkus/v2",
}


class Expired(Problem):
    pass


class NoSku(Problem):
    pass


def signed_request(key, secret, method, values, stamp):
    body = json.dumps(values, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    body = body.replace("&", r"\u0026").replace("<", r"\u003c").replace(">", r"\u003e")
    body = re.sub(r"\\.", lambda pair: r"\u0008" if pair[0] == r"\b" else pair[0], body)
    params = {"app_key": key, "method": method, "timestamp": stamp, "v": "2"}
    fields = params | {"param_json": body}
    value = secret + "".join(k + fields[k] for k in sorted(fields)) + secret
    params["sign"] = hmac.new(secret.encode(), value.encode(), hashlib.sha256).hexdigest()
    params["sign_method"] = "hmac-sha256"
    return params, body.encode()


def unpack(response, method):
    if response.status_code == 429:
        raise Problem("联盟请求过于频繁，请稍后再试", 429)
    if response.status_code in (401, 403):
        raise Problem("联盟拒绝访问，请核对应用权限与授权账号", 403)
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict):
        raise Problem("联盟返回内容不完整，请稍后再试", 502)
    code = str(payload.get("code"))
    sub = str(payload.get("sub_code", "")).rsplit(":", 1)[-1]
    if code == "10000":
        data = payload.get("data")
        if not isinstance(data, dict):
            raise Problem("联盟响应缺少数据，请稍后重试", 502)
        return data
    if code in ("30002", "30005"):
        raise Expired("精选联盟授权已过期，请重新授权", 403)
    if code in ("2", "30001", "30003", "30004", "30006", "30007") or sub in ("4348", "4173"):
        raise Problem("请核对精选联盟权限包和达人或抖客授权，必要时重新授权", 403)
    if code == "9" or sub in ("4195", "31012"):
        raise Problem(
            "联盟今日商品额度已用完，请明天再试" if sub == "4195" else "联盟请求频繁，请稍后重试", 429
        )
    if code == "11":
        raise Problem("联盟签名未通过，请管理员检查应用配置和服务器时间", 502)
    if method.startswith("token.") or sub in ("31006", "31008", "31009"):
        raise Problem("未能获得联盟授权，请使用有效授权码重新连接", 403)
    if method.startswith("buyin.productSkus") and code == "50002" and sub == "4134":
        raise NoSku("联盟未提供这件商品的款式信息")
    if sub in ("265", "4133"):
        raise Problem("商品编号无效或商品未加入精选联盟", 404)
    if code in ("3", "4", "5", "6", "40004") or sub in ("257", "4099"):
        raise Problem("联盟未接受本次查询条件，请核对商品编号或关键词", 422)
    marker = "/".join(s for s in (code, sub) if s.isdecimal() and len(s) <= 6)
    raise Problem("联盟查询失败，请稍后重试" + (f"（{marker}）" if marker else ""), 502)


def valid_token(value):
    return isinstance(value, str) and 5 <= len(value) <= 4096 and all(32 < ord(c) < 127 for c in value)


class DouyinClient:
    def __init__(self, cfg, transport=None):
        self.options = cfg.douyin
        self.path = cfg.data / ".douyin.json"
        self.invited = cfg.invite_only
        self.transport = transport
        logging.getLogger("httpx").setLevel(logging.WARNING)
        logging.getLogger("httpcore").setLevel(logging.WARNING)

    def post(self, method, values, token=None):
        opt = self.options
        if not opt.app_key or not opt.secret:
            raise Problem("管理员尚未配置精选联盟的应用凭据", 503)
        stamp = datetime.now(CHINA).strftime("%Y-%m-%d %H:%M:%S")
        params, body = signed_request(opt.app_key, opt.secret, method, values, stamp)
        if token:
            params["access_token"] = token
        try:
            with httpx.Client(
                transport=self.transport,
                trust_env=False,
                follow_redirects=False,
                timeout=httpx.Timeout(18, connect=6),
            ) as client:
                response = client.post(
                    GATEWAY + PATHS[method],
                    params=params,
                    content=body,
                    headers={"Content-Type": "application/json"},
                )
            return unpack(response, method)
        except (httpx.HTTPError, ValueError, RecursionError, UnicodeError):
            raise Problem("精选联盟暂时无法连接或响应异常，请稍后再试", 502) from None

    @contextmanager
    def lock(self):
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with self.path.with_suffix(".lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            yield

    def read(self):
        opt = self.options
        if self.path.is_file():
            try:
                saved = json.loads(self.path.read_bytes())
                if not isinstance(saved, dict) or saved.get("app_key") != opt.app_key:
                    raise ValueError
                if not valid_token(saved.get("access_token")) or type(saved.get("expires_at")) is not int:
                    raise ValueError
                return saved
            except (OSError, ValueError, RecursionError):
                raise Problem("联盟授权记录与应用不匹配或已损坏，请重新授权", 403) from None
        if not self.invited and valid_token(opt.token):
            return {"access_token": opt.token, "refresh_token": opt.refresh, "expires_at": opt.expires_at}
        raise Problem("此空间还没有达人或抖客授权，请先连接精选联盟", 403)

    def status(self):
        opt = self.options
        if not opt.app_key or not opt.secret:
            return "unconfigured"
        try:
            data = self.read()
        except Problem:
            return "unauthorized"
        if (
            data["expires_at"]
            and data["expires_at"] <= time.time()
            and not valid_token(data.get("refresh_token"))
        ):
            return "unauthorized"
        return "configured"

    def save(self, data, require_refresh=False):
        access = data.get("access_token")
        refresh = data.get("refresh_token", "")
        if not valid_token(access) or ((refresh or require_refresh) and not valid_token(refresh)):
            raise Problem("联盟返回的授权信息不完整，原记录已保留", 502)
        expires = str(data.get("expires_in", "0"))
        if not expires.isdecimal() or len(expires) > 10 or (require_refresh and int(expires) <= 0):
            raise Problem("联盟未返回有效的授权到期时间，原记录已保留", 502)
        ends = int(expires)
        if 0 < ends < 1_000_000_000:
            ends += int(time.time())
        if ends and ends <= time.time():
            raise Problem("收到的联盟授权已过期，请重新授权", 403)
        record = dict(
            app_key=self.options.app_key, access_token=access, refresh_token=refresh, expires_at=ends
        )
        with tempfile.NamedTemporaryFile(dir=self.path.parent, mode="w", delete=False) as f:
            temp = Path(f.name)
            try:
                json.dump(record, f)
                f.flush()
                os.fsync(f.fileno())
                os.replace(temp, self.path)
            finally:
                temp.unlink(missing_ok=True)
        return access

    def connect(self, code):
        if not valid_token(code):
            raise Problem("请提供有效的一次性授权码")
        with self.lock():
            data = self.post("token.create", {"code": code, "grant_type": "authorization_code"})
            self.save(data, require_refresh=True)

    def install(self, token, refresh="", expires_at=0):
        with self.lock():
            self.save({"access_token": token, "refresh_token": refresh, "expires_in": expires_at})

    def token(self, expired=None):
        data = self.read()
        if expired is None and (not data["expires_at"] or data["expires_at"] > time.time() + 1200):
            return data["access_token"]
        with self.lock():
            data = self.read()
            if expired is not None and expired != data["access_token"]:
                return data["access_token"]
            if expired is None and (not data["expires_at"] or data["expires_at"] > time.time() + 1200):
                return data["access_token"]
            if not valid_token(data.get("refresh_token")):
                if expired is None and data["expires_at"] > time.time():
                    return data["access_token"]
                raise Expired("精选联盟授权已过期，请重新授权", 403)
            result = self.post(
                "token.refresh", {"refresh_token": data["refresh_token"], "grant_type": "refresh_token"}
            )
            return self.save(result, require_refresh=True)

    def call(self, method, values):
        access = self.token()
        try:
            return self.post(method, values, access)
        except Expired:
            return self.post(method, values, self.token(expired=access))
