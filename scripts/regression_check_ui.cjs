// 巻き戻り検知（画面）：ブラウザでページを開き、一度直した表示の問題が戻っていないかを調べる。
// 2026-11-30 の視覚レビュー指摘と、その後の修正内容が基準。結果は JSON に書き出し、
// scripts/regression_check.py がまとめて Issue にする。push や公開は止めない。
//
// ページの作り（旧デザイン／v4）が変わっても誤った指摘を出さないよう、調べる対象が
// 見つからない項目は「問題」ではなく「検査できなかった項目」として報告する。
//
// 使い方: node scripts/regression_check_ui.cjs <ページのURL> <結果JSONの出力先>
const fs = require('fs');
const path = require('path');
const { chromium } = require('playwright');

const url = process.argv[2];
const outPath = process.argv[3] || 'ui.json';
const baseline = JSON.parse(fs.readFileSync(path.join(__dirname, 'regression_baseline.json'), 'utf8'));
const TRUE_FIRST_EPISODES = Object.entries(baseline['第1話'] || {})
  .filter(([k, v]) => !k.startsWith('_') && /^\d+$/.test(v))
  .map(([, v]) => v);

const problems = [];
const skipped = [];
const problem = m => { if (!problems.includes(m)) problems.push(m); };
const skip = m => { if (!skipped.includes(m)) skipped.push(m); };

// 作品カード（記事要素）の数。旧デザインは .post-row、v4 は #timeline 内の article
const countCards = page => page.evaluate(() => {
  const set = new Set([...document.querySelectorAll('#timeline article, .post-row')]);
  return [...set].filter(e => e.offsetParent !== null).length;
});

// 「N件を表示中」「N／M件を表示中」「収録0件」などの件数表示を読む
const readCount = page => page.evaluate(() => {
  const text = document.body.innerText;
  const m = text.match(/(\d+)(?:\s*／\s*(\d+))?\s*件を表示中[^\n]*/);
  if (m) return { shown: Number(m[1]), total: m[2] ? Number(m[2]) : Number(m[1]), text: m[0].trim() };
  const z = text.match(/収録0件[^\n]*/);
  if (z) return { shown: 0, total: 0, text: z[0].trim(), explained: true };
  const all = text.match(/(\d+)\s*件の作品・記録/);
  if (all) return { shown: Number(all[1]), total: Number(all[1]), text: all[0].trim() };
  return null;
});

// カテゴリの切り替え操作（旧デザインのタブ／v4 のカテゴリ一覧）
const categoryControls = page => page.$$('[role=tab][data-cat], #category-list button, #category-list a');

async function openWorksView(page) {
  const worksTab = await page.$('#view-tab-works');
  if (worksTab && await worksTab.isVisible()) { await worksTab.click(); await page.waitForTimeout(400); }
}

async function layoutChecks(page, label) {
  // 横はみ出し
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  if (overflow > 1) problem(`${label}でページが横にはみ出しています（${overflow}px）。`);

  // 横スクロールで隠れた項目に、続きがあると分かる印があるか（11/30 指摘3・5）
  const hidden = await page.evaluate(() => {
    const out = [];
    for (const el of document.querySelectorAll('body *')) {
      const cs = getComputedStyle(el);
      if (!['auto', 'scroll'].includes(cs.overflowX)) continue;
      if (el.clientWidth === 0 || el.offsetParent === null) continue;
      if (el.scrollWidth - el.clientWidth <= 8 || el.scrollLeft > 0) continue;
      // 印は「実際に見えているか」で判定する（class 名だけ残っていても見えなければ印なし）
      const rail = el.parentElement;
      const hasArrow = rail && [...rail.querySelectorAll('button, [class*=arrow]')].some(b => b !== el && !el.contains(b) && b.offsetParent !== null && getComputedStyle(b).visibility !== 'hidden' && Number(getComputedStyle(b).opacity) > 0);
      const hasMask = (cs.maskImage && cs.maskImage !== 'none') || (cs.webkitMaskImage && cs.webkitMaskImage !== 'none');
      const after = rail ? getComputedStyle(rail, '::after') : null;
      const hasFade = after && /gradient/.test(after.backgroundImage) && Number(after.opacity) > 0;
      if (hasArrow || hasMask || hasFade) continue;
      const lastVisibleRight = el.getBoundingClientRect().right;
      const cut = [...el.children].find(c => c.getBoundingClientRect().right > lastVisibleRight + 2);
      out.push((cut ? cut.textContent : el.textContent).trim().replace(/\s+/g, ' ').slice(0, 24));
    }
    return out;
  });
  hidden.forEach(t => problem(`${label}で、横に隠れた項目（「${t}」など）があるのに、続きがあると分かる印（端のフェードや矢印）がありません。`));
}

