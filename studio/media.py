import json
import math
import os
import re
import tempfile
import zipfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageOps

from . import design
from .audio import FPS, FRAME, RATE, soundtrack
from .config import Problem, checksum, command

SIZE = (1080, 1920)
INK = "#142F2E"
GREEN = "#006352"
PAPER = "#F6F4ED"
AMBER = "#FFD384"
FF = ["ffmpeg", "-hide_banner", "-v", "error", "-nostdin", "-y", "-xerror"]


def probe(path, decode=True):
    try:
        data = json.loads(
            command(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    "-protocol_whitelist",
                    "file",
                    "-show_entries",
                    "stream=codec_type,codec_name,width,height,pix_fmt,avg_frame_rate,nb_frames,start_time,duration,sample_rate:format=duration,format_name",
                    "-of",
                    "json",
                    path,
                ]
            )
        )
        if "mp4" not in data["format"]["format_name"]:
            raise ValueError
        video = next(s for s in data["streams"] if s["codec_type"] == "video")
        duration = float(video.get("duration", data["format"]["duration"]))
        if min(video["width"], video["height"]) < 16 or not 0 < duration <= 400:
            raise ValueError
        if decode:
            command(
                FF
                + [
                    "-protocol_whitelist",
                    "file",
                    "-i",
                    path,
                    "-map",
                    "0:v:0",
                    "-map",
                    "0:a?",
                    "-f",
                    "null",
                    "-",
                ],
                timeout=300,
            )
        return data["streams"], video, duration
    except (ValueError, KeyError, StopIteration, Problem, TypeError):
        raise Problem("视频损坏、未下载完整或无法解码") from None


def verify(path, frames):
    streams, video, duration = probe(path)
    try:
        audio = next(s for s in streams if s["codec_type"] == "audio")
        expected = frames / FPS
        a0, v0 = float(audio["start_time"]), float(video["start_time"])
        a1, v1 = a0 + float(audio["duration"]), v0 + duration
        valid = (
            len(streams) == 2
            and (video["width"], video["height"]) == SIZE
            and video["codec_name"] == "h264"
            and video["pix_fmt"] == "yuv420p"
            and video["avg_frame_rate"] == "24/1"
            and int(video["nb_frames"]) == frames
            and audio["codec_name"] == "aac"
            and audio["sample_rate"] == str(RATE)
            and max(abs(a0), abs(v0), abs(a0 - v0), abs(a1 - v1), abs(v1 - expected), abs(a1 - expected))
            <= 0.1
        )
        if not valid:
            raise ValueError
        return {
            "frames": frames,
            "seconds": expected,
            "start_diff": round(abs(a0 - v0), 6),
            "end_diff": round(abs(a1 - v1), 6),
            "sha256": checksum(path),
        }
    except (KeyError, ValueError, StopIteration):
        raise Problem("成片的轨道、编码、画幅、帧数或音画时间不符合要求") from None


def fit_lines(cfg, text, width, limit, start, minimum=34):
    for size in range(start, minimum - 1, -2):
        font = cfg.font_at(size)
        if font.getlength(text) <= width:
            return font, [text]
        if size > start * 0.76 and font.getlength(text) < width * 1.3:
            continue
        for match in re.finditer(r"[，。？！：]|为(?=[0-9])", text):
            parts = [text[: match.end()], text[match.end() :]]
            if min(map(len, parts)) >= 3 and all(font.getlength(line) <= width for line in parts):
                return font, parts
        lines = [""]
        for c in text:
            if font.getlength(lines[-1] + c) > width:
                lines.append("")
            lines[-1] += c
        if len(lines) <= limit and (len(lines[-1]) >= 3 or size <= minimum + 1):
            return font, lines
    raise Problem("标题或画面标注过长，请改短后重试")


def draw_text(draw, xy, text, font, color=INK, anchor="lm"):
    draw.text(xy, text, font=font, fill=color, anchor=anchor)


