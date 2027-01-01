import math
import re
from io import BytesIO

from PIL import Image, ImageDraw, ImageFilter, ImageOps

from .config import Problem

SIZE = (1080, 1920)
PHOTO = (1000, 924)
MIDDLE = 964
COLORS = {
    "warm": ("#FFF3DF", "#281D1A", "#F95624", "#FFFFFF"),
    "fresh": ("#ECF4E4", "#123E39", "#BEEA75", "#113F30"),
    "ink": ("#1C2031", "#FCF8F0", "#FFDA77", "#23221B"),
}


def test_product(product, draft):
    source = product["source"]
    mode = draft["shots"][0]["mode"]
    if source == "manual":
        return mode not in ("motion", "h3")
    return source != "alliance" or mode != "h3"


def photo(cfg, folder, product, draft, index, background=False):
    theme = draft["theme"]
    image_id = draft["shots"][index]["image_id"] if index is not None else draft["main"]
    image = next((i for i in product["images"] if i["id"] == image_id), None)
    if not image:
        raise Problem("请先选好要展示的图片")
    with Image.open(folder / image["file"]) as src:
        main = src.convert("RGB")
    paper = Image.new("RGB", SIZE, COLORS[theme][0])
    backdrop = ImageOps.fit(main, (108, 192)).filter(ImageFilter.GaussianBlur(10))
    backdrop = backdrop.resize(SIZE, Image.Resampling.BICUBIC)
    tint = {"warm": 0.22, "ink": 0.04, "fresh": 0.11}[theme]
    canvas = Image.blend(paper, backdrop, tint)
    if theme != "warm":
        frame = ImageDraw.Draw(canvas)
        frame.rounded_rectangle((34, 496, 1046, 1432), 54, fill="#FFFFFF" if theme == "fresh" else "#30354A")
    if not background:
        w, h = PHOTO if theme == "warm" else (934, 864)
        art = ImageOps.contain(main, (w, h), Image.Resampling.LANCZOS)
        mask = Image.new("L", art.size, 255)
        x, y = (1080 - art.width) // 2, MIDDLE - art.height // 2
        if theme == "warm":
            extended = Image.new("RGB", (1080, art.height))
            extended.paste(art, (x, 0))
            extended.paste(art.crop((0, 0, 1, art.height)).resize((x, art.height)), (0, 0))
            extended.paste(
                art.crop((art.width - 1, 0, art.width, art.height)).resize(
                    (1080 - x - art.width, art.height)
                ),
                (x + art.width, 0),
            )
            surface = Image.new("RGB", SIZE)
            surface.paste(extended, (0, y))
            surface.paste(extended.crop((0, 0, 1080, 1)).resize((1080, y)))
            surface.paste(
                extended.crop((0, art.height - 1, 1080, art.height)).resize((1080, 1920 - y - art.height)),
                (0, y + art.height),
            )
            blur = (
                surface.resize((135, 240))
                .filter(ImageFilter.GaussianBlur(9))
                .resize(SIZE, Image.Resampling.BICUBIC)
            )
            canvas = Image.blend(paper, blur, 0.76)
            edge = Image.new("L", (1, 1920))
            edge.putdata([round(255 * max(0, min(0.99, (800 - abs(t - MIDDLE)) / 320))) for t in range(1920)])
            canvas.paste(surface, mask=edge.resize(SIZE))
            shade = Image.new("L", (1, 1920))
            shade.putdata([int(226 * max(0, min(1, (abs(t - MIDDLE) - 460) / 220))) for t in range(1920)])
            canvas.paste(paper, mask=shade.resize(SIZE))
            if x > 80:
                side = Image.new("L", (1080, 1))
                side.putdata(
                    [int(255 * max(0, min(1, (abs(t - 540) - art.width / 2) / 90))) for t in range(1080)]
                )
                canvas.paste(blur, mask=side.resize(SIZE))
        else:
            mask = Image.new("L", art.size)
            ImageDraw.Draw(mask).rounded_rectangle((0, 0, art.width - 1, art.height - 1), radius=28, fill=255)
        canvas.paste(art, (x, y), mask)
    return canvas


def star(draw, x, y, r, shade):
    for k in range(6):
        dx, dy = math.cos(k * math.pi / 6) * r, math.sin(k * math.pi / 6) * r
        draw.line((x - dx, y - dy, x + dx, y + dy), fill=shade, width=max(3, int(r * 0.25)))


