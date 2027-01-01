import wave

from conftest import ok, prepared, recording, save, upload, url
from studio.audio import subtitle_chunks, timeline
from studio.config import command


def test_ac05_mp3_and_recording_preview(cfg, client, fake):
    task = prepared(client)
    listen = url(task) + "/listen/S2"
    assert client.get(listen).status_code == 422
    task["draft"]["voice"] = "recording"
    task = save(client, task)
    mp3 = command(["ffmpeg","-v","error","-i","-","-f","mp3","-"], recording(2))
    new = ok(upload(client, task, "S2", mp3, "voice.mp3"))
    a = ok(client.get(listen))
    assert a == ok(client.get(listen)) and a["source"] == "人工录音"
    assert client.get(url(task) + "/listen/S1").status_code == 422
    with wave.open(str(cfg.data/task["id"]/new["recordings"]["S2"]["file"])) as wav:
        assert wav.getframerate()==48000 and wav.getnchannels()==1 and wav.getnframes()>48000
    assert not fake.calls


def test_missing_audio(tmp_path):
    from studio.audio import original_audio

    clip = tmp_path / "silent.mp4"
    command(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=s=64x64:d=1", "-an", clip])
    audio = original_audio(tmp_path, dict(target_ms=1000, shot_id="S1"), clip.name)
    assert "无音轨" in audio["source"]
    with wave.open(str(tmp_path / audio["file"])) as track:
        assert track.getnchannels() == 2 and track.readframes(48000) == bytes(192000)


def test_short_subtitle_tail(cfg):
    font = cfg.font_at(57)
    assert subtitle_chunks("这是日落橙配色的随行迷你蓝牙音箱", font) == ["这是日落橙配色的\n随行迷你蓝牙音箱"]
    assert subtitle_chunks("音量和播放，三个按键都在顶部", font) == ["音量和播放，三个按键都在顶部"]


def test_ac06_long_subtitle_layout(cfg):
    font=cfg.font_at(57)
    text="核对商品页面的规格。确认抽屉净宽和净高，选择合适的款式。" * 5
    chunks=subtitle_chunks(text,font)
    assert len(chunks)>1 and "".join(chunks).replace("\n","")==text
    for cue in chunks:
        assert len(cue.splitlines())<=2
        assert all(font.getlength(line)<=855 for line in cue.splitlines())
    shots=[{"shot_id":f"S{i}","target_ms":5000,"subtitle":text,"mode":"image","image_id":"img01"} for i in (1,2,3)]
    plan=timeline(cfg,shots,[{"samples":n} for n in [240001,240000,239999]])
    assert [item["frames"] for item in plan]==[121,120,120]
    assert [item["start_frame"] for item in plan]==[0,121,241]
    for item in plan:
        captions=item["captions"]
        assert captions[0]["start_sample"]==0
        assert captions[-1]["end_sample"]==item["audio"]["samples"]
        assert all(x["end_sample"]==y["start_sample"] for x,y in zip(captions,captions[1:]))
