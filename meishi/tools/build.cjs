#!/usr/bin/env node
'use strict';
/**
 * 月待ルフラン 名刺 — 書き出しと検査
 *
 *   npm run build        （= python3 tools/prepare_assets.py && node tools/build.cjs）
 *
 * 必要なもの：Chromium入りの Playwright、Ghostscript（gs）、poppler-utils（pdftoppm など）、
 *             Python 3（Pillow・numpy・pikepdf）
 *
 * 出力（dist/）
 *   print/meishi_<版>_cmyk.pdf        入稿用。CMYK・文字はアウトライン化・塗り足し3mm・1ページ目が表、2ページ目が裏
 *   print/meishi_<版>_cmyk_tombo.pdf  同じ内容を、日本式トンボ付きの用紙（137×101mm）に配置したもの
 *   print/meishi_<版>_rgb.pdf         RGBのまま（RGB入稿を受け付ける印刷所・家庭用プリンター向け）
 *   preview/*.png                     仕上がりサイズの確認画像（350dpi）、CMYKでの見え方の目安、一覧
 *   preflight.json / preflight.md     検査結果
 *   <版> は A-face（顔画像あり）と B-noface（顔画像なし）
 */
const { chromium } = require('playwright');
const { execFileSync } = require('child_process');
const fs = require('fs');
const path = require('path');
const { PNG } = require('pngjs');
const jsQR = require('jsqr');

const ROOT = path.resolve(__dirname, '..');
const SRC = path.join(ROOT, 'src');
const WORK = path.join(ROOT, '.work');          // 中間ファイル（Gitには入れない）
const DIST = path.join(ROOT, 'dist');
const PRINT = path.join(DIST, 'print');
const PREVIEW = path.join(DIST, 'preview');

const PT = 72 / 25.4;
const CANVAS = { w: 97, h: 61 };
const BLEED = 3;
const TOMBO = 20;
const PREVIEW_DPI = 350;
const EXPECTED_QR = 'https://x.com/tukimatirefrain';
// 裏面のQRコードの内側（mm、キャンバス座標）。角丸の縁を避け、静かな余白の内側だけを測る
const QR_INNER = [8.5, 35.5, 25.5, 52.5];

const VARIANTS = [
  { id: 'A-face', v: 'a', name: 'A（顔画像あり）' },
  { id: 'B-noface', v: 'b', name: 'B（顔画像なし）' },
];

const run = (cmd, args) => execFileSync(cmd, args, { encoding: 'utf8', maxBuffer: 64 << 20 });
const py = (...args) => JSON.parse(run('python3', [path.join(__dirname, 'postprocess.py'), ...args]));
const fileUrl = (p, query) => 'file://' + p + (query ? '?' + query : '');
const rel = p => path.relative(ROOT, p);

function resetDir(dir) {
  fs.rmSync(dir, { recursive: true, force: true });
  fs.mkdirSync(dir, { recursive: true });
}

async function renderPdf(page, html, query, out) {
  await page.goto(fileUrl(path.join(SRC, html), query));
  await page.waitForSelector('body[data-ready="1"]', { timeout: 30000 });
  const boxes = await page.evaluate(() => window.__textBoxes || []);
  await page.pdf({ path: out, printBackground: true, preferCSSPageSize: true });
  return boxes;
}

// Ghostscript で表裏を1つのPDFにまとめ、文字をアウトライン化する（cmyk: true でCMYKに変換）
function pdfwrite(inputs, out, { cmyk, offset, title }) {
  const args = ['-q', '-dSAFER', '-dBATCH', '-dNOPAUSE', '-sDEVICE=pdfwrite', '-dCompatibilityLevel=1.6',
    '-dNoOutputFonts', '-dAutoRotatePages=/None',
    '-dDownsampleColorImages=false', '-dDownsampleGrayImages=false', '-dDownsampleMonoImages=false',
    '-dAutoFilterColorImages=false', '-dColorImageFilter=/FlateEncode',
    '-dAutoFilterGrayImages=false', '-dGrayImageFilter=/FlateEncode'];
  if (cmyk) args.push('-sColorConversionStrategy=CMYK', '-dProcessColorModel=/DeviceCMYK');
  args.push('-o', out, ...inputs);
  run('gs', args);
  // 用紙サイズを正確にし、仕上がり線・塗り足し線を書き込む
  const page = [CANVAS.w + 2 * offset, CANVAS.h + 2 * offset];
  py('fix-boxes', out, page[0], page[1], offset);
  // 表裏をまとめると裏面のタイトルが残るので、ファイルの中身に合った名前に書き換える
  py('set-title', out, title);
}

