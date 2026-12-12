"""data/exhibitions.json から公開用サイト dist/ を作る。

SITE_PASSWORD がある場合（限定公開モード）:
    展覧会データとポスター画像（縮小版）を AES-256-GCM で暗号化して配置する。
    パスワードを知っている人のブラウザでだけ復号・表示される。
SITE_PASSWORD がない場合（公開モード）:
    画像と紹介文は載せず、展覧会名・会場・会期・公式ページへのリンクだけを公開する。

    SITE_PASSWORD=xxxx python -m scraper.build
"""
from __future__ import annotations

import argparse
import base64
import gzip
import hashlib
import io
import json
import os
import shutil
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import yaml
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from PIL import Image

from .fetch import Fetcher

ROOT = Path(__file__).resolve().parent.parent
ITERATIONS = 310_000
MAX_SIZE = (640, 960)


def derive_key(password: str, salt: bytes) -> bytes:
    kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt, iterations=ITERATIONS)
    return kdf.derive(password.encode("utf-8"))


def encrypt(key: bytes, data: bytes) -> bytes:
    iv = os.urandom(12)
    return iv + AESGCM(key).encrypt(iv, data, None)


def thumbnail(raw: bytes) -> bytes | None:
    try:
        im = Image.open(io.BytesIO(raw))
        im.load()
    except Exception:  # noqa: BLE001
        return None
    if im.width < 200 or im.height < 200:
        return None  # アイコン等
    if im.mode not in ("RGB", "L"):
        bg = Image.new("RGB", im.size, (255, 255, 255))
        im = im.convert("RGBA")
        bg.paste(im, mask=im.split()[-1])
        im = bg
    im.thumbnail(MAX_SIZE, Image.LANCZOS)
    buf = io.BytesIO()
    im.convert("RGB").save(buf, "JPEG", quality=80, progressive=True)
    return buf.getvalue()


def fetch_thumb(fx: Fetcher, url: str, cache: Path, referer: str | None = None) -> bytes | None:
    h = hashlib.sha1(url.encode()).hexdigest()
    p = cache / f"{h}.jpg"
    miss = cache / f"{h}.miss2"  # 取得に失敗した画像の記録（3日たったら再挑戦）
    if p.exists():
        return p.read_bytes()
    if miss.exists() and time.time() - miss.stat().st_mtime < 3 * 86400:
        return None
    if url.startswith("file://") or not url.startswith("http"):
        src = Path(url.removeprefix("file://"))
        raw = (ROOT / src).read_bytes() if not src.is_absolute() else src.read_bytes()
    else:
        try:
            raw, _, _ = fx.get(url, referer=referer)
        except Exception as e:  # noqa: BLE001
            print(f"  image failed: {url} ({e})")
            miss.write_text(str(e)[:200])
            return None
    t = thumbnail(raw)
    if t:
        p.write_bytes(t)
    else:
        miss.write_text("too small or not an image")
    return t


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=str(ROOT / "data/exhibitions.json"))
    ap.add_argument("--out", default=str(ROOT / "dist"))
    ap.add_argument("--cache", default=str(ROOT / "cache/img"))
    ap.add_argument("--site", default=str(ROOT / "config/site.yaml"))
    a = ap.parse_args(argv)

    site = yaml.safe_load(Path(a.site).read_text(encoding="utf-8"))
    data = json.loads(Path(a.data).read_text(encoding="utf-8"))
    password = os.environ.get("SITE_PASSWORD", "").strip()
    out = Path(a.out)
    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(ROOT / "web", out)

    meta = {"title": site.get("title"), "generated_at": data["generated_at"], "today": data["today"]}
    if password:
        salt = base64.b64decode(site["salt"])
        key = derive_key(password, salt)
        cache = Path(a.cache)
        cache.mkdir(parents=True, exist_ok=True)
        (out / "img").mkdir()
        fx = Fetcher(delay=1.0)

        def resolve(item):
            for url in item.get("images", []):
                t = fetch_thumb(fx, url, cache, item.get("homepage") or item.get("url"))
                if t:
                    iid = hashlib.sha1(url.encode()).hexdigest()[:16]
                    (out / "img" / f"{iid}.bin").write_bytes(encrypt(key, t))
                    return iid
            return None

        with ThreadPoolExecutor(max_workers=8) as pool:
            for item, iid in zip(data["items"], pool.map(resolve, data["items"])):
                item["img"] = iid
        for item in data["items"]:
            item.pop("images", None)
        payload = gzip.compress(json.dumps(data, ensure_ascii=False).encode("utf-8"))
        (out / "data.bin").write_bytes(encrypt(key, payload))
        meta |= {"mode": "private", "salt": site["salt"], "iterations": ITERATIONS}
        (out / "robots.txt").write_text("User-agent: *\nDisallow: /\n")
        n = sum(1 for i in data["items"] if i.get("img"))
        print(f"限定公開モード: {len(data['items'])}件（画像 {n}件）を暗号化しました")
    else:
        for item in data["items"]:
            item.pop("images", None)
            item["description"] = ""
            item["img"] = None
        (out / "data.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        meta |= {"mode": "public"}
        print(f"公開モード（画像なし）: {len(data['items'])}件")
    (out / "meta.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    (out / ".nojekyll").write_text("")


if __name__ == "__main__":
    main()
