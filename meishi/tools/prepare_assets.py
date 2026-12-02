#!/usr/bin/env python3
"""名刺に使う画像を、作者から受け取った素材（assets/source/）から作って assets/build/ に置く。

画像生成は使わない。ここで行うのは、受け取った素材の「縮小・切り抜き・単色との重ね合わせ」だけ。

- avatar.jpg     … Xアイコン（2048px）を、表の満月（直径24mm）に足りる解像度へ縮小（A：顔画像あり）
- moon-sky.jpg   … Xヘッダー中央「星月夜」の大きな渦の部分を正方形で切り抜き（B：顔画像なし。拡大縮小なし）
- back.jpg       … 同じ「星月夜」を裏面の塗り足し込みサイズ（97×61mm）で切り抜き、
                   文字を置く左側に藍色のベールを重ねて1枚に焼き込んだもの
- x-qr.png       … 作者のXのQRコードをグレースケールで保存し直したもの。模様は1画素も変えない
                   （CMYK変換でスミ（K版）1色になるようにするため）
"""
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "assets" / "source"
OUT = ROOT / "assets" / "build"

MM_PER_INCH = 25.4
DPI = 350  # 印刷用の目安解像度

CANVAS_MM = (97.0, 61.0)  # 仕上がり91×55mm＋塗り足し3mm
MOON_DIAMETER_MM = 24.0   # 表の満月の直径（src/front.html の MARK.R × 2 と同じ値にする）

# ヘッダー（2500×1000px）の中で「星月夜」が占める範囲（px）。
# 左右の別作品との境目の黒い線（x=615〜620、1881〜1888）を含めないよう、内側に数px寄せてある。
STARRY_NIGHT_BOX = (626, 0, 1870, 1000)

# Bの満月に入れる、渦の中心と半径（ヘッダー上のpx）
SWIRL = (1262, 300, 190)

# 裏面の文字を置く左側に重ねる藍色（--night と同じ #1b1f45）と、その濃さの変化（キャンバス左端からのmm, 不透明度）
NIGHT = (0x1B, 0x1F, 0x45)
VEIL_STOPS = [(0.0, 0.93), (40.0, 0.93), (56.0, 0.55), (74.0, 0.0), (97.0, 0.0)]


def px(mm: float, dpi: int = DPI) -> int:
    return round(mm / MM_PER_INCH * dpi)


def make_avatar() -> None:
    icon = Image.open(SRC / "icon.jpg").convert("RGB")
    size = 900  # 直径24mmの円で約950dpi。これ以上は印刷で差が出ない
    icon.resize((size, size), Image.LANCZOS).save(OUT / "avatar.jpg", quality=95, subsampling=0)
    print(f"avatar.jpg: {icon.size[0]}px -> {size}px（直径{MOON_DIAMETER_MM:.0f}mmで {size / (MOON_DIAMETER_MM / MM_PER_INCH):.0f}dpi）")


def make_moon_sky() -> None:
    header = Image.open(SRC / "header.jpg").convert("RGB")
    cx, cy, r = SWIRL
    left, top, right, bottom = STARRY_NIGHT_BOX
    assert left <= cx - r and cx + r <= right and top <= cy - r and cy + r <= bottom, "渦の切り抜きが絵の外に出ています"
    crop = header.crop((cx - r, cy - r, cx + r, cy + r))
    crop.save(OUT / "moon-sky.jpg", quality=95, subsampling=0)
    print(f"moon-sky.jpg: {2 * r}px角（直径{MOON_DIAMETER_MM:.0f}mmで {2 * r / (MOON_DIAMETER_MM / MM_PER_INCH):.0f}dpi、拡大縮小なし）")


def veil_alpha(x_mm: float) -> float:
    for (x0, a0), (x1, a1) in zip(VEIL_STOPS, VEIL_STOPS[1:]):
        if x0 <= x_mm <= x1:
            return a0 + (a1 - a0) * (x_mm - x0) / (x1 - x0) if x1 > x0 else a1
    return VEIL_STOPS[-1][1]


def make_back() -> None:
    header = Image.open(SRC / "header.jpg").convert("RGB")
    left, top, right, _ = STARRY_NIGHT_BOX
    w = right - left
    h = round(w * CANVAS_MM[1] / CANVAS_MM[0])  # 97:61 に合わせ、絵の上端（空と月）から切り出す
    sky = header.crop((left, top, right, top + h))
    target = (px(CANVAS_MM[0]), px(CANVAS_MM[1]))
    sky = sky.resize(target, Image.LANCZOS)

    mask = Image.new("L", target)
    row = bytes(round(255 * veil_alpha((x + 0.5) / target[0] * CANVAS_MM[0])) for x in range(target[0]))
    mask.frombytes(row * target[1])
    night = Image.new("RGB", target, NIGHT)
    back = Image.composite(night, sky, mask)
    back.save(OUT / "back.jpg", quality=95, subsampling=0, dpi=(DPI, DPI))
    eff = w / (CANVAS_MM[0] / MM_PER_INCH)
    print(f"back.jpg: 切り抜き {w}x{h}px -> {target[0]}x{target[1]}px（元画像の実効解像度 {eff:.0f}dpi）")


def make_qr() -> None:
    qr = Image.open(SRC / "x-qr.png").convert("L")
    levels = [v for v, n in enumerate(qr.histogram()) if n]
    if not set(levels) <= {0, 255}:
        raise SystemExit(f"QRコードに中間調の画素があります: {levels[:10]}")
    qr.save(OUT / "x-qr.png")
    print(f"x-qr.png: {qr.size[0]}px（白黒2値のまま）")


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for stale in ("back-sky.jpg",):
        (OUT / stale).unlink(missing_ok=True)
    make_avatar()
    make_moon_sky()
    make_back()
    make_qr()


if __name__ == "__main__":
    main()
