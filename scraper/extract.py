"""美術館サイトの一覧ページ・詳細ページから展覧会情報を取り出す汎用ロジック。"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date
from urllib.parse import urldefrag, urljoin, urlparse

from bs4 import BeautifulSoup, Tag

from .dates import best_range, find_until, normalize

LINK_HINTS = re.compile(
    r"(exhibit|exhibition|exh|/ex/|tenrankai|kikakuten|program|special|event|show|展)", re.I)
SKIP_TEXT = re.compile(
    r"^(過去の展覧会|過去|アーカイブ|archive|past|一覧|一覧へ|もっと見る|more|view more|read more|詳しく|詳細|"
    r"次へ|前へ|next|prev|english|en|jp|日本語|page ?\d+|\d+)$", re.I)
SKIP_URL = re.compile(r"\.(pdf|jpe?g|png|gif|webp|zip|mp4|docx?|xlsx?)($|\?)|/(past|archive|archives)/?$|"
                      r"[?&]page=|/page/\d+|mailto:|tel:|javascript:", re.I)
BAD_IMG = re.compile(r"(logo|icon|favicon|sprite|banner_sns|/sns|twitter|facebook|instagram|line_|youtube|"
                     r"arrow|btn|button|loading|spacer|blank|noimage|no_image|dummy|qr|\.svg)", re.I)
POSTER_IMG = re.compile(r"(poster|flyer|chirashi|チラシ|ポスター|mainvisual|main_visual|key_?visual|kv|ogp|"
                        r"thumb|eyecatch|hero)", re.I)


@dataclass
class LinkHint:
    url: str
    title: str = ""
    start: date | None = None
    end: date | None = None
    image: str | None = None


@dataclass
class Detail:
    url: str
    title: str = ""
    start: date | None = None
    end: date | None = None
    description: str = ""
    images: list[str] = field(default_factory=list)


def soupify(content: bytes | str, url: str = "") -> BeautifulSoup:
    return BeautifulSoup(content, "lxml")


def _text(el) -> str:
    return re.sub(r"\s+", " ", el.get_text(" ", strip=True)) if el else ""


def _img_src(img: Tag, base: str) -> str | None:
    for attr in ("data-src", "data-original", "data-lazy-src", "src"):
        v = img.get(attr)
        if v and not v.startswith("data:"):
            return urljoin(base, v.strip())
    srcset = img.get("data-srcset") or img.get("srcset")
    if srcset:
        last = srcset.split(",")[-1].strip().split(" ")[0]
        if last:
            return urljoin(base, last)
    return None


def _strip_chrome(soup: BeautifulSoup) -> BeautifulSoup:
    s = BeautifulSoup(str(soup), "lxml")
    for el in s.select("script, style, noscript, header, nav, footer, aside, form, iframe, "
                       "[role=navigation], [class*=breadcrumb], [id*=breadcrumb], [class*=gnav], [id*=gnav]"):
        el.decompose()
    return s


def discover_links(soup: BeautifulSoup, base_url: str, pattern: str | None = None,
                   limit: int = 12, ref: date | None = None) -> list[LinkHint]:
    """一覧ページから展覧会の詳細ページらしいリンクを集める。"""
    body = _strip_chrome(soup)
    base_host = urlparse(base_url).netloc
    base_clean = urldefrag(base_url)[0].rstrip("/")
    rx = re.compile(pattern) if pattern else None
    hints: dict[str, LinkHint] = {}
    order: list[tuple[float, str]] = []
    for i, a in enumerate(body.find_all("a", href=True)):
        href = a["href"].strip()
        url = urldefrag(urljoin(base_url, href))[0]
        if not url.startswith("http") or SKIP_URL.search(url):
            continue
        if url.rstrip("/") == base_clean:
            continue
        atext = _text(a)
        if SKIP_TEXT.match(atext or "-"):
            continue
        if rx:
            if not rx.search(url):
                continue
        else:
            if urlparse(url).netloc != base_host:
                continue
            if not LINK_HINTS.search(urlparse(url).path + "?" + urlparse(url).query):
                continue
        # カード（li/article など）の範囲を推定してヒントを集める
        card = a
        for _ in range(4):
            parent = card.parent
            if parent is None or parent.name in ("body", "html", "main"):
                break
            if len(_text(parent)) > 500:
                break
            others = {urldefrag(urljoin(base_url, x["href"].strip()))[0] for x in parent.find_all("a", href=True)}
            others = {o for o in others - {url}
                      if (rx.search(o) if rx else LINK_HINTS.search(urlparse(o).path))}
            if others:
                break  # 別の展覧会へのリンクを含む＝カードの外に出た
            card = parent
        ctext = _text(card)
        rng = best_range(ctext, ref)
        img = None
        for im in card.find_all("img"):
            src = _img_src(im, base_url)
            if src and not BAD_IMG.search(src):
                img = src
                break
        title = ""
        h = card.find(["h1", "h2", "h3", "h4", "h5"])
        if h:
            title = _text(h)
        if not title:
            title = atext
        h0 = hints.get(url)
        if h0 is None:
            hints[url] = LinkHint(url, title[:200], rng[0] if rng else None, rng[1] if rng else None, img)
            score = (10 if rng else 0) + (3 if img else 0) - i / 1000
            order.append((score, url))
        else:
            h0.title = h0.title or title
            h0.image = h0.image or img
            if not h0.start and rng:
                h0.start, h0.end = rng
    # 日付が見えるカードを優先しつつ、ページ上の順序もある程度保つ
    ranked = [u for _, u in sorted(order, key=lambda x: -x[0])]
    return [hints[u] for u in ranked[:limit]]


def _jsonld(soup: BeautifulSoup) -> list[dict]:
    out = []
    for s in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(s.string or "")
        except (json.JSONDecodeError, TypeError):
            continue
        stack = data if isinstance(data, list) else [data]
        while stack:
            d = stack.pop()
            if isinstance(d, dict):
                if "@graph" in d:
                    stack.extend(d["@graph"])
                out.append(d)
            elif isinstance(d, list):
                stack.extend(d)
    return out


def _meta(soup: BeautifulSoup, *names: str) -> str:
    for n in names:
        m = soup.find("meta", attrs={"property": n}) or soup.find("meta", attrs={"name": n})
        if m and m.get("content"):
            return m["content"].strip()
    return ""


def clean_title(raw: str, venue_names: list[str]) -> str:
    t = normalize(raw).strip()
    parts = [p.strip() for p in re.split(r"\s+[|｜/]\s+|\s*[|｜]\s*|\s+[-–—]\s+", t) if p.strip()]
    vn = [normalize(v) for v in venue_names if v]

    def is_site(p):
        return any(v and (v in p or p in v) for v in vn) or re.fullmatch(
            r"(展覧会|展示|企画展|特別展|exhibitions?|展覧会情報|現在の展覧会|top|home|ホーム)", p, re.I)

    keep = [p for p in parts if not is_site(p)]
    t = keep[0] if keep else (parts[0] if parts else t)
    return t.strip(" 　-–—|｜")[:160]


def extract_detail(soup: BeautifulSoup, url: str, venue_names: list[str],
                   hint: LinkHint | None = None, ref: date | None = None) -> Detail:
    d = Detail(url=url)
    events = [j for j in _jsonld(soup) if str(j.get("@type", "")).lower().endswith(("event", "exhibitionevent"))]

    # タイトル
    candidates = []
    for ev in events:
        if ev.get("name"):
            candidates.append(str(ev["name"]))
    candidates.append(_meta(soup, "og:title", "twitter:title"))
    body = _strip_chrome(soup)
    h1 = body.find("h1")
    if h1:
        candidates.append(_text(h1))
    if hint and hint.title and len(hint.title) >= 4:
        candidates.append(hint.title)
    if soup.title:
        candidates.append(_text(soup.title))
    for c in candidates:
        ct = clean_title(c, venue_names) if c else ""
        if len(ct) >= 2 and not any(normalize(v) == ct for v in venue_names):
            d.title = ct
            break

    # 会期
    for ev in events:
        try:
            s = date.fromisoformat(str(ev.get("startDate", ""))[:10])
            e = date.fromisoformat(str(ev.get("endDate", ""))[:10])
            if e >= s:
                d.start, d.end = s, e
                break
        except ValueError:
            continue
    text = _text(body.find("main") or body.find("article") or body)
    if not d.start:
        rng = best_range(text[:6000], ref)
        if rng:
            d.start, d.end = rng
    if not d.start and hint and hint.start:
        d.start, d.end = hint.start, hint.end
    if not d.start:
        until = find_until(text[:3000], ref)
        if until:
            d.end = until

    d.description = _meta(soup, "og:description", "description", "twitter:description")[:300]

    # 画像候補（ポスターらしいもの → JSON-LD → og:image → 一覧のサムネ → 本文の大きい画像）
    imgs: list[str] = []
    content_imgs = []
    for im in body.find_all("img"):
        src = _img_src(im, url)
        if not src or BAD_IMG.search(src):
            continue
        try:
            w = int(str(im.get("width", "0")).replace("px", "") or 0)
        except ValueError:
            w = 0
        if 0 < w < 150:
            continue
        label = " ".join([src, im.get("alt", ""), " ".join(im.get("class", []))])
        content_imgs.append((bool(POSTER_IMG.search(label)) or (d.title and d.title[:6] in im.get("alt", "")), src))
    # CSS の背景画像として置かれたキービジュアル（style="background-image:url(...)"）
    for el in body.select("[style*=background]")[:20]:
        m = re.search(r"url\(\s*['\"]?([^'\")]+)", el.get("style", ""))
        if m and not m.group(1).startswith("data:"):
            src = urljoin(url, m.group(1))
            if not BAD_IMG.search(src):
                label = src + " " + " ".join(el.get("class", []))
                content_imgs.append((bool(POSTER_IMG.search(label)), src))
    imgs += [s for p, s in content_imgs if p]
    for ev in events:
        im = ev.get("image")
        if isinstance(im, dict):
            im = im.get("url")
        if isinstance(im, list) and im:
            im = im[0] if isinstance(im[0], str) else im[0].get("url")
        if isinstance(im, str):
            imgs.append(urljoin(url, im))
    for m in (_meta(soup, "og:image", "og:image:url"), _meta(soup, "twitter:image", "twitter:image:src")):
        if m:
            imgs.append(urljoin(url, m))
    if hint and hint.image:
        imgs.append(hint.image)
    imgs += [s for p, s in content_imgs[:6] if not p]
    seen = set()
    d.images = [i for i in imgs if not (i in seen or seen.add(i)) and not BAD_IMG.search(i)][:6]
    return d


def links_from_feed(content: bytes, base_url: str, limit: int = 15) -> list[LinkHint]:
    s = BeautifulSoup(content, "xml")
    out = []
    for item in s.find_all(["item", "entry"])[:limit]:
        link = item.find("link")
        href = (link.get("href") if link and link.get("href") else _text(link)) if link else ""
        if href:
            out.append(LinkHint(urljoin(base_url, href), _text(item.find("title"))))
    return out