async function run() {
  const browser = await chromium.launch();
  try {
    for (const vp of [{ label: 'スマホ幅（390px）', width: 390, height: 844 }, { label: 'PC幅（1280px）', width: 1280, height: 900 }]) {
      const page = await browser.newPage({ viewport: { width: vp.width, height: vp.height } });
      const errors = [];
      page.on('pageerror', e => errors.push(e.message));
      await page.goto(url, { waitUntil: 'networkidle' });
      await page.waitForTimeout(600);
      errors.forEach(e => problem(`ページ表示時にスクリプトのエラーが出ています：${e}`));
      await layoutChecks(page, vp.label);

      if (vp.width !== 390) { await page.close(); continue; }

      // 検索欄のクリアボタンが二重に出ないか（11/30 指摘6）
      const clear = await page.evaluate(() => {
        const input = document.querySelector('input[type=search]');
        if (!input) return null;
        const custom = document.querySelector('.clear-search-btn, #clear-search-btn');
        const hidesNative = [...document.styleSheets].some(ss => {
          // display: none でも appearance: none でも、標準のクリアボタンは表示されない
          try {
            return [...ss.cssRules].some(r => /search-cancel-button/.test(r.selectorText || '') &&
              (r.style.display === 'none' || r.style.appearance === 'none' || r.style.webkitAppearance === 'none'));
          } catch (e) { return false; }
        });
        return { custom: !!custom, hidesNative };
      });
      if (!clear) skip('検索欄が見つからないため、クリアボタンの二重表示は調べられませんでした。');
      else if (clear.custom && !clear.hidesNative) problem('検索欄に独自のクリアボタンがあるのに、ブラウザ標準のクリアボタンを消していません（「×」が二重に出ます）。');

      // フッター・終了表示（11/30 指摘8）
      const hasFooter = await page.evaluate(() => !!document.querySelector('footer') || /ここまで/.test(document.body.innerText));
      if (!hasFooter) problem('ページ最下部のフッター（終了表示）がありません。');

      // 固定ポストのリンク重複（11/30 指摘7）
      const pinnedDup = await page.evaluate(() => {
        const badge = [...document.querySelectorAll('body *')].find(e => e.children.length === 0 && /固定されたポスト|固定ツイート/.test(e.textContent));
        if (!badge) return null;
        const card = badge.closest('article') || badge.parentElement.parentElement;
        const labels = [...card.querySelectorAll('a')].map(a => a.textContent.trim().replace(/[↗\s]+/g, '')).filter(Boolean);
        const dup = labels.find((l, i) => labels.indexOf(l) !== i && /Xポスト|ツイート/.test(l));
        return dup || '';
      });
      if (pinnedDup === null) skip('固定ポストのカードが見つからないため、リンクの重複は調べられませんでした。');
      else if (pinnedDup) problem(`固定ポストのカードに同じ「${pinnedDup}」リンクが重複しています。`);

      // 作品一覧：段階表示・件数表示（11/30 指摘1・4・9）
      await openWorksView(page);
      const controls = await categoryControls(page);
      if (controls.length === 0) {
        skip('カテゴリの切り替え操作が見つからないため、段階表示と件数表示は調べられませんでした。');
      } else {
        await controls[0].click();
        await page.waitForTimeout(400);
        const cardsAll = await countCards(page);
        const hasMore = await page.evaluate(() => [...document.querySelectorAll('button')].some(b => /もっと見る/.test(b.textContent) && b.offsetParent !== null));
        if (cardsAll > 10 && !hasMore) problem(`作品一覧の「すべて」で、最初から ${cardsAll} 枚のカードが並んでいます。段階表示（初期8件＋「もっと見る」）が効いていません。`);

        for (let i = 0; i < controls.length; i++) {
          const ctrl = (await categoryControls(page))[i];
          const name = (await ctrl.textContent()).trim().replace(/\s+/g, ' ');
          await ctrl.click();
          await page.waitForTimeout(400);
          const count = await readCount(page);
          const cards = await countCards(page);
          if (!count) { skip(`カテゴリ「${name}」で件数表示が見つかりませんでした。`); continue; }
          if (count.shown === 0 && cards > 0 && !count.explained && !/X記事/.test(count.text)) {
            problem(`カテゴリ「${name}」で件数が「${count.text}」なのに、カードが ${cards} 枚表示されています。件数と内容が一致していません。`);
          }
          if (count.shown > cards) {
            problem(`カテゴリ「${name}」で件数が「${count.text}」なのに、表示中のカードは ${cards} 枚です。`);
          }
        }
      }

      // 「第1話から読む」の行き先（12/2 修正）：「すべて」に戻し、全件を展開してから調べる
      const firstControl = (await categoryControls(page))[0];
      if (firstControl) { await firstControl.click(); await page.waitForTimeout(400); }
      for (let k = 0; k < 10; k++) {
        const more = await page.$('button:has-text("もっと見る")');
        if (!more || !(await more.isVisible())) break;
        await more.click();
        await page.waitForTimeout(200);
      }
      const firstEpLinks = await page.evaluate(() => [...document.querySelectorAll('a')]
        .filter(a => /第\s*[1１一]\s*話から読む/.test(a.textContent))
        .map(a => a.href));
      for (const href of firstEpLinks) {
        const id = (href.match(/status\/(\d+)/) || [])[1];
        if (!id || !TRUE_FIRST_EPISODES.includes(id)) problem(`「第1話から読む」のリンク先（${href}）が、どのシリーズの第1話とも一致しません。`);
      }
      await page.close();
    }
  } finally {
    await browser.close();
  }
}

run()
  .catch(e => skip(`画面の検査が途中で止まりました：${e.message.split('\n')[0]}`))
  .finally(() => {
    fs.writeFileSync(outPath, JSON.stringify({ problems, skipped }, null, 1));
    console.log(JSON.stringify({ problems, skipped }, null, 1));
  });
