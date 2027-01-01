import re
import unicodedata
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .config import SECRET, SHOTS, Problem, checksum, digest
from .media import fit_lines

PROMPT = (
    "保持原图商品静止，镜头轻微推进后停稳。保留原构图、颜色、轮廓、数量和可见文字，不添加物件或字幕。保留自然环境声，无配乐。"
)


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Shot(Input):
    shot_id: Literal["S1", "S2", "S3"]
    mode: Literal["image", "motion", "h3"]
    image_id: str = Field("", max_length=80)
    fact_ids: list[str] = Field(default_factory=list, max_length=10)
    narration: str = Field(default="", max_length=300)
    subtitle: str = Field(default="", max_length=300)
    overlay: str = Field(default="", max_length=60)
    target_ms: int = 5000
    prompt: str | None = Field(None, max_length=12000)
    advice: bool = False


class Draft(Input):
    short_name: str = Field(default="", max_length=100)
    variant: str = Field(default="", max_length=50)
    main: str = Field("", max_length=24)
    detail: str = Field("", max_length=24)
    finish: str = Field("", max_length=24)
    fact: str = Field("", max_length=24)
    verified: list[str] = Field(default_factory=list, max_length=30)
    licensed: bool = False
    ai_licensed: bool = False
    title: str = Field(default="", max_length=100)
    shots: list[Shot] = Field(default_factory=list, max_length=3)
    voice: Literal["original", "local", "recording"] = "original"
    speaker: Literal["natural", "calm", "bright"] = "natural"
    theme: Literal["classic", "warm", "fresh", "ink"] = "classic"
    angle: Literal["classic", "guide", "scene", "direct"] = "classic"


def initial(product):
    return Draft(
        short_name=product["title"],
        variant=product["variant"],
        main=product["images"][0]["id"] if len(product["images"]) == 1 else "",
        fact=product["facts"][0]["id"] if product["facts"] else "",
    ).model_dump()


def ready_draft(task):
    d, p = task["draft"], task["product"]
    images = [entry["id"] for entry in p["images"]]
    d.update(
        main=images[0],
        detail=images[1] if len(images) > 1 else "",
        finish=images[2] if len(images) > 2 else "",
        verified=[d["fact"]],
        licensed=True,
        angle="guide",
        theme="warm",
    )
    d.update(candidate(task, "guide", "motion"))
    return d


def words(text):
    return "".join(c for c in text if not c.isspace() and not unicodedata.category(c).startswith("P"))


def edited(task, draft):
    product, old = task["product"], task["draft"]
    if product["sku_id"] and product["variant"] and draft["variant"] != product["variant"]:
        raise Problem("更换 SKU 请新建任务")
    if draft["variant"] != old["variant"]:
        if task["runs"]:
            raise Problem("更换款式请新建任务")
        draft.update(licensed=False, ai_licensed=False, verified=[])
    changed = {
        old[key]: draft[key] or draft["main"]
        for key in ("main", "detail", "finish")
        if old.get(key) and draft[key] != old[key]
    }
    if any(draft[k] != old.get(k, "") for k in ("main", "detail", "finish")):
        draft.update(licensed=False, ai_licensed=False)
    if draft["short_name"] != old["short_name"]:
        draft["licensed"] = False
    for shot, prior in zip(draft["shots"], old["shots"], strict=False):
        if shot["image_id"] == prior["image_id"] and shot["image_id"] in changed:
            shot["image_id"] = changed[shot["image_id"]]
        if shot["narration"] != prior["narration"]:
            shot["subtitle"] = shot["narration"]
            task["recordings"].pop(shot["shot_id"], None)
        if shot["shot_id"] == "S1" and shot["image_id"] != prior["image_id"]:
            draft["ai_licensed"] = False
    if any(
        len(ref) > 24
        for ref in draft["verified"] + [ref for shot in draft["shots"] for ref in shot["fact_ids"]]
    ):
        raise Problem("商品依据编号无效")
    if any(
        SECRET.search(text)
        for text in [draft["variant"], draft["short_name"], draft["title"]]
        + [
            shot[key] or ""
            for shot in draft["shots"]
            for key in ("narration", "subtitle", "prompt", "overlay")
        ]
    ):
        raise Problem("文案请勿包含凭据或链接")
    if any(
        ord(c) < 32 and c not in "\n\r"
        for shot in draft["shots"]
        for key in ("narration", "overlay", "subtitle", "prompt")
        for c in (shot[key] or "")
    ):
        raise Problem("分镜内容包含不支持的控制字符")
    if any(ord(c) < 32 for key in ("variant", "short_name", "title") for c in draft[key]):
        raise Problem("款式、短名和标题不能包含换行或控制字符")
    return draft