def tag(cfg, draw, x, y, text, color, foreground):
    font = cfg.font_at(34)
    w = int(font.getlength(text)) + 56
    draw.rounded_rectangle((x, y, x + w, y + 65), radius=32, fill=color)
    draw_text(draw, (x + w // 2, y + 31), text, font, foreground, "mm")
    return x + w


def artwork(cfg, product, draft, index=None):
    layer = Image.new("RGBA", SIZE)
    d = ImageDraw.Draw(layer)
    cover = index is None
    if design.test_product(product, draft):
        tag(cfg, d, 74, 112, "仅供测试", AMBER, INK)
    if not cover:
        for k in range(3):
            x = 762 + k * 80
            d.rounded_rectangle((x, 140, x + 65, 151), 6, GREEN if k <= index else "#FFFFFFB0")
        shot = draft["shots"][index]
        lead = ("选购提示", "商品信息", "下单前确认")[index]
        text = shot["overlay"] or draft["short_name"]
        font, lines = fit_lines(cfg, text, 926, 2, 88, 30)
        d.rounded_rectangle((70, 243, 80, 282), 5, GREEN)
        draw_text(d, (103, 260), f"0{index + 1}    {lead}", cfg.font_at(38), GREEN)
        for i, line in enumerate(lines):
            draw_text(d, (68, 357 + i * (font.size + 15)), line, font)
    else:
        draw_text(d, (1000, 142), "选购笔记", cfg.font_at(38), GREEN, "rm")
        font, lines = fit_lines(cfg, draft["title"], 932, 3, 99, 48)
        for i, line in enumerate(lines):
            draw_text(d, (70, 286 + i * (font.size + 20)), line, font)
        d.rounded_rectangle((73, 1406, 198, 1420), 6, GREEN)
        font, lines = fit_lines(cfg, draft["variant"], 910, 2, 58)
        for i, line in enumerate(lines):
            draw_text(d, (70, 1510 + i * (font.size + 15)), line, font)
    return layer


def backdrop(path, studio, detail=False):
    with Image.open(path) as image:
        image = ImageOps.exif_transpose(image).convert("RGB")
        canvas = Image.new("RGB", SIZE, PAPER)
        if studio:
            if detail:
                image = image.crop((50, 88, image.width - 50, image.height - 88))
            image = image.resize(SIZE, Image.Resampling.LANCZOS)
        else:
            image = ImageOps.contain(image, (1080, 830), Image.Resampling.LANCZOS)
        canvas.paste(image, ((1080 - image.width) // 2, (1920 - image.height) // 2))
        return canvas


def cover(cfg, folder, product, draft, path):
    canvas = design.still(cfg, folder, product, draft)
    canvas.save(path, format="JPEG", quality=94, subsampling=0)


def caption(cfg, text, path=None, theme="classic"):
    font = cfg.font_at(57)
    lines = text.splitlines()
    w = min(988, int(max(font.getlength(s) for s in lines)) + 96)
    h = 52 + 79 * len(lines)
    layer = Image.new("RGBA", (1080, 230))
    draw = ImageDraw.Draw(layer)
    bg, fg = {
        "classic": ("#102828EF", "white"),
        "warm": ("#281D1AF5", "#FFF9F0"),
        "fresh": ("#113F30F5", "#FFFFFF"),
        "ink": ("#FFDA77", "#151929"),
    }[theme]
    draw.rounded_rectangle((540 - w // 2, 115 - h // 2, 540 + w // 2, 115 + h // 2), radius=32, fill=bg)
    for k, line in enumerate(lines):
        draw_text(draw, (540, 112 + round((k - (len(lines) - 1) / 2) * 79)), line, font, fg, "mm")
    if path:
        layer.save(path)
    return layer


def segment(cfg, folder, tmp, product, draft, index, item):
    if item["mode"] == "scene":
        return scene_segment(cfg, folder, tmp, index, item)
    image = next(i for i in product["images"] if i["id"] == item["image_id"])
    theme = draft.get("theme", "classic")
    modern = theme != "classic"
    base = (
        design.photo(cfg, folder, product, draft, index)
        if modern
        else backdrop(folder / image["file"], product["studio"], index == 1)
    )
    base.save(tmp / "base.png")
    labels = design.banner(cfg, product, draft, index) if modern else artwork(cfg, product, draft, index)
    if not modern and product["studio"] and item["mode"] == "h3":
        mask = Image.new("L", (1, SIZE[1]))
        mask.putdata(
            [round(255 * max(0, min(1, max((586 - y) / 27, (y - 1449) / 9)))) for y in range(SIZE[1])]
        )
        plate = base.convert("RGBA")
        plate.putalpha(mask.resize(SIZE))
        labels = Image.alpha_composite(plate, labels)
    labels.save(tmp / "labels.png")
    args = FF + ["-filter_complex_threads", "2"]
    if modern and item["mode"] != "h3" and draft["shots"][0]["mode"] != "image":
        frames = item["frames"]
        ramp = f"(1-cos(PI*on/{max(1, frames - 1)}))/2"
        scale = ("1+0.053*" + ramp, "1.054-0.054*" + ramp, "1+0.037*" + ramp)[index]
        args.extend(["-i", tmp / "base.png"])
        filters = [
            f"[0:v]scale=2700:4800:flags=bicubic,format=yuv444p,zoompan=z='{scale}':"
            f"x='(iw-iw/zoom)/2':y='(ih-ih/zoom)/2':d={frames}:s=1080x1920:fps={FPS},format=yuv420p[base]"
        ]
    else:
        args.extend(["-loop", "1", "-framerate", str(FPS), "-i", tmp / "base.png"])
        filters = ["[0:v]format=yuv420p[base]"]
    active = "base"
    n = 1
    if item["mode"] == "h3":
        args.extend(["-i", folder / item["clip"]])
        size = "1000:924" if modern else "1080:1920" if product["studio"] else "1080:830"
        if modern:
            design.photo(cfg, folder, product, draft, index, True).save(tmp / "blank.png")
            args.extend(["-i", tmp / "blank.png"])
            filters.append(f"[base][2:v]overlay=enable='lt(n,{item['clip_frames']})'[paper]")
            active = "paper"
            n += 1
        filters += [
            f"[1:v]setpts=PTS-STARTPTS,fps={FPS},scale={size}:force_original_aspect_ratio=decrease:"
            "force_divisible_by=2,setsar=1[clip]",
            f"[{active}][clip]overlay=(W-w)/2:(H-h)/2:eof_action=pass:repeatlast=0[video]",
        ]
        active = "video"
        n += 1
    args.extend(["-i", tmp / "labels.png"])
    filters.append(f"[{active}][{n}:v]overlay=0:0[marked]")
    active = "marked"
    for i, cue in enumerate(item["captions"]):
        path = tmp / f"line{i}.png"
        caption(cfg, cue["text"], path, theme)
        args.extend(["-i", path])
        n += 1
        a = math.ceil(cue["start_sample"] / FRAME)
        b = math.ceil(cue["end_sample"] / FRAME) - 1
        filters.append(f"[{active}][{n}:v]overlay=0:1422:enable='between(n,{a},{b})'[s{i}]")
        active = f"s{i}"
    command(
        args
        + [
            "-filter_complex",
            ";".join(filters),
            "-map",
            f"[{active}]",
            "-frames:v",
            str(item["frames"]),
            "-an",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "17",
            "-threads",
            "4",
            "-pix_fmt",
            "yuv420p",
            "-r",
            str(FPS),
            tmp / f"{index}.mp4",
        ],
        timeout=480,
    )


def render(cfg, folder, product, draft, timeline, path):
    with tempfile.TemporaryDirectory(dir=folder) as work:
        tmp = Path(work)
        for i, item in enumerate(timeline):
            try:
                segment(cfg, folder, tmp, product, draft, i, item)
            except Problem as e:
                raise Problem(f"{item['shot_id']} · {e.message}") from None
        (tmp / "clips.txt").write_text("".join(f"file '{i}.mp4'\n" for i in range(len(timeline))))
        soundtrack(folder, timeline, tmp / "soundtrack.wav")
        command(
            FF
            + [
                "-f",
                "concat",
                "-safe",
                "1",
                "-i",
                tmp / "clips.txt",
                "-i",
                tmp / "soundtrack.wav",
                "-map",
                "0:v:0",
                "-map",
                "1:a:0",
                "-c:v",
                "copy",
                "-c:a",
                "aac",
                "-b:a",
                "160k",
                "-ar",
                str(RATE),
                "-video_track_timescale",
                "24000",
                "-movflags",
                "+faststart",
                path,
            ]
        )


def package_kind(task):
    product, draft, result = (task[k] for k in ("product", "draft", "result"))
    if (
        design.test_product(product, draft)
        or draft["shots"][0]["mode"] == "h3"
        and not result.get("real_h3")
    ):
        return "仅供测试"
    return "自有素材" if product["source"] == "manual" else "联盟商品"


def publish_info(task):
    product, draft = task["product"], task["draft"]
    kind = package_kind(task)
    lines = ["仅供测试，请勿发布"] if kind == "仅供测试" else []
    if product["source"] == "manual":
        lines.extend(
            ["自有素材 · 商品信息由创作者自行提供，未通过精选联盟核验", "商品　" + draft["short_name"]]
        )
    elif product["source"] == "alliance":
        lines.extend(["精选联盟 · 发布前请复核当前推广状态与素材授权", "商品　" + product["title"]])
    lines.extend(
        [
            "标题　" + draft["title"],
            "商品 ID　" + (product["product_id"] or "未填写"),
            "款式　" + draft["variant"],
            "SKU　" + (product["sku_id"] or "未提供"),
        ]
    )
    if product["source"] in ("manual", "alliance"):
        lines.extend(
            [
                "",
                "口播文案",
                *(s["narration"] for s in draft["shots"]),
                "",
                "首镜　" + ("AI 生成画面" if draft["shots"][0]["mode"] == "h3" else "商品照片"),
                "声音　" + " / ".join(item["audio"]["source"] for item in task["result"]["timeline"]),
            ]
        )
    return "\n".join(
        lines + ["请核对挂车商品、AI 生成内容声明及适用的广告标识。", "本工具不会发布或挂车。", ""]
    )


def pack(folder, task):
    version, result = task["version"], task["result"]
    prefix = package_kind(task) + "-"
    path = folder / f"{prefix}{task['id']}-v{version}.zip"
    if path.exists():
        return path
    text = publish_info(task)
    temp = path.with_suffix(".part")
    with zipfile.ZipFile(temp, "w") as archive:
        archive.write(folder / result["video"], "video.mp4")
        archive.write(folder / result["cover"], "cover.jpg")
        archive.writestr("publish.txt", text.encode("utf-8"))
    os.replace(temp, path)
    return path


def scene_segment(cfg, folder, tmp, index, item):
    args = FF + ["-filter_complex_threads", "2", "-i", folder / item["clip"]]
    filters = [
        f"[0:v]setpts=PTS-STARTPTS,fps={FPS},"
        "crop=w='if(between(a,9/16,9/16*1.02),ih*9/16,iw)',"
        "scale=1080:1920:force_original_aspect_ratio=decrease:force_divisible_by=2,setsar=1,"
        f"pad=1080:1920:(ow-iw)/2:(oh-ih)/2,tpad=stop_mode=clone:stop={item['frames']}[v0]",
    ]
    for n, cue in enumerate(item["captions"], 1):
        image = tmp / f"text{n}.png"
        caption(cfg, cue["text"], image)
        args += ["-i", image]
        start = math.ceil(cue["start_sample"] / FRAME)
        end = math.ceil(cue["end_sample"] / FRAME) - 1
        filters.append(f"[v{n - 1}][{n}:v]overlay=0:1440:enable='between(n,{start},{end})'[v{n}]")
    command(
        args
        + [
            "-filter_complex",
            ";".join(filters),
            "-map",
            f"[v{len(item['captions'])}]",
            "-frames:v",
            str(item["frames"]),
            "-an",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "17",
            "-threads",
            "4",
            "-pix_fmt",
            "yuv420p",
            "-r",
            "24",
            tmp / f"{index}.mp4",
        ],
        timeout=480,
    )


def portrait(cfg, folder, v):
    target = Image.new("RGB", SIZE, "#eff2ff")
    row = next(i for i in v["product"]["images"] if i["plan"] and i["video"])
    with Image.open(folder / row["file"]) as src:
        picture = ImageOps.contain(src, (1000, 1170))
        target.paste(picture, ((1080 - picture.width) // 2, 770 - picture.height // 2))
    draw = ImageDraw.Draw(target)
    font, lines = fit_lines(cfg, v["title"], 952, 5, 72)
    for i, line in enumerate(lines):
        draw.text((540, 1450 + i * (font.size + 18)), line, font=font, fill="#172038", anchor="mm")
    path = folder / f"cover-{v['version']}.jpg"
    target.save(path, quality=95)
    return path.name
