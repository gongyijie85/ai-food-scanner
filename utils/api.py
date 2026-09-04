"""识别管道（Recognition Pipeline）：外部 AI 模型交互、归一化与评分融合.

对外唯一入口：recognize(images, health_groups, ...) -> RecognitionResult。
传输函数（get_api_key / encode_image_to_base64 / build_system_prompt /
call_api / call_api_with_fallback）是文档化内部 seam：供 research 评测
（eval_model.py 等）与管道自身测试使用，页面不应直接接触。
"""

import base64
import hashlib
import io
import json
import logging
import os
import re
import time
from dataclasses import dataclass
from typing import Optional

import requests
import streamlit as st
from PIL import Image

from services.additive_matcher import _clean_name
from utils.metrics import Timer, incr, track_event
from utils.score import (
    _is_blocklisted,
    compute_score_from_additives,
    compute_score_from_nutrition,
    enrich_additive_levels,
)

logger = logging.getLogger("ai-food-scanner")


class ApiError(Exception):
    """API 调用失败（传输层内部 seam 用），携带机器可读错误分类.

    kind ∈ {auth, network, busy, parse, generic}
    """

    def __init__(self, kind: str, msg: str = ""):
        super().__init__(msg)
        self.kind = kind
        self.msg = msg


@dataclass
class RecognitionResult:
    """识别管道返回值：成功 result 为 Scan Result dict；失败 error_kind 为分类."""

    result: Optional[dict] = None
    error_kind: Optional[str] = None  # auth/network/busy/parse/json/generic


# 识别结果去重缓存：同一图片+人群在 5min 内直接复用，避免重复扣费
_RECOGNIZE_CACHE: dict[str, tuple[float, RecognitionResult]] = {}
_RECOGNIZE_CACHE_TTL = 300  # 5min

# 子模块拆分：prompt / 营养归一化（保持 api.py 为编排门面，兼容旧 import 路径）
from utils.nutrition_normalizer import _normalize_nutrition_nrv
from utils.prompt_builder import (
    AGNES_API_URL,
    AGNES_MODEL_NAME,
    API_URL,
    MODEL_NAME,
    _generate_advice,
    build_system_prompt,
)


def get_api_key():
    """从环境变量或 secrets 读取 MiMo API 密钥.

    安全说明：
    - 本地开发使用 .env（已被 .gitignore 排除，禁止提交）；
    - 生产环境（Streamlit Cloud）必须使用 Settings → Secrets 配置，禁止在源码中写死 key；
    - 不要把真实 key 写入 README、issue、commit message 或聊天记录。

    注意：app 启动时应 load_dotenv(override=True) 加载项目 .env，避免 OS 里
    残留的错误 MIMO_API_KEY 覆盖 .env（常见 401 假阳性）。
    """
    key = (os.getenv("MIMO_API_KEY") or "").strip()
    if key:
        return key
    try:
        return str(st.secrets["MIMO_API_KEY"]).strip()
    except (KeyError, FileNotFoundError, TypeError):
        return ""


def encode_image_to_base64(image_file, max_size=4000):
    """压缩图片并转 base64：优先保留清晰度，再控制 base64 ≤2MB.

    策略：
    - 默认 max_size=4000, quality=90
    - 若超过 2MB，先降 quality (90→85→80→75)
    - 仍超过则回退到 max_size=3000 + quality=80

    棕色包装上的小字（如"浓缩苹果汁"）对清晰度敏感，优先保尺寸/质量
    而不是先压到 2MB，以减少漏字。
    """
    img = Image.open(image_file)
    if img.mode in ("RGBA", "P"):
        img = img.convert("RGB")
    w, h = img.size
    if max(w, h) > max_size:
        ratio = max_size / max(w, h)
        img = img.resize((int(w * ratio), int(h * ratio)), Image.LANCZOS)

    max_base64_bytes = 2 * 1024 * 1024  # 2 MB 上限
    for quality in (90, 85, 80, 75):
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=quality, optimize=True)
        b64 = base64.b64encode(buf.getvalue()).decode("utf-8")
        if len(b64) <= max_base64_bytes:
            return b64

    # 回退：降低尺寸到 3000px + quality 80
    fallback_size = 3000
    ratio = fallback_size / max(w, h)
    img = img.resize((int(w * ratio), int(h * ratio)), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=80, optimize=True)
    return base64.b64encode(buf.getvalue()).decode("utf-8")


