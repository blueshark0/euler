from copy import deepcopy

from .config import Problem, checksum
from .drafts import revision, version
from .media import portrait
from .products import clean
from .planning import direct_sound
from .shoot import asset_valid, check_script, visual


def visual_change(p, d, sid, changes, commit):
    v = d["current"]
    selected = next((s for s in v["shots"] if s["shot_id"] == sid), None)
    if not selected or not v["result"] or d["state"] not in ("待审核", "已通过"):
        raise Problem("请先完成当前版本", 409)
    image = clean(changes.get("image_id", selected["image_id"]), 40, "图片")
    if not any(i["id"] == image and i["plan"] and i["video"] for i in v["product"]["images"]):
        raise Problem("请核对图片许可")
    prompt = clean(changes.get("prompt", selected["prompt"]), 1200, "提示词")
    old = selected["image_id"]
    shots = deepcopy(v["shots"])
    folder = p.cfg.data / d["id"]
    affected = []
    calls = 0
    for row in shots:
        direct = row["shot_id"] == sid
        if direct or (changes.get("shared") is True and row["image_id"] == old):
            if row["image_id"] != image:
                row.update(
                    image_id=image,
                    reason="手动换图 · " + v["planning"]["observations"].get(image, "请复核画面"),
                )
            if direct:
                row.update(prompt=prompt)
            if changes.get("force") or row["image_id"] != old or prompt != selected["prompt"]:
                direct_sound(row)
        key = visual(p.cfg, v, row)
        forced = direct and changes.get("force") is True
        if not forced and key == row["asset"]["key"] and asset_valid(folder, row["asset"]):
            continue
        affected.append(row["shot_id"])
        cached = next(
            (
                a["asset"]
                for a in reversed(d["attempts"])
                if a["status"] == "done" and a["key"] == key and asset_valid(folder, a.get("asset"))
            ),
            None,
        )
        if cached and not forced:
            row.update(asset=cached, attempt=cached["attempt"])
        else:
            calls += 1
            row.pop("attempt", None)
            row.pop("asset", None)
            row.update(status="等待中")
    check_script(p.cfg, v | dict(shots=shots))
    if commit:
        if not affected:
            raise Problem("没有画面变化，请选择主动重做")
        prior = v["version"]
        revision(d)
        v.update(shots=shots, compare=prior, affected=affected)
        d.update(state="生成中")
    return dict(affected=affected, calls=calls)


def decide(d, keep):
    v = d["current"]
    if not v.get("compare") or (not keep and d["state"] != "待比较"):
        raise Problem("暂无可采用的候选", 409)
    if keep:
        old = version(d, v["compare"])
        revision(d)
        d["current"] = deepcopy(old) | dict(version=v["version"], created=v["created"], approved=None)
        d.update(state="待审核", playable=v["version"])
    else:
        v.pop("compare")
        d.update(state="合成中")


def change_title(p, d, title):
    v = d["current"]
    folder = p.cfg.data / d["id"]
    old = deepcopy(v["result"])
    revision(d)
    v.update(title=clean(title, 80, "标题"))
    check_script(p.cfg, v)
    name = portrait(p.cfg, folder, v)
    v["result"] = old | dict(cover=name, cover_sha=checksum(folder / name))
    d.update(state="待审核", playable=v["version"])


def remove_fact(d, fid):
    v = d["current"]
    facts = v["product"]["facts"]
    if not any(f["id"] == fid for f in facts):
        raise Problem("找不到事实")
    revision(d)
    facts[:] = [f for f in facts if f["id"] != fid]
    affected = []
    for s in v["shots"]:
        if fid in s["fact_ids"]:
            affected.append(s["shot_id"])
            s.update(needs_review=True, status="待复核")
    if affected:
        d.update(state="待补充", resume="合成中", error="请逐镜核对事实和文案：" + "、".join(affected))
    else:
        v["result"] = deepcopy(d["history"][-1]["result"])
        d.update(state="待审核", playable=v["version"])
