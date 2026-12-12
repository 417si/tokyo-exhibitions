from datetime import date

from scraper.dates import best_range, find_until

REF = date(2026, 12, 12)


def r(text):
    return best_range(text, REF)


def test_full_japanese():
    assert r("会期：2026年12月12日（土）～2027年3月1日（日）") == (date(2026, 12, 12), date(2027, 3, 1))


def test_end_without_year():
    assert r("2026年10月4日(土)―1月12日(月・祝)") == (date(2026, 10, 4), date(2027, 1, 12))


def test_dotted():
    assert r("2026.12.12 [Sat] – 2027.3.1 [Sun]") == (date(2026, 12, 12), date(2027, 3, 1))
    assert r("2026/11/3-2026/12/25") == (date(2026, 11, 3), date(2026, 12, 25))


def test_short_end_day():
    assert r("2026年12月1日(火)〜20日(日)") == (date(2026, 12, 1), date(2026, 12, 20))


def test_no_year_infers():
    assert r("12月5日（土）〜1月18日（日）") == (date(2026, 12, 5), date(2027, 1, 18))
    assert r("2月7日(土)~5月10日(日)") == (date(2027, 2, 7), date(2027, 5, 10))


def test_reiwa_and_kara():
    assert r("令和8年11月1日から令和9年1月31日まで") == (date(2026, 11, 1), date(2027, 1, 31))


def test_fullwidth_digits():
    assert r("２０２６年１２月１２日（土）〜２０２７年２月２８日（日）") == (date(2026, 12, 12), date(2027, 2, 28))


def test_prefers_kaiki_keyword():
    text = "開館時間 10:00-17:00 講演会 2026年12月20日(日) 会期 2026年11月21日(土)〜2027年2月23日(火・祝)"
    assert r(text) == (date(2026, 11, 21), date(2027, 2, 23))


def test_ignores_times():
    assert r("10:00-18:00") is None


def test_until():
    assert find_until("2027年1月12日（月・祝）まで", REF) == date(2027, 1, 12)