# build_system_prompt 已拆至 utils/prompt_builder.py（re-export 见顶部 import）


def call_api(
    api_key,
    image_b64,
    system_prompt,
    url=API_URL,
    model=MODEL_NAME,
    *,
    silent: bool = False,
):
    """调用多模态 API（默认 MiMo，可切換 Agnes），返回模型回复文本.

    image_b64 支持单个 base64 字符串（单图）或 base64 字符串列表（多图，
    如 [配料表, 营养成分表]），兼容旧单图调用。

    Phase 4 (v0.2.5) 健壮性增强：
    - 最多 2 次指数退避重试（第1次等2秒，第2次等4秒）
    - 仅网络错误或 5xx 状态码才重试，4xx 直接返回不重试
    - 错误提示使用用户友好文案，不直接展示 resp.text
    - 原始错误信息仅写入日志（v0.7.2 起不再在 UI 折叠区展示，防泄露）
    - silent=True：不 st.error（用于 fallback 中间步，由外层统一提示）

    失败时抛出 ApiError（kind: auth/network/busy/parse/generic）——
    本函数是内部 seam，页面请走 recognize()。
    """

    def _fail(msg, detail="", code: str = "generic"):
        """统一失败处理：非 silent 时展示友好文案，然后抛出 ApiError.

        安全说明：
        - resp.text 可能包含上游服务返回的请求 ID / 鉴权细节，不可信；
        - 用户侧只看 msg（友好文案），detail 只进 logger，便于事后排查。
        """
        if not silent:
            st.error(msg)
        if detail:
            logger.error(f"API错误详情: {detail}")
        raise ApiError(code, msg)

    # Agnes 用 Authorization: Bearer 鑑權，MiMo 用 api-key；两者不通用
    if url == AGNES_API_URL:
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
    else:
        headers = {"api-key": api_key, "Content-Type": "application/json"}
    # 支持单图（str）或多图（list[str]）：统一转成图片数组
    image_items = image_b64 if isinstance(image_b64, list) else [image_b64]
    image_blocks = [
        {
            "type": "image_url",
            "image_url": {"url": f"data:image/jpeg;base64,{b}"},
        }
        for b in image_items
    ]
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {
                "role": "user",
                "content": [
                    *image_blocks,
                    {
                        "type": "text",
                        "text": "请严格根据图片中配料表实际出现的文字回答。第一步先输出配料表区域的完整原始文字到 ocr_text，第二步只从 ocr_text 中提取 ingredients/additives，禁止加入 ocr_text 中没有显示的配料。若提供了多张图片，最后一张是营养成分表，请从其中提取 nutrition_nrv（钠/糖/脂肪 NRV%，无则不给该字段）。按规则返回 JSON。",
                    },
                ],
            },
        ],
        "temperature": 0,
        # v1.5.0（2026-06-25）已验证 1024 太小会导致 finish_reason=length，
        # 模型返回空内容或半截 JSON；此处保持 >=4096（勿再为"性能优化"调低）。
        "max_tokens": 4096,
        "response_format": {"type": "json_object"},
    }

    # 日志：记录请求开始
    img_size_kb = sum(len(b) for b in image_items) / 1024
    logger.info(
        f"API调用开始: model={model}, 图片数量={len(image_items)}, "
        f"图片大小={img_size_kb:.1f}KB"
    )
    start_time = time.time()

    # 指数退避重试：1 次初始 + 最多 2 次重试 = 共 3 次
    max_attempts = 3
    for attempt in range(1, max_attempts + 1):
        # 发起请求
        try:
            # 视觉模型偶发 >30s；超时设 45s 兼顾可用性与页面阻塞
            resp = requests.post(url, headers=headers, json=payload, timeout=45)
        except requests.exceptions.Timeout:
            # 超时属于网络错误，可重试
            logger.warning(f"API请求超时: attempt={attempt}, timeout=45s")
            if attempt < max_attempts:
                time.sleep(2**attempt)  # attempt=1→2秒，attempt=2→4秒
                continue
            elapsed = time.time() - start_time
            logger.error(f"API调用失败: 超时, 总耗时={elapsed:.2f}s")
            _fail(
                "识别服务暂时不可用，请稍后重试。",
                f"Timeout after 45s, attempts={attempt}",
                code="network",
            )
        except requests.exceptions.RequestException as e:
            # 连接错误/网络异常，可重试
            logger.warning(f"API网络错误: attempt={attempt}, error={str(e)[:200]}")
            if attempt < max_attempts:
                time.sleep(2**attempt)
                continue
            elapsed = time.time() - start_time
            logger.error(f"API调用失败: 网络错误, 总耗时={elapsed:.2f}s")
            _fail(
                "网络连接失败，请检查网络后重试。",
                str(e)[:1000],
                code="network",
            )

        # 收到 HTTP 响应
        elapsed = time.time() - start_time
        if resp.status_code == 200:
            try:
                content = resp.json()["choices"][0]["message"]["content"]
                logger.info(
                    f"API调用成功: status=200, 耗时={elapsed:.2f}s, 响应长度={len(content)}"
                )
                return content
            except (KeyError, IndexError, json.JSONDecodeError) as e:
                # 响应内容解析失败：不重试（重试也不会变好）
                logger.error(f"API响应解析失败: error={str(e)[:200]}")
                _fail(
                    "识别结果解析失败，请重试。",
                    f"Parse error: {e}\n{resp.text[:1000]}",
                    code="parse",
                )

        # 4xx 客户端错误：不重试（密钥无效 / 限流 / 请求格式错误等）
        if 400 <= resp.status_code < 500:
            logger.error(
                f"API客户端错误: status={resp.status_code}, 耗时={elapsed:.2f}s"
            )
            # 按状态码细分用户提示，避免把限流误判为密钥问题
            if resp.status_code in (401, 403):
                user_msg = "API 密钥无效或无权限，请检查密钥后重试。"
                err_code = "auth"
            elif resp.status_code == 429:
                user_msg = "识别服务繁忙，请稍后再试。"
                err_code = "busy"
            elif resp.status_code == 404:
                user_msg = "识别服务地址错误，请联系管理员。"
                err_code = "generic"
            else:
                # 400 / 405 / 406 等：请求异常，不是密钥问题
                user_msg = "请求异常，请稍后重试或更换图片。"
                err_code = "generic"
            _fail(
                user_msg, f"HTTP {resp.status_code}\n{resp.text[:1000]}", code=err_code
            )

        # 5xx 服务端错误：可重试
        logger.warning(
            f"API服务端错误: status={resp.status_code}, attempt={attempt}, 耗时={elapsed:.2f}s"
        )
        if attempt < max_attempts:
            time.sleep(2**attempt)
            continue
        # 最后一次仍失败
        logger.error(f"API调用失败: 服务端错误, 总耗时={elapsed:.2f}s")
        _fail(
            "识别服务暂时不可用，请稍后重试。",
            f"HTTP {resp.status_code}\n{resp.text[:1000]}",
            code="network",
        )

    raise ApiError("network", "识别服务暂时不可用，请稍后重试。")


