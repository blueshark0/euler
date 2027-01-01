import io
import zipfile

from PIL import Image

from conftest import approve, done, launch, ok, prepared, read, recording, run, save, upload, url
from studio.audio import FRAME
from studio.config import command
from studio import design, media


def test_h3_template_corner(cfg):
    draft = dict(short_name="商品", shots=[dict(mode="h3", overlay="商品")])
    for theme in ("classic", "warm", "fresh", "ink"):
        render = media.artwork if theme == "classic" else design.banner
        layer = render(cfg, dict(source="manual"), draft | dict(theme=theme), 0)
        assert layer.crop((0, 80, 630, 200)).getbbox() is None
        sample = render(cfg, dict(source="sample"), draft | dict(theme=theme), 0)
        assert sample.crop((0, 80, 300, 200)).getbbox() is not None
        assert sample.crop((300, 80, 630, 200)).getbbox() is None


def frame_color(path, frame):
    raw = command(["ffmpeg","-v","error","-i",path,"-vf",f"select=eq(n\\,{frame}),crop=20:20:(iw-20)/2:(ih-20)/2,scale=1:1",
                   "-frames:v","1","-pix_fmt","rgb24","-f","rawvideo","-"])
    return tuple(raw)


def test_ac04_09_12_single_submission_approval_and_reuse(client, fake, cfg):
    task = prepared(client)
    path = url(task)
    assert task["submissions"] == 0
    fake.hold.clear()
    ok(launch(client,task))
    assert launch(client,task).status_code == 409
    assert client.post("/api/tasks",json={"source":"sample"}).status_code == 409
    running = read(client,task)
    assert running["state"]=="running"
    assert client.put(path+"/draft",json={"rev":running["rev"],"draft":task["draft"]}).status_code==409
    fake.hold.set()
    task=done(client,task)
    assert len(fake.calls)==1 and task["submissions"]==1
    first=task["result"]["timeline"][0]
    assert first["remote"]=="remote-1" and first["clip"].startswith("clip-")
    video=client.get(path+"/media/"+task["result"]["video"]).content
    assert client.get(path+"/media/"+first["clip"]).content==fake.clip.read_bytes()
    bundle=path+"/export?version=1"
    assert client.get(bundle).status_code==403
    assert client.get(path+"/media/"+task["id"]+"-v1.zip").status_code==404
    assert client.post(path+"/approve",json={"rev":task["rev"],"product":True,"voice":False,"subtitle":True,"labels":True}).status_code==422
    task=approve(client,task)
    r=client.get(bundle)
    assert r.status_code==200
    assert client.get(bundle).content==r.content
    with zipfile.ZipFile(io.BytesIO(r.content)) as z:
        assert sorted(z.namelist())==["cover.jpg","publish.txt","video.mp4"]
        assert z.testzip() is None
        assert z.read("video.mp4")==video
        with Image.open(io.BytesIO(z.read("cover.jpg"))) as poster:
            assert poster.size==(1080,1920)
            poster.load()
        text=z.read("publish.txt").decode()
        for value in ("仅供测试","demo-001","demo-001-A","单只装",task["draft"]["title"],"AI","广告","挂车"):
            assert value in text
        assert "test-key" not in text and "http" not in text
    old=task["result"]
    task["draft"]["title"]="桌面收纳盒选购提示"
    task=save(client,task)
    assert task["version"]==2 and not task["approved"] and task["versions"][0]["approved"]
    assert client.get(bundle).status_code==403
    task=run(client,task)
    assert task["result"]["video"]==old["video"] and task["result"]["cover_sha256"]!=old["cover_sha256"]
    assert task["runs"][-1]["reuse_video"] and not task["approved"]
    task=approve(client,task)
    task["draft"]["shots"][0]["mode"]="image"
    task=run(client,save(client,task))
    assert not task["result"]["real_h3"] and "clip" not in task["result"]["timeline"][0]
    assert len(fake.calls)==1
    approve(client,task)
    data=client.get(path+"/export?version=3").content
    assert "仅供测试" in zipfile.ZipFile(io.BytesIO(data)).read("publish.txt").decode()
    assert (cfg.data/task["id"]/old["video"]).is_file()