def banner(cfg, product, draft, index):
    from .media import draw_text, fit_lines, tag

    cover = index is None
    theme = draft["theme"]
    bg, ink, accent, _ = COLORS[theme]
    layer = Image.new("RGBA", SIZE)
    draw = ImageDraw.Draw(layer)
    test = test_product(product, draft)
    if test:
        tag(cfg, draw, 70, 111, "仅供测试", ink, bg)
    if not cover:
        for k in range(3):
            xx = 738 + k * 83
            draw.rounded_rectangle((xx, 137, xx + 67, 149), 6, accent if k <= index else ink + "48")
        text = draft["shots"][index]["overlay"] or draft["short_name"]
    else:
        if not test:
            star(draw, 105, 135, 31, accent)
            draw_text(draw, (161, 132), "好物笔记", cfg.font_at(39), ink)
        else:
            star(draw, 947, 140, 45, accent)
        text = draft["title"]
    font, lines = fit_lines(cfg, text, 904, 3 if cover else 2, 114 if cover else 103, 46 if cover else 29)
    if cover:
        split = re.split("，", text, maxsplit=1)
        large = cfg.font_at(109)
        if len(split) == 2 and all(part and large.getlength(part) < 900 for part in split):
            lines, font = split, large
    if len(lines) > 2:
        font, lines = fit_lines(cfg, text, 900, 3, 72, 46)
    center = 331
    for k, line in enumerate(lines):
        y = int(center + (k - (len(lines) - 1) * 0.5) * (font.size + 13))
        pos = (540, y) if theme == "fresh" else (66, y)
        anchor = "mm" if theme == "fresh" else "lm"
        if k == len(lines) - 1:
            length = font.getlength(line)
            start = 540 - length / 2 if theme == "fresh" else 70
            if theme == "ink":
                draw.rounded_rectangle(
                    (start, y + font.size * 0.66, start + 142, y + font.size * 0.66 + 10), 5, accent
                )
            elif theme == "fresh":
                draw.rounded_rectangle(
                    (start, y + font.size * 0.3, start + length, y + font.size * 0.54), 8, accent + "91"
                )
            else:
                draw.rounded_rectangle(
                    (start, y + font.size * 0.67, start + min(240, length), y + font.size * 0.67 + 14),
                    7,
                    accent,
                )
        color = "#D43B0E" if k and theme == "warm" and cover else ink
        draw_text(draw, pos, line, font, color, anchor)
    if cover:
        font, lines = fit_lines(cfg, draft["variant"], 846, 2, 59)
        draw.line((74, 1510, 988, 1510), fill=ink + "70", width=3)
        for i, text in enumerate(lines):
            draw_text(draw, (70, 1597 + i * (font.size + 16)), text, font, ink)
        if not test:
            star(draw, 950, 1598, 43, accent)
    return layer


def still(cfg, folder, product, draft, index=None):
    from .media import artwork, backdrop

    if draft.get("theme", "classic") == "classic":
        image_id = draft["main"] if index is None else draft["shots"][index]["image_id"]
        img = next((i for i in product["images"] if i["id"] == image_id), None)
        if not img:
            raise Problem("请先选好要展示的图片")
        canvas = backdrop(folder / img["file"], product["studio"], index == 1)
        layer = artwork(cfg, product, draft, index)
    else:
        canvas = photo(cfg, folder, product, draft, index)
        layer = banner(cfg, product, draft, index)
    canvas.paste(layer, mask=layer.getchannel("A"))
    return canvas


def preview(cfg, folder, task, index):
    from .audio import subtitle_chunks
    from .media import caption

    draft = task["draft"]
    if len(draft["shots"]) != 3:
        raise Problem("先完成三段文案，就可以看排版了")
    picture = still(cfg, folder, task["product"], draft, index)
    if index is not None and draft["shots"][index]["subtitle"].strip():
        chunk = subtitle_chunks(draft["shots"][index]["subtitle"], cfg.font_at(57))[0]
        layer = caption(cfg, chunk, theme=draft.get("theme", "classic"))
        picture.paste(layer, (0, 1422), layer.getchannel("A"))
    output = BytesIO()
    picture.resize((540, 960), Image.Resampling.LANCZOS).save(output, format="JPEG", quality=88)
    return output.getvalue()