def _call_with_fallback(
    api_key,
    image_b64,
    system_prompt,
    agnes_key=None,
    prefer_primary: str = "",
    on_fallback=None,
):
    """内部编排：先主后备，返回 (raw, error_kind).

    默认主模型是 MiMo，备用是 Agnes。prefer_primary="agnes" 或环境变量
    PRIMARY_PROVIDER=agnes 时以 Agnes 为主（失败降级 MiMo）。
    成功：raw 非 None，error_kind=None；失败：raw=None，error_kind 为分类。
    本函数不触碰 Streamlit（页面请走 recognize()）；
    on_fallback 为可选回调，主模型失败切换备用时触发（页面用于提示用户）。
    """
    use_agnes_primary = prefer_primary == "agnes" or (
        os.getenv("PRIMARY_PROVIDER", "").lower() == "agnes"
    )
    if use_agnes_primary and agnes_key:
        logger.info("使用 Agnes 作为主识别模型")
        try:
            raw = call_api(
                agnes_key,
                image_b64,
                system_prompt,
                url=AGNES_API_URL,
                model=AGNES_MODEL_NAME,
                silent=True,
            )
        except ApiError as e:
            raw, err_kind = None, e.kind
        else:
            if raw:
                return raw, None
            raw, err_kind = None, "network"
        if api_key:
            logger.warning("Agnes 调用失败，降级到 MiMo")
            if on_fallback:
                on_fallback()
            try:
                raw = call_api(api_key, image_b64, system_prompt, silent=True)
            except ApiError as e:
                return None, e.kind
            if raw:
                return raw, None
            return None, err_kind or "network"
        return None, err_kind or "network"

    try:
        raw = call_api(api_key, image_b64, system_prompt, silent=True)
    except ApiError as e:
        raw, err_kind = None, e.kind
    else:
        if raw:
            return raw, None
        raw, err_kind = None, "network"

    if agnes_key:
        logger.warning("MiMo 调用失败，降级到 Agnes 备用模型")
        if on_fallback:
            on_fallback()
        try:
            raw = call_api(
                agnes_key,
                image_b64,
                system_prompt,
                url=AGNES_API_URL,
                model=AGNES_MODEL_NAME,
                silent=True,
            )
        except ApiError as e:
            return None, e.kind
        if raw:
            return raw, None
        return None, err_kind or "network"
    return None, err_kind or "network"


