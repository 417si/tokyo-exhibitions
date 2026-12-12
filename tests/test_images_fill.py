from pathlib import Path

from scraper.images_fill import apply_overrides, fill_missing

PAGES = {
    "https://museum.example.jp/exhibitions/": """<html><body><ul>
        <li><a href="/ex/a.html">国宝 雪松図と四季</a></li>
        <li><a href="/ex/b.html"><img src="/thumb/b.jpg" alt="彫る漆"></a></li></ul></body></html>""",
    "https://museum.example.jp/ex/a.html": """<html><head><title>国宝 雪松図と四季</title>
        <meta property="og:image" content="https://museum.example.jp/img/a_poster.jpg"></head><body><main>国宝 雪松図と四季</main></body></html>""",
    "https://museum.example.jp/ex/b.html": """<html><head><title>彫る漆</title></head><body><main><h1>彫る漆</h1>
        <img src="/img/b_flyer.jpg" alt="チラシ"></main></body></html>""",
}


class F:
    def get(self, url, render=False, referer=None):
        return PAGES[url].encode(), url, "text/html"


def test_fill_follows_title_link():
    venues = {"m": {"name": "テスト館", "list_url": "https://museum.example.jp/exhibitions/"}}
    items = [
        {"id": "1", "title": "国宝 雪松図と四季", "venue_id": "m", "source": "seed", "url": "", "images": []},
        {"id": "2", "title": "彫る漆", "venue_id": "m", "source": "seed", "url": "", "images": []},
        {"id": "3", "title": "存在しない展", "venue_id": "m", "source": "seed", "url": "", "images": []},
    ]
    cache = {}
    fill_missing(F(), items, venues, cache)
    assert items[0]["images"] == ["https://museum.example.jp/img/a_poster.jpg"]
    assert items[0]["homepage"] == "https://museum.example.jp/ex/a.html"
    assert items[1]["images"][0] == "https://museum.example.jp/img/b_flyer.jpg"
    assert items[2]["images"] == []


def test_overrides(tmp_path: Path):
    p = tmp_path / "images.yaml"
    p.write_text("- {title: 彫る漆, image: 'https://x.jp/p.jpg', page: 'https://x.jp/'}\n", encoding="utf-8")
    items = [{"id": "2", "title": "彫る 漆", "url": "", "images": ["https://x.jp/other.jpg"]}]
    apply_overrides(items, p)
    assert items[0]["images"][0] == "https://x.jp/p.jpg" and items[0]["homepage"] == "https://x.jp/"
