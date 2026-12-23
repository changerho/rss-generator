"""Local manager logic, independent of GUI."""
import copy
import ipaddress
import json
import re
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

import requests
from lxml import html
from generate import extract_html, fetch_page, select, clean

REPO = "https://github.com/changerho/rss-generator.git"
RAW = "https://raw.githubusercontent.com/changerho/rss-generator/main/sources.json"
PAGES = "https://changerho.github.io/rss-generator/"
DEFAULT_EXCLUDE = r"/(?:category|tag|author|page|wp-admin|wp-content)(?:/|$)|[?]s=|/feed/?$"


def check_public_url(url):
    p = urlsplit(url)
    if p.scheme not in ("http", "https") or not p.hostname or p.username or p.password:
        raise ValueError("請提供公開 HTTP 或 HTTPS 網址，不可包含帳密")
    host = p.hostname.lower()
    if host == "localhost" or host.endswith((".local", ".localhost", ".internal")) or "." not in host:
        raise ValueError("只能設定公開網站，不接受內部網址")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return
    if not ip.is_global:
        raise ValueError("不接受私人 IP 或本機網址")


def validate_source(c):
    if not re.fullmatch(r"[a-z0-9_-]{1,64}", c.get("id", "")):
        raise ValueError("ID 需為 1–64 個小寫英數、- 或 _")
    if not c.get("name", "").strip():
        raise ValueError("請輸入網站名稱")
    check_public_url(c["url"])
    rule = c.get("selector", {})
    if len(rule) != 1 or next(iter(rule), None) not in ("xpath", "css") or not str(next(iter(rule.values()), "")).strip():
        raise ValueError("請選擇 CSS 或 XPath 並填入規則")
    probe = select(html.fromstring("<html><body></body></html>"), rule)
    if not isinstance(probe, list):
        raise ValueError("規則必須選取 HTML 元素，而非數值或文字")
    for name in ("include_url", "exclude_url"):
        if c.get(name):
            re.compile(c[name])
    limit, minimum, short = (int(c.get("limit", 50)), int(c.get("minimum_items", 2)), int(c.get("min_title_length", 8)))
    if not (1 <= limit <= 200 and 1 <= minimum <= limit and 1 <= short <= 100):
        raise ValueError("保留篇數 1–200、最低篇數 1–保留篇數、標題長度 1–100")
    return c


def validate_all(configs):
    ids = set()
    for c in configs:
        validate_source(c)
        if c["id"] in ids:
            raise ValueError("重複的 ID：" + c["id"])
        ids.add(c["id"])
    return configs


def candidate_rules(body):
    doc = html.fromstring(body)
    base = ["article h2 a", "article h3 a", "h2 a", "h3 a", "article a", "main h2 a", "main h3 a", "table tr td a", "ul li a"]
    counts = {}
    for anchor in doc.xpath("//a[@href]")[:2500]:
        if len(clean(anchor.text_content())) < 4:
            continue
        for node in [anchor, *list(anchor.iterancestors())[:3]]:
            if not isinstance(node.tag, str) or node.tag in ("html", "body", "main", "nav", "header", "footer"):
                continue
            for cls in (node.get("class", "").split())[:4]:
                if re.fullmatch(r"[a-zA-Z_][\w-]{0,60}", cls):
                    rule = f"a.{cls}" if node is anchor else f"{node.tag}.{cls} a"
                    counts[rule] = counts.get(rule, 0) + 1
    others = [k for k, v in sorted(counts.items(), key=lambda x: -x[1]) if v >= 2][:30]
    return list(dict.fromkeys(base+others))


def detect(body, final_url, config):
    results = []
    seen = set()
    for rule in candidate_rules(body):
        try:
            c = dict(config, selector={"css":rule}, limit=50)
            items = extract_html(body, final_url, c)
            if len(items) < int(c.get("minimum_items", 2)):
                continue
            fingerprint = tuple(i["link"] for i in items)
            if fingerprint in seen:
                continue
            seen.add(fingerprint)
            # Prefer focused headings and populated date fields over giant generic lists.
            score = min(len(items), 20) + 5*sum(bool(i["pubDate"]) for i in items)/len(items)
            if "h2 " in rule or "h3 " in rule:
                score += 9
            if "article " in rule:
                score += 3
            if rule in ("article a", "ul li a", "table tr td a"):
                score -= 6
            results.append({"selector":rule, "items":items, "score":score})
        except Exception:
            continue
    return sorted(results, key=lambda x: -x["score"])[:20]


def download_page(config):
    check_public_url(config["url"])
    return fetch_page(config)


def remote_sources():
    resp = requests.get(RAW, headers={"Cache-Control":"no-cache"}, timeout=20)
    resp.raise_for_status()
    return validate_all(resp.json())


def remote_status():
    resp = requests.get(PAGES+"status.json", headers={"Cache-Control":"no-cache"}, timeout=15)
    resp.raise_for_status()
    return resp.json()


def git(path, *args, timeout=180):
    try:
        result = subprocess.run(["git", *args], cwd=path, text=True, encoding="utf-8",
                                errors="replace", capture_output=True, timeout=timeout)
    except FileNotFoundError as exc:
        raise RuntimeError("找不到 Git。請先安裝 Git for Windows。") from exc
    if result.returncode:
        raise RuntimeError((result.stderr or result.stdout or "Git 執行失敗").strip()[-1200:])
    return result.stdout


def sync_sources(configs, baseline, repo=REPO):
    """Optimistic comparison via isolated clone, no force push or filesystem reset."""
    validate_all(configs)
    with tempfile.TemporaryDirectory(prefix="rss-manager-") as tmp:
        folder = Path(tmp)/"repo"
        git(tmp, "clone", "--depth", "1", "--branch", "main", repo, str(folder))
        path = folder/"sources.json"
        remote = json.loads(path.read_text(encoding="utf-8"))
        if remote == configs:
            return "設定已與 GitHub 一致"
        if remote != baseline:
            raise RuntimeError("GitHub 上的網站設定已變動；請先匯出草稿，再重新載入並合併。沒有覆寫遠端。")
        path.write_text(json.dumps(configs, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
        git(folder, "add", "--", "sources.json")
        git(folder, "commit", "-m", "Update website sources via RSS Manager")
        git(folder, "push", "origin", "HEAD:main")
        return "設定同步成功，GitHub Actions 將開始發布 RSS"
