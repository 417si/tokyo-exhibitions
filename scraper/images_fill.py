"""画像が見つからなかった展覧会について、公式サイトの中から展覧会のページを探して画像を補う。

1. 展覧会ホームページ（アートコモンズに登録されたもの）
2. 会場の一覧ページ・トップページ
の順に開き、そのページ自体に展覧会名が書かれていればそのページの画像を、
そうでなければ展覧会名を含むリンク（文字・画像の alt）を1段たどって、そのページの画像を使う。
どの場合も、開いたページに展覧会名が書かれていることを確認してから採用する。
"""
from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urldefrag, urljoin

import yaml

from .directory import norm_name, title_core
from .extract import _text, extract_detail, soupify

RETRY_AFTER = 3 * 86400


def _page_has(soup, core: str) -> bool:
    head = soup.title.get_text() if soup.title else ""
    return core in norm_name(head + " " + _text(soup)[:8000])


def _find(fx, it: dict, venue: dict) -> list[str]:
    core = title_core(it["title"])
    if len(core) < 2:
        return []
    starts = []
    for u in [it.get("homepage"), it.get("url") if it.get("source") != "artcommons" else None]:
        if u:
            starts.append(u)
    lu = venue.get("list_url")
    starts += lu if isinstance(lu, list) else [lu]
    starts.append(venue.get("url"))
    seen = set()
    for s in starts:
        if not s or not str(s).startswith("http") or s in seen:
            continue
        seen.add(s)
        try:
            c, f, ctype = fx.get(s)
        except Exception:  # noqa: BLE001
            continue
        if ctype and "html" not in ctype:
            continue
        soup = soupify(c, f)
        # 展覧会名を含むリンクを1段たどる
        for a in soup.find_all("a", href=True):
            label = " ".join([a.get_text(" ", strip=True), a.get("title", "")] +
                             [im.get("alt", "") for im in a.find_all("img")])
            if core not in norm_name(label):
                continue
            href = urldefrag(urljoin(f, a["href"]))[0]
            if not href.startswith("http") or href in seen:
                continue
            seen.add(href)
            try:
                c2, f2, t2 = fx.get(href, referer=f)
            except Exception:  # noqa: BLE001
                continue
            if t2 and "html" not in t2:
                continue
            s2 = soupify(c2, f2)
            if _page_has(s2, core):
                imgs = extract_detail(s2, f2, [venue.get("name", "")], None).images
                if imgs:
                    if not it.get("url") or it.get("source") in ("seed", "artcommons"):
                        it["homepage"] = f2
                    return imgs
        # 開いたページ自体がその展覧会のページ
        if _page_has(soup, core):
            d = extract_detail(soup, f, [venue.get("name", "")], None)
            # 一覧ページで別の展示の画像を拾わないよう、ポスターらしい画像かページ固有の画像だけ使う
            if d.images and (s == it.get("homepage") or len(soup.find_all("a", href=True)) < 400):
                return d.images[:1]
    return []


def fill_missing(fx, items: list[dict], venues: dict, cache: dict, max_new: int = 150):
    store: dict = cache.setdefault("found_images", {})
    now = time.time()
    todo = []
    for it in items:
        if it.get("images"):
            continue
        rec = store.get(it["id"])
        if rec and (rec["images"] or now - rec["t"] < RETRY_AFTER):
            if rec["images"]:
                it["images"] = rec["images"]
                if rec.get("homepage"):
                    it.setdefault("homepage", rec["homepage"])
            continue
        todo.append(it)
    todo = todo[:max_new]

    def work(it):
        return _find(fx, it, venues.get(it["venue_id"], {}))

    with ThreadPoolExecutor(max_workers=8) as pool:
        for it, imgs in zip(todo, pool.map(work, todo)):
            store[it["id"]] = {"images": imgs, "t": now, "homepage": it.get("homepage")}
            if imgs:
                it["images"] = imgs
    left = sum(1 for i in items if not i.get("images"))
    print(f"画像の補完: 今回 {len(todo)}件を調べ、{sum(1 for i in todo if i.get('images'))}件で見つかりました（画像なし残り {left}件）")


def apply_overrides(items: list[dict], path: Path):
    """config/images.yaml に手で書いた公式画像のURLを最優先で使う。"""
    if not path.exists():
        return
    rows = yaml.safe_load(path.read_text(encoding="utf-8")) or []
    by_url = {r["url"]: r for r in rows if isinstance(r, dict) and r.get("url")}
    by_title = {norm_name(r["title"]): r for r in rows if isinstance(r, dict) and r.get("title")}
    for it in items:
        r = by_url.get(it.get("url")) or by_url.get(it.get("homepage")) or by_title.get(norm_name(it["title"]))
        if r and r.get("image"):
            it["images"] = [r["image"]] + [u for u in it.get("images", []) if u != r["image"]]
            if r.get("page"):
                it["homepage"] = r["page"]
