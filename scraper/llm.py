"""任意機能: ANTHROPIC_API_KEY があれば、規則で会期が読めなかったページを Claude に読ませて補う。"""
from __future__ import annotations

import json
import os
import re
from datetime import date

import requests

MODEL = os.environ.get("LLM_MODEL", "claude-haiku-5-5")
API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")

PROMPT = """以下は日本の美術館・博物館・ギャラリーのウェブページの本文です。
このページが1つの展覧会（展示）の紹介ページなら、次のJSONだけを返してください。
{"is_exhibition": true, "title": "展覧会名", "start": "YYYY-MM-DD", "end": "YYYY-MM-DD"}
展覧会ページでない、または会期が書かれていない場合は {"is_exhibition": false} を返してください。
年が省略されている場合は、今日が %s であることを手がかりに補ってください。

本文:
%s"""


def enabled() -> bool:
    return bool(API_KEY)


def extract(text: str, today: date) -> dict | None:
    if not API_KEY:
        return None
    try:
        r = requests.post(
            "https://api.anthropic.com/v1/messages",
            headers={"x-api-key": API_KEY, "anthropic-version": "2023-06-01", "content-type": "application/json"},
            json={"model": MODEL, "max_tokens": 300,
                  "messages": [{"role": "user", "content": PROMPT % (today.isoformat(), text[:5000])}]},
            timeout=60,
        )
        r.raise_for_status()
        out = "".join(b.get("text", "") for b in r.json().get("content", []))
        m = re.search(r"\{.*\}", out, re.S)
        data = json.loads(m.group(0)) if m else None
        if not data or not data.get("is_exhibition"):
            return None
        return {"title": data.get("title", ""),
                "start": date.fromisoformat(data["start"]), "end": date.fromisoformat(data["end"])}
    except Exception as e:  # noqa: BLE001 - 任意機能なので失敗しても続行
        print(f"  [llm] skipped: {e}")
        return None
