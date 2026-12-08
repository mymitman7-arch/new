"""AI 장면 이미지 생성.

엔진
- pollinations : 무료, API 키 불필요 (무료는 IP당 약 45초에 1장 → 자동으로 기다렸다가 재시도).
                 POLLINATIONS_API_KEY 환경변수가 있으면 제한 없이 빠르게 생성.
- openai       : OPENAI_API_KEY 환경변수 필요 (gpt-image-1). 한국어 이해도가 높고 품질이 좋음.

한국어 대본은 먼저 영어 그림 프롬프트로 바꾼 뒤 이미지를 만듭니다.
"""

from __future__ import annotations

import base64
import io
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from PIL import Image

UA = {"User-Agent": "video-voice-maker/1.0"}
PROMPT_SYSTEM = (
    "You turn a Korean video narration line into ONE concise English prompt for an "
    "image generator (max 45 words). Describe a single concrete visual scene that "
    "illustrates the meaning. Never include written words, letters, captions or signs "
    "in the image. Output only the prompt."
)


def _request(url: str, data: dict | None = None, headers: dict | None = None,
             timeout: int = 180) -> bytes:
    body = json.dumps(data).encode() if data is not None else None
    h = {**UA, **(headers or {})}
    if body is not None:
        h["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=body, headers=h)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


# ---------------------------------------------------------------- 프롬프트 만들기
def to_image_prompt(text: str, style: str) -> str:
    """한국어 장면 문장 → 영어 이미지 프롬프트. 실패하면 원문을 그대로 사용."""
    english = None
    if re.search(r"[가-힣]", text):
        msgs = [{"role": "system", "content": PROMPT_SYSTEM}, {"role": "user", "content": text}]
        if os.environ.get("OPENAI_API_KEY"):
            url, body = "https://api.openai.com/v1/chat/completions", {"model": "gpt-4o-mini"}
            headers = {"Authorization": f"Bearer {os.environ['OPENAI_API_KEY']}"}
        else:
            url, body, headers = "https://text.pollinations.ai/openai", {"model": "openai"}, {}
        for attempt in range(4):
            try:
                raw = _request(url, {**body, "messages": msgs}, headers, timeout=60)
                english = json.loads(raw)["choices"][0]["message"]["content"].strip().strip('"')
                break
            except Exception as e:  # 사용 제한이면 잠시 후 재시도, 끝내 실패해도 생성은 계속
                if attempt < 3:
                    time.sleep(8 * (attempt + 1))
                    continue
                print(f"  ! 프롬프트 번역 실패({type(e).__name__}) → 원문으로 생성합니다.")
    base = english or text
    return (f"{base}, {style}, people fully clothed in modest everyday clothes, "
            "family-friendly, no text, no letters, no watermark")


# ---------------------------------------------------------------- 생성기
class PollinationsGenerator:
    WATERMARK_CROP = 0.06  # 무료 이미지 오른쪽 아래 로고 부분을 잘라냄

    def __init__(self, model: str = "flux"):
        self.key = os.environ.get("POLLINATIONS_API_KEY")
        self.model = model

    def generate(self, prompt: str, size: tuple[int, int], seed: int) -> Image.Image:
        w, h = size
        scale = 1024 / max(w, h)  # 긴 변 1024 정도로 요청 (나중에 영상 크기로 확대)
        rw, rh = int(w * scale) // 8 * 8, int(h * scale / (1 - self.WATERMARK_CROP)) // 8 * 8
        params = {"width": rw, "height": rh, "seed": seed, "nologo": "true",
                  "model": self.model, "enhance": "false", "safe": "true"}
        url = ("https://image.pollinations.ai/prompt/" + urllib.parse.quote(prompt)
               + "?" + urllib.parse.urlencode(params))
        headers = {"Authorization": f"Bearer {self.key}"} if self.key else {}

        for attempt in range(8):
            try:
                data = _request(url, headers=headers)
                img = Image.open(io.BytesIO(data)).convert("RGB")
                cut = int(img.height * self.WATERMARK_CROP)
                return img.crop((0, 0, img.width, img.height - cut))
            except urllib.error.HTTPError as e:
                msg = e.read().decode("utf-8", "ignore")
                if e.code in (402, 429, 500, 502, 503) and attempt < 7:
                    m = re.search(r"Retry after (\d+)", msg)
                    wait = int(m.group(1)) + 2 if m else 20
                    print(f"  … 무료 사용 제한/일시 오류로 {wait}초 기다립니다.")
                    time.sleep(wait)
                    continue
                raise RuntimeError(f"Pollinations 오류 {e.code}: {msg[:300]}") from e
            except (urllib.error.URLError, TimeoutError, OSError) as e:
                if attempt < 7:
                    time.sleep(10)
                    continue
                raise RuntimeError(f"Pollinations 접속 실패: {e}") from e
        raise RuntimeError("이미지 생성 재시도 횟수를 넘었습니다.")


class OpenAIGenerator:
    def __init__(self):
        self.key = os.environ.get("OPENAI_API_KEY")
        if not self.key:
            raise SystemExit("OpenAI 엔진은 OPENAI_API_KEY 환경변수가 필요합니다.")

    def generate(self, prompt: str, size: tuple[int, int], seed: int) -> Image.Image:
        w, h = size
        api_size = "1024x1536" if h > w else "1536x1024" if w > h else "1024x1024"
        raw = _request(
            "https://api.openai.com/v1/images/generations",
            {"model": "gpt-image-1", "prompt": prompt, "size": api_size, "n": 1},
            {"Authorization": f"Bearer {self.key}"}, timeout=300)
        b64 = json.loads(raw)["data"][0]["b64_json"]
        return Image.open(io.BytesIO(base64.b64decode(b64))).convert("RGB")


def make_generator(engine: str):
    return OpenAIGenerator() if engine == "openai" else PollinationsGenerator()


# ---------------------------------------------------------------- 캐시 포함 생성
def scene_image(gen, text: str, style: str, size: tuple[int, int], seed: int,
                out_path: Path, regenerate: bool = False) -> Path:
    """이미 만든 이미지가 있으면 재사용. 지우거나 직접 바꿔 넣으면 그대로 반영됨."""
    if out_path.exists() and not regenerate:
        print(f"  · 기존 이미지 사용: {out_path.name}")
        return out_path
    prompt = to_image_prompt(text, style)
    print(f"  🎨 이미지 생성 중: {prompt[:90]}{'…' if len(prompt) > 90 else ''}")
    img = gen.generate(prompt, size, seed)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path)
    with open(out_path.parent / "prompts.txt", "a", encoding="utf-8") as f:
        f.write(f"{out_path.name}\t{prompt}\n")
    return out_path