def call_api_with_fallback(mimo_key, image_b64, system_prompt, agnes_key=None):
    """先调用主模型，失败时降级到备用模型（内部 seam，research 评测用）.

    默认主模型是 MiMo，备用是 Agnes。
    可通过环境变量 PRIMARY_PROVIDER=agnes 切换主模型为 Agnes，
    方便对比不同模型对同一配料表的识别效果。
    成功返回模型文本；全部失败返回 None（并展示一次友好错误）。
    """
    raw, kind = _call_with_fallback(
        mimo_key, image_b64, system_prompt, agnes_key=agnes_key
    )
    if raw:
        return raw
    if kind == "auth":
        st.error(
            "识别密钥无效或未配置（MiMo/Agnes）。"
            "请在服务器环境变量中更新 MIMO_API_KEY 后重试；"
            "这与照片清晰度无关。"
        )
    elif kind == "network":
        st.error("识别服务连不上或超时，请检查网络后重试。照片本身可能没问题。")
    else:
        st.error("识别服务暂时不可用，请稍后重试。")
    return None


# 营养键名与归一化已拆至 utils/nutrition_normalizer.py（re-export 见顶部 import）


# _pop_metric_value 已拆至 utils/nutrition_normalizer.py


# _normalize_nutrition_nrv 已拆至 utils/nutrition_normalizer.py


def _item_in_ocr_text(item: str, ocr_text: str) -> bool:
    """判断单个配料/添加剂名称是否能在 ocr_text 中找到。"""
    if not item or not ocr_text:
        return False
    # 清洗括号补充说明、常见量词后再匹配
    cleaned = re.sub(r"[(（][^）)]*[）)]", "", item).strip()
    return cleaned in ocr_text


