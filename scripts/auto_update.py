#!/usr/bin/env python3
"""作品目次（index.html）の自動更新と点検。GitHub Actions から毎日実行する。

対象は v4 デザインの index.html（LIVE_FEED／PROFILE_STATS を持つ構造）。

自動で書き換えるもの（X 上の公開情報をそのまま反映するだけのもの）
  - LIVE_FEED ブロック内の PROFILE_STATS（ツイート数・フォロー数・フォロワー数）
  - カテゴリ別 X 記事の、「X記事カードN枚」形式の件数表記

書き換えずに Issue で知らせるもの（作品データは正本＝カタログ側で直す）
  - ブログに載っている作品が、カテゴリ別 X 記事から消えている
  - シリーズ作品が X 記事のどの見出しにも見当たらない
  - 商業作品の X 記事に掲載が現れた（公式発表済みかを人が確認する）
  - 取得値が不自然（急増・急減等）で自動反映を見送った

v4 で対象から外れたもの（格納欄自体が新デザインに存在しないため）
  - X 記事タイトルの照合（旧 articleTitle 欄は v4 で廃止）
  - 「第1話から読む」の照合（旧 firstEpisodeUrl 欄は v4 で廃止。
    シリーズについては X 記事の見出しに作品が載っているかの確認だけを行う）

取得元は fxtwitter の公開 API（X の公開ポストを JSON で返す非公式サービス）。
フォロワー数・フォロー数は、カテゴリ別 X 記事の各ポストの応答に含まれる
投稿者情報から得る。ツイート数は記事応答に含まれないため、ユーザー情報の
窓口から補助的に得る。同サービスのユーザー情報の窓口は応答が不安定なため、
取得できない項目は前回値を保持し、推測で補わない（設計書 5.2 の運用ルール）。
記事の取得に失敗した日は何も書き換えず、終了コード 2 でジョブを失敗させて
通知する。

使い方:
  python3 scripts/auto_update.py --report auto_update_report.md   # 実際に更新
  python3 scripts/auto_update.py --dry-run                         # 書き込まず結果だけ表示
"""

import argparse
import datetime
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request

API = "https://api.fxtwitter.com"
HANDLE = "tukimatirefrain"
JST = datetime.timezone(datetime.timedelta(hours=9))
USER_AGENT = "Mozilla/5.0 (compatible; static-site-updater/1.0)"

PROFILE_STATS_RE = re.compile(
    r"const PROFILE_STATS = \{ tweets: (?P<tweets>[\d,]+), following: (?P<following>[\d,]+), followers: (?P<followers>[\d,]+) \};"
)
CATEGORY_RE = re.compile(
    r"\{ id: '(?P<id>[a-z]+)',\s*"
    r"tabLabel: '(?P<tab>(?:[^'\\]|\\.)*)',\s*"
    r"fullLabel: '(?P<full>(?:[^'\\]|\\.)*)',\s*"
    r"articleUrl: 'https://x\.com/" + HANDLE + r"/status/(?P<sid>\d+)',\s*"
    r"publishedCountLabel: '(?P<label>(?:[^'\\]|\\.)*)' \}"
)
SERIES_RE = re.compile(
    r"\{ id: '(?P<id>[^']+)',\s*label: '(?P<label>(?:[^'\\]|\\.)*)',\s*category: '(?P<category>[a-z]+)' \}"
)
CARD_LABEL_RE = re.compile(r"^X記事カード(\d+)枚(?:＋URL(\d+)件)?$")
URL_IN_TEXT_RE = re.compile(r"https?://[^\s　）)」』]+")
STATUS_ID_RE = re.compile(r"/status/(\d+)")

METRIC_LABELS = {"followers": "フォロワー数", "tweets": "ツイート数", "following": "フォロー数"}


class SourceError(Exception):
    """取得元が応答しない・形式が想定外。"""


def fetch_json(url, tries=3):
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=30) as res:
                return json.load(res)
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, ConnectionError) as e:
            last = e
            if i < tries - 1:
                time.sleep(5 * (3 ** i))
    raise SourceError(f"{url} の取得に失敗: {last}")