function gsRender(pdf, outPattern, device, dpi) {
  run('gs', ['-q', '-dSAFER', '-dBATCH', '-dNOPAUSE', `-sDEVICE=${device}`, `-r${dpi}`,
    '-dTextAlphaBits=4', '-dGraphicsAlphaBits=4', '-o', outPattern, pdf]);
}

function decodeQr(pngPath) {
  const png = PNG.sync.read(fs.readFileSync(pngPath));
  const r = jsQR(new Uint8ClampedArray(png.data), png.width, png.height);
  return r ? r.data : null;
}

function fontsIn(pdf) {
  const lines = run('pdffonts', [pdf]).trim().split('\n');
  return lines.slice(2).filter(Boolean);
}

function boxesIn(pdf) {
  const out = run('pdfinfo', ['-box', '-f', '1', '-l', '99', pdf]);
  const pages = {};
  for (const m of out.matchAll(/^Page\s+(\d+)\s+(MediaBox|TrimBox|BleedBox):\s+([\d.\s-]+)$/gm)) {
    const [x0, y0, x1, y1] = m[3].trim().split(/\s+/).map(Number);
    (pages[m[1]] ||= {})[m[2]] = { wMm: +((x1 - x0) / PT).toFixed(2), hMm: +((y1 - y0) / PT).toFixed(2), x0Mm: +(x0 / PT).toFixed(2), y0Mm: +(y0 / PT).toFixed(2) };
  }
  return pages;
}

function imagesIn(pdf) {
  const lines = run('pdfimages', ['-list', pdf]).trim().split('\n').slice(2);
  return lines.map(l => l.trim().split(/\s+/)).map(c => ({
    page: +c[0], width: +c[3], height: +c[4], color: c[5], enc: c[8], xppi: +c[12], yppi: +c[13],
  }));
}