def errors(task, materials=False):
    p, d = task["product"], task["draft"]
    image_ids = {i["id"] for i in p["images"] if i["sku_id"] == p["sku_id"]}
    selected = {d["main"], d["detail"], d.get("finish", "")} - {""}
    facts = {i["id"] for i in p["facts"] if i["sku_id"] == p["sku_id"]}
    confirmed = set(d["verified"]) & facts
    result = []
    if not d["variant"].strip():
        result.append("款式 · 请填写并核对所选规格")
    if not d["short_name"].strip():
        result.append("短名 · 请填写商品短名")
    if d["main"] not in image_ids or not selected <= image_ids:
        result.append("图片 · 请选择本款的有效主图与细节图")
    if not d["licensed"]:
        result.append("图片 · 请确认款式一致且有本地处理许可")
    if d["fact"] not in confirmed or set(d["verified"]) - facts:
        result.append("核心事实 · 请选择本款已核实事实")
    if materials:
        return result
    if not d["title"].strip():
        result.append("标题 · 请填写标题")
    if [s["shot_id"] for s in d["shots"]] != list(SHOTS):
        return result + ["分镜编号 · 须按顺序提供 S1、S2、S3 各一条"]
    for s in d["shots"]:
        sid = s["shot_id"]

        def check(condition, reason, sid=sid):
            if not condition:
                result.append(f"{sid} · {reason}")

        check(s["image_id"] in selected & image_ids and d["licensed"], "图片未获准或不属于当前款式")
        check(set(s["fact_ids"]) <= confirmed, "事实引用无效或未核实")
        if sid == "S2":
            check(d["fact"] in s["fact_ids"] and d["fact"] in confirmed, "须引用已核实的核心事实")
        else:
            check(s["advice"] or s["fact_ids"], "商品陈述须选择一条已核实依据")
        check(0 < s["target_ms"] <= 120000, "目标时长须大于 0 且不超过 120 秒")
        check(s["narration"].strip(), "请填写口播")
        check(s["subtitle"].strip(), "请填写字幕")
        check(words(s["subtitle"]) == words(s["narration"]), "字幕仅允许调整标点和断句，请核对口播")
        if s["mode"] == "h3":
            check(sid == "S1", "仅首镜可使用 H3")
            check((s["prompt"] or "").strip(), "请填写 H3 提示词")
            check(d["ai_licensed"] and p["ai_allowed"], "未获准向 H3 发送图片")
        if s["mode"] == "motion":
            check(sid == "S1" and d.get("theme", "classic") != "classic", "请选择照片动效模板")
        if d["voice"] == "recording" and s["mode"] != "h3":
            r = task["recordings"].get(sid)
            check(r and r["text"] == digest(s["narration"]), "请上传与口播一致的录音")
    return result


