#!/usr/bin/env python3
"""대본 텍스트로 음성(TTS)이 자동으로 들어간 영상을 만드는 프로그램.

사용 예:
    python video_maker.py 대본.txt -o 결과.mp4
    python video_maker.py 대본.txt --format landscape --bgm music.mp3

대본 형식 (빈 줄로 장면 구분):
    # 영상 제목            <- 첫 줄이 '#'로 시작하면 제목 화면 (선택)

    [이미지: photos/a.jpg]  <- 이 장면의 배경 이미지 (선택)
    첫 번째 장면 문장입니다. 문장마다 자막이 바뀝니다.

    [배경: #1e3a5f]         <- 단색 배경 (선택)
    두 번째 장면입니다.

    [그림: 비 오는 창가의 고양이]  <- AI가 이 설명으로 배경 이미지를 생성 (선택)
    세 번째 장면입니다.          ('[그림]'만 쓰면 장면 문장으로 자동 생성)

    --auto-images 를 켜면 배경을 지정하지 않은 모든 장면에 AI 이미지를 만듭니다.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image, ImageColor, ImageDraw, ImageFont

SIZES = {"shorts": (1080, 1920), "landscape": (1920, 1080), "square": (1080, 1080)}
FPS = 30
# Windows에서 ffmpeg 실행 시 검은 콘솔 창이 깜빡이지 않도록
NO_WINDOW = {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}
GAP_SEC = 0.25  # 문장 사이 쉼

FONT_CANDIDATES = [
    "/usr/share/fonts/truetype/nanum/NanumSquareB.ttf",
    "/usr/share/fonts/truetype/nanum/NanumGothicBold.ttf",
    "C:/Windows/Fonts/malgunbd.ttf",
    "C:/Windows/Fonts/malgun.ttf",
    "/System/Library/Fonts/AppleSDGothicNeo.ttc",
    "/Library/Fonts/AppleGothic.ttf",
]


# ---------------------------------------------------------------- 대본 파싱
@dataclass
class Scene:
    sentences: list[str]
    image: Path | None = None
    color: str | None = None
    is_title: bool = False
    ai_prompt: str | None = None  # '' 이면 장면 문장으로 자동 생성

    @property
    def text(self) -> str:
        return " ".join(self.sentences)


@dataclass
class Script:
    scenes: list[Scene] = field(default_factory=list)


DIRECTIVE = re.compile(r"^\[(이미지|image|배경|bg|그림|ai)\s*(?::\s*(.*?))?\]$", re.I)


def split_sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?。…])\s+|\n+", text.strip())
    return [p.strip() for p in parts if p.strip()]


def parse_script(path: Path) -> Script:
    base = path.parent
    script = Script()
    blocks = re.split(r"\n\s*\n", path.read_text(encoding="utf-8").strip())
    for block in blocks:
        lines = [l.strip() for l in block.splitlines() if l.strip()]
        image = color = ai_prompt = None
        text_lines = []
        is_title = False
        for line in lines:
            m = DIRECTIVE.match(line)
            if m:
                kind, value = m.group(1).lower(), (m.group(2) or "").strip()
                if kind in ("그림", "ai"):
                    ai_prompt = value
                elif not value:
                    sys.exit(f"[{m.group(1)}: ...] 값이 비어 있습니다: {line}")
                elif kind in ("이미지", "image"):
                    image = (base / value) if not Path(value).is_absolute() else Path(value)
                    if not image.exists():
                        sys.exit(f"이미지 파일을 찾을 수 없습니다: {image}")
                else:
                    color = value
            elif line.startswith("#"):
                is_title = True
                text_lines.append(line.lstrip("#").strip())
            else:
                text_lines.append(line)
        if not text_lines:
            continue
        sentences = [" ".join(text_lines)] if is_title else split_sentences(" ".join(text_lines))
        script.scenes.append(Scene(sentences, image, color, is_title, ai_prompt))
    if not script.scenes:
        sys.exit("대본에 내용이 없습니다.")
    return script


# ---------------------------------------------------------------- 음성 합성
async def _edge_tts(text: str, voice: str, out: Path) -> None:
    import edge_tts  # noqa: WPS433

    await edge_tts.Communicate(text, voice).save(str(out))


def _gtts(text: str, lang: str, out: Path) -> None:
    from gtts import gTTS  # noqa: WPS433

    gTTS(text=text, lang=lang).save(str(out))


class TTS:
    def __init__(self, engine: str, voice: str, lang: str):
        self.engine, self.voice, self.lang = engine, voice, lang

    def synth(self, text: str, out: Path) -> None:
        if self.engine == "edge":
            try:
                asyncio.run(_edge_tts(text, self.voice, out))
                if out.exists() and out.stat().st_size > 0:
                    return
                raise RuntimeError("빈 오디오")
            except Exception as e:  # 네트워크·설치 문제 시 gTTS로 전환
                print(f"  ! edge-tts 실패({type(e).__name__}) → gTTS로 전환합니다.")
                self.engine = "gtts"
        _gtts(text, self.lang, out)


# ---------------------------------------------------------------- 유틸
def run(cmd: list[str]) -> None:
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                       errors="replace", **NO_WINDOW)
    if r.returncode != 0:
        sys.exit(f"ffmpeg 오류:\n{' '.join(cmd)}\n{r.stderr[-2000:]}")


def duration(path: Path) -> float:
    r = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(path)],
        capture_output=True, text=True, check=True, **NO_WINDOW,
    )
    return float(json.loads(r.stdout)["format"]["duration"])


def load_font(size: int, custom: str | None) -> ImageFont.FreeTypeFont:
    for p in ([custom] if custom else []) + FONT_CANDIDATES:
        if p and Path(p).exists():
            return ImageFont.truetype(p, size)
    sys.exit("한글 폰트를 찾지 못했습니다. --font 로 .ttf 경로를 지정하세요.")


def wrap(draw: ImageDraw.ImageDraw, text: str, font, max_w: int) -> list[str]:
    """한글은 띄어쓰기 단위, 너무 긴 단어는 글자 단위로 줄바꿈."""
    lines, cur = [], ""
    for word in text.split(" "):
        trial = f"{cur} {word}".strip()
        if draw.textlength(trial, font=font) <= max_w:
            cur = trial
            continue
        if cur:
            lines.append(cur)
        cur = ""
        for ch in word:
            if draw.textlength(cur + ch, font=font) > max_w and cur:
                lines.append(cur)
                cur = ""
            cur += ch
    if cur:
        lines.append(cur)
    return lines


# ---------------------------------------------------------------- 화면 그리기
def background_source(scene: Scene, size: tuple[int, int], default_color: str) -> Image.Image:
    """장면 배경의 원본 이미지 (이미지 파일 또는 그라데이션)."""
    w, h = size
    if scene.image:
        return Image.open(scene.image).convert("RGB")
    c1 = ImageColor.getrgb(scene.color or default_color)
    c2 = tuple(max(0, int(v * 0.45)) for v in c1)
    grad = Image.new("RGB", (1, h))
    for y in range(h):
        t = y / (h - 1)
        grad.putpixel((0, y), tuple(int(a + (b - a) * t) for a, b in zip(c1, c2)))
    return grad.resize((w, h))


def render_overlay(size: tuple[int, int], text: str, title: bool, font_path: str | None) -> Image.Image:
    """자막(또는 제목) 글자만 그린 투명 레이어."""
    w, h = size
    img = Image.new("RGBA", size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    short = min(w, h)
    font = load_font(int(short * (0.085 if title else 0.055)), font_path)
    lines = wrap(draw, text, font, int(w * 0.84))
    lh = int(font.size * 1.35)
    block_h = lh * len(lines)

    if title:
        y0 = (h - block_h) // 2
        # 제목 뒤를 은은하게 어둡게 (밝은 그림 위에서도 잘 보이도록)
        shade = Image.new("RGBA", size, (0, 0, 0, 0))
        ImageDraw.Draw(shade).rectangle([0, y0 - lh, w, y0 + block_h + lh // 2], fill=(0, 0, 0, 90))
        img = Image.alpha_composite(img, shade)
    else:
        y0 = int(h * (0.70 if h > w else 0.78)) - block_h // 2
        pad = int(font.size * 0.6)
        widest = max(draw.textlength(l, font=font) for l in lines)
        ImageDraw.Draw(img).rounded_rectangle(
            [(w - widest) / 2 - pad, y0 - pad, (w + widest) / 2 + pad, y0 + block_h + pad * 0.6],
            radius=pad, fill=(0, 0, 0, 150),
        )
    draw = ImageDraw.Draw(img)
    stroke = max(2, font.size // 14)
    for i, line in enumerate(lines):
        tw = draw.textlength(line, font=font)
        draw.text(((w - tw) / 2, y0 + i * lh), line, font=font, fill="white",
                  stroke_width=stroke, stroke_fill="black")
    return img


# ---------------------------------------------------------------- 영상 조립
def srt_time(t: float) -> str:
    ms = int(round(t * 1000))
    return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02},{ms % 1000:03}"


@dataclass
class Cue:
    scene: int
    start: float
    end: float
    overlay: Image.Image


def render_video(cues: list[Cue], scene_spans: list[tuple[float, float]], bgs: list,
                 total: float, size: tuple[int, int], audio: Path, out: Path,
                 transition: float, text_fade: float) -> None:
    """프레임을 하나씩 그려 ffmpeg로 바로 인코딩."""
    from motion import put_overlay

    w, h = size
    n_frames = math.ceil(total * FPS)
    half = transition / 2
    rise = int(min(w, h) * 0.02)
    proc = subprocess.Popen(
        ["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
         "-s", f"{w}x{h}", "-r", str(FPS), "-i", "-", "-i", str(audio),
         "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart", str(out)],
        stdin=subprocess.PIPE, **NO_WINDOW,
    )

    def bg_at(i: int, t: float) -> Image.Image:
        s, e = scene_spans[i]
        # 전환 구간까지 포함해 움직임이 이어지도록 진행도 계산
        return bgs[i].frame((t - (s - half)) / max(1e-6, (e - s) + transition))

    ci = 0
    cache_key, cache_bytes = None, None
    for f in range(n_frames):
        t = f / FPS
        while ci + 1 < len(cues) and t >= cues[ci + 1].start:
            ci += 1
        cue = cues[ci]
        si = cue.scene

        # 배경 (+ 장면 전환 크로스페이드)
        blend = None
        s, e = scene_spans[si]
        if transition > 0 and si + 1 < len(scene_spans) and t > e - half:
            blend = (si + 1, (t - (e - half)) / transition)
        elif transition > 0 and si > 0 and t < s + half:
            blend = (si - 1, 0.5 - (t - s) / transition)  # 이전 장면 비중

        appear = (t - cue.start) / text_fade if text_fade > 0 else 1.0
        static = bgs[si].kind == "none" and blend is None and appear >= 1.0
        if static and cache_key == ci:
            proc.stdin.write(cache_bytes)
            continue

        base = bg_at(si, t)
        if blend:
            other, a = blend  # a: 다른 장면이 섞이는 비율 (경계에서 0.5)
            base = Image.blend(base, bg_at(other, t), min(1.0, max(0.0, a)))
        frame = put_overlay(base.convert("RGBA"), cue.overlay, min(1.0, appear), rise)
        data = frame.convert("RGB").tobytes()
        if static:
            cache_key, cache_bytes = ci, data
        proc.stdin.write(data)
        if f % (FPS * 5) == 0:
            print(f"\r  영상 렌더링 {f / n_frames * 100:5.1f}%", end="", flush=True)
    proc.stdin.close()
    if proc.wait() != 0:
        sys.exit("ffmpeg 인코딩 오류")
    print("\r  영상 렌더링 100.0%")


def build(args: argparse.Namespace) -> None:
    from motion import MovingBackground, pick_motion

    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        sys.exit("ffmpeg가 필요합니다. https://ffmpeg.org 에서 설치하세요.")

    script = parse_script(Path(args.script))
    size = SIZES[args.format]
    tts = TTS(args.engine, args.voice, args.lang)
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    total = sum(len(s.sentences) for s in script.scenes)

    # AI 장면 이미지 생성 (음성보다 먼저 해 두면 실패 시 빨리 알 수 있음)
    targets = [
        (i, sc) for i, sc in enumerate(script.scenes)
        if sc.ai_prompt is not None
        or (args.auto_images and not sc.image and not sc.color)
    ]
    if targets:
        from image_gen import make_generator, scene_image

        gen = make_generator(args.image_engine)
        img_dir = Path(args.image_dir) if args.image_dir else out.parent / f"{out.stem}_images"
        print(f"AI 이미지 {len(targets)}장 → {img_dir}")
        for k, (i, sc) in enumerate(targets, 1):
            print(f"[이미지 {k}/{len(targets)}] 장면 {i + 1}")
            sc.image = scene_image(
                gen, sc.ai_prompt or sc.text, args.image_style, size,
                args.seed + i, img_dir / f"scene_{i + 1:02}.png", args.regen_images)
        print()

    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp = Path(tmp_dir)
        cues: list[Cue] = []
        spans: list[tuple[float, float]] = []
        wavs, srt, t, n = [], [], 0.0, 0

        # 1) 음성 합성 → 타임라인 확정
        for si, scene in enumerate(script.scenes):
            scene_start = t
            for sent in scene.sentences:
                n += 1
                print(f"[음성 {n}/{total}] {sent}")
                raw = tmp / f"a{n}.mp3"
                tts.synth(sent, raw)
                wav = tmp / f"a{n:04}.wav"
                af = f"atempo={args.speed},apad=pad_dur={GAP_SEC}"
                if scene.is_title:
                    af += ",adelay=300|300"
                run(["ffmpeg", "-y", "-i", str(raw), "-af", af, "-ar", "44100", "-ac", "2", str(wav)])
                dur = duration(wav)
                wavs.append(wav)
                cues.append(Cue(si, t, t + dur, render_overlay(size, sent, scene.is_title, args.font)))
                if not scene.is_title:
                    srt.append(f"{len(srt) + 1}\n{srt_time(t)} --> {srt_time(t + dur - GAP_SEC)}\n{sent}\n")
                t += dur
            spans.append((scene_start, t))

        # 2) 음성 이어 붙이기
        concat_list = tmp / "audio.txt"
        concat_list.write_text("".join(f"file '{w.as_posix()}'\n" for w in wavs), encoding="utf-8")
        voice = tmp / "voice.wav"
        run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(concat_list), "-c", "copy", str(voice)])

        # 3) 배경음악 섞기 (음성 아래로 깔고 끝부분 페이드아웃)
        audio = voice
        if args.bgm:
            audio = tmp / "mixed.wav"
            fade_st = max(0.0, t - 2)
            run([
                "ffmpeg", "-y", "-i", str(voice), "-stream_loop", "-1", "-i", args.bgm,
                "-filter_complex",
                f"[1:a]volume={args.bgm_volume},afade=t=out:st={fade_st:.2f}:d=2[m];"
                f"[0:a][m]amix=inputs=2:duration=first:dropout_transition=0:normalize=0[a]",
                "-map", "[a]", "-t", f"{t:.3f}", str(audio),
            ])

        # 4) 움직이는 배경 + 자막으로 프레임 렌더링
        bgs = [
            MovingBackground(background_source(sc, size, args.bg_color), size,
                             pick_motion(args.motion, i, bool(sc.image)), args.motion_strength)
            for i, sc in enumerate(script.scenes)
        ]
        print(f"\n움직임: {', '.join(b.kind for b in bgs)}")
        render_video(cues, spans, bgs, t, size, audio, out,
                     args.transition, args.text_fade)

    out.with_suffix(".srt").write_text("\n".join(srt), encoding="utf-8")
    print(f"\n완료: {out}  ({duration(out):.1f}초)\n자막: {out.with_suffix('.srt')}")


def main() -> None:
    p = argparse.ArgumentParser(description="대본 → 음성 자동 삽입 영상 생성기")
    p.add_argument("script", help="대본 텍스트 파일 (UTF-8)")
    p.add_argument("-o", "--output", default="output.mp4", help="결과 영상 경로")
    p.add_argument("--format", choices=SIZES, default="shorts",
                   help="shorts(9:16, 기본) / landscape(16:9) / square(1:1)")
    p.add_argument("--engine", choices=["edge", "gtts"], default="edge",
                   help="음성 엔진: edge(자연스러움, 기본) / gtts. edge 실패 시 자동으로 gtts 사용")
    p.add_argument("--voice", default="ko-KR-SunHiNeural",
                   help="edge 음성 (여: ko-KR-SunHiNeural, 남: ko-KR-InJoonNeural, ko-KR-HyunsuNeural)")
    p.add_argument("--lang", default="ko", help="gTTS 언어 코드 (기본 ko)")
    p.add_argument("--speed", type=float, default=1.0, help="말 속도 배율 (0.5~2.0, 기본 1.0)")
    p.add_argument("--bg-color", default="#2b4a7a", help="이미지 없는 장면의 기본 배경색")
    p.add_argument("--bgm", help="배경음악 파일 (선택)")
    p.add_argument("--bgm-volume", type=float, default=0.12, help="배경음악 볼륨 (기본 0.12)")
    p.add_argument("--font", help="자막 폰트 .ttf/.ttc 경로 (선택)")
    m = p.add_argument_group("움직임 효과")
    m.add_argument("--motion", default="auto",
                   choices=["auto", "zoom", "pan", "none", "zoom_in", "zoom_out",
                            "pan_left", "pan_right", "pan_up", "pan_down"],
                   help="배경 움직임: auto(장면마다 확대/축소/이동을 번갈아, 기본) / zoom / pan / none 등")
    m.add_argument("--motion-strength", type=float, default=0.15,
                   help="움직임 크기 (확대 비율, 기본 0.15 = 15%%)")
    m.add_argument("--transition", type=float, default=0.6,
                   help="장면 전환 크로스페이드 길이(초), 0이면 바로 전환 (기본 0.6)")
    m.add_argument("--text-fade", type=float, default=0.25,
                   help="자막이 나타나는 애니메이션 길이(초), 0이면 즉시 (기본 0.25)")
    g = p.add_argument_group("AI 이미지")
    g.add_argument("--auto-images", action="store_true",
                   help="배경을 지정하지 않은 모든 장면에 AI 이미지를 자동 생성")
    g.add_argument("--image-engine", choices=["pollinations", "openai"], default="pollinations",
                   help="pollinations(무료, 기본) / openai(OPENAI_API_KEY 필요)")
    g.add_argument("--image-style", default="cinematic photo, soft natural lighting, high detail",
                   help="모든 이미지에 붙는 그림체 (예: 'watercolor illustration', 'anime style')")
    g.add_argument("--image-dir", help="생성 이미지 저장 폴더 (기본: <결과파일이름>_images)")
    g.add_argument("--regen-images", action="store_true",
                   help="저장된 이미지를 무시하고 새로 생성")
    g.add_argument("--seed", type=int, default=42, help="이미지 시드 (바꾸면 다른 그림)")
    args = p.parse_args()
    if not 0.5 <= args.speed <= 2.0:
        p.error("--speed 는 0.5 ~ 2.0 사이여야 합니다.")
    build(args)


if __name__ == "__main__":
    main()