async function main() {
  resetDir(WORK);
  resetDir(PRINT);
  resetDir(PREVIEW);
  const report = { generatedAt: new Date().toISOString(), textBoxes: {}, files: {}, titles: {}, checks: [] };
  const check = (name, ok, detail) => { report.checks.push({ name, ok, detail }); if (!ok) console.error('NG', name, detail); };

  const browser = await chromium.launch();
  const page = await browser.newPage();

  // 1) Chromium で各面を描画してPDFにする（文字は埋め込みフォントのまま）
  const label = (side, v) => `月待ルフラン 名刺　${side}　仕上がり 91×55mm／塗り足し 3mm${v ? '' : ''}`;
  report.tomboLabels = {};
  for (const v of VARIANTS) {
    report.textBoxes[`${v.id}_front`] = await renderPdf(page, 'front.html', `v=${v.v}`, path.join(WORK, `${v.id}_front.pdf`));
    await renderPdf(page, 'front.html', `v=${v.v}&tombo&label=${encodeURIComponent(label(`${v.name} 表`))}`, path.join(WORK, `${v.id}_front_tombo.pdf`));
    report.tomboLabels[`${v.id}_front`] = await page.evaluate(() => window.__tomboLabel || null);
  }
  report.textBoxes.back = await renderPdf(page, 'back.html', '', path.join(WORK, 'back.pdf'));
  await renderPdf(page, 'back.html', `tombo&label=${encodeURIComponent(label('裏（A・B共通）'))}`, path.join(WORK, 'back_tombo.pdf'));
  report.tomboLabels.back = await page.evaluate(() => window.__tomboLabel || null);

  for (const [side, t] of Object.entries(report.tomboLabels)) {
    check(`トンボ付きの用紙で、説明の1行がトンボの線と重ならず用紙内に収まっている：${side}`, !!t && t.hits === 0 && t.inPage,
      t ? `説明の行 ${t.x0}〜${t.x1}mm × ${t.y0}〜${t.y1}mm／重なる線 ${t.hits}本` : '情報が取れなかった');
  }

  for (const [side, boxes] of Object.entries(report.textBoxes)) {
    const out = boxes.filter(b => !b.inside);
    const minMargin = Math.min(...boxes.map(b => b.marginFromTrim));
    check(`文字が安全域（仕上がり線から4mm以上内側）に収まっている：${side}`, out.length === 0,
      out.length ? out.map(b => `${b.id} ${b.marginFromTrim}mm`).join(', ') : `仕上がり線までの最小距離 ${minMargin.toFixed(2)}mm`);
  }

  // 2) Ghostscript で表裏をまとめ、文字をアウトライン化。CMYK版はQRコードをスミ1色に差し替える
  for (const v of VARIANTS) {
    const front = path.join(WORK, `${v.id}_front.pdf`), back = path.join(WORK, 'back.pdf');
    const rgb = path.join(PRINT, `meishi_${v.id}_rgb.pdf`);
    const cmyk = path.join(PRINT, `meishi_${v.id}_cmyk.pdf`);
    const tombo = path.join(PRINT, `meishi_${v.id}_cmyk_tombo.pdf`);
    const title = kind => `月待ルフラン 名刺 ${v.name} ${kind}（1ページ目 表／2ページ目 裏）`;
    report.titles[rel(rgb)] = title('RGB');
    report.titles[rel(cmyk)] = title('CMYK');
    report.titles[rel(tombo)] = title('CMYK トンボ付き');
    pdfwrite([front, back], rgb, { cmyk: false, offset: 0, title: report.titles[rel(rgb)] });
    pdfwrite([front, back], cmyk, { cmyk: true, offset: 0, title: report.titles[rel(cmyk)] });
    pdfwrite([path.join(WORK, `${v.id}_front_tombo.pdf`), path.join(WORK, 'back_tombo.pdf')], tombo,
      { cmyk: true, offset: TOMBO, title: report.titles[rel(tombo)] });
    for (const f of [cmyk, tombo]) {
      const r = py('qr-gray', f);
      check(`QRコードをスミ1色（DeviceGray）に差し替えた：${rel(f)}`, r.replaced === 1, `差し替え ${r.replaced}件`);
    }
    report.files[v.id] = { rgb: rel(rgb), cmyk: rel(cmyk), cmykTombo: rel(tombo) };
  }

  // 3) PDFの検査：アウトライン化・用紙サイズと仕上がり線・画像の解像度
  for (const v of VARIANTS) {
    for (const [kind, rp] of Object.entries(report.files[v.id])) {
      const f = path.join(ROOT, rp);
      const gotTitle = (run('pdfinfo', [f]).match(/^Title:\s+(.*)$/m) || [])[1];
      check(`文書のタイトルが中身に合っている：${rp}`, gotTitle === report.titles[rp], `タイトル「${gotTitle}」`);
      const fonts = fontsIn(f);
      check(`フォントが残っていない（すべてアウトライン化）：${rp}`, fonts.length === 0, fonts.length ? fonts.join(' / ') : 'フォント 0件');
      const boxes = boxesIn(f);
      const expectMedia = kind === 'cmykTombo' ? [CANVAS.w + 2 * TOMBO, CANVAS.h + 2 * TOMBO] : [CANVAS.w, CANVAS.h];
      const pagesOk = Object.keys(boxes).length === 2 && Object.values(boxes).every(b =>
        Math.abs(b.MediaBox.wMm - expectMedia[0]) < 0.05 && Math.abs(b.MediaBox.hMm - expectMedia[1]) < 0.05 &&
        b.TrimBox && Math.abs(b.TrimBox.wMm - 91) < 0.05 && Math.abs(b.TrimBox.hMm - 55) < 0.05 &&
        b.BleedBox && Math.abs(b.BleedBox.wMm - 97) < 0.05 && Math.abs(b.BleedBox.hMm - 61) < 0.05);
      const p1 = boxes['1'] || {};
      check(`用紙・仕上がり線・塗り足し線が正しい（2ページ）：${rp}`, pagesOk,
        `用紙 ${p1.MediaBox?.wMm}×${p1.MediaBox?.hMm}mm／仕上がり ${p1.TrimBox?.wMm}×${p1.TrimBox?.hMm}mm／塗り足し ${p1.BleedBox?.wMm}×${p1.BleedBox?.hMm}mm`);
      const imgs = imagesIn(f);
      const low = imgs.filter(i => Math.min(i.xppi, i.yppi) < 300);
      check(`画像の実効解像度がすべて300ppi以上：${rp}`, low.length === 0,
        imgs.map(i => `${i.width}×${i.height} ${i.color} ${Math.min(i.xppi, i.yppi)}ppi`).join(' / '));
    }
  }

  // 4) インキ量の検査（CMYK版を tiff32nc で描き、総インキ量とQRコード部分の版を測る）
  for (const v of VARIANTS) {
    const f = path.join(ROOT, report.files[v.id].cmyk);
    const pattern = path.join(WORK, `${v.id}_cmyk-%d.tif`);
    gsRender(f, pattern, 'tiff32nc', 300);
    const front = py('inks', pattern.replace('%d', '1'), 0, 0, 1, 1);
    const back = py('inks', pattern.replace('%d', '2'), ...QR_INNER);
    const tacMax = Math.max(front.tac_max, back.tac_max);
    check(`総インキ量が320%以下：${v.id}`, tacMax <= 320, `表 最大${front.tac_max}%（99.9%点 ${front.tac_p999}%）／裏 最大${back.tac_max}%（99.9%点 ${back.tac_p999}%）`);
    const r = back.region_max;
    check(`QRコードがスミ（K版）1色だけで刷られる：${v.id}`, r.C === 0 && r.M === 0 && r.Y === 0 && r.K >= 99.5, `QR部分の最大値 C${r.C}% M${r.M}% Y${r.Y}% K${r.K}%`);
  }

  // 5) 確認画像（350dpi・仕上がりサイズ）と、CMYKでの見え方の目安
  for (const v of VARIANTS) {
    const prefix = path.join(WORK, `${v.id}_rgb`);
    run('pdftoppm', ['-r', String(PREVIEW_DPI), '-png', path.join(ROOT, report.files[v.id].rgb), prefix]);
    py('crop', `${prefix}-1.png`, path.join(PREVIEW, `${v.id}_front.png`), PREVIEW_DPI, BLEED);
    if (v.id === 'A-face') py('crop', `${prefix}-2.png`, path.join(PREVIEW, 'back.png'), PREVIEW_DPI, BLEED);

    const proof = path.join(WORK, `${v.id}_proof-%d.png`);
    gsRender(path.join(ROOT, report.files[v.id].cmyk), proof, 'png16m', PREVIEW_DPI);
    py('crop', proof.replace('%d', '1'), path.join(PREVIEW, `proof-cmyk_${v.id}_front.png`), PREVIEW_DPI, BLEED);
    if (v.id === 'A-face') py('crop', proof.replace('%d', '2'), path.join(PREVIEW, 'proof-cmyk_back.png'), PREVIEW_DPI, BLEED);

    // 6) QRコードの読み取り（RGB版・CMYK版・スマートフォンで撮った状態に近づけたもの）
    const tests = [
      ['RGB版 350dpi', `${prefix}-2.png`],
      ['CMYK版 350dpi', proof.replace('%d', '2')],
    ];
    const phonePng = path.join(WORK, `${v.id}_phone.png`);
    py('phone', proof.replace('%d', '2'), phonePng);
    tests.push(['CMYK版 縮小＋ぼかし（約110dpi相当）', phonePng]);
    for (const [name, png] of tests) {
      const got = decodeQr(png);
      check(`QRコードが ${EXPECTED_QR} と読める：${v.id} ${name}`, got === EXPECTED_QR, `読み取り結果 ${got}`);
    }
  }

  // 7) 一覧画像
  const sheet = await browser.newPage({ viewport: { width: 1080, height: 800 }, deviceScaleFactor: 2 });
  await sheet.goto(fileUrl(path.join(SRC, 'overview.html')));
  await sheet.waitForSelector('body[data-ready="1"]', { timeout: 30000 });
  await sheet.screenshot({ path: path.join(PREVIEW, 'overview.png'), fullPage: true });
  await browser.close();

  // 8) 検査結果
  const ng = report.checks.filter(c => !c.ok);
  report.summary = { total: report.checks.length, ng: ng.length };
  fs.writeFileSync(path.join(DIST, 'preflight.json'), JSON.stringify(report, null, 2) + '\n');
  const md = ['# 入稿前の検査結果', '', `書き出し：${report.generatedAt}`, '',
    `検査 ${report.checks.length}項目のうち、不合格 ${ng.length}項目`, '',
    '| 結果 | 項目 | 内容 |', '|---|---|---|',
    ...report.checks.map(c => `| ${c.ok ? '合格' : '**不合格**'} | ${c.name} | ${String(c.detail).replace(/\|/g, '／')} |`), ''];
  fs.writeFileSync(path.join(DIST, 'preflight.md'), md.join('\n'));
  console.log(`checks: ${report.checks.length}, NG: ${ng.length}`);
  if (ng.length) process.exitCode = 1;
}

main().catch(e => { console.error(e); process.exit(1); });