def copy_for(name, text, variant, angle):
    patterns = [
        (r"容量|毫升|[mM][lL]|\d\s*升", "容量", "平时一杯喝多少？", "对照平时的饮用量，再来选容量。"),
        (
            r"[长宽高]\s*\d|尺寸|厘米|毫米|\d\s*(?:cm|mm)",
            "尺寸",
            "放得下吗？",
            "先量好要放的位置，再对照尺寸。",
        ),
        (r"净重|重量|公斤|千克|\d\s*(?:g|克)", "重量", "带出门有多重？", "带出门之前，记得把重量也算进去。"),
        (r"材质|成分|纯棉|不锈钢|涤纶|面料", "材质", "选什么材质？", "还可以看看商品页上的保养说明。"),
        (r"\d+\s*[包件只片盒条枚个袋支]", "数量", "一份有多少？", "按自己需要的数量，选合适的包装。"),
    ]
    topic, hook, advice = next(
        ((t, h, a) for pattern, t, h, a in patterns if re.search(pattern, text)),
        ("细节", "先看哪一点？", "再看看商品页，挑适合自己的那一款。"),
    )
    if angle == "direct":
        title = f"{name}，看清{topic}再选"
        first, last = f"选{name}，今天只讲一个{topic if topic == '细节' else '关键点'}。", advice
    elif angle == "scene":
        title = f"{name}，适合你吗？"
        first, last = f"挑{name}，你会先考虑什么？", advice
    elif angle == "guide":
        title = f"{name}怎么选？" if topic == "细节" else f"{name}，先看{topic}"
        first, last = f"买{name}之前，{hook}" if topic == "细节" else f"挑{name}，先看{topic}。", advice
    else:
        return (
            f"选购{name}，这点先看清",
            [f"准备买{name}？先看这一点。", text, "下单前，对照商品页确认所选款式和规格。"],
            [name, text, variant or name],
        )
    if topic == "容量" and re.search(r"杯|水壶|水瓶", name):
        if angle == "guide":
            first, title = f"选{name}，多大才刚好？", f"{name}，多大刚好？"
        if angle == "scene":
            first = "每天出门，你习惯带多少水？"
        if "咖啡" in name:
            if angle == "guide":
                first = "每天一杯咖啡，随行杯选多大？"
            if angle == "scene":
                first = "早上带咖啡出门，你会装多少？"
            last = "如果爱喝冰咖啡，记得给冰块留点空间。"
        elif "杯" in name:
            last = "看看常用的杯子做对比，选起来更直观。"
    elif topic == "容量":
        last = "先想好要装多少，再对照容量选。"
    if topic == "尺寸" and re.search(r"收纳|抽屉|置物", name):
        last = "量好里面的长宽高，再看能不能放下。"
        if angle == "scene":
            first = "担心买回去放不下？先量好位置。"
    display = text
    if topic == "容量" and re.fullmatch(
        r"(?:这款杯子的|这款|本款)?容量[为是]?\s*[0-9.]+\s*(?:毫升|升|ml|L)[。！]?", text
    ):
        display = re.sub(r".*?容量[为是]?\s*", "容量 ", text).rstrip("。！")
    return title, [first, text, last], [name, display, variant if variant != "图示款" else "选适合自己的款"]


def candidate(task, angle="classic", mode="h3"):
    issues = errors(task, materials=True)
    if issues:
        raise Problem("；".join(issues))
    d, p = task["draft"], task["product"]
    fact = next(f for f in p["facts"] if f["id"] == d["fact"])
    name = d["short_name"].strip()
    if len(name) > 50:
        raise Problem("请先将商品短名改到 50 字以内，避免标题和画面标注过长")
    title, lines, annotations = copy_for(name, fact["text"], d["variant"], angle)
    shots = []
    for i, sid in enumerate(SHOTS):
        shots.append(
            Shot(
                shot_id=sid,
                mode=mode if i == 0 else "image",
                image_id=[d["main"], d["detail"] or d["main"], d.get("finish") or d["main"]][i],
                fact_ids=[fact["id"]] if i == 1 else [],
                advice=i != 1,
                narration=lines[i],
                subtitle=lines[i],
                overlay=annotations[i],
                prompt=PROMPT if i == 0 else None,
            ).model_dump()
        )
    return {"title": title, "shots": shots}


def validate(cfg, folder, task, needs_h3):
    issues = errors(task)
    d = task["draft"]
    if task["product"]["source"] == "alliance":
        if cfg.alliance != "douyin" or not cfg.douyin.materials:
            issues.append("精选联盟素材处理已停用，请联系管理员")
        if needs_h3 and not cfg.douyin.ai:
            issues.append("本次未获准向 AI 运镜服务发送联盟图片")
    checks = cfg.checks()["errors"]
    for key in ("disk", "media", "font", "h3"):
        if key == "h3" and not needs_h3:
            continue
        if key in checks:
            issues.append(checks[key])
    if issues:
        raise Problem("；".join(issues))
    if cfg.invite_only and (
        sum(s["target_ms"] for s in d["shots"]) > 60000 or any(len(s["narration"]) > 100 for s in d["shots"])
    ):
        raise Problem("试用版每段口播最多 100 字，全片目标时长最多 60 秒")
    fit_lines(cfg, d["title"], 932, 3, 99, 48)
    fit_lines(cfg, d["variant"], 910, 2, 58)
    for s in d["shots"]:
        try:
            fit_lines(cfg, s["overlay"] or d["short_name"], 926, 2, 88, 30)
        except Problem:
            raise Problem(f"{s['shot_id']} · 画面标注过长，请改短") from None
    for image in task["product"]["images"]:
        if image["id"] not in (d["main"], d["detail"], d.get("finish")):
            continue
        path = folder / image["file"]
        if not path.is_file() or checksum(path) != image["sha256"]:
            ids = "、".join(s["shot_id"] for s in d["shots"] if s["image_id"] == image["id"])
            raise Problem(f"{ids or '图片'} · 图片已丢失或被替换，请重新获取或改选")
