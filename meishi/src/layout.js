/*
 * 表・裏で共通の配置ヘルパー。
 *   ?guides … 仕上がり線（赤）と文字の安全域（青）を重ねて表示（確認用。書き出しでは付けない）
 *   ?tombo  … 137×101mmの用紙に、日本式トンボ（仕上がり線・塗り足し線・センター）付きで配置する
 * 書き出しスクリプトは body[data-ready="1"] を待ち、window.__textBoxes で文字の位置を検査する。
 */
(function () {
  const PX_PER_MM = 96 / 25.4;
  const CANVAS = { w: 97, h: 61 };
  const BLEED = 3;
  const SAFE = 4;              // 仕上がり線から文字までの最小距離（mm）
  const TOMBO_MARGIN = 20;     // トンボ用の余白（mm）

  function mmBox(id) {
    const el = typeof id === 'string' ? document.getElementById(id) : id;
    const canvas = document.getElementById('canvas').getBoundingClientRect();
    const b = el.getBoundingClientRect();
    return {
      x: (b.left - canvas.left) / PX_PER_MM,
      y: (b.top - canvas.top) / PX_PER_MM,
      w: b.width / PX_PER_MM,
      h: b.height / PX_PER_MM,
    };
  }

  function place(id, xMm, yMm) {
    const el = document.getElementById(id);
    el.style.left = xMm + 'mm';
    el.style.top = yMm + 'mm';
  }

  // data-ink-left="0.5" … 行頭の約物（『など）の字面が始まるまでの空き（em）。ぶら下げた括弧の判定に使う
  function collectTextBoxes() {
    const TOL = 0.02;   // レイアウトの丸め誤差（mm）
    return [...document.querySelectorAll('[data-check], .name, .title, .roman')].map(el => {
      const b = mmBox(el);
      const inkLeft = parseFloat(el.dataset.inkLeft || '0') * parseFloat(getComputedStyle(el).fontSize) / PX_PER_MM;
      if (inkLeft) { b.x += inkLeft; b.w -= inkLeft; }
      const s = { x0: BLEED + SAFE, y0: BLEED + SAFE, x1: CANVAS.w - BLEED - SAFE, y1: CANVAS.h - BLEED - SAFE };
      const inside = b.x >= s.x0 - TOL && b.y >= s.y0 - TOL && b.x + b.w <= s.x1 + TOL && b.y + b.h <= s.y1 + TOL;
      const margin = Math.min(b.x - BLEED, b.y - BLEED, CANVAS.w - BLEED - (b.x + b.w), CANVAS.h - BLEED - (b.y + b.h));
      return { id: el.id || el.className, text: el.textContent.trim(), ...b, inside, marginFromTrim: +margin.toFixed(2) };
    });
  }

  function drawTombo(label) {
    const W = CANVAS.w + 2 * TOMBO_MARGIN, H = CANVAS.h + 2 * TOMBO_MARGIN;
    const L = 10;    // トンボの線の長さ
    // 説明の1行は、トンボの線が終わる位置より下に置く（センタートンボと重ねない）
    const labelTop = H - TOMBO_MARGIN + L + 1.5;
    const style = document.createElement('style');
    style.textContent = `@page { size: ${W}mm ${H}mm; margin: 0; }
      html, body { width: ${W}mm !important; height: ${H}mm !important; background: #fff !important; }
      .canvas { inset: auto !important; left: ${TOMBO_MARGIN}mm !important; top: ${TOMBO_MARGIN}mm !important; }
      .guides { display: none !important; }
      .tombo { position: absolute; left: 0; top: 0; width: ${W}mm; height: ${H}mm; }
      .tombo-label { position: absolute; left: ${TOMBO_MARGIN + BLEED}mm; top: ${labelTop}mm;
        font: 500 5.5pt/1.4 "Shippori Mincho B1", serif; color: #000; letter-spacing: 0.04em; white-space: nowrap; }`;
    document.head.appendChild(style);

    const x0 = TOMBO_MARGIN, y0 = TOMBO_MARGIN, x1 = x0 + CANVAS.w, y1 = y0 + CANVAS.h;   // 塗り足し線
    const tx0 = x0 + BLEED, ty0 = y0 + BLEED, tx1 = x1 - BLEED, ty1 = y1 - BLEED;           // 仕上がり線
    const lines = [], segs = [];
    const seg = (ax, ay, bx, by) => {
      segs.push([ax, ay, bx, by]);
      lines.push(`<line x1="${ax}" y1="${ay}" x2="${bx}" y2="${by}"/>`);
    };
    // 角トンボ：塗り足し線のL字（外トンボ）と、仕上がり線の延長（内トンボ）
    for (const [cx, cy, sx, sy, tx, ty] of [[x0, y0, -1, -1, tx0, ty0], [x1, y0, 1, -1, tx1, ty0], [x0, y1, -1, 1, tx0, ty1], [x1, y1, 1, 1, tx1, ty1]]) {
      seg(cx, cy, cx, cy + sy * L);          // 外トンボ（縦）
      seg(cx, cy, cx + sx * L, cy);          // 外トンボ（横）
      seg(tx, cy, tx, cy + sy * L);          // 内トンボ（縦）＝仕上がりの左右位置
      seg(cx, ty, cx + sx * L, ty);          // 内トンボ（横）＝仕上がりの上下位置
    }
    // センタートンボ（十字）
    const mx = (x0 + x1) / 2, my = (y0 + y1) / 2;
    for (const [ax, ay, dir] of [[mx, y0, 'top'], [mx, y1, 'bottom'], [x0, my, 'left'], [x1, my, 'right']]) {
      if (dir === 'top' || dir === 'bottom') {
        const s = dir === 'top' ? -1 : 1;
        seg(ax, ay + s * 1, ax, ay + s * L);
        seg(ax - 5, ay + s * (L - 4), ax + 5, ay + s * (L - 4));
      } else {
        const s = dir === 'left' ? -1 : 1;
        seg(ax + s * 1, ay, ax + s * L, ay);
        seg(ax + s * (L - 4), ay - 5, ax + s * (L - 4), ay + 5);
      }
    }
    const svg = `<svg class="tombo" viewBox="0 0 ${W} ${H}" xmlns="http://www.w3.org/2000/svg">
      <g stroke="#000" stroke-width="0.1" fill="none" stroke-linecap="butt">${lines.join('')}</g></svg>`;
    document.body.insertAdjacentHTML('beforeend', svg + `<div class="tombo-label">${label}</div>`);

    // 説明の1行がトンボの線に重なっていないか、用紙からはみ出していないかを実寸で確かめる（tools/build.cjs が読む）
    const k = 25.4 / 96;
    const r = document.querySelector('.tombo-label').getBoundingClientRect();
    const b = { x0: r.left * k, y0: r.top * k, x1: r.right * k, y1: r.bottom * k };
    const hits = segs.filter(([ax, ay, bx, by]) =>
      Math.max(ax, bx) >= b.x0 && Math.min(ax, bx) <= b.x1 && Math.max(ay, by) >= b.y0 && Math.min(ay, by) <= b.y1);
    const round = n => +n.toFixed(2);
    window.__tomboLabel = { x0: round(b.x0), y0: round(b.y0), x1: round(b.x1), y1: round(b.y1),
      hits: hits.length, inPage: b.x0 >= 0 && b.y0 >= 0 && b.x1 <= W && b.y1 <= H };
  }

  function finish() {
    const q = new URLSearchParams(location.search);
    if (q.has('guides')) document.body.classList.add('show-guides');
    window.__textBoxes = collectTextBoxes();
    if (q.has('tombo')) drawTombo(q.get('label') || '');
    document.body.dataset.ready = '1';
  }

  window.CardLayout = { mmBox, place, finish, PX_PER_MM };
})();
