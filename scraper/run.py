"""会場リストを巡回して data/exhibitions.json を作る。

    python -m scraper.run                 # 全会場
    python -m scraper.run --only tobikan  # 1会場だけ試す
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
import traceback
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import yaml

from . import llm
from .directory import enrich_images, norm_name, scrape_artcommons
from .extract import _strip_chrome, _text, discover_links, extract_detail, links_from_feed, soupify
from .fetch import Fetcher
from .images_fill import apply_overrides, fill_missing

JST = timezone(timedelta(hours=9))
ROOT = Path(__file__).resolve().parent.parent


def today_jst() -> date:
    return datetime.now(JST).date()


def item_id(url: str, title: str) -> str:
    return hashlib.sha1(f"{url}|{title}".encode()).hexdigest()[:12]


def _to_item(soup, url, v, names, hint, today, verbose=False):
    d = extract_detail(soup, url, names, hint, today)
    if (not d.start or not d.title) and llm.enabled():
        got = llm.extract(_text(_strip_chrome(soup))[:6000], today)
        if got:
            d.title = d.title or got["title"]
            d.start, d.end = got["start"], got["end"]
    if not d.end or not d.title:
        return None
    start = d.start or d.end
    if d.end < today or start > today + timedelta(days=400):
        return None
    if d.start and (d.end - d.start).days < 2 and not v.get("allow_short"):
        return None  # 講演会などの単日イベントは除外
    if verbose:
        print(f"    + {d.start}〜{d.end} {d.title} [{len(d.images)} img]")
    return {
        "id": item_id(url, d.title), "title": d.title, "venue_id": v["id"],
        "start": d.start.isoformat() if d.start else None, "end": d.end.isoformat(),
        "url": url, "description": d.description, "images": d.images, "source": "scrape",
    }


def scrape_venue(fx: Fetcher, v: dict, today: date, verbose=False) -> list[dict]:
    render = bool(v.get("render"))
    names = [v["name"], *v.get("aliases", [])]
    limit = int(v.get("max_items", 12))
    list_urls = v["list_url"] if isinstance(v.get("list_url"), list) else [v.get("list_url")]
    items = []
    errors = []
    for list_url in ([v["feed"]] if v.get("feed") else list_urls):
        try:
            content, final, _ = fx.get(list_url, render=render)
        except Exception as e:  # noqa: BLE001
            errors.append(e)
            continue
        if v.get("feed"):
            hints = links_from_feed(content, final, limit)
            lsoup = None
        else:
            lsoup = soupify(content, final)
            hints = discover_links(lsoup, final, v.get("link_pattern"), limit * 2, today)
            if not hints and not render and fx.browser_fallback:
                # JavaScriptで一覧を描画するサイト → ブラウザで開き直す
                try:
                    content, final, _ = fx.render(list_url)
                    lsoup = soupify(content, final)
                    hints = discover_links(lsoup, final, v.get("link_pattern"), limit * 2, today)
                    if verbose:
                        print(f"    (browser) {len(hints)} links")
                except Exception as e:  # noqa: BLE001
                    if verbose:
                        print(f"    ! browser {list_url}: {e}")
        found = []
        fetched = 0
        for h in hints:
            if fetched >= limit:
                break
            if h.end and h.end < today:  # 一覧の時点で終了済みとわかるものは取りに行かない
                continue
            try:
                body, durl, ctype = fx.get(h.url, render=render, referer=final)
            except Exception as e:  # noqa: BLE001
                if verbose:
                    print(f"    ! {h.url}: {e}")
                continue
            fetched += 1
            if ctype and "html" not in ctype:
                continue
            it = _to_item(soupify(body, durl), durl, v, names, h, today, verbose)
            if it:
                found.append(it)
        if not found and lsoup is not None:
            # 一覧ページ自体が「開催中の展覧会」1件のページになっている館（サントリー・根津など）
            it = _to_item(lsoup, final, v, names, None, today, verbose)
            if it:
                found.append(it)
        items += found
    if not items and errors and len(errors) == len(list_urls):
        raise errors[0]
    # 同じ会場の複数展覧会で同じ画像 → サイト共通のOGP画像とみなして外す
    cnt = Counter(i["images"][0] for i in items if i["images"])
    for it in items:
        it["images"] = [u for u in it["images"] if cnt.get(u, 0) < 2]
    # 同じURLやタイトルの重複を除く
    seen, uniq = set(), []
    for it in items:
        key = (it["title"], it["start"])
        if it["url"] in seen or key in seen:
            continue
        seen.update([it["url"], key])
        uniq.append(it)
    return uniq


def load_manual(path: Path, venues: dict, today: date) -> list[dict]:
    if not path.exists():
        return []
    rows = yaml.safe_load(path.read_text(encoding="utf-8")) or []
    if not isinstance(rows, list):
        return []
    out = []
    for r in rows:
        if not r or not r.get("title") or not r.get("end"):
            continue
        end = date.fromisoformat(str(r["end"]))
        if end < today:
            continue
        vid = r.get("venue_id") or ("manual-" + hashlib.sha1(str(r.get("venue", "")).encode()).hexdigest()[:8])
        if vid not in venues:
            venues[vid] = {"id": vid, "name": r.get("venue", "（会場未設定）"), "area": r.get("area", "その他"),
                           "kind": r.get("kind", "gallery"), "url": r.get("venue_url", ""), "manual": True}
        out.append({
            "id": item_id(r.get("url", ""), r["title"]),
            "title": r["title"], "venue_id": vid,
            "start": str(r["start"]) if r.get("start") else None, "end": end.isoformat(),
            "url": r.get("url", ""), "description": r.get("note", ""),
            "images": [r["image"]] if r.get("image") else [], "source": "manual",
        })
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--venues", default=str(ROOT / "config/venues.yaml"))
    ap.add_argument("--manual", default=str(ROOT / "config/manual.yaml"))
    ap.add_argument("--seed", default=str(ROOT / "config/seed.yaml"))
    ap.add_argument("--out", default=str(ROOT / "data/exhibitions.json"))
    ap.add_argument("--state", default=str(ROOT / "cache/state.json"))
    ap.add_argument("--only", help="カンマ区切りの会場ID")
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--delay", type=float, default=2.0)
    ap.add_argument("--no-fill", action="store_true", help="画像の補完をしない")
    ap.add_argument("--fill-limit", type=int, default=150)
    ap.add_argument("--no-browser", action="store_true", help="ヘッドレスブラウザでの再取得をしない")
    ap.add_argument("-v", "--verbose", action="store_true")
    a = ap.parse_args(argv)

    today = today_jst()
    vlist = [v for v in yaml.safe_load(Path(a.venues).read_text(encoding="utf-8")) if v.get("enabled", True)]
    if a.only:
        ids = set(a.only.split(","))
        vlist = [v for v in vlist if v["id"] in ids]
    venues = {v["id"]: v for v in vlist}
    state_path = Path(a.state)
    state = json.loads(state_path.read_text()) if state_path.exists() else {}
    fx = Fetcher(delay=a.delay, browser_fallback=not a.no_browser)
    statuses: dict[str, dict] = {}
    results: dict[str, list] = {}
    found_venues: dict[str, dict] = state.get("found_venues", {})

    def run_one(v):
        t0 = time.time()
        try:
            if v.get("type") == "artcommons":
                items, nv = scrape_artcommons(fx, v, today, {x["name"]: x for x in vlist if not x.get("type")}, state, a.verbose)
                found_venues.update(nv)
                enrich_images(fx, items, state, int(v.get("max_new_images", 120)), a.verbose)
            else:
                items = scrape_venue(fx, v, today, a.verbose)
            return v, items, None, time.time() - t0
        except Exception as e:  # noqa: BLE001
            if a.verbose:
                traceback.print_exc()
            return v, None, f"{type(e).__name__}: {e}"[:300], time.time() - t0

    plain = [v for v in vlist if not v.get("render")]
    rendered = [v for v in vlist if v.get("render")]
    outcomes = []
    with ThreadPoolExecutor(max_workers=a.workers) as pool:
        futs = [pool.submit(run_one, v) for v in plain]
        for f in as_completed(futs):
            outcomes.append(f.result())
            v, items, err, sec = outcomes[-1]
            print(f"[{v['id']}] {'ERROR ' + err if err else str(len(items)) + '件'} ({sec:.0f}s)", flush=True)
    for v in rendered:
        outcomes.append(run_one(v))
        v, items, err, sec = outcomes[-1]
        print(f"[{v['id']}] (render) {'ERROR ' + err if err else str(len(items)) + '件'} ({sec:.0f}s)", flush=True)

    for v, items, err, _ in outcomes:
        prev = [i for i in state.get(v["id"], []) if i["end"] >= today.isoformat()]
        if err or (not items and prev):
            # 失敗・0件のときは前回の結果（まだ会期中のもの）を使う
            results[v["id"]] = prev
            statuses[v["id"]] = {"ok": False, "count": len(prev), "error": err or "0件（前回の結果を表示）",
                                 "stale": bool(prev)}
        else:
            results[v["id"]] = items
            state[v["id"]] = items
            statuses[v["id"]] = {"ok": True, "count": len(items), "error": None, "stale": False}

    state["found_venues"] = found_venues
    sources = {v["id"] for v in vlist if v.get("type")}
    for vid, nv in found_venues.items():
        venues.setdefault(vid, nv)
    scraped = [i for v in vlist for i in results.get(v["id"], [])]
    manual = load_manual(Path(a.manual), venues, today)
    # 初期データ（seed）は、その会場の自動取得が0件のときだけ使う
    have = {i["venue_id"] for i in scraped}
    seed = [i for i in load_manual(Path(a.seed), venues, today) if i["venue_id"] not in have]
    for i in seed:
        i["source"] = "seed"

    # 重複除去: 手動 > 各館サイト > アートコモンズ > 初期データ の優先順
    prio = {"manual": 0, "scrape": 1, "artcommons": 2, "seed": 3}
    merged, seen = [], set()
    for it in sorted(manual + scraped + seed, key=lambda i: prio.get(i["source"], 9)):
        keys = {("u", it["url"])} if it["url"] else set()
        keys.add(("t", norm_name(it["title"]), it["end"]))
        if keys & seen:
            continue
        seen |= keys
        merged.append(it)
    all_items = sorted(merged, key=lambda i: (i["end"], i["title"]))
    apply_overrides(all_items, ROOT / "config/images.yaml")
    if not a.no_fill:
        fill_missing(fx, all_items, venues, state, a.fill_limit)
    used = {i["venue_id"] for i in all_items}

    def vout(v):
        d = {k: v.get(k) for k in ("id", "name", "area", "kind", "url", "list_url")}
        st = statuses.get(v["id"])
        d |= st if st else {"ok": True, "count": sum(1 for i in all_items if i["venue_id"] == v["id"])}
        if v.get("via") or v.get("manual"):
            d["manual"] = True  # 情報源から見つかった会場（巡回対象ではない）
        return d

    out = {
        "generated_at": datetime.now(JST).isoformat(timespec="minutes"),
        "today": today.isoformat(),
        "venues": [vout(v) for vid, v in venues.items() if vid not in sources and (not v.get("via") or vid in used)],
        "sources": [{"id": s, "name": venues[s]["name"]} | statuses.get(s, {}) for s in sources],
        "items": all_items,
    }
    fx.close()
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    missing = [i for i in all_items if not i.get("images")]
    if missing:
        print(f"\n--- 画像が見つからなかった展覧会 {len(missing)}件 ---")
        for i in missing:
            vn = venues.get(i["venue_id"], {}).get("name", "")
            print(f"NOIMG\t{i['title']}\t{vn}\t{i.get('homepage') or i.get('url') or ''}")
    ok = sum(1 for s in statuses.values() if s["ok"] and s["count"])
    print(f"\n完了: {len(all_items)}件 / 取得できた会場 {ok}/{len(vlist)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
