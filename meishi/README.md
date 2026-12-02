# 月待ルフラン 名刺

作家・月待ルフランの名刺の入稿データと、その元データ一式です。表面だけが違う2種類（A：顔画像あり／B：顔画像なし）があり、裏面は共通です。

![A・Bの表と裏の一覧](dist/preview/overview.png)

## 入稿するファイル

| 用途 | A（顔画像あり） | B（顔画像なし） |
|---|---|---|
| 印刷会社への入稿（基本はこれ） | [`meishi_A-face_cmyk.pdf`](dist/print/meishi_A-face_cmyk.pdf) | [`meishi_B-noface_cmyk.pdf`](dist/print/meishi_B-noface_cmyk.pdf) |
| トンボ付きのデータを求められたとき | [`meishi_A-face_cmyk_tombo.pdf`](dist/print/meishi_A-face_cmyk_tombo.pdf) | [`meishi_B-noface_cmyk_tombo.pdf`](dist/print/meishi_B-noface_cmyk_tombo.pdf) |
| RGBでの入稿を勧める印刷会社、家庭用プリンター | [`meishi_A-face_rgb.pdf`](dist/print/meishi_A-face_rgb.pdf) | [`meishi_B-noface_rgb.pdf`](dist/print/meishi_B-noface_rgb.pdf) |

- どのPDFも2ページで、1ページ目が表、2ページ目が裏です。注文は両面カラー（表裏とも4色）です。
- 用紙サイズは97×61mm（仕上がり91×55mm＋塗り足し3mm）です。トンボ付きは137×101mmの用紙の中央に置いてあります。

## 仕様

| 項目 | 内容 |
|---|---|
| 仕上がり | 91×55mm（日本の標準的な名刺の大きさ）、塗り足し3mm |
| 文字の位置 | すべて仕上がり線から4mm以上内側（表は最小6.37mm、裏は最小4.00mm） |
| 文字 | すべてアウトライン化済み（PDFにフォントを含まない） |
| CMYK変換 | Ghostscript 10.02.1 の標準プロファイル（Artifex CMYK SWOP Profile） |
| 総インキ量 | 最大296.9%（上限の目安320%を下回る） |
| QRコード | CMYK版はスミ（K版）1色・K100%。縮小とぼかしを加えた画像でも `https://x.com/tukimatirefrain` と読めることを確認 |
| 画像の実効解像度 | アイコン953ppi、渦の切り抜き402ppi、裏面の絵350ppi、QRコード1243ppi |

44項目の検査結果は [`dist/preflight.md`](dist/preflight.md) にあります。

## デザイン

- **表**は白地に藍（#1b1f45）の1色です。Xアイコンの右下にある「三日月・満月・三日月」の印を図形に起こし、満月の円の中だけを版で替えています。Aはアイコンそのもの、Bはヘッダーにあるゴッホ『星月夜』の渦です。
- 筆名は縦組みの明朝（しっぽり明朝B1）です。肩書「作家」を右肩に小さく添え、欧文表記「Tsukimachi Refrain」（EB Garamond）を下に置いています。
- **裏**はXヘッダーの中央にある『星月夜』です。文字を置く左側に藍を重ね、受賞歴・作品名・XのQRコード・アカウント名をまとめています。絵の右上の月が、表の月の印と対になります。

## 載せた情報

| 項目 | 表記 |
|---|---|
| 筆名 | 月待ルフラン／Tsukimachi Refrain |
| 肩書 | 作家 |
| 受賞歴 | 第一回Nola原作大賞　大賞受賞『虫めづる姫君の死因究明録』 |
| X | @tukimatirefrain（QRコードは作者のXアカウントから書き出したもの） |

受賞歴の表記は、主催の株式会社indentによる[受賞作品の発表（2026年3月30日）](https://indent.co.jp/news/8746fi)に合わせています（「第一回」は漢数字、「Nola原作大賞」は空白なし）。

## 使った素材

画像生成は使っていません。使ったのは作者から受け取った次の3点と、コードで描いた図形だけです。

| 素材 | 使った場所 |
|---|---|
| Xのアイコン | Aの表の満月 |
| Xのヘッダー中央にあるゴッホ『星月夜』（1889年。ゴッホは1890年没で、絵はパブリックドメイン） | Bの表の満月、裏面 |
| XのQRコード | 裏面 |

- 三日月と満月のふちの線は、SVGの図形として描いています。
- 画像に加えた処理は、縮小・切り抜き・藍色との重ね合わせだけです（[`tools/prepare_assets.py`](tools/prepare_assets.py)）。受け取った素材は [`assets/source/`](assets/source/) に手を加えずに置いてあります。
- 書体はしっぽり明朝B1とEB Garamondで、どちらも SIL Open Font License 1.1 です。

## 色について

- CMYK版は、RGBで組んだデータを上のプロファイルでCMYKに変換しています。日本の印刷会社が標準にしている Japan Color とは条件が違うため、刷り上がりの色は画面と少し変わります。とくに『星月夜』の青は落ち着いた色になります。変換後の見え方の目安は [`dist/preview/proof-cmyk_back.png`](dist/preview/proof-cmyk_back.png) などで確かめられます。
- 印刷会社がRGBでの入稿を受け付け、自社の印刷条件で変換してくれる場合は、RGB版で入稿する手もあります。その場合、QRコードは4色を重ねた黒で刷られます。

## 用紙と加工

- 用紙はマットコート紙の厚手（220kg前後）が向いています。表の細い明朝と、裏の濃い夜空のどちらも安定して刷れます。
- 加工は、裏面だけにマットPPをかけると、濃い面のこすれと指紋を防げます。

## 作り直すとき

```sh
npm install
npm install --no-save playwright && npx playwright install chromium   # Playwright がなければ
npm run build
```

- ほかに必要なもの：Python 3（Pillow・numpy・pikepdf）、Ghostscript、poppler-utils（pdftoppm・pdffonts・pdfinfo・pdfimages）。
- 文字を変えるときは、表は [`src/front.html`](src/front.html)、裏は [`src/back.html`](src/back.html) を編集します。
- ブラウザで `src/front.html?v=a&guides` を開くと、仕上がり線と安全域を重ねて確認できます（Bは `v=b`、裏は `src/back.html?guides`）。
- `npm run build` は `dist/` を作り直し、検査結果を `dist/preflight.md` に書き出します。不合格の項目が1つでもあると、終了コード1で終わります。

## フォルダ

```text
assets/source/   作者から受け取った素材（手を加えない）
assets/build/    書き出し用に縮小・切り抜きした画像（tools/prepare_assets.py が作る）
src/             名刺の組版（HTML・CSS）
tools/           書き出しと検査の手順
dist/print/      入稿用のPDF
dist/preview/    確認用の画像（350dpi）と一覧
```
