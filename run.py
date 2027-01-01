import argparse
import json
import os
import sqlite3
from dataclasses import replace
from datetime import datetime
from getpass import getpass
from statistics import median

import uvicorn

from studio.access import Access
from studio.config import Problem, Settings
from studio.douyin import DouyinClient
from studio.h3 import job_id
from studio.store import Store


def report(cfg, with_feedback, summary=False):
    guests = Access(cfg.data) if cfg.invite_only else None
    visitors = guests.guests() if cfg.invite_only else [("local", True, False)]
    times = []
    totals = {
        "spaces": len(visitors),
        "entered": 0,
        "imported": 0,
        "started": 0,
        "rendered": 0,
        "approved": 0,
        "downloaded": 0,
        "repeat": 0,
        "alliance_imported": 0,
        "alliance_downloaded": 0,
        "feedback": 0,
    }
    for uid, seen, revoked in visitors:
        record = {"space": uid, "entered": bool(seen), "revoked": bool(revoked)}
        totals["entered"] += int(bool(seen))
        folder = guests.root / uid if cfg.invite_only else cfg.data
        if (folder / "studio.sqlite3").is_file():
            db = sqlite3.connect(f"file:{folder / 'studio.sqlite3'}?mode=ro", uri=True)
            try:
                if db.execute("SELECT 1 FROM sqlite_master WHERE name='events'").fetchone():
                    stats = dict(db.execute("SELECT kind, COUNT(DISTINCT uid) FROM events GROUP BY kind"))
                    record["works"] = {
                        k: stats.get(k, 0)
                        for k in (
                            "manual",
                            "alliance",
                            "example",
                            "review",
                            "failed",
                            "approved",
                            "export",
                            "manual_export",
                            "alliance_export",
                        )
                    }
                    record["h3_requests"] = db.execute(
                        "SELECT count(*) FROM events WHERE kind='h3'"
                    ).fetchone()[0]
                    own = dict(
                        db.execute("""SELECT kind, COUNT(DISTINCT uid) FROM events
                              WHERE uid IN (SELECT uid FROM events WHERE kind='manual') GROUP BY kind""")
                    )
                    record["own_flow"] = {
                        k: own.get(k, 0) for k in ("manual", "video", "review", "approved", "manual_export")
                    }
                    for total, kind in (
                        ("imported", "manual"),
                        ("started", "video"),
                        ("rendered", "review"),
                        ("approved", "approved"),
                        ("downloaded", "manual_export"),
                    ):
                        totals[total] += int(bool(own.get(kind)))
                    totals["repeat"] += int(own.get("manual_export", 0) >= 2)
                    totals["alliance_imported"] += int(bool(stats.get("alliance")))
                    totals["alliance_downloaded"] += int(bool(stats.get("alliance_export")))
                    if own.get("manual_export"):
                        elapsed = db.execute("""SELECT MIN(CASE WHEN kind='manual_export' THEN stamp END)
                            - MIN(CASE WHEN kind='manual' THEN stamp END) FROM events""").fetchone()[0]
                        if elapsed is not None and elapsed >= 0:
                            times.append(elapsed)
                            record["first_download_seconds"] = elapsed
                    totals["feedback"] += int(bool(db.execute("SELECT 1 FROM feedback LIMIT 1").fetchone()))
                    if with_feedback:
                        record["feedback"] = [
                            {"time": datetime.fromtimestamp(t).isoformat(), "choice": s, "text": b}
                            for t, s, b in db.execute("SELECT * FROM feedback ORDER BY stamp DESC")
                        ]
            finally:
                db.close()
        if not summary:
            print(json.dumps(record, ensure_ascii=False))
    totals["median_seconds"] = median(times) if times else None
    if not summary:
        print(json.dumps(totals))
        return
    print("欧拉片场 · 试用概况　每个空间计一次，示例商品不计入制作和下载")
    for field, title in (
        ("spaces", "全部空间"),
        ("entered", "进入工作台"),
        ("imported", "上传自有商品"),
        ("started", "自有商品 · 启动制作"),
        ("rendered", "自有商品 · 生成成片"),
        ("approved", "自有商品 · 完成核对"),
        ("downloaded", "自有商品 · 请求下载视频或整包"),
        ("repeat", "自有商品 · 下载过至少两条不同作品"),
        ("alliance_imported", "精选联盟 · 已导入商品"),
        ("alliance_downloaded", "精选联盟 · 请求下载正式视频或整包"),
        ("feedback", "提交反馈"),
    ):
        print(f"{title}　{totals[field]}")
    if totals["imported"]:
        print(f"从上传到下载的比例　{totals['downloaded'] / totals['imported']:.1%}")
    if times:
        print(f"首次上传到首次下载的中位耗时　{median(times) / 60:.1f} 分钟，含编辑和等待")


