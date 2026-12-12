"""国立新美術館「アートコモンズ」の検索結果一覧から、小さなギャラリーの展覧会も含めて取り込む。"""
from __future__ import annotations

import hashlib
import re
from datetime import date, timedelta
from urllib.parse import urljoin

from .dates import best_range, normalize
from .extract import _text, soupify

DETAIL = re.compile(r"/artcommons/user/detail/\d+")

# 住所の区市町村 → サイト上のエリア
WARD_AREA = {
    "台東区": "上野・谷中", "荒川区": "上野・谷中", "北区": "上野・谷中",
    "千代田区": "丸の内・銀座・竹橋", "中央区": "丸の内・銀座・竹橋",
    "港区": "六本木・青山・白金",
    "渋谷区": "渋谷・表参道",
    "新宿区": "新宿・初台", "中野区": "新宿・初台",
    "文京区": "文京・池袋", "豊島区": "文京・池袋",
    "江東区": "清澄白河・両国", "墨田区": "清澄白河・両国", "江戸川区": "清澄白河・両国",
    "葛飾区": "清澄白河・両国", "足立区": "清澄白河・両国",
    "目黒区": "恵比寿・目黒・品川", "品川区": "恵比寿・目黒・品川", "大田区": "恵比寿・目黒・品川",
    "世田谷区": "世田谷・杉並・練馬", "杉並区": "世田谷・杉並・練馬", "練馬区": "世田谷・杉並・練馬",
    "板橋区": "世田谷・杉並・練馬",
}


def area_from_address(addr: str) -> str | None:
    a = normalize(addr)
    if "神奈川" in a:
        return "神奈川"
    if "埼玉" in a or "千葉" in a:
        return "埼玉・千葉"
    for ward, area in WARD_AREA.items():
        if ward in a:
            return area
    if re.search(r"東京都\s*\S+?[市町村]", a) or re.search(r"(八王子|町田|府中|調布|三鷹|武蔵野|立川|国分寺|小平|多摩)", a):
        return "多摩"
    return None


def guess_kind(name: str) -> str:
    if re.search(r"博物館|資料館|記念館|文学館|ミュージアム$", name):
        return "history"
    if "美術館" in name:
        return "museum"
    if re.search(r"写真|フォト|photo|デザイン|design", name, re.I):
        return "design"
    return "gallery"


def norm_name(s: str) -> str:
    return re.sub(r"[\s・　\-_／/()（）「」]", "", normalize(s)).lower()


def scrape_artcommons(fx, v: dict, today: date, known: dict[str, dict], cache: dict, verbose=False):
    """戻り値: (items, 新しく見つかった会場 {id: venue})"""
    max_pages = int(v.get("max_pages", 12))
    max_new = int(v.get("max_new_venues", 40))
    floor = today - timedelta(days=150)
    rows = []
    for page in range(1, max_pages + 1):
        url = v["list_url"] + (f"&page={page}" if page > 1 else "")
        content, final, _ = fx.get(url)
        soup = soupify(content, final)
        page_rows = []
        for a in soup.find_all("a", href=DETAIL):
            durl = urljoin(final, a["href"])
            row = a
            for _ in range(5):
                p = row.parent
                if p is None or len(p.find_all("a", href=DETAIL)) > 1:
                    break
                row = p
            rtext = _text(row)
            rng = best_range(rtext, today)
            if not rng:
                continue
            venue_a = next((x for x in row.find_all("a", href=True) if not DETAIL.search(x["href"])), None)
            vname = _text(venue_a) if venue_a else ""
            vurl = urljoin(final, venue_a["href"]) if venue_a else ""
            page_rows.append((_text(a), rng[0], rng[1], durl, vname, vurl))
        rows += page_rows
        if verbose:
            print(f"    page {page}: {len(page_rows)} rows")
        if not page_rows or min(r[1] for r in page_rows) < floor:
            break  # 開幕日の新しい順なので、十分古いところまで来たら終わり

    by_name = {norm_name(k): k for k in known}
    new_venues: dict[str, dict] = {}
    addr_cache: dict = cache.setdefault("artcommons_venues", {})
    items = []
    looked_up = 0
    for title, s, e, durl, vname, vurl in rows:
        if e < today or s > today + timedelta(days=400) or not title:
            continue
        key = norm_name(vname)
        if key in by_name:
            vid = known[by_name[key]]["id"]
        else:
            vid = "ac-" + hashlib.sha1(key.encode()).hexdigest()[:10]
            if vid not in new_venues:
                info = addr_cache.get(vid)
                if info is None and looked_up < max_new:
                    looked_up += 1
                    info = {"area": None, "url": ""}
                    try:
                        c, f, _ = fx.get(durl)
                        ds = soupify(c, f)
                        txt = _text(ds)
                        m = re.search(r"会場住所\s*(.{0,80})", txt)
                        info["area"] = area_from_address(m.group(1) if m else txt[:3000])
                        hp = re.search(r"ホームページ\s*(https?://\S+)", txt)
                        info["url"] = hp.group(1) if hp else ""
                    except Exception as ex:  # noqa: BLE001
                        if verbose:
                            print(f"    ! {durl}: {ex}")
                    addr_cache[vid] = info
                info = info or {"area": None, "url": ""}
                new_venues[vid] = {"id": vid, "name": vname or "（会場不明）", "area": info.get("area") or "東京（エリア未確認）",
                                   "kind": guess_kind(vname), "url": info.get("url", ""), "list_url": "",
                                   "via": "artcommons"}
        items.append({
            "id": hashlib.sha1(durl.encode()).hexdigest()[:12],
            "title": normalize(title)[:160], "venue_id": vid,
            "start": s.isoformat(), "end": e.isoformat(), "url": durl,
            "description": "", "images": [], "source": "artcommons",
        })
    return items, new_venues


