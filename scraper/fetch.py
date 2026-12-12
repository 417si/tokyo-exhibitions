"""礼儀正しい取得: robots.txt を守り、同じサイトへは間隔をあけてアクセスする。"""
from __future__ import annotations

import os
import threading
import time
import urllib.robotparser
from urllib.parse import urlparse

import requests

BOT_NAME = "TokyoExhibitionsBot"
_repo = os.environ.get("GITHUB_REPOSITORY", "")
USER_AGENT = os.environ.get(
    "SCRAPER_USER_AGENT",
    f"Mozilla/5.0 (compatible; {BOT_NAME}/1.0; +https://github.com/{_repo})" if _repo
    else f"Mozilla/5.0 (compatible; {BOT_NAME}/1.0)",
)


class Blocked(Exception):
    pass


class Fetcher:
    def __init__(self, delay: float = 2.0, timeout: float = 25.0):
        self.delay = delay
        self.timeout = timeout
        self._local = threading.local()
        self._robots: dict[str, urllib.robotparser.RobotFileParser | None] = {}
        self._last: dict[str, float] = {}
        self._lock = threading.Lock()
        self._host_locks: dict[str, threading.Lock] = {}
        self._pw = None
        self._browser = None
        self._pw_lock = threading.Lock()

    @property
    def session(self) -> requests.Session:
        s = getattr(self._local, "s", None)
        if s is None:
            s = requests.Session()
            s.headers.update({
                "User-Agent": USER_AGENT,
                "Accept-Language": "ja,en;q=0.7",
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
                if r.status_code >= 400:
                    rp = None
                else:
                    rp.parse(r.text.splitlines())
            except requests.RequestException:
                rp = None
            with self._lock:
                self._robots[base] = rp
        rp = self._robots.get(base)
        return True if rp is None else rp.can_fetch(BOT_NAME, url)

    def _wait(self, host: str):
        last = self._last.get(host, 0)
        gap = time.monotonic() - last
        if gap < self.delay:
            time.sleep(self.delay - gap)
        self._last[host] = time.monotonic()

    def get(self, url: str, render: bool = False) -> tuple[bytes, str, str]:
        """(本文バイト列, 最終URL, Content-Type) を返す。"""
        if not self.allowed(url):
            raise Blocked(f"robots.txt disallows {url}")
        host = urlparse(url).netloc
        with self._host_lock(host):
            self._wait(host)
            if render:
                html = self._render(url)
                return html.encode("utf-8"), url, "text/html; charset=utf-8"
            r = self.session.get(url, timeout=self.timeout, allow_redirects=True)
            r.raise_for_status()
            return r.content, r.url, r.headers.get("Content-Type", "")

    # --- JavaScript が必要なサイト用（venues.yaml で render: true） ---
    def _render(self, url: str) -> str:
        with self._pw_lock:
            if self._browser is None:
                from playwright.sync_api import sync_playwright
                self._pw = sync_playwright().start()
                self._browser = self._pw.chromium.launch()
            page = self._browser.new_page(user_agent=USER_AGENT, locale="ja-JP")
            try:
                page.goto(url, wait_until="networkidle", timeout=45000)
                return page.content()
            finally:
                page.close()

    def close(self):
        if self._browser:
            self._browser.close()
            self._pw.stop()
            self._browser = None