# ---------------------------------------------------------------------------
# index.html の読み取り
# ---------------------------------------------------------------------------
def js_unescape(s):
    return s.replace("\\'", "'").replace("\\\\", "\\")


def js_escape(s):
    return s.replace("\\", "\\\\").replace("'", "\\'")


def parse_index(html):
    works_block = html[html.index("// === WORKS_DATA_START ==="):html.index("// === WORKS_DATA_END ===")]
    works = [json.loads(line.strip().rstrip(","))
             for line in works_block.splitlines() if line.strip().startswith('{"id"')]
    categories = [m.groupdict() for m in CATEGORY_RE.finditer(html)]
    for c in categories:
        c["tab"] = js_unescape(c["tab"])
        c["full"] = js_unescape(c["full"])
        c["label"] = js_unescape(c["label"])
    series = [m.groupdict() for m in SERIES_RE.finditer(html)]
    sm = PROFILE_STATS_RE.search(html)
    stats = {k: int(sm.group(k).replace(",", "")) for k in ("tweets", "following", "followers")} if sm else None
    if not works or len(categories) < 8 or stats is None:
        raise ValueError(f"index.html の構造が想定外です（作品{len(works)}件・カテゴリ{len(categories)}件・プロフィール統計{'あり' if sm else 'なし'}）")
    return {"works": works, "categories": categories, "series": series, "stats": stats}


# ---------------------------------------------------------------------------
# X 記事の読み取り
# ---------------------------------------------------------------------------
def norm_url(u):
    u = u.strip().split("?")[0].split("#")[0].rstrip("/")
    return re.sub(r"^https?://(www\.)?", "", u).lower()


def analyze_article(tweet):
    """埋め込みポストID（出現順）、リンク、見出し区切りを取り出す。"""
    art = tweet.get("article")
    if not art:
        return None
    content = art.get("content") or {}
    entity_map = {str(e["key"]): e["value"] for e in content.get("entityMap", [])}
    tweets, links, sections = [], [], []
    current = {"heading": "", "items": []}
    last_label = ""
    for b in content.get("blocks", []):
        text = (b.get("text") or "").strip()
        if b.get("type") == "atomic":
            for r in b.get("entityRanges", []):
                v = entity_map.get(str(r.get("key")), {})
                if v.get("type") == "TWEET":
                    tid = str(v.get("data", {}).get("tweetId") or "")
                    if tid:
                        tweets.append(tid)
                        current["items"].append((last_label, tid))
            continue
        for r in b.get("entityRanges", []):
            v = entity_map.get(str(r.get("key")), {})
            if v.get("type") == "LINK" and v.get("data", {}).get("url"):
                links.append(v["data"]["url"])
        links.extend(URL_IN_TEXT_RE.findall(text))
        if text.startswith("【"):
            if current["items"] or current["heading"]:
                sections.append(current)
            current = {"heading": text, "items": []}
            last_label = ""
        elif text:
            last_label = text
    sections.append(current)
    uniq_links = list(dict.fromkeys(norm_url(u) for u in links))
    return {"title": (art.get("title") or "").strip(), "tweets": tweets, "links": uniq_links, "sections": sections}


def build_card_label(tweet_count, link_count):
    return f"X記事カード{tweet_count}枚" + (f"＋URL{link_count}件" if link_count else "")


