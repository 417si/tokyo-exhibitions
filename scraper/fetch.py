"""取得: robots.txt を守り、同じサイトへは間隔をあけてアクセスする。

ふつうの HTTP 取得で 403/429 などになったサイトや、JavaScript で描画されるサイトは、
ヘッドレスブラウザ（Playwright）で開き直す。
"""
from __future__ import annotations

import os
import threading
import time
import urllib.robotparser
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse

import requests

BOT_NAME = "TokyoExhibitionsBot"
USER_AGENT = os.environ.get(
    "SCRAPER_USER_AGENT",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36",
)
RETRY_WITH_BROWSER = {403, 406, 429, 503}


class Blocked(Exception):
    pass


def playwright_available() -> bool:
    try:
        import playwright  # noqa: F401
        return True
    except ImportError:
        return False


class Fetcher:
    def __init__(self, delay: float = 2.0, timeout: float = 25.0, browser_fallback: bool = True):
        self.delay = delay
        self.timeout = timeout
        self.browser_fallback = browser_fallback and playwright_available()
        self._local = threading.local()
        self._robots: dict[str, urllib.robotparser.RobotFileParser | None] = {}
        self._last: dict[str, float] = {}
        self._lock = threading.Lock()
        self._host_locks: dict[str, threading.Lock] = {}
        # Playwright の同期APIは起動したスレッドでしか使えないので、専用の1スレッドで動かす
        self._pw_pool = ThreadPoolExecutor(max_workers=1) if self.browser_fallback else None
        self._pw = None
        self._browser = None
        self._context = None

    @property
    def session(self) -> requests.Session:
        s = getattr(self._local, "s", None)
        if s is None:
            s = requests.Session()
            s.headers.update({
                "User-Agent": USER_AGENT,
                "Accept-Language": "ja,en-US;q=0.8,en;q=0.6",
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
            })
            self._local.s = s
        return s

    def _host_lock(self, host: str) -> threading.Lock:
        with self._lock:
            return self._host_locks.setdefault(host, threading.Lock())

    def allowed(self, url: str) -> bool:
        p = urlparse(url)
        base = f"{p.scheme}://{p.netloc}"
        with self._lock:
            known = base in self._robots
        if not known:
            rp = urllib.robotparser.RobotFileParser()
            try:
                r = self.session.get(base + "/robots.txt", timeout=10)
                if r.status_code >= 400 or "html" in r.headers.get("Content-Type", ""):
                    rp = None
                else:
                    rp.parse(r.text.splitlines())
            except requests.RequestException:
                rp = None
            with self._lock:
                self._robots[base] = rp
        rp = self._robots.get(base)
        return True if rp is None else (rp.can_fetch(BOT_NAME, url) and rp.can_fetch("*", url))

    def _wait(self, host: str):
        last = self._last.get(host, 0)
        gap = time.monotonic() - last
        if gap < self.delay:
            time.sleep(self.delay - gap)
        self._last[host] = time.monotonic()

    def get(self, url: str, render: bool = False, referer: str | None = None) -> tuple[bytes, str, str]:
        """(本文バイト列, 最終URL, Content-Type) を返す。"""
        if not self.allowed(url):
            raise Blocked(f"robots.txt disallows {url}")
        host = urlparse(url).netloc
        with self._host_lock(host):
            self._wait(host)
            if render:
                return self.render(url)
            try:
                headers = {"Referer": referer} if referer else None
                r = self.session.get(url, timeout=self.timeout, allow_redirects=True, headers=headers)
                if r.status_code in RETRY_WITH_BROWSER and self.browser_fallback:
                    return self.render(url)
                r.raise_for_status()
                return r.content, r.url, r.headers.get("Content-Type", "")
            except (requests.ConnectionError, requests.Timeout):
                if self.browser_fallback:
                    return self.render(url)
                raise

    # --- ヘッドレスブラウザ ---
    def render(self, url: str) -> tuple[bytes, str, str]:
        if not self._pw_pool:
            raise RuntimeError("playwright is not installed")
        return self._pw_pool.submit(self._render, url).result(timeout=120)

    def _render(self, url: str):
        if self._browser is None:
            from playwright.sync_api import sync_playwright
            self._pw = sync_playwright().start()
            self._browser = self._pw.chromium.launch()
            self._context = self._browser.new_context(user_agent=USER_AGENT, locale="ja-JP",
                                                      viewport={"width": 1280, "height": 1600})
        page = self._context.new_page()
        try:
            resp = page.goto(url, wait_until="domcontentloaded", timeout=40000)
            try:
                page.wait_for_load_state("networkidle", timeout=12000)
            except Exception:  # noqa: BLE001 - 常に通信しているサイトもある
                pass
            # 遅延読み込みの画像を出すために少しスクロール
            page.evaluate("window.scrollTo(0, document.body.scrollHeight / 2)")
            page.wait_for_timeout(800)
            status = resp.status if resp else 200
            if status >= 400:
                raise requests.HTTPError(f"{status} (browser) for url: {url}")
            ctype = (resp.headers.get("content-type", "") if resp else "") or "text/html"
            if "image/" in ctype and resp:
                return resp.body(), page.url, ctype
            return page.content().encode("utf-8"), page.url, "text/html; charset=utf-8"
        finally:
            page.close()

    def close(self):
        if self._pw_pool:
            def _shutdown():
                if self._browser:
                    self._browser.close()
                    self._pw.stop()
            self._pw_pool.submit(_shutdown).result(timeout=30)
            self._pw_pool.shutdown()
