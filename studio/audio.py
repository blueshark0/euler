import array
import math
import os
import re
import tempfile
import wave
from pathlib import Path

from .config import Problem, checksum, command, digest

RATE = 48000
FPS = 24
FRAME = RATE // FPS


def wav_samples(path):
    try:
        with wave.open(str(path), "rb") as wav:
            if (wav.getframerate(), wav.getnchannels(), wav.getsampwidth()) != (RATE, 1, 2):
                raise ValueError
            raw = wav.readframes(wav.getnframes())
            samples = array.array("h", raw)
            if len(samples) != wav.getnframes() or len(samples) < RATE // 10 or len(samples) > RATE * 120:
                raise ValueError
            mean = sum(samples) / len(samples)
            if max(map(abs, samples)) < 145 or sum(x * x for x in samples) / len(samples) - mean * mean < 100:
                raise Problem("音频静音或音量过低，请重新录制")
            return len(samples)
    except (wave.Error, ValueError, EOFError, OSError):
        raise Problem("音频损坏或长度不在 0.1 至 120 秒之间") from None


def convert_audio(src, dest):
    try:
        command(
            [
                "ffmpeg",
                "-v",
                "error",
                "-nostdin",
                "-xerror",
                "-y",
                "-protocol_whitelist",
                "file",
                "-format_whitelist",
                "mp3,wav",
                "-i",
                src,
                "-map",
                "0:a:0",
                "-ac",
                "1",
                "-ar",
                str(RATE),
                "-c:a",
                "pcm_s16le",
                "-t",
                "121",
                dest,
            ],
            timeout=40,
        )
    except Problem:
        raise Problem("无法解码音频，请上传有效 WAV 或 MP3") from None
    return wav_samples(dest)


def recording_audio(folder, shot, recording):
    sid = shot["shot_id"]
    try:
        if not recording or recording["text"] != digest(shot["narration"]):
            raise Problem("缺少与当前口播一致的录音，请重新上传")
        path = folder / recording["file"]
        if checksum(path) != recording["sha256"]:
            raise Problem("录音文件已损坏，请重新上传")
        return dict(file=path.name, samples=wav_samples(path), source="人工录音", sha256=recording["sha256"])
    except Problem as e:
        raise Problem(f"{sid} · {e.message}") from None
    except OSError:
        raise Problem(f"{sid} · 音频文件不可读，请重新准备") from None


def original_audio(folder, shot, clip=None):
    from .media import probe

    samples = math.ceil(shot["target_ms"] * FPS / 1000) * FRAME
    try:
        source = "照片静音"
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            path = Path(tmp) / "track.wav"
            if clip:
                streams, video, _ = probe(folder / clip, decode=False)
                source = "H3 原声" if any(s["codec_type"] == "audio" for s in streams) else "原片无音轨 · 静音"
            if source == "H3 原声":
                offset = float(video.get("start_time", 0))
                command([
                    "ffmpeg", "-v", "error", "-nostdin", "-xerror", "-protocol_whitelist", "file",
                    "-copyts", "-i", folder / clip, "-map", "0:a:0", "-ac", "2",
                    "-af", f"asetpts=PTS-({offset})/TB,aresample={RATE}:async=1:first_pts=0,apad,atrim=end_sample={samples}",
                    "-c:a", "pcm_s16le", path,
                ], timeout=60)
            else:
                with wave.open(str(path), "wb") as out:
                    out.setparams((2, 2, RATE, 0, "NONE", ""))
                    out.writeframes(bytes(4 * samples))
            with wave.open(str(path), "rb") as audio:
                if audio.getparams()[:4] != (2, 2, RATE, samples):
                    raise Problem("原声音轨长度异常")
            sha = checksum(path)
            name = f"track-{sha}.wav"
            os.replace(path, folder / name)
        return dict(file=name, samples=samples, source=source, sha256=sha)
    except (OSError, ValueError, Problem, wave.Error, EOFError):
        raise Problem(f"{shot['shot_id']} · 无法读取原声音轨，请检查原片") from None


def subtitle_chunks(text, font, width=855):
    lines = []
    for paragraph in text.strip().splitlines():
        line = ""
        for word in re.findall(r"[^，。？！；、,!?;：:]+[，。？！；、,!?;：:]*|.", paragraph.strip()):
            if line and font.getlength(line + word) > width:
                lines.append(line)
                line = ""
            start = len(lines)
            for ch in word:
                if line and font.getlength(line + ch) > width:
                    lines.append(line)
                    line = ""
                line += ch
            if len(lines) > start and len(line) <= 2:
                pair = lines[-1] + line
                split = len(pair) // 2
                if split and max(font.getlength(pair[:split]), font.getlength(pair[split:])) <= width:
                    lines[-1], line = pair[:split], pair[split:]
        if line:
            lines.append(line)
    chunks = ["\n".join(lines[i : i + 2]) for i in range(0, len(lines), 2)]
    if not chunks:
        raise Problem("字幕不可为空")
    return chunks


def timeline(cfg, shots, voices):
    timeline = []
    start = 0
    font = cfg.font_at(57)
    for shot, voice in zip(shots, voices, strict=True):
        frames = max(math.ceil(shot["target_ms"] * FPS / 1000), math.ceil(voice["samples"] / FRAME))
        parts = subtitle_chunks(shot["subtitle"], font)
        weights = [max(1, len(re.sub(r"\s", "", part))) for part in parts]
        captions = []
        begin, weight = 0, 0
        for part, n in zip(parts, weights, strict=True):
            weight += n
            end = round(voice["samples"] * weight / sum(weights))
            if math.ceil(end / FRAME) <= math.ceil(begin / FRAME):
                raise Problem(f"{shot['shot_id']} · 字幕过长，请精简或调整断句")
            captions.append({"text": part, "start_sample": begin, "end_sample": end})
            begin = end
        timeline.append(
            {
                "shot_id": shot["shot_id"],
                "start_frame": start,
                "frames": frames,
                "audio": voice,
                "captions": captions,
                "image_id": shot["image_id"],
                "mode": shot["mode"],
            }
        )
        start += frames
    return timeline


def soundtrack(folder, timeline, path):
    with wave.open(str(path), "wb") as out:
        out.setparams((2, 2, RATE, 0, "NONE", ""))
        for item in timeline:
            track = item["audio"]
            with wave.open(str(folder / track["file"]), "rb") as src:
                pcm = src.readframes(track["samples"])
                if src.getnchannels() == 1:
                    mono = array.array("h", pcm)
                    stereo = array.array("h", [0]) * (2 * len(mono))
                    stereo[::2] = stereo[1::2] = mono
                    pcm = stereo.tobytes()
                if len(pcm) != 4 * track["samples"]:
                    raise Problem("音轨长度不匹配")
                out.writeframesraw(pcm)
            out.writeframesraw(bytes(4 * (item["frames"] * FRAME - track["samples"])))