def resolve(cfg, uid, task_id, remote):
    guests = Access(cfg.data)
    if uid not in (row[0] for row in guests.guests()):
        raise Problem("请核对邀请码编号")
    store = Store(guests.root / uid, cfg)
    with store.edit(task_id, store.get(task_id)["rev"], allow_pending=True) as task:
        if task["state"] != "unknown":
            raise Problem("只能核对受理状态未知的作品")
        run = task["runs"][-1]
        if remote == "not-accepted":
            task.update(state="failed", message="已确认上次未受理，可以重新生成")
            run.update(status="failed", phase="rejected", checked=True)
        else:
            task.update(state="waiting", message="已核对原任务，请点继续取回")
            run.update(status="waiting", phase="poll", remote=job_id(remote))
    print("已更新受理状态，请刷新作品后继续。")


def grant(cfg, uid, use_code):
    if cfg.alliance != "douyin" or not (cfg.douyin.app_key and cfg.douyin.secret):
        raise Problem("请先配置抖店应用和 EULER_ALLIANCE=douyin")
    if cfg.invite_only:
        guests = Access(cfg.data)
        if not any(uid == space and not revoked for space, _, revoked in guests.guests()):
            raise Problem("请核对有效的邀请码编号")
        cfg = replace(cfg, data=guests.root / uid)
    elif uid != "local":
        raise Problem("个人模式的空间名称为 local")
    client = DouyinClient(cfg)
    if use_code:
        client.connect(getpass("请输入百应返回的临时授权码，输入时不显示　").strip())
    else:
        token = getpass("请输入 access_token，输入时不显示　").strip()
        refresh = getpass("请输入 refresh_token，没有可留空　").strip()
        client.install(token, refresh)
    print("已保存到此空间。请在工作台刷新后核对授权和商品。")


def query_alliance(cfg, args):
    from studio.buyin import Buyin
    from studio.products import matches

    if cfg.invite_only:
        raise Problem("邀请空间请在工作台登录后查询商品")
    if cfg.alliance != "douyin" or not cfg.douyin.app_key or not cfg.douyin.secret:
        raise Problem("请配置 EULER_ALLIANCE=douyin、DY_APP_KEY 和 DY_APP_SECRET，再连接百应授权")
    catalog = Buyin(cfg)
    if args.douyin_product is not None:
        data = matches(catalog, args.douyin_product, "id")[0]
    else:
        data = catalog.search_page(args.douyin_search, args.page, args.page_size, args.sort)
    print(json.dumps(data, ensure_ascii=False, indent=2))


