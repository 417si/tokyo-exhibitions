from datetime import date
from pathlib import Path

from scraper.extract import clean_title, discover_links, extract_detail, soupify

FX = Path(__file__).parent / "fixtures"
REF = date(2026, 12, 12)


def test_discover_links():
    s = soupify((FX / "list.html").read_bytes())
    hints = discover_links(s, "https://example.jp/exhibition/", ref=REF)
    urls = [h.url for h in hints]
    assert urls[:3] == [
        "https://example.jp/exhibition/2026_alpha.html",
        "https://example.jp/exhibition/2026_beta.html",
        "https://example.jp/exhibition/2027_gamma.html",
    ]
    assert "https://example.jp/exhibition/past/" not in urls
    a = hints[0]
    assert a.title == "アルファ展 光と影"
    assert (a.start, a.end) == (date(2026, 11, 21), date(2027, 2, 23))
    assert a.image == "https://example.jp/img/alpha_thumb.jpg"
    assert hints[2].start == date(2027, 1, 10)


def test_extract_detail():
    s = soupify((FX / "detail.html").read_bytes())
    d = extract_detail(s, "https://example.jp/exhibition/2026_alpha.html", ["テスト美術館"], ref=REF)
    assert d.title == "アルファ展 光と影"
    assert (d.start, d.end) == (date(2026, 11, 21), date(2027, 2, 23))
    assert d.images[0] == "https://example.jp/img/alpha_poster.jpg"
    assert "https://example.jp/ogp/default.png" in d.images
    assert not any("logo" in i for i in d.images)


def test_clean_title():
    assert clean_title("特別展「〇〇」 | 展覧会 | 東京国立博物館", ["東京国立博物館"]) == "特別展「〇〇」"
    assert clean_title("東京都美術館 - 〇〇展", ["東京都美術館"]) == "〇〇展"
