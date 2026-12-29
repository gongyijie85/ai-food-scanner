"""探测 MiMo(v2.5) 是否支持单次请求多张图片输入.

方法：同一请求的 user content 里放两张不同内容的图片（图A=配料表，图B=营养成分表），
让模型分别读出两块内容。若返回能同时给出两块内容 → 支持多图；
若报错 / 只读一张 / 需要两次调用 → 反证不支持。

用法：python scripts/local/probe_mimo_multimage.py
"""

from __future__ import annotations

import base64
import io
import os
from pathlib import Path

import requests
from dotenv import load_dotenv
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env", override=True)

KEY = (os.getenv("MIMO_API_KEY") or "").strip()
URL = "https://token-plan-sgp.xiaomimimo.com/v1/chat/completions"
MODEL = "mimo-v2.5"


def _make_img(lines: list[str], title: str) -> str:
    """生成一张带文字的 JPEG 图并返回 base64."""
    img = Image.new("RGB", (640, 220), "white")
    draw = ImageDraw.Draw(img)
    draw.text((12, 12), title, fill="black")
    for i, ln in enumerate(lines):
        draw.text((12, 44 + i * 30), ln, fill="black")
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=90)
    return base64.b64encode(buf.getvalue()).decode()


def main() -> None:
    print("key", f"{KEY[:8]}...{KEY[-4:]}" if KEY else "EMPTY", "len", len(KEY))
    if not KEY:
        print("缺少 MIMO_API_KEY，无法探测")
        return

    # 图A：配料表；图B：营养成分表
    b64_a = _make_img(
        ["PeiLiao: shan zha, ning meng suan, guo jiao"], "TULIAO (INGREDIENTS)"
    )
    b64_b = _make_img(
        ["每100g: 能量500kJ 蛋白质5g 脂肪10g 钠600mg"],
        "YINGYANG (NUTRITION)",
    )

    payload = {
        "model": MODEL,
        "messages": [
            {"role": "system", "content": "Return pure JSON only."},
            {
                "role": "user",
                "content": [
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:image/jpeg;base64,{b64_a}"},
                    },
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:image/jpeg;base64,{b64_b}"},
                    },
                    {
                        "type": "text",
                        "text": (
                            "图1是配料表，图2是营养成分表。"
                            "请分别提取，返回JSON："
                            '{"ingredients":"从图1提取","nutrition_nrv":{"钠":20,"糖":10,"脂肪":15}}'
                        ),
                    },
                ],
            },
        ],
        "temperature": 0,
        "max_tokens": 1024,
        "response_format": {"type": "json_object"},
    }
    resp = requests.post(
        URL,
        headers={"api-key": KEY, "Content-Type": "application/json"},
        json=payload,
        timeout=90,
    )
    print("status", resp.status_code)
    if resp.status_code != 200:
        print("error", resp.text[:500])
        return
    data = resp.json()
    msg = data.get("choices", [{}])[0].get("message", {})
    print("content", repr((msg.get("content") or "")[:600]))
    print("finish", data.get("choices", [{}])[0].get("finish_reason"))
    print("usage", data.get("usage"))


if __name__ == "__main__":
    main()
