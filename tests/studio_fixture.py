import io

from PIL import Image, ImageDraw

from studio.config import Problem

PID = "3680291754062810351"
SKU = "123456789012345678901"
CHOICE = dict(product_id=PID, sku_id=SKU, variant="日落橙", planning=True, video=True)


def picture(index):
    image = Image.new("RGB", (600, 560), "#f9ebdc")
    draw = ImageDraw.Draw(image)
    x = 80 + index * 9
    draw.ellipse((x, 390, 580, 475), fill="#dac7b3")
    draw.rounded_rectangle((x + 45, 154, 560, 418), 58, fill="#db580d")
    draw.rounded_rectangle((x, 145, 510, 425), 55, fill="#ff7516")
    draw.rounded_rectangle((x + 13, 159, 497, 412), 45, fill="#e85a0b")
    for j in range(185, 390, 9):
        for i in range(x + 33 + j % 2 * 4, 480, 10):
            draw.ellipse((i, j, i + 5, j + 5), fill="#913501")
    for i in range(x + 80, x + 220, 55):
        draw.rounded_rectangle((i, 134, i + 32, 145), 4, fill="#ff913a")
    if index % 2:
        draw.rounded_rectangle((95, 93, 538, 198), 40, fill="#ff8124")
        for x in (180, 280, 380):
            draw.rounded_rectangle((x, 124, x + 52, 164), 13, fill="#d3520a")
            draw.line((x + 13, 143, x + 39, 143), fill="#ffe0ad", width=5)
        image = image.rotate(-13, resample=Image.Resampling.BICUBIC, fillcolor="#f9ebdc")
    buf = io.BytesIO()
    image.save(buf, "JPEG")
    return buf.getvalue()


class Goods:
    source = "mock"

    def __init__(self, cfg=None):
        self.rows = [dict(file=str(i)) for i in range(2)]
        self.files = {str(i): picture(i) for i in range(6)}
        self.facts = [dict(text=t, source="规格") for t in ["橙色", "顶部按键", "编织网面"]]
        self.skus = [dict(sku_id="100", variant="橘色"), dict(sku_id=SKU, variant="日落橙")]
        self.fail = False

    def search(self, query, mode):
        if query not in (PID, "音箱"):
            raise Problem("无结果", 404)
        return [dict(product_id=PID, title="随行 Mini 蓝牙音箱", skus=self.skus)]

    def fetch(self, pid, sku):
        if self.fail:
            raise Problem("授权已失效", 401)
        if pid != PID or not any(row["sku_id"] == sku for row in self.skus):
            raise Problem("请选款")
        variant = next(row["variant"] for row in self.skus if row["sku_id"] == sku)
        return dict(
            product_id=pid,
            sku_id=sku,
            title="随行 Mini 蓝牙音箱",
            variant=variant,
            description="橙色，顶部按键，编织网面。",
            facts=self.facts,
            images=self.rows,
            ai_allowed=True,
            plan_allowed=True,
        ), self.files


def proposal(n=3):
    return dict(
        title="随行 Mini 蓝牙音箱",
        shots=[
            dict(
                shot_id=f"S{i + 1}",
                image_id=f"I{i % 2 + 1}",
                reason="看清" + text,
                goal="展示" + text,
                fact_ids=[f"F{i % 3 + 1}"],
                narration="看看" + text + "。",
                subtitle="看看" + text + "。",
                target_ms=5000,
                prompt=f"镜头{i + 1}：缓慢推近展示{text}，保持原图外观。",
            )
            for i, text in enumerate(["橙色", "顶部按键", "编织网面"] * n)
            if i < n
        ],
    )


class Director:
    def __init__(self, n=3):
        self.calls = []
        self.output = proposal(n)

    def ask(self, instruction, images):
        self.calls.append(images)
        if images:
            return {"observations": {i: "橙色音箱" for i, data in images}}
        return self.output
