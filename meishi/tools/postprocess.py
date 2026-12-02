#!/usr/bin/env python3
"""書き出しの後処理と検査（tools/build.cjs から呼ぶ）。

  fix-boxes <pdf> <w_mm> <h_mm> <offset_mm>
                              用紙サイズを正確な値にそろえ、仕上がり線（TrimBox）と塗り足し線（BleedBox）を書き込む。
                              Chromium のPDFは用紙サイズが1/300インチ単位に丸められるため、内容を左上基準のまま
                              ずらさずに、用紙だけを正しい寸法に作り直す
  qr-gray <pdf>               CMYK版のPDFで、QRコードの画像をスミ（K版）1色のグレー画像に差し替える
  set-title <pdf> <title>     文書のタイトル（情報辞書とXMPの両方）を書き換える。Ghostscript で表裏をまとめると
                              最後に読んだ面（裏）のタイトルが残るため、ファイルの中身に合った名前にする
  inks <tiff> <x0> <y0> <x1> <y1>
                              tiff32nc で描いたCMYK画像から、総インキ量（TAC）の最大値と、
                              指定範囲（mm、キャンバス座標）のC/M/Y/Kの最大値を返す
  crop <png> <out> <dpi> <offset_mm>
                              PNGを仕上がりサイズ（91×55mm）に切り抜く。offset_mm は用紙端から仕上がり線までの距離
  phone <png> <out>           スマートフォンで少し離れて撮った状態に近づけた画像（縮小＋ぼかし）を作る
結果は JSON で標準出力に書く。
"""
import json
import sys
import zlib
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

ROOT = Path(__file__).resolve().parent.parent
QR_SOURCE = ROOT / "assets" / "build" / "x-qr.png"
MM_PER_INCH = 25.4
PT_PER_MM = 72 / MM_PER_INCH
TRIM_MM = (91.0, 55.0)
CANVAS_MM = (97.0, 61.0)
BLEED_MM = 3.0


def fix_boxes(pdf_path: str, w_mm: float, h_mm: float, offset_mm: float) -> dict:
    import pikepdf

    W, H = w_mm * PT_PER_MM, h_mm * PT_PER_MM
    o = offset_mm * PT_PER_MM
    bleed = [o, o, o + CANVAS_MM[0] * PT_PER_MM, o + CANVAS_MM[1] * PT_PER_MM]
    b = BLEED_MM * PT_PER_MM
    trim = [bleed[0] + b, bleed[1] + b, bleed[2] - b, bleed[3] - b]
    shifts = []
    with pikepdf.open(pdf_path, allow_overwriting_input=True) as pdf:
        for page in pdf.pages:
            x0, y0, x1, y1 = [float(v) for v in page.MediaBox]
            if abs(x0) > 1e-6 or abs(y0) > 1e-6:
                raise SystemExit(f"想定外の MediaBox: {page.MediaBox}")
            dy = H - y1   # 左上を基準に描かれているので、上端をそろえるために縦だけずらす
            page.contents_add(pikepdf.Stream(pdf, f"q 1 0 0 1 0 {dy:.4f} cm\n".encode()), prepend=True)
            page.contents_add(pikepdf.Stream(pdf, b"\nQ\n"), prepend=False)
            box = pikepdf.Array([0, 0, round(W, 4), round(H, 4)])
            page.MediaBox = box
            page.CropBox = box
            page.BleedBox = pikepdf.Array([round(v, 4) for v in bleed])
            page.TrimBox = pikepdf.Array([round(v, 4) for v in trim])
            shifts.append(round(dy, 4))
        pdf.save(pdf_path)
    return {"pdf": pdf_path, "dy_pt": shifts}