def test_ac05_ac06_recorded_audio_and_exact_frames(client,fake,cfg):
    task=prepared(client)
    task["draft"]["voice"]="recording"
    task=save(client,task)
    assert "S2" in launch(client,task).text
    assert "S2" in upload(client,task,"S2",b"not sound").text
    assert "静音" in upload(client,task,"S2",recording(1,True)).text
    assert not fake.calls
    for i,(sid,seconds) in enumerate(zip(("S1","S2","S3"),(3,6.25,4))):
        task=ok(upload(client,task,sid,recording(seconds)))
        if i<2:
            assert launch(client,task).status_code==422 and not fake.calls
    task=run(client,task)
    assert len(fake.calls)==1
    result=task["result"]
    tl=result["timeline"]
    assert [v["frames"] for v in tl]==[120,150,120]
    assert [v["start_frame"] for v in tl]==[0,120,270]
    assert tl[0]["clip_frames"]==96 and tl[0]["still_frames"]==24
    assert result["check"]["frames"]==390 and result["check"]["seconds"]==16.25
    assert result["check"]["end_diff"]<=.1
    for item,seconds in zip(tl,(5,6.25,4)):
        assert item["audio"]["source"]==("H3 原声" if item["shot_id"]=="S1" else "人工录音")
        assert item["captions"][-1]["end_sample"]==item["audio"]["samples"]==48000*seconds
        assert item["captions"][-1]["end_sample"]<=item["frames"]*FRAME
        assert all(len(s["text"].splitlines())<=2 for s in item["captions"])
    path=cfg.data/task["id"]/result["video"]
    red=frame_color(path,95)
    still=frame_color(path,96)
    assert red[0]>220 and red[1]<20
    assert still[1]>65 and still==frame_color(path,119)
    task["draft"]["shots"][1]["narration"]="这款最大外尺寸为二十四乘十六乘八厘米。"
    task=save(client,task)
    assert "S2" not in task["recordings"]
    assert "S2" in launch(client,task).text and len(fake.calls)==1


def test_ac07_narration_subtitle_and_redo(client,fake):
    t=approve(client,run(client,prepared(client)))
    original=t["result"]["timeline"]
    t["draft"]["shots"][2]["narration"]="下单前，记得核对款式和规格。"
    t=save(client,t)
    assert t["version"]==2 and not t["approved"]
    t=run(client,t)
    after=t["result"]["timeline"]
    assert len(fake.calls)==1 and original[0]["clip"]==after[0]["clip"]
    assert [a["audio"]==b["audio"] for a,b in zip(original,after)]==[True,True,True]
    t["draft"]["shots"][0]["subtitle"]="准备买桌面收纳盒？\n先看这一点！"
    t=run(client,save(client,t))
    assert len(fake.calls)==1
    assert [x["audio"] for x in after]==[x["audio"] for x in t["result"]["timeline"]]
    assert t["result"]["timeline"][0]["captions"][0]["text"].endswith("！")
    t=approve(client,t)
    t=run(client,t,"redo")
    assert t["version"]==4 and not t["approved"] and len(fake.calls)==2
    assert t["result"]["timeline"][0]["remote"]=="remote-2"
    assert t["versions"][-1]["result"]["timeline"][0]["remote"]=="remote-1"
    assert [x["audio"] for x in t["result"]["timeline"]]==[x["audio"] for x in after]
    t["draft"]["shots"][0]["prompt"]="在原图上缓慢推进。"
    t=run(client,save(client,t))
    assert len(fake.calls)==3 and fake.calls[-1][1]=="在原图上缓慢推进。"


def test_ac12_sku_isolation(client,fake):
    def select(sku):
        return ok(client.post("/api/tasks",json={"source":"mock","product_id":"9812345678901234567","sku_id":sku}))
    one=approve(client,run(client,prepared(client,select("981234567890123456701"))))
    one["draft"]["variant"]="杏橙色 · 单只装"
    assert client.put(url(one)+"/draft",json={"rev":one["rev"],"draft":one["draft"]}).status_code==422
    two=select("981234567890123456702")
    assert two["id"]!=one["id"] and two["draft"]["verified"]==[] and two["submissions"]==0
    assert not two["approved"] and not two["result"] and not two["draft"]["licensed"]
    assert read(client,one)["approved"]
