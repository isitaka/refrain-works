#!/usr/bin/env python3
"""作品目次（index.html）の自動更新と点検。GitHub Actions から毎日実行する。

自動で書き換えるもの（X 上の公開情報をそのまま反映するだけのもの）
  - プロフィール欄のフォロワー数
  - カテゴリ別 X 記事の記事タイトルと、「ポストN件」形式の件数表記

書き換えずに Issue で知らせるもの（作品データは正本＝カタログ側で直す）
  - 「第1話から読む」のリンク先が、X 記事上の第1話と食い違う
  - ブログに載っている作品が、カテゴリ別 X 記事から消えている
  - 商業作品の X 記事に掲載が現れた（公式発表済みかを人が確認する）
  - 取得値が不自然（急増・急減・記事が消えた等）で自動反映を見送った

取得元は fxtwitter の公開 API（X の公開ポストを JSON で返す非公式サービス）。
フォロワー数は、カテゴリ別 X 記事の各ポストの応答に含まれる投稿者情報から得る
（同サービスのユーザー情報の窓口は応答が不安定なため使わない）。
取得に失敗した日は何も書き換えず、終了コード 2 でジョブを失敗させて通知する。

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

FOLLOWERS_RE = re.compile(
    r'(<span data-auto="followers" title=")([^"]*)("><strong>)([\d,]+)(</strong> フォロワー</span>)'
)
CATEGORY_RE = re.compile(
    r"\{ id: '(?P<id>[a-z]+)',.*?"
    r"articleTitle: '(?P<title>(?:[^'\\]|\\.)*)',\s*"
    r"articleUrl: 'https://x\.com/" + HANDLE + r"/status/(?P<sid>\d+)',\s*"
    r"publishedCountLabel: '(?P<label>(?:[^'\\]|\\.)*)' \}"
)
SERIES_RE = re.compile(
    r"\{ id: '(?P<id>[^']+)',\s*label: '(?P<label>(?:[^'\\]|\\.)*)',.*?"
    r"firstEpisodeUrl: 'https://x\.com/" + HANDLE + r"/status/(?P<sid>\d+)'"
)
POST_LABEL_RE = re.compile(r"^ポスト(\d+)件(?:＋リンク(\d+)件)?$")
URL_IN_TEXT_RE = re.compile(r"https?://[^\s　）)」』]+")
STATUS_ID_RE = re.compile(r"/status/(\d+)")
FIRST_EP_LABEL_RE = re.compile(r"^第\s*(1|１|一)\s*話")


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
        c["title"] = js_unescape(c["title"])
        c["label"] = js_unescape(c["label"])
    series = [m.groupdict() for m in SERIES_RE.finditer(html)]
    fm = FOLLOWERS_RE.search(html)
    followers = int(fm.group(4).replace(",", "")) if fm else None
    if not works or len(categories) < 8 or followers is None:
        raise ValueError(f"index.html の構造が想定外です（作品{len(works)}件・カテゴリ{len(categories)}件・フォロワー欄{'あり' if fm else 'なし'}）")
    return {"works": works, "categories": categories, "series": series, "followers": followers}


# ---------------------------------------------------------------------------
# X 記事の読み取り
# ---------------------------------------------------------------------------
def norm_url(u):
    u = u.strip().split("?")[0].split("#")[0].rstrip("/")
    return re.sub(r"^https?://(www\.)?", "", u).lower()


def analyze_article(tweet):
    """記事タイトル、埋め込みポストID（出現順）、リンク、見出し区切りを取り出す。"""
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


def build_post_label(tweet_count, link_count):
    return f"ポスト{tweet_count}件" + (f"＋リンク{link_count}件" if link_count else "")


# ---------------------------------------------------------------------------
# 更新と点検
# ---------------------------------------------------------------------------
def run(html, fetch=fetch_json, today=None):
    today = today or datetime.datetime.now(JST).date()
    data = parse_index(html)
    changes, issues = [], []

    # --- カテゴリ別 X 記事（各ポストの応答に入っている投稿者情報からフォロワー数も得る）
    articles = {}
    follower_samples = []
    for cat in data["categories"]:
        tweet = fetch(f"{API}/status/{cat['sid']}").get("tweet") or {}
        author = tweet.get("author") or {}
        if str(author.get("screen_name", "")).lower() == HANDLE and isinstance(author.get("followers"), int):
            follower_samples.append(author["followers"])
        info = analyze_article(tweet)
        if info is None:
            issues.append(f"「{cat['title']}」（{cat['id']}）の X 記事を読めませんでした。削除・非公開・URL 変更がないか確認してください。https://x.com/{HANDLE}/status/{cat['sid']}")
            continue
        articles[cat["id"]] = info
        new_title, new_label = cat["title"], cat["label"]

        if info["title"] and info["title"] != cat["title"]:
            new_title = info["title"]
            changes.append(f"{cat['id']} の記事タイトル「{cat['title']}」→「{new_title}」")

        m = POST_LABEL_RE.match(cat["label"])
        if m:
            old_count = int(m.group(1))
            candidate = build_post_label(len(info["tweets"]), len(info["links"]))
            if candidate != cat["label"]:
                if old_count > 0 and len(info["tweets"]) == 0:
                    issues.append(f"「{cat['title']}」の埋め込みポストが 0 件になったため、件数の自動反映を見送りました（表記は「{cat['label']}」のまま）。")
                else:
                    new_label = candidate
                    changes.append(f"{cat['id']} の件数「{cat['label']}」→「{new_label}」")
        elif cat["id"] == "commercial" and (info["tweets"] or info["links"]):
            issues.append(f"商業作品の X 記事に掲載（ポスト{len(info['tweets'])}件・リンク{len(info['links'])}件）が現れました。公式発表済みであることを確認のうえ、件数表記「{cat['label']}」とブログ側の掲載を正本に合わせて更新してください。")

        if (new_title, new_label) != (cat["title"], cat["label"]):
            def repl(mm, cid=cat["id"]):
                if mm.group("id") != cid:
                    return mm.group(0)
                s = mm.group(0)
                s = s.replace(f"articleTitle: '{js_escape(cat['title'])}'", f"articleTitle: '{js_escape(new_title)}'", 1)
                s = s.replace(f"publishedCountLabel: '{js_escape(cat['label'])}'", f"publishedCountLabel: '{js_escape(new_label)}'", 1)
                return s
            html = CATEGORY_RE.sub(repl, html)

    # --- フォロワー数（取得時刻の差で数件揺れることがあるので最大値を採る）
    if not follower_samples:
        raise SourceError("フォロワー数を取得できませんでした（どの記事の応答にも投稿者情報がない）")
    new_followers = max(follower_samples)
    old_followers = data["followers"]
    if new_followers != old_followers:
        ratio = abs(new_followers - old_followers) / max(old_followers, 1)
        if new_followers <= 0 or ratio > 0.2:
            issues.append(f"フォロワー数が {old_followers:,} → {new_followers:,} と大きく変わったため、自動反映を見送りました。X のプロフィールで確認してください。")
        else:
            stamp = f"毎日自動確認（最終変更 {today.year}年{today.month}月{today.day}日）"
            html = FOLLOWERS_RE.sub(
                lambda m: f"{m.group(1)}{stamp}{m.group(3)}{new_followers:,}{m.group(5)}", html, count=1)
            changes.insert(0, f"フォロワー数 {old_followers:,} → {new_followers:,}")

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

        # 「第1話から読む」のリンク先 = X 記事上でそのシリーズの第1話か
        for s in data["series"]:
            ids = {STATUS_ID_RE.search(u).group(1) for w in works if w.get("seriesId") == s["id"]
                   for u in w.get("urls", []) if STATUS_ID_RE.search(u)}
            section = next((sec for sec in fan["sections"] if ids & {tid for _, tid in sec["items"]}), None)
            if not section:
                issues.append(f"シリーズ「{js_unescape(s['label'])}」の作品が X 記事「二次創作SS」のどの見出しにも見当たらず、第1話を照合できませんでした。")
                continue
            first = next((tid for label, tid in section["items"] if FIRST_EP_LABEL_RE.match(label)), None) \
                or section["items"][0][1]
            if first != s["sid"]:
                issues.append(
                    f"シリーズ「{js_unescape(s['label'])}」の「第1話から読む」は {s['sid']} を指していますが、"
                    f"X 記事「二次創作SS」の{section['heading']}では第1話が {first} です。"
                    f"https://x.com/{HANDLE}/status/{first}")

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