# ---------------------------------------------------------------------------
# 更新と点検
# ---------------------------------------------------------------------------
def run(html, fetch=fetch_json, today=None):
    today = today or datetime.datetime.now(JST).date()
    data = parse_index(html)
    changes, issues = [], []

    # --- カテゴリ別 X 記事（各ポストの応答に入っている投稿者情報からフォロワー数・フォロー数も得る）
    articles = {}
    metric_samples = {"followers": [], "following": [], "tweets": []}
    for cat in data["categories"]:
        tweet = fetch(f"{API}/status/{cat['sid']}").get("tweet") or {}
        author = tweet.get("author") or {}
        if str(author.get("screen_name", "")).lower() == HANDLE:
            for key in ("followers", "following"):
                if isinstance(author.get(key), int):
                    metric_samples[key].append(author[key])
        info = analyze_article(tweet)
        if info is None:
            issues.append(f"「{cat['full']}」（{cat['id']}）の X 記事を読めませんでした。削除・非公開・URL 変更がないか確認してください。https://x.com/{HANDLE}/status/{cat['sid']}")
            continue
        articles[cat["id"]] = info
        new_label = cat["label"]

        m = CARD_LABEL_RE.match(cat["label"])
        if m:
            old_count = int(m.group(1))
            candidate = build_card_label(len(info["tweets"]), len(info["links"]))
            if candidate != cat["label"]:
                if old_count > 0 and len(info["tweets"]) == 0:
                    issues.append(f"「{cat['full']}」の埋め込みカードが 0 件になったため、件数の自動反映を見送りました（表記は「{cat['label']}」のまま）。")
                else:
                    new_label = candidate
                    changes.append(f"{cat['id']} の件数「{cat['label']}」→「{new_label}」")
        elif cat["id"] == "commercial" and (info["tweets"] or info["links"]):
            issues.append(f"商業作品の X 記事に掲載（ポスト{len(info['tweets'])}件・リンク{len(info['links'])}件）が現れました。公式発表済みであることを確認のうえ、件数表記「{cat['label']}」とブログ側の掲載を正本に合わせて更新してください。")

        if new_label != cat["label"]:
            def repl(mm, cid=cat["id"]):
                if mm.group("id") != cid:
                    return mm.group(0)
                return mm.group(0).replace(
                    f"publishedCountLabel: '{js_escape(cat['label'])}'",
                    f"publishedCountLabel: '{js_escape(new_label)}'", 1)
            html = CATEGORY_RE.sub(repl, html)

    # --- プロフィール統計（PROFILE_STATS）
    # ツイート数は記事応答に含まれないため、ユーザー情報の窓口から補助的に得る。
    # 同窓口は応答が不安定なので、失敗した項目は前回値を保持して続行する。
    try:
        profile = fetch(f"{API}/{HANDLE}").get("user") or {}
    except SourceError:
        profile = {}
    if str(profile.get("screen_name", "")).lower() == HANDLE:
        for key in metric_samples:
            if isinstance(profile.get(key), int):
                metric_samples[key].append(profile[key])

    if not metric_samples["followers"]:
        raise SourceError("フォロワー数を取得できませんでした（どの記事の応答にも投稿者情報がない）")
    stats = dict(data["stats"])
    metric_changes = []
    for key in ("followers", "tweets", "following"):
        if not metric_samples[key]:
            continue  # 取得できなかった項目は前回値を保持する
        # 取得時刻の差で数件揺れることがあるので最大値を採る
        new_val = max(metric_samples[key])
        old_val = stats[key]
        if new_val == old_val:
            continue
        ratio = abs(new_val - old_val) / max(old_val, 1)
        if new_val <= 0 or ratio > 0.2:
            issues.append(f"{METRIC_LABELS[key]}が {old_val:,} → {new_val:,} と大きく変わったため、自動反映を見送りました。X のプロフィールで確認してください。")
        else:
            stats[key] = new_val
            metric_changes.append(f"{METRIC_LABELS[key]} {old_val:,} → {new_val:,}")
    if stats != data["stats"]:
        html = PROFILE_STATS_RE.sub(
            f"const PROFILE_STATS = {{ tweets: {stats['tweets']}, following: {stats['following']}, followers: {stats['followers']} }};",
            html, count=1)
    changes = metric_changes + changes

    # --- 点検：ブログの作品がカテゴリ別 X 記事に載っているか
    works = data["works"]
    # 記事の中身が丸ごと空なら取得元の一時的な不具合の可能性が高いので、作品ごとの照合は省く（件数欄で1件だけ知らせる）
    fan = articles.get("fanworks")
    if fan and fan["tweets"]:
        in_article = set(fan["tweets"])
        for w in works:
            if w["category"] != "fanworks":
                continue
            ids = [STATUS_ID_RE.search(u).group(1) for u in w.get("urls", []) if STATUS_ID_RE.search(u)]
            if ids and not any(i in in_article for i in ids):
                issues.append(f"二次創作SS「{w['title']}」が X 記事「二次創作SS」に見当たりません。{w['url']}")

        # シリーズ作品が X 記事の見出し区切りのどこかに載っているか
        # （v4 では「第1話から読む」の格納欄がなくなったため、第1話そのものの照合は行わない）
        for s in data["series"]:
            if s["category"] != "fanworks":
                continue
            ids = {STATUS_ID_RE.search(u).group(1) for w in works if w.get("seriesId") == s["id"]
                   for u in w.get("urls", []) if STATUS_ID_RE.search(u)}
            if not ids:
                continue
            section = next((sec for sec in fan["sections"] if ids & {tid for _, tid in sec["items"]}), None)
            if not section:
                issues.append(f"シリーズ「{js_unescape(s['label'])}」の作品が X 記事「二次創作SS」のどの見出しにも見当たらず、掲載を確認できませんでした。")

    org = articles.get("original")
    if org and org["links"]:
        art_links = set(org["links"])
        for w in works:
            if w["category"] != "original":
                continue
            if not any(norm_url(u) in art_links for u in w.get("urls", [])):
                issues.append(f"オリジナル作品「{w['title']}」のリンクが X 記事「オリジナル作品」に見当たりません。")
        blog_links = {norm_url(u) for w in works for u in w.get("urls", [])}
        own_article_urls = {norm_url(f"https://x.com/{HANDLE}/status/{c['sid']}") for c in data["categories"]}
        for u in org["links"]:
            if u not in blog_links and u not in own_article_urls and "x.com/" not in u:
                issues.append(f"X 記事「オリジナル作品」に、ブログ未収録のリンクがあります（正本のカタログに追加済みか確認してください）：https://{u}")

    return html, changes, issues


