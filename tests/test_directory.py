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
