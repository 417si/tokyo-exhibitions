from datetime import date

from scraper.directory import area_from_address, scrape_artcommons

REF = date(2026, 12, 12)
LIST = """<html><body><ul class="result">
<li><a href="/artcommons/user/detail/1">小さな個展 ひかり</a><p>2026年12月5日（土）～2026年12月20日（日）</p>
    <a href="/artcommons/user/venue/9">ギャラリー青</a></li>
<li><a href="/artcommons/user/detail/2">ルーヴル美術館展 ルネサンス</a><p>2026年9月9日（水）～2026年12月13日（日）</p>
    <a href="/artcommons/user/venue/1">国立新美術館</a></li>
<li><a href="/artcommons/user/detail/3">終わった展示</a><p>2026年11月1日（日）～2026年11月8日（日）</p>
    <a href="/artcommons/user/venue/9">ギャラリー青</a></li>
</ul></body></html>"""
DETAIL = "<html><body>会場住所 〒150-0001 渋谷区神宮前1-2-3 ホームページ https://ao.example.jp</body></html>"


class FakeFetcher:
    def __init__(self):
        self.calls = []

    def get(self, url, render=False):
        self.calls.append(url)
        if "search" in url:
            return (LIST if "page=" not in url else "<html></html>").encode(), url, "text/html"
        return DETAIL.encode(), url, "text/html"


def test_artcommons_rows():
    fx = FakeFetcher()
    known = {"国立新美術館": {"id": "nact", "name": "国立新美術館"}}
    cache = {}
    items, venues = scrape_artcommons(fx, {"list_url": "https://www.nact.jp/artcommons/user/search?prefectures=13", "max_pages": 2},
                                      REF, known, cache)
    titles = {i["title"]: i for i in items}
    assert set(titles) == {"小さな個展 ひかり", "ルーヴル美術館展 ルネサンス"}
    assert titles["ルーヴル美術館展 ルネサンス"]["venue_id"] == "nact"
    vid = titles["小さな個展 ひかり"]["venue_id"]
    assert venues[vid]["name"] == "ギャラリー青"
    assert venues[vid]["area"] == "渋谷・表参道"
    assert venues[vid]["url"] == "https://ao.example.jp"
    assert cache["artcommons_venues"][vid]["area"] == "渋谷・表参道"


def test_area():
    assert area_from_address("東京都港区六本木6-6-9") == "六本木・青山・白金"
    assert area_from_address("東京都三鷹市下連雀") == "多摩"
    assert area_from_address("神奈川県横浜市西区") == "神奈川"


def test_enrich_images_only_when_title_matches():
    from scraper.directory import enrich_images

    pages = {
        "https://www.nact.jp/artcommons/user/detail/1": "<p>展覧会ホームページ https://ao.example.jp/show</p>",
        "https://www.nact.jp/artcommons/user/detail/2": "<p>展覧会ホームページ https://other.example.jp/</p>",
        "https://ao.example.jp/show": '<html><head><title>小さな個展 ひかり</title><meta property="og:image" content="https://ao.example.jp/flyer.jpg"></head><body><main>小さな個展 ひかり</main></body></html>',
        "https://other.example.jp/": '<html><head><title>ギャラリー</title><meta property="og:image" content="https://other.example.jp/logo-top.jpg"></head><body>別の展示</body></html>',
    }

    class F:
        def get(self, url, render=False, referer=None):
            return pages[url].encode(), url, "text/html"

    items = [
        {"id": "a", "title": "小さな個展 ひかり", "url": "https://www.nact.jp/artcommons/user/detail/1", "images": []},
        {"id": "b", "title": "まったく別の展", "url": "https://www.nact.jp/artcommons/user/detail/2", "images": []},
    ]
    cache = {}
    enrich_images(F(), items, cache)
    assert items[0]["images"] == ["https://ao.example.jp/flyer.jpg"]
    assert items[0]["homepage"] == "https://ao.example.jp/show"
    assert items[1]["images"] == []
    assert set(cache["artcommons_images"]) == {"a", "b"}