def qr_gray(pdf_path: str) -> dict:
    import pikepdf

    qr = Image.open(QR_SOURCE).convert("L")
    data = qr.tobytes()
    replaced = 0
    with pikepdf.open(pdf_path, allow_overwriting_input=True) as pdf:
        for obj in pdf.objects:
            if not isinstance(obj, pikepdf.Stream):
                continue
            if obj.get("/Subtype") != "/Image":
                continue
            if int(obj.get("/Width", 0)) != qr.width or int(obj.get("/Height", 0)) != qr.height:
                continue
            # 差し替え前の画素が本当にQRコードか確かめる（明るさの分布が白黒の2値に近いこと）
            pix = pikepdf.PdfImage(obj).as_pil_image().convert("L")
            arr = np.asarray(pix, dtype=np.uint8)
            mid = np.count_nonzero((arr > 40) & (arr < 215)) / arr.size
            if mid > 0.02:
                continue
            obj.write(zlib.compress(data, 9), filter=pikepdf.Name.FlateDecode)
            obj.ColorSpace = pikepdf.Name.DeviceGray
            obj.BitsPerComponent = 8
            for key in ("/DecodeParms", "/Decode", "/SMask", "/Intent", "/Interpolate"):
                if key in obj:
                    del obj[key]
            replaced += 1
        pdf.save(pdf_path)
    return {"pdf": pdf_path, "replaced": replaced}


def set_title(pdf_path: str, title: str) -> dict:
    import pikepdf

    with pikepdf.open(pdf_path, allow_overwriting_input=True) as pdf:
        with pdf.open_metadata(set_pikepdf_as_editor=False) as meta:
            meta["dc:title"] = title
        pdf.docinfo["/Title"] = title
        pdf.save(pdf_path)
    return {"pdf": pdf_path, "title": title}


def inks(tiff_path: str, x0: float, y0: float, x1: float, y1: float) -> dict:
    im = Image.open(tiff_path)
    if im.mode != "CMYK":
        raise SystemExit(f"CMYKのTIFFではありません: {im.mode}")
    dpi = float(im.info.get("dpi", (300, 300))[0])
    a = np.asarray(im, dtype=np.float32) / 255.0 * 100.0
    tac = a.sum(axis=2)
    to_px = lambda mm: int(round(mm / MM_PER_INCH * dpi))
    region = a[to_px(y0):to_px(y1), to_px(x0):to_px(x1)]
    return {
        "tiff": tiff_path,
        "dpi": dpi,
        "tac_max": round(float(tac.max()), 1),
        "tac_p999": round(float(np.percentile(tac, 99.9)), 1),
        "region_max": {ch: round(float(region[..., i].max()), 1) for i, ch in enumerate("CMYK")},
    }


def crop(png: str, out: str, dpi: float, offset_mm: float) -> dict:
    im = Image.open(png).convert("RGB")
    px = lambda mm: mm / MM_PER_INCH * dpi
    box = (round(px(offset_mm)), round(px(offset_mm)),
           round(px(offset_mm + TRIM_MM[0])), round(px(offset_mm + TRIM_MM[1])))
    im.crop(box).save(out, dpi=(dpi, dpi), optimize=True)
    return {"out": out, "size": [box[2] - box[0], box[3] - box[1]]}


def phone(png: str, out: str) -> dict:
    # 350dpiの画像を約110dpi相当まで縮小し、手ぶれ程度のぼかしを加える
    im = Image.open(png).convert("RGB")
    small = im.resize((round(im.width * 0.32), round(im.height * 0.32)), Image.BILINEAR)
    small.filter(ImageFilter.GaussianBlur(0.7)).save(out)
    return {"out": out, "size": list(small.size)}


def main() -> None:
    cmd, *args = sys.argv[1:]
    if cmd == "fix-boxes":
        res = fix_boxes(args[0], *map(float, args[1:4]))
    elif cmd == "qr-gray":
        res = qr_gray(args[0])
    elif cmd == "set-title":
        res = set_title(args[0], args[1])
    elif cmd == "inks":
        res = inks(args[0], *map(float, args[1:5]))
    elif cmd == "crop":
        res = crop(args[0], args[1], float(args[2]), float(args[3]))
    elif cmd == "phone":
        res = phone(args[0], args[1])
    else:
        raise SystemExit(f"unknown command: {cmd}")
    print(json.dumps(res, ensure_ascii=False))


if __name__ == "__main__":
    main()