def main():
    parser = argparse.ArgumentParser(description="欧拉片场 · 商品短视频工作台")
    parser.add_argument("--port", type=int)
    parser.add_argument("--page", type=int, default=1)
    parser.add_argument("--page-size", type=int, default=10)
    parser.add_argument("--sort", default="default", help="default / sales / price_asc / price_desc / commission / rate")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--pilot", action="store_true", help="使用独立的邀请试用目录和本机端口 8109")
    mode.add_argument("--public", action="store_true", help="要求配置 HTTPS 外部站点，供反向代理使用")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--check", action="store_true")
    group.add_argument("--invite", type=int, metavar="COUNT")
    group.add_argument("--revoke", metavar="SPACE")
    group.add_argument("--report", action="store_true")
    group.add_argument("--summary", action="store_true", help="用中文查看试用与自有视频下载概况")
    group.add_argument("--feedback", action="store_true")
    group.add_argument("--douyin-code", metavar="SPACE", help="通过百应授权码连接此空间")
    group.add_argument("--douyin-token", metavar="SPACE", help="私密录入已签发的联盟令牌")
    group.add_argument("--douyin-search", metavar="关键词", help="个人空间查询精选联盟商品，输出 JSON")
    group.add_argument("--douyin-product", metavar="商品ID", help="个人空间读取商品详情和款式，输出 JSON")
    group.add_argument("--resolve", nargs=3, metavar=("SPACE", "TASK", "REMOTE_ID"))
    args = parser.parse_args()
    os.umask(0o077)
    cfg = Settings.load()
    if args.public and not cfg.origin:
        parser.error("请在 .env 中设置 EULER_PUBLIC_ORIGIN=https://你的域名")
    if args.pilot:
        cfg = replace(cfg, origin="", invite_only=True, data=cfg.data / "pilot")
    port = args.port or (8109 if args.pilot else 8108)
    if args.douyin_search is not None or args.douyin_product is not None:
        return query_alliance(cfg, args)
    if args.douyin_code or args.douyin_token:
        return grant(cfg, args.douyin_code or args.douyin_token, bool(args.douyin_code))
    if args.invite is not None or args.revoke or args.resolve:
        if not cfg.invite_only:
            parser.error("请先设置 EULER_INVITE_ONLY=1 或 EULER_PUBLIC_ORIGIN，确保进入邀请模式")
        access = Access(cfg.data)
        if args.invite is not None:
            if not 1 <= args.invite <= 100:
                parser.error("每次可生成 1 至 100 个邀请码")
            print("每人一行。前面是编号，后面是只显示本次的私人邀请码，切勿公开。")
            for _ in range(args.invite):
                print(*access.issue())
        elif args.revoke:
            access.revoke(args.revoke)
            print("已停用该邀请码及所有关联会话，原作品保留。")
        else:
            resolve(cfg, *args.resolve)
        return
    if args.report or args.feedback or args.summary:
        return report(cfg, args.feedback, args.summary)
    health = cfg.checks()
    print("工作目录", cfg.data)
    print("访问方式", "邀请试用" if cfg.invite_only else "本机个人", cfg.origin)
    if cfg.invite_only:
        print("每个空间每天", cfg.daily_videos, "次视频制作，", cfg.daily_h3, "次 AI 运镜")
        if cfg.origin and not all((cfg.operator, cfg.contact, cfg.retention)):
            print("上线提醒 · 请补充公开的运营主体、联系渠道与数据保留说明")
    for key, title in [
        ("disk", "磁盘"),
        ("media", "FFmpeg / ffprobe"),
        ("font", "中文字体"),
        ("voice", health["voice"]),
        ("h3", "欧拉 Max 配置"),
    ]:
        print(title, "·", health["errors"].get(key, "就绪"))
    print("多图策划 ·",cfg.vision_model if cfg.vision_ready else "请核实并设置 EULER_VISION_ENDPOINT、KEY、IMAGES、BYTES")
    if cfg.alliance == "douyin":
        status = (
            "请按邀请码空间分别授权"
            if cfg.invite_only
            else {
                "configured": "凭据已配置，待实际取数确认",
                "unauthorized": "待连接达人或抖客授权",
                "unconfigured": "缺少应用凭据",
            }[DouyinClient(cfg).status()]
        )
        print("精选联盟 ·", health["errors"].get("alliance", status))
        print("素材处理 ·", "已配置许可" if cfg.douyin.materials else "只查询，不导入图片")
        if cfg.origin and (cfg.douyin.service_id or cfg.douyin.unlisted):
            print("应用使用地址", cfg.origin + "/auth/douyin/callback")
    else:
        print("精选联盟 ·", "演示商品可用，尚未连接真实数据" if health["mock"] else "未启用")
    if args.check:
        return
    from studio.app import create_app

    uvicorn.run(
        create_app(cfg),
        host="127.0.0.1",
        port=port,
        ws="none",
        access_log=False,
        proxy_headers=bool(cfg.origin),
        forwarded_allow_ips="127.0.0.1",
        limit_concurrency=48,
    )


if __name__ == "__main__":
    try:
        main()
    except Problem as exc:
        raise SystemExit(exc.message) from None