def _tag_inferred_ingredients(data: dict) -> dict:
    """标记/收集未在 ocr_text 中原文出现的 AI 推断项.

    additives：逐项写入 ai_inferred 布尔字段（供 UI 逐条渲染徽标）。
    ingredients：收集未在 ocr_text 出现的项名到 data["ingredients_unconfirmed"]
    （ingredients 本身是 list[str]，不能像 additives 那样逐项写字段，
    因此用一个平行列表记录未确认项，供下游过敏原/药物冲突判断标注来源）。
    """
    ocr_text = str(data.get("ocr_text", ""))
    if not ocr_text:
        return data

    additives = data.get("additives")
    if isinstance(additives, list):
        for item in additives:
            if not isinstance(item, dict):
                continue
            name = item.get("name", "")
            item["ai_inferred"] = not _item_in_ocr_text(name, ocr_text)

    ingredients = data.get("ingredients")
    if isinstance(ingredients, list):
        data["ingredients_unconfirmed"] = [
            ing
            for ing in ingredients
            if isinstance(ing, str) and not _item_in_ocr_text(ing, ocr_text)
        ]

    return data


def _split_ingredient_text(text: str) -> list:
    """把配料表原文切成配料名列表（兜底用）.

    尊重中英文括号嵌套，避免把「鱼糜(海水鱼肉,鳕鱼肉,...)」拆碎。
    """
    if not text or not isinstance(text, str):
        return []
    s = text.strip()
    s = re.sub(r"^(配料表?|原料|成分)[：:\s]*", "", s)
    s = re.sub(r"[。；;]+$", "", s)

    parts = []
    buf = []
    depth = 0
    for ch in s:
        if ch in "(（":
            depth += 1
            buf.append(ch)
        elif ch in ")）":
            depth = max(0, depth - 1)
            buf.append(ch)
        elif ch in ",，、;；\n" and depth == 0:
            item = "".join(buf).strip()
            if item:
                parts.append(item)
            buf = []
        else:
            buf.append(ch)
    tail = "".join(buf).strip()
    if tail:
        parts.append(tail)

    out = []
    for item in parts:
        item = re.sub(r"^[0-9]+[\.、\)]\s*", "", item).strip()
        if not item:
            continue
        if len(item) > 80:
            item = item[:80]
        out.append(item)
    seen = set()
    uniq = []
    for x in out:
        if x in seen:
            continue
        seen.add(x)
        uniq.append(x)
    return uniq


def _harvest_additives_from_text(data: dict) -> dict:
    """从 ocr_text / ingredients 中补捞风险表里的常见添加剂名.

    模型常把「三聚磷酸钠」等埋在复合配料括号里，导致 additives 只剩一项。
    按名称从长到短匹配，已占用区间不可再被短名（如「山梨酸」）截胡。
    """
    from utils.data import get_additive_override_repository

    override = get_additive_override_repository()
    names = sorted(override.to_dict().keys(), key=len, reverse=True)
    if not names:
        return data

    blob_parts = [str(data.get("ocr_text", "") or "")]
    for ing in data.get("ingredients") or []:
        blob_parts.append(str(ing))
    blob = " ".join(blob_parts)
    if not blob.strip():
        return data

    existing = set()
    additives = data.get("additives")
    if not isinstance(additives, list):
        additives = []
        data["additives"] = additives
    for a in additives:
        if isinstance(a, dict) and a.get("name"):
            existing.add(_clean_name(a.get("name", "")))

    # 记录已占用的 [start, end) 区间，避免「山梨酸」命中「山梨酸钾」子串
    occupied: list = []

    def _is_free(start: int, end: int) -> bool:
        for a, b in occupied:
            if start < b and end > a:
                return False
        return True

    for name in names:
        if len(name) < 2:
            continue
        if name in existing:
            # 仍占用原文中所有该长名出现位置
            start = 0
            while True:
                idx = blob.find(name, start)
                if idx < 0:
                    break
                if _is_free(idx, idx + len(name)):
                    occupied.append((idx, idx + len(name)))
                start = idx + len(name)
            continue

        start = 0
        found = False
        # 占用全文所有出现位置，避免 ocr+ingredients 重复文本里短名二次命中
        while True:
            idx = blob.find(name, start)
            if idx < 0:
                break
            if _is_free(idx, idx + len(name)):
                occupied.append((idx, idx + len(name)))
                found = True
            start = idx + len(name)
        if found:
            additives.append({"name": name, "harvested": True})
            existing.add(name)
    return data