_SUFFIX = re.compile(r"(展覧会|写真展|作品展|個展|二人展|グループ展|企画展|特別展|展示会|展|exhibition)$", re.I)


def title_core(title: str) -> str:
    t = norm_name(re.sub(r"[「」『』【】〈〉《》\"'“”]", "", title))
    t = _SUFFIX.sub("", t)
    return t[:8] if len(t) >= 2 else norm_name(title)


def enrich_images(fx, items: list[dict], cache: dict, max_new: int = 120, verbose=False):
    """アートコモンズの詳細ページにある「展覧会ホームページ」から公式画像を探す。

    取りに行ったページの本文に展覧会名が含まれているときだけ採用する（別の展示の画像を誤って付けないため）。
    結果は cache に保存し、次回からは取りに行かない。
    """
    from concurrent.futures import ThreadPoolExecutor

    from .extract import extract_detail

    store: dict = cache.setdefault("artcommons_images", {})
    todo = [it for it in items if it["id"] not in store][:max_new]

    def homepage_of(it):
        try:
            c, f, _ = fx.get(it["url"])
            txt = _text(soupify(c, f))
            m = re.search(r"展覧会ホームページ\s*(https?://[^\s　]+)", txt)
            return m.group(1).rstrip("。、)）") if m else None
        except Exception:  # noqa: BLE001
            return None

    def images_from(it, hp):
        if not hp:
            return []
        try:
            c, f, ctype = fx.get(hp, referer=it["url"])
            if ctype and "html" not in ctype:
                return []
            s = soupify(c, f)
            page_text = norm_name(" ".join([s.title.get_text() if s.title else "", _text(s)[:6000]]))
            if title_core(it["title"]) not in page_text:
                return []
            return extract_detail(s, f, [], None).images
        except Exception:  # noqa: BLE001
            return []

    # 詳細ページは同じサイトなので順番に、各館・ギャラリーのページは並行して取りに行く
    with ThreadPoolExecutor(max_workers=6) as pool:
        futs = []
        for it in todo:
            hp = homepage_of(it)
            futs.append((it, hp, pool.submit(images_from, it, hp)))
        for it, hp, fut in futs:
            store[it["id"]] = {"homepage": hp, "images": fut.result()}
    found = 0
    for it in items:
        info = store.get(it["id"])
        if info:
            if info.get("images"):
                it["images"] = info["images"]
                found += 1
            if info.get("homepage"):
                it["homepage"] = info["homepage"]
    if verbose or True:
        print(f"  [artcommons] 画像 {found}/{len(items)}件（今回新たに調べたページ {len(todo)}件）")
