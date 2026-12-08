"""장면 배경 움직임(켄 번스 효과)과 프레임 합성.

정지 이미지의 일부 영역을 시간에 따라 조금씩 옮기거나 키워서 잘라내는 방식입니다.
Image.transform(EXTENT)로 소수점 좌표까지 샘플링하므로 ffmpeg zoompan처럼 떨리지 않습니다.
"""

from __future__ import annotations

import math

from PIL import Image

# auto 모드에서 장면마다 돌아가며 쓰는 움직임
AUTO_CYCLE = ["zoom_in", "pan_right", "zoom_out", "pan_left", "zoom_in", "pan_up"]


def ease(p: float) -> float:
    """시작과 끝이 부드러운 곡선 (sine in-out)."""
    p = min(1.0, max(0.0, p))
    return 0.5 - 0.5 * math.cos(math.pi * p)


class MovingBackground:
    def __init__(self, src: Image.Image, size: tuple[int, int], kind: str, strength: float):
        self.size = size
        self.kind = kind
        self.zmax = 1.0 + strength
        w, h = size
        # 원본 이미지 안에서 화면 비율에 맞는 가장 큰 영역(cover-fit)
        sw, sh = src.size
        if sw / sh > w / h:
            bw, bh = sh * w / h, sh
        else:
            bw, bh = sw, sw * h / w
        self.cx, self.cy, self.bw, self.bh = sw / 2, sh / 2, bw, bh
        # 확대해서 쓰일 원본이 너무 작으면 미리 키워 두어 화질 저하를 줄임
        need = max(w / bw, h / bh) * self.zmax
        if need > 1.0:
            src = src.resize((round(sw * need), round(sh * need)), Image.LANCZOS)
            self.cx, self.cy, self.bw, self.bh = (v * need for v in (self.cx, self.cy, bw, bh))
        self.src = src
        self._static = None
        if kind == "none":
            self._static = self._render(1.0, 0.0, 0.0)

    def _render(self, zoom: float, dx: float, dy: float) -> Image.Image:
        bw, bh = self.bw / zoom, self.bh / zoom
        x0 = self.cx - bw / 2 + dx
        y0 = self.cy - bh / 2 + dy
        return self.src.transform(self.size, Image.EXTENT, (x0, y0, x0 + bw, y0 + bh),
                                  Image.BILINEAR)

    def frame(self, p: float) -> Image.Image:
        """p: 장면 진행도 0~1."""
        if self._static is not None:
            return self._static
        e = ease(p)
        z = self.zmax
        if self.kind == "zoom_in":
            return self._render(1.0 + (z - 1.0) * e, 0, 0)
        if self.kind == "zoom_out":
            return self._render(z - (z - 1.0) * e, 0, 0)
        # 이동: 확대된 상태에서 남는 여백만큼 움직임
        mx = (self.bw - self.bw / z) / 2
        my = (self.bh - self.bh / z) / 2
        if self.kind == "pan_right":
            return self._render(z, -mx + 2 * mx * e, 0)
        if self.kind == "pan_left":
            return self._render(z, mx - 2 * mx * e, 0)
        if self.kind == "pan_up":
            return self._render(z, 0, my - 2 * my * e)
        if self.kind == "pan_down":
            return self._render(z, 0, -my + 2 * my * e)
        raise ValueError(f"알 수 없는 움직임: {self.kind}")


def pick_motion(mode: str, index: int, has_image: bool) -> str:
    if mode == "none" or not has_image:  # 단색 배경은 움직여도 티가 안 나므로 고정
        return "none"
    if mode == "auto":
        return AUTO_CYCLE[index % len(AUTO_CYCLE)]
    if mode == "zoom":
        return "zoom_in" if index % 2 == 0 else "zoom_out"
    if mode == "pan":
        return "pan_right" if index % 2 == 0 else "pan_left"
    return mode


def put_overlay(base: Image.Image, overlay: Image.Image, appear: float, rise_px: int) -> Image.Image:
    """자막 오버레이를 합성. appear(0~1)에 따라 서서히 나타나며 아래에서 살짝 떠오름."""
    if appear >= 1.0:
        return Image.alpha_composite(base, overlay)
    a = ease(appear)
    dy = round(rise_px * (1 - a))
    moved = Image.new("RGBA", overlay.size, (0, 0, 0, 0))
    moved.paste(overlay, (0, dy))
    shown = Image.alpha_composite(base, moved)
    return Image.blend(base, shown, a)