def _recover_ingredients_from_ocr(data: dict) -> dict:
    """ingredients 为空时，尝试从 ocr_text 切分恢复，减少「配料没找到」.

    不编造包装上没有的文字；仅当模型漏提 ingredients 但留下了 OCR 原文时启用。
    """
    ings = data.get("ingredients")
    if isinstance(ings, list) and any(str(x).strip() for x in ings):
        return data
    ocr = str(data.get("ocr_text", "") or "").strip()
    if not ocr:
        return data
    recovered = _split_ingredient_text(ocr)
    if recovered:
        data["ingredients"] = recovered
        data["ingredients_recovered_from_ocr"] = True
    elif not isinstance(ings, list):
        data["ingredients"] = []
    return data


def normalize_model_output(raw: str) -> str:
    """把 MiMo 的原始返回统一成标准 JSON 字符串.

    职责：
    - 去掉 Markdown 代码块；
    - 字段别名映射（兼容可能的历史字段名）；
    - 类型修正：additives 强制 list、ingredients 字符串自动切分；
    - 过滤基础配料黑名单与异常条目；
    - product_name 英文时替换为「该产品」；
    - 删除模型自带的 score / level，统一由本地 GB2760 库判定。

    参数：
        raw: 模型原始返回文本

    返回：
        清洗后的 JSON 字符串；若解析失败则原样返回，让下游 parse_result 处理。
    """
    s = raw.strip()
    # 1) 去掉 Markdown 代码块
    if s.startswith("```"):
        s = s.strip("`")
        if s.lower().startswith("json"):
            s = s[4:].strip()

    try:
        data = json.loads(s)
    except json.JSONDecodeError:
        return s

    if not isinstance(data, dict):
        return s

    # 2) 字段别名映射（保留少量兼容字段）
    alias_map = {
        "additive": "additives",
        "additive_list": "additives",
        "ingredient": "ingredients",
        "ingredient_list": "ingredients",
        "supplement_facts": "functional_ingredients",
        "health_function": "health_claims",
        "functions": "health_claims",
        "applicant": "suitable_for",
        "target": "suitable_for",
        "contraindication": "unsuitable_for",
        "nutrition": "nutrition_nrv",
        "nrv": "nutrition_nrv",
        "营养成分": "nutrition_nrv",
    }
    for old_key, new_key in alias_map.items():
        if old_key in data and new_key not in data:
            data[new_key] = data.pop(old_key)

    # 3) 类型修正与兜底
    if "additives" in data and not isinstance(data["additives"], list):
        data["additives"] = []
    if "ingredients" in data:
        if isinstance(data["ingredients"], str):
            data["ingredients"] = [
                x.strip()
                for x in re.split(r"[,，、;；]", data["ingredients"])
                if x.strip()
            ]
        elif not isinstance(data["ingredients"], list):
            data["ingredients"] = []
    if "functional_ingredients" in data and isinstance(
        data["functional_ingredients"], str
    ):
        data["functional_ingredients"] = [data["functional_ingredients"].strip()]

    # 4) product_name 强制中文，英文替换为「该产品」
    if "product_name" in data:
        name = data["product_name"]
        if not isinstance(name, str):
            name = str(name)
        name = name.strip()
        is_english_name = re.fullmatch(r"[A-Za-z\s\-.&]+", name)
        if not name or is_english_name:
            name = "该产品"
        data["product_name"] = name

    # 5) 过滤 additives：去掉黑名单基础配料、空名称、过长/过短条目
    if isinstance(data.get("additives"), list):
        cleaned = []
        for a in data["additives"]:
            if not isinstance(a, dict):
                continue
            a.pop("level", None)
            a.pop("score", None)
            n = _clean_name(a.get("name", ""))
            if not n or len(n) < 2 or len(n) > 30 or _is_blocklisted(n):
                continue
            a["name"] = n
            cleaned.append(a)
        data["additives"] = cleaned

    # 6) 删除模型自带评分
    data.pop("score", None)

    # 6.5) ingredients 为空时从 ocr_text 恢复
    data = _recover_ingredients_from_ocr(data)

    # 6.6) 从原文/配料中补捞漏提的添加剂（嵌套在复合配料括号里的常见项）
    data = _harvest_additives_from_text(data)

    # 6.7) 归一化营养成分表（清洗键名与数值范围）
    data = _normalize_nutrition_nrv(data)

    # 7) 校验 additives 是否能在 ocr_text 中找到，标记 AI 推断项
    data = _tag_inferred_ingredients(data)

    return json.dumps(data, ensure_ascii=False)


