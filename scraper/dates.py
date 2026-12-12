"""日本語の会期表記（2026年12月12日（土）〜2027年3月1日（日） など）を解析する。"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import date, timedelta

SEP_CHARS = "~〜∼\\-‐‑‒–—―−ー－"
_SEP = re.compile(rf"\s*(?:[{SEP_CHARS}]+|から|to|TO)\s*")
_NOISE = re.compile(r"(?:\s*[\(\[【][^)\]】]{1,12}[\)\]】]|\s*\d{1,2}:\d{2})")
_KEYWORDS = re.compile(r"(会期|開催期間|期間|開催日|日程|Dates?|Period|Duration)", re.I)

_YEAR = r"(?:(?P<y>(?:19|20)\d{2})\s*年\s*|令和\s*(?P<r>\d{1,2}|元)\s*年\s*)"
TOKEN_RES = [
    # 2026年12月12日 / 令和8年12月12日 / 12月12日
    ("jp", re.compile(_YEAR + r"?(?P<m>\d{1,2})\s*月\s*(?P<d>\d{1,2})\s*日")),
    # 2026.12.12 / 2026/12/12 / 2026-12-12
    ("num", re.compile(r"(?<![\d.])(?P<y>(?:19|20)\d{2})\s*[./\-]\s*(?P<m>\d{1,2})\s*[./\-]\s*(?P<d>\d{1,2})(?![\d])")),
    # 12.12 / 12/12 （年なし）
    ("md", re.compile(r"(?<![\d./:])(?P<m>\d{1,2})\s*[./]\s*(?P<d>\d{1,2})(?![\d./:])")),
    # 28日 （終了日のみ）
    ("d", re.compile(r"(?<![\d./月])(?P<d>\d{1,2})\s*日")),
]
_PRIORITY = {"jp": 0, "num": 0, "md": 1, "d": 2}


@dataclass
class Token:
    kind: str
    start: int
    end: int
    y: int | None
    m: int | None
    d: int
    weekday: bool = False


def normalize(text: str) -> str:
    t = unicodedata.normalize("NFKC", text or "")
    return t.replace("〜", "~").replace("∼", "~")


def _tokens(text: str) -> list[Token]:
    found: list[Token] = []
    for kind, rx in TOKEN_RES:
        for m in rx.finditer(text):
            g = m.groupdict()
            y = None
            if g.get("y"):
                y = int(g["y"])
            elif g.get("r"):
                y = 2018 + (1 if g["r"] == "元" else int(g["r"]))
            mo = int(g["m"]) if g.get("m") else None
            d = int(g["d"])
            if mo is not None and not 1 <= mo <= 12:
                continue
            if not 1 <= d <= 31:
                continue
            after = text[m.end(): m.end() + 14]
            wd = bool(re.match(r"\s*[\(\[【]\s*(?:[月火水木金土日祝休・,、]|Mon|Tue|Wed|Thu|Fri|Sat|Sun)", after, re.I))
            found.append(Token(kind, m.start(), m.end(), y, mo, d, wd))
    # 重なりを除去（優先度の高い・長いものを残す）
    found.sort(key=lambda t: (_PRIORITY[t.kind], -(t.end - t.start), t.start))
    kept: list[Token] = []
    for t in found:
        if any(not (t.end <= k.start or t.start >= k.end) for k in kept):
            continue
        kept.append(t)
    kept.sort(key=lambda t: t.start)
    return kept


def _safe(y, m, d):
    try:
        return date(y, m, d)
    except ValueError:
        return None


def _resolve(a: Token, b: Token | None, ref: date):
    sm, sd = a.m, a.d
    if b is None:
        return None
    em = b.m if b.m is not None else sm
    ed = b.d
    if sm is None or em is None:
        return None
    sy, ey = a.y, b.y
    if sy and not ey:
        ey = sy + (1 if (em, ed) < (sm, sd) else 0)
    elif ey and not sy:
        sy = ey - (1 if (sm, sd) > (em, ed) else 0)
    elif not sy and not ey:
        sy = ref.year
        ey = sy + (1 if (em, ed) < (sm, sd) else 0)
        s, e = _safe(sy, sm, sd), _safe(ey, em, ed)
        if s and e:
            if e < ref - timedelta(days=200):
                sy, ey = sy + 1, ey + 1
            elif s > ref + timedelta(days=300):
                sy, ey = sy - 1, ey - 1
    s, e = _safe(sy, sm, sd), _safe(ey, em, ed)
    if not s or not e or e < s or (e - s).days > 800:
        return None
    return s, e


def find_ranges(text: str, ref: date | None = None) -> list[tuple[date, date, int]]:
    """テキスト中の会期（開始日, 終了日, 位置）をすべて返す。"""
    ref = ref or date.today()
    t = normalize(text)
    toks = _tokens(t)
    out = []
    for i in range(len(toks) - 1):
        a, b = toks[i], toks[i + 1]
        if a.kind == "d":
            continue
        if a.kind == "md" and not a.weekday:
            continue
        gap = _NOISE.sub("", t[a.end: b.start])
        if not _SEP.fullmatch(gap):
            continue
        r = _resolve(a, b, ref)
        if r:
            out.append((r[0], r[1], a.start))
    return out


def find_until(text: str, ref: date | None = None):
    """「2027年1月12日まで」のような終了日のみの表記。"""
    ref = ref or date.today()
    t = normalize(text)
    for tok in _tokens(t):
        if tok.kind not in ("jp", "num") or tok.m is None:
            continue
        rest = _NOISE.sub("", t[tok.end: tok.end + 20])
        if re.match(r"\s*まで", rest):
            y = tok.y or ref.year
            d = _safe(y, tok.m, tok.d)
            if d and not tok.y and d < ref - timedelta(days=200):
                d = _safe(y + 1, tok.m, tok.d)
            if d:
                return d
    return None


def best_range(text: str, ref: date | None = None):
    """最も会期らしい範囲を1つ選ぶ。「会期」などの見出し直後を優先。"""
    ref = ref or date.today()
    t = normalize(text)
    ranges = find_ranges(t, ref)
    if not ranges:
        return None
    kw = [m.end() for m in _KEYWORDS.finditer(t)]

    def score(r):
        s, e, pos = r
        sc = 0.0
        if any(0 <= pos - k <= 40 for k in kw):
            sc += 10
        span = (e - s).days
        if 3 <= span <= 400:
            sc += 3
        sc -= pos / 5000
        return sc

    s, e, _ = max(ranges, key=score)
    return s, e
