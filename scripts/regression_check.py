#!/usr/bin/env python3
"""巻き戻り検知：一度直した問題が index.html に戻っていないかを調べる。

push のたびと毎日1回、GitHub Actions（.github/workflows/regression-check.yml）から実行する。
見つけた問題は Issue「巻き戻り検知：要確認」で知らせるだけで、push や公開は止めない。

このスクリプトが調べるもの（文言・データ）
  - 未入力の仮置き（「xx件」など）が残っていないか
  - 作品名の公式表記（GROTESQQQUE／TOP SECCCRET／TRUE QQQUEEN）が崩れていないか
  - 基準（scripts/regression_baseline.json）にある作品が消えていないか、
    タイトル・分類が変わっていないか
画面の検査（scripts/regression_check_ui.cjs）の結果も --ui-json で受け取り、まとめて報告する。

使い方:
  python3 scripts/regression_check.py --ui-json ui.json --report regression_report.md
"""

import argparse
import json
import os
import re
import sys

PLACEHOLDER_RE = re.compile(r"(?:xx|ＸＸ|ｘｘ)\s*(?:件|枚|話|人)", re.IGNORECASE)
SPELLING_RULES = [
    # (検出用の正規表現, 正しい数, 正しい表記, 何の数か)
    (re.compile(r"GU?ROTES(Q+)UE", re.IGNORECASE), 3, "GROTESQQQUE", "Q"),
    (re.compile(r"TOP SE(C+)RET"), 3, "TOP SECCCRET", "C"),
    (re.compile(r"TRUE (Q+)UEEN"), 3, "TRUE QQQUEEN", "Q"),
]


def line_of(text, pos):
    return text.count("\n", 0, pos) + 1


def mask_live_feed(html):
    """LIVE_FEED 配列の中身を同じ長さの空白に置き換える（行番号はそのまま保つ）。"""
    start = html.find("const LIVE_FEED = [")
    if start < 0:
        return html
    end = html.find("\n];", start)
    if end < 0:
        end = html.find("];", start)
    if end < 0:
        return html
    masked = re.sub(r"[^\n]", " ", html[start:end])
    return html[:start] + masked + html[end:]


def parse_works(html):
    start, end = "// === WORKS_DATA_START ===", "// === WORKS_DATA_END ==="
    if start not in html or end not in html:
        return None
    block = html[html.index(start):html.index(end)]
    works = []
    for line in block.splitlines():
        line = line.strip()
        if line.startswith('{"id"'):
            works.append(json.loads(line.rstrip(",")))
    return works


def static_checks(html, baseline):
    problems, skipped = [], []

    # 1. 未入力の仮置き
    for m in PLACEHOLDER_RE.finditer(html):
        problems.append(f"未入力の仮置き「{m.group(0)}」が残っています（index.html {line_of(html, m.start())} 行目）。実数に置き換えてください。")

    # 2. 公式表記（LIVE_FEED は X のポストの本文をそのまま写したもので、他人の表記も含むため対象外）
    own_text = mask_live_feed(html)
    for rx, count, correct, letter in SPELLING_RULES:
        for m in rx.finditer(own_text):
            word = m.group(0)
            if len(m.group(1)) != count or word.upper().startswith("GU"):
                problems.append(f"表記「{word}」は公式表記「{correct}」（{letter}が{count}つ）と違います（index.html {line_of(html, m.start())} 行目）。")

    # 3. 作品データ（基準との比較）
    works = parse_works(html)
    if works is None:
        skipped.append("作品データの目印（WORKS_DATA_START／END）が見つからないため、作品の消失・改題は調べられませんでした。")
    else:
        now = {w["id"]: w for w in works}
        for wid, base in baseline.get("works", {}).items():
            if wid not in now:
                problems.append(f"作品「{base['title']}」（{wid}）が作品データから消えています。正本（カタログ）で削除が決まったものでなければ、戻してください。")
                continue
            w = now[wid]
            if w.get("title") != base["title"]:
                problems.append(f"作品のタイトルが「{base['title']}」から「{w.get('title')}」に変わっています（{wid}）。正本どおりなら scripts/regression_baseline.json も同じ内容に更新してください。")
            if w.get("category") != base["category"]:
                problems.append(f"作品「{base['title']}」の分類が「{base['category']}」から「{w.get('category')}」に変わっています（{wid}）。正本どおりなら基準も更新してください。")

    return problems, skipped


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--index", default="index.html")
    ap.add_argument("--baseline", default="scripts/regression_baseline.json")
    ap.add_argument("--ui-json", default=None)
    ap.add_argument("--report", default="regression_report.md")
    args = ap.parse_args()

    with open(args.index, encoding="utf-8") as f:
        html = f.read()
    with open(args.baseline, encoding="utf-8") as f:
        baseline = json.load(f)

    problems, skipped = static_checks(html, baseline)

    if args.ui_json:
        try:
            with open(args.ui_json, encoding="utf-8") as f:
                ui = json.load(f)
            problems += ui.get("problems", [])
            skipped += ui.get("skipped", [])
        except (OSError, json.JSONDecodeError) as e:
            skipped.append(f"画面の検査結果を読めませんでした（{e}）。")

    problems = list(dict.fromkeys(problems))
    skipped = list(dict.fromkeys(skipped))

    print("要確認:", *(problems or ["なし"]), sep="\n  ")
    print("検査できなかった項目:", *(skipped or ["なし"]), sep="\n  ")

    if problems:
        lines = [
            "一度直した問題が、ページに戻っている可能性があります。push や公開は止めていません。確認のうえ直してください。",
            "",
        ] + [f"- [ ] {p}" for p in problems]
        if skipped:
            lines += ["", "ページの構造が変わって調べられなかった項目（問題とは限りません）：", ""] + [f"- {s}" for s in skipped]
        lines += ["", "このIssueは push のたびと毎日1回更新され、指摘がなくなると自動で閉じます。検査の中身は scripts/regression_check.py と scripts/regression_check_ui.cjs です。"]
        with open(args.report, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")

    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a", encoding="utf-8") as f:
            f.write(f"found={'true' if problems else 'false'}\n")
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as f:
            f.write("## 巻き戻り検知\n\n**要確認**\n\n" + ("\n".join(f"- {p}" for p in problems) if problems else "- なし") + "\n\n")
            f.write("**検査できなかった項目**\n\n" + ("\n".join(f"- {s}" for s in skipped) if skipped else "- なし") + "\n")


if __name__ == "__main__":
    sys.exit(main())