# _generate_advice 已拆至 utils/prompt_builder.py


def parse_result(raw, health_groups=None):
    """解析模型返回的 JSON 文本，并对 type=food 强制按 GB 2760 库覆盖 level 和 score.

    输入应为 normalize_model_output 的输出（fence 剥离 / 英文名兜底 / 别名映射
    已在归一化层完成，ADR-0002 单一路径）；直接调用时需自行归一化。

    返回：解析成功返回 dict，失败返回 None（不直接调用 st.error，由调用方处理）。
    """
    try:
        result = json.loads(raw.strip())
    except json.JSONDecodeError:
        return None
    if not isinstance(result, dict):
        return None

    # 仅对普通食品做客户端本地 GB 2760 / 风险表匹配和分类
    if result.get("type") == "food":
        result = rescore_result(result, health_groups)
    return result


def rescore_result(result, health_groups=None):
    """对已解析的普通食品结果重算等级、分数与建议（共享打分入口）.

    与 parse_result 的评分逻辑同一来源；校正路径（排除识别错的添加剂后）
    与解析路径都调本函数，保证 score/level 不变量一致。

    仅对 type=food 生效；supplement 直接原样返回。
    """
    if not isinstance(result, dict):
        return result
    if result.get("type") != "food":
        return result

    additives = result.get("additives", [])
    if isinstance(additives, list):
        result["additives"] = enrich_additive_levels(additives)
        result["score"] = compute_score_from_additives(
            result["additives"], health_groups or []
        )
    # 营养评分融合：有 nutrition_nrv 时，取添加剂分与营养分较低者
    nrv = result.get("nutrition_nrv")
    if isinstance(nrv, dict) and nrv:
        nutrition_score = compute_score_from_nutrition(nrv, health_groups or [])
        result["nutrition_score"] = nutrition_score
        food_score = result.get("score")
        if isinstance(food_score, (int, float)):
            result["score"] = int(min(food_score, nutrition_score))
    # advice 兜底：若为空或包含禁用词，用本地模板替换
    advice = str(result.get("advice", "")).strip()
    if not advice or any(
        w in advice for w in ["治疗", "疗效", "降三高", "防癌", "治愈"]
    ):
        advice = _generate_advice(health_groups)
    result["advice"] = advice
    return result


def _recognize_cache_key(image_b64, health_groups, prefer_primary: str) -> str:
    h = hashlib.sha256()
    for b in image_b64:
        h.update(b[:2048].encode("utf-8"))
        h.update(str(len(b)).encode())
    h.update("|".join(sorted(health_groups or [])).encode("utf-8"))
    h.update(prefer_primary.encode("utf-8"))
    return h.hexdigest()[:32]