def write_report(path, changes, issues, today):
    lines = [
        "毎日の自動点検で、人の確認が必要な点が見つかりました。作品データは正本（カタログ）側で確認のうえ直してください。",
        "",
    ]
    lines += [f"- [ ] {i}" for i in issues]
    if changes:
        lines += ["", "同じ実行で自動反映した変更：", ""] + [f"- {c}" for c in changes]
    lines += ["", f"確認日：{today.isoformat()}（JST）。このIssueは毎日更新され、指摘が解消すると自動で閉じます。"]
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def set_output(name, value):
    path = os.environ.get("GITHUB_OUTPUT")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            if "\n" in value:
                f.write(f"{name}<<__EOF__\n{value}\n__EOF__\n")
            else:
                f.write(f"{name}={value}\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--index", default="index.html")
    ap.add_argument("--report", default="auto_update_report.md")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    today = datetime.datetime.now(JST).date()
    with open(args.index, encoding="utf-8") as f:
        html = f.read()
    try:
        new_html, changes, issues = run(html, today=today)
    except SourceError as e:
        print(f"::error::取得元の応答がないため、今日は何も更新しません。{e}")
        sys.exit(2)

    print("自動反映:", *(changes or ["なし"]), sep="\n  ")
    print("要確認:", *(issues or ["なし"]), sep="\n  ")

    if args.dry_run:
        return
    if new_html != html:
        with open(args.index, "w", encoding="utf-8") as f:
            f.write(new_html)
    if issues:
        write_report(args.report, changes, issues, today)
    set_output("changed", "true" if new_html != html else "false")
    set_output("drift", "true" if issues else "false")
    set_output("summary", "、".join(changes) if changes else "")

    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as f:
            f.write("## 作品目次の自動更新\n\n")
            f.write("**自動反映**\n\n" + ("\n".join(f"- {c}" for c in changes) if changes else "- なし") + "\n\n")
            f.write("**要確認**\n\n" + ("\n".join(f"- {i}" for i in issues) if issues else "- なし") + "\n")


if __name__ == "__main__":
    main()