def recognize(images, health_groups=None, *, on_stage=None, prefer_primary: str = ""):
    """识别管道（Recognition Pipeline）唯一入口：图片 → Scan Result 或失败分类.

    参数：
        images: 1-2 个图片文件对象列表（配料表图 + 可选营养成分表图）
        health_groups: 人群标签（如 ["糖尿病", "高血压"]），影响评分与建议文案
        on_stage: 可选进度回调 on_stage(stage: str)，
                  stage ∈ {upload, analyze, score, done}（页面用于 st.status）
        prefer_primary: "agnes" 时以 Agnes 为主模型（失败降级 MiMo）；
                        默认空串 = MiMo 主、Agnes 备（环境变量 PRIMARY_PROVIDER 亦可切换）

    返回：
        RecognitionResult：
        - 成功 result=Scan Result dict（含 score/additives/nutrition_nrv 等），error_kind=None
        - 失败 result=None，error_kind ∈ {auth, network, busy, parse, json, generic}

    本函数不触碰 Streamlit 状态与历史记录；副作用（add_history / session 写入 /
    页面路由）由调用方页面负责。
    """
    _stage = on_stage or (lambda s: None)

    _stage("upload")
    api_key = get_api_key()
    if not api_key:
        return RecognitionResult(None, "auth")

    image_b64 = [encode_image_to_base64(img) for img in (images or [])]
    if not image_b64:
        return RecognitionResult(None, "generic")

    # 去重：同一图片+人群 5min 内直接复用，避免重复扣费与阻塞
    cache_key = _recognize_cache_key(image_b64, health_groups or [], prefer_primary)
    cached = _RECOGNIZE_CACHE.get(cache_key)
    if cached:
        ts, res = cached
        if time.time() - ts < _RECOGNIZE_CACHE_TTL and res.result is not None:
            logger.info(f"识别缓存命中: key={cache_key[:8]}...")
            incr("recognize.cache_hit", 1)
            _stage("analyze")
            _stage("score")
            _stage("done")
            return res
        elif time.time() - ts >= _RECOGNIZE_CACHE_TTL:
            _RECOGNIZE_CACHE.pop(cache_key, None)

    _stage("analyze")
    system_prompt = build_system_prompt(health_groups or [])
    agnes_key = os.getenv("AGNES_API_KEY", "")

    def _on_fallback():
        incr("fallback.primary_to_secondary", 1)
        track_event("fallback", {"from": "mimo", "to": "agnes"})
        _stage("fallback")

    timer = Timer("recognize")
    with timer:
        raw, kind = _call_with_fallback(
            api_key,
            image_b64,
            system_prompt,
            agnes_key=agnes_key,
            prefer_primary=prefer_primary,
            on_fallback=_on_fallback,
        )
    elapsed = round(timer.elapsed, 2)
    if raw is None:
        incr("recognize.fail", 1)
        incr(f"recognize.kind.{kind or 'network'}", 1)
        track_event(
            "recognize",
            {
                "outcome": "fail",
                "kind": (kind or "network"),
                "engine": "mimo",
                "elapsed": elapsed,
            },
        )
        return RecognitionResult(None, kind or "network")

    _stage("score")
    normalized = normalize_model_output(raw)
    result = parse_result(normalized, health_groups=health_groups)
    if result is None:
        incr("recognize.fail", 1)
        incr("recognize.kind.json", 1)
        track_event(
            "recognize", {"outcome": "fail", "kind": "json", "elapsed": elapsed}
        )
        return RecognitionResult(None, "json")

    _stage("done")
    out = RecognitionResult(result, None)
    # 仅缓存成功结果；做 LRU 截断防内存膨胀
    _RECOGNIZE_CACHE[cache_key] = (time.time(), out)
    if len(_RECOGNIZE_CACHE) > 32:
        oldest = min(_RECOGNIZE_CACHE, key=lambda k: _RECOGNIZE_CACHE[k][0])
        _RECOGNIZE_CACHE.pop(oldest, None)
    incr("recognize.success", 1)
    track_event(
        "recognize",
        {
            "outcome": "success",
            "type": result.get("type", "food"),
            "score": result.get("score"),
            "engine": result.get("engine", "mimo"),
            "elapsed": elapsed,
        },
    )
    return out


def clear_recognize_cache():
    """测试辅助：清空识别去重缓存."""
    _RECOGNIZE_CACHE.clear()
