"""识别管道（Recognition Pipeline）：外部 AI 模型交互、归一化与评分融合.

对外唯一入口：recognize(images, health_groups, ...) -> RecognitionResult。
传输函数（get_api_key / encode_image_to_base64 / build_system_prompt /
call_api / call_api_with_fallback）是文档化内部 seam：供 research 评测
（eval_model.py 等）与管道自身测试使用，页面不应直接接触。
"""

import base64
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
from utils.score import (
    _is_blocklisted,
    compute_score_from_additives,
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


# MiMo Token Plan - 新加坡集群
API_URL = "https://token-plan-sgp.xiaomimimo.com/v1/chat/completions"
MODEL_NAME = "mimo-v2.5"

# Agnes 降級備用模型（僅在 MiMo 失敗時調用）
# 2026-07-30 核實 https://www.agnes-ai.com/zh-Hans/docs/agnes-25-flash：
# base URL 是 apihub（非 api）子域名，模型名是 agnes-2.5-flash（非 agnes-20-flash），
# 鑑權需要 Authorization: Bearer（非 MiMo 用的 api-key），否則會拿到 401/404。
AGNES_API_URL = "https://apihub.agnes-ai.com/v1/chat/completions"
AGNES_MODEL_NAME = "agnes-2.5-flash"

# 建议文案模板（降低模型随机性，统一兜底）
# 键必须与 CONDITION_ITEMS 中的疾病名一致；"孕妇/儿童" 永不匹配（HEALTH_GROUPS 无此组合），已移除
ADVICE_TEMPLATES = {
    "default": "普通人群可适量食用，建议保持均衡饮食。",
    "糖尿病": "糖尿病患者请注意控制摄入量，具体请咨询医生或营养师。",
    "高血压": "高血压患者建议关注钠含量，具体请咨询医生或营养师。",
    "脑梗/心血管": "脑梗/心血管人群建议低脂低盐饮食，具体请咨询医生或营养师。",
    "减脂": "减脂人群建议关注糖分和脂肪含量，具体请咨询教练或营养师。",
    "过敏": "过敏体质请仔细核对配料，具体请咨询医生。",
    "儿童": "儿童请谨慎选择，具体请咨询医生或营养师。",
    "孕妇": "孕妇请谨慎选择，具体请咨询医生或营养师。",
}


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


def build_system_prompt(groups):
    """构建 system 提示词：自动判断食品/保健品，单次 API 返回双模式 JSON."""
    group_str = "、".join(groups) if groups else "普通人群"
    return (
        "你是食品/保健食品标签解读助手，专门为老年人解析中国境内销售的预包装食品和保健食品标签。"
        "用户会上传一张标签图片（可能是普通食品配料表，也可能是保健食品标签）。"
        "**第一步判断产品类型**：(1) 看到'蓝帽子'标志、'国食健字'/'国食健注'/'食健备'备案号、'保健食品'字样、'本品不能代替药物'等表述 → **supplement**（保健食品）"
        "(2) 否则 → **food**（普通预包装食品）。"
        "**第二步按类型返回 JSON**。必须返回合法 JSON，不要 Markdown 代码块，不要任何解释。\n\n"
        "## type=supplement（保健食品）必填字段\n"
        '- type: "supplement"\n'
        "- product_name: 产品名称（**必须中文**），英文产品名翻译成中文或填'该产品'\n"
        "- approval_no: 批准文号/备案号（如'国食健注 G20170479'、'食健备 G202537000369'），**未显示则填'未显示'**\n"
        "- ingredients: 全部原料/配料成分（按包装原文顺序）\n"
        "- functional_ingredients: 标志性成分/功效成分及含量（如'每100g含辅酶Q10 24g'、'每片含钙 150mg'）\n"
        "- health_claims: 包装上写的保健功能（**严格按包装原文引用，不评价**），如'补充多种维生素和矿物质'、'有助于增强免疫力和抗氧化'\n"
        "- suitable_for: 包装上的适宜人群（**严格按包装原文引用**），如'需要补充多种维生素和矿物质的成人'、'成人'\n"
        "- unsuitable_for: 包装上的不适宜人群（**严格按包装原文引用**），如'17岁以下人群、孕妇、乳母'\n"
        "- usage: 食用方法及食用量（**严格按包装原文引用**），如'每日1次，每次2片，口服'、'每日1次，每次1粒，口服'\n"
        "- storage: 贮藏方法（按包装原文）\n"
        "- shelf_life: 保质期\n"
        "- summary: **30字以内**的事实摘要（如'成人多种维生素补充剂，每日2片'），**禁止评价、禁止推荐**\n\n"
        "## type=food（普通预包装食品）必填字段\n"
        '- type: "food"\n'
        "- product_name: 产品名称（**必须中文**），英文产品名翻译成中文或填'该产品'，图片未显示则填'未知'\n"
        "- ocr_text: 配料表区域图片中实际出现的**完整原始文字**（含标点、括号、添加量等），不得补全、不得推断、不得省略\n"
        "- ingredients: 所有配料成分列表，**必须严格从 ocr_text 提取**，顺序与 ocr_text 一致。禁止把基础配料（水、饮用水、白砂糖、白糖、冰糖、红糖、食用盐、食盐、食用油、植物油、面粉、大米、淀粉、食品用香精、食用香精、香精、酵母、蜂蜜、麦芽糖浆、果葡糖浆、葡萄糖浆）列入 additives。\n"
        "- additives: 只含 GB 2760 具体食品添加剂。**绝对不要**把基础配料、保健品辅料列入。每个添加剂必须含 name（字符串），可选 code（INS/E号，没有留空）。additives 必须是数组，无添加剂时传 []。**不要输出 level 字段，不要给 score 评分，风险等级由系统判定。**\n"
        "- advice: 针对以下人群的一句话建议，使用固定句式：" + group_str + "。"
        "例如：普通人群可适量食用，建议保持均衡饮食；糖尿病患者请注意控制摄入量，具体请咨询医生或营养师。"
        "只输出一句，禁止医学疗效词。\n"
        '- nutrition_nrv: **可选**。当用户额外提供了营养成分表图片时，从中提取各成分。**第一步先识别计量基准**：标签标的是"每100克"（basis="per_100g"）还是"每份/每袋"（basis="per_serving"，并给出 serving_size 克数）。然后按基准提取：钠/脂肪给 NRV%（每日推荐摄入量百分比，整数，如 {"钠": {"nrv": 20}}）；糖/反式脂肪/饱和脂肪给绝对含量 g（如 {"糖": {"g": 12}}）。结构示例：{"basis": "per_100g", "钠": {"nrv": 20}, "糖": {"g": 12}, "脂肪": {"nrv": 10}, "反式脂肪": {"g": 0}, "饱和脂肪": {"g": 5}}。只取这些键，其余（能量/蛋白质/碳水化合物等）忽略。**没有营养成分表图片则不输出该字段**。\n\n'
        "## 强制规则（两类产品都适用）\n"
        "- product_name **必须中文**，英文产品名翻译成中文或填'该产品'\n"
        "- **先完整 OCR 配料表原文到 ocr_text，再从 ocr_text 提取 ingredients/additives；ingredients 中的每一项必须能在 ocr_text 中找到对应文字**\n"
        "- **禁止根据产品类型、常识、宣传文案、营养成分表或'常见配方'推测配料**；禁止把'可能含有'当作配料返回；禁止把 ocr_text 中没有的文字加入 ingredients\n"
        "- 所有引用包装的内容（health_claims/suitable_for/usage/ingredients/ocr_text）**严格按包装原文**，不评价、不推荐、不补全；看不清或缺失的字段宁可为空或'未显示'，也禁止编造\n"
        "- 禁止任何医学疗效措辞：'治疗/疗效/降三高/防癌/增强免疫力+治愈'等\n"
        "- 所有健康相关结论以'请咨询医生/药师/营养师'收尾\n"
        "- **单图时只识别配料表区域的文字**：忽略图片中的风景、山水、人物、营销口号、产地故事、营养成分表、生产商信息等非配料表内容。若提供了多张图片，仅从最后一张营养成分表图中读取 nutrition_nrv，不混入配料表\n"
        "- **必须定位'配料表'**：先找到包装上'配料表'三个字，只读取其后面连续的文字作为 ocr_text；不要把包装正面/背面的产品宣传语、广告语混入 ingredients\n"
        "- **ocr_text 必须严格对应图片文字**：ingredients 和 additives 中的每一项都必须能在 ocr_text 中找到对应文字，找不到的必须丢弃，禁止用常见配方补全\n"
        "- 返回必须是纯 JSON 对象，不要数组、不要 Markdown、不要注释\n\n"
        "## 输出示例（仅供格式参考，不要返回多余说明）\n"
        "### 普通食品示例\n"
        '{"type":"food","product_name":"某牌苏打饼干",'
        '"ocr_text":"配料：小麦粉、植物油、食用盐、碳酸氢钠、酵母。",'
        '"ingredients":["小麦粉","植物油","食用盐","碳酸氢钠","酵母"],'
        '"additives":[{"name":"碳酸氢钠","code":"500ii"}],'
        '"advice":"普通人群可适量食用，建议保持均衡饮食。"}\n'
        "### 保健食品示例\n"
        '{"type":"supplement","product_name":"某牌鱼油软胶囊","approval_no":"国食健注G20251234",'
        '"ingredients":["鱼油","明胶","甘油","纯化水"],'
        '"functional_ingredients":["每100g含EPA 18g、DHA 12g"],'
        '"health_claims":"辅助降血脂","suitable_for":"血脂偏高者","unsuitable_for":"少年儿童、孕妇、乳母",'
        '"usage":"每日2次，每次1粒，口服","storage":"置阴凉干燥处","shelf_life":"24个月",'
        '"summary":"鱼油软胶囊，每日2次每次1粒"}\n\n'
        "## 反例：以下输出是严重错误，绝对禁止\n"
        "错误示例：包装只写了'山楂、低聚果糖、浓缩苹果汁'，模型却返回'水、白砂糖、食用盐、柠檬酸'等包装中没有的成分。这种'补全'或'常见配方推断'必须杜绝。\n"
        "错误示例：配料表只写了'山楂、低聚果糖、浓缩苹果汁'，模型却返回'白砂糖、饮用水、山梨糖醇、食用葡萄糖'等山楂制品常见配方。山楂制品常见配方不能作为推断依据，这种补全必须杜绝。\n\n"
        "## 格式强制规则\n"
        "- 必须返回纯 JSON 对象，不要 Markdown 代码块，不要任何解释。\n"
        "- food 类型必须包含 ocr_text 字段。\n"
        "- additives 数组中只允许出现 GB 2760 规定的食品添加剂名称，禁止出现食品原料、基础配料、保健品辅料。\n"
        "- 同一添加剂只出现一次，不要重复。\n"
        "- 不要输出 '未检出'、'无' 等文字，无添加剂时 additives 必须是空数组 []。\n"
    )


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
            # 视觉模型偶发 >30s；过短易把可用服务误判为失败
            resp = requests.post(url, headers=headers, json=payload, timeout=60)
        except requests.exceptions.Timeout:
            # 超时属于网络错误，可重试
            logger.warning(f"API请求超时: attempt={attempt}, timeout=30s")
            if attempt < max_attempts:
                time.sleep(2**attempt)  # attempt=1→2秒，attempt=2→4秒
                continue
            elapsed = time.time() - start_time
            logger.error(f"API调用失败: 超时, 总耗时={elapsed:.2f}s")
            _fail(
                "识别服务暂时不可用，请稍后重试。",
                f"Timeout after 30s, attempts={attempt}",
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
):
    """内部编排：先主后备，返回 (raw, error_kind).

    默认主模型是 MiMo，备用是 Agnes。prefer_primary="agnes" 或环境变量
    PRIMARY_PROVIDER=agnes 时以 Agnes 为主（失败降级 MiMo）。
    成功：raw 非 None，error_kind=None；失败：raw=None，error_kind 为分类。
    本函数不触碰 Streamlit（页面请走 recognize()）。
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


# 营养成分表键名归一化：模型可能返回 能量/蛋白质/碳水化合物 等别名，
# 只保留评分需要的 钠/糖/脂肪/反式脂肪/饱和脂肪。别名映射到标准键。
_NUTRITION_KEY_ALIASES = {
    "钠": "钠",
    "钠（na）": "钠",
    "钠(na)": "钠",
    "糖": "糖",
    "糖（g）": "糖",
    "糖(g)": "糖",
    "脂肪": "脂肪",
    "脂肪（g）": "脂肪",
    "脂肪(g)": "脂肪",
    "总脂肪": "脂肪",
    "反式脂肪": "反式脂肪",
    "反式脂肪酸": "反式脂肪",
    "反式脂肪（酸）": "反式脂肪",
    "饱和脂肪": "饱和脂肪",
    "饱和脂肪酸": "饱和脂肪",
}


def _pop_metric_value(val) -> tuple:
    """从某指标的值提取 (数值, 单位kind).

    支持：dict {"nrv": 20} / {"g": 3.6}；或平铺数字（视为 NRV%，旧结构兼容）。
    返回 (float|None, 'nrv'|'g'|None)。
    """
    if isinstance(val, dict):
        # NRV% 优先
        if "nrv" in val:
            try:
                return float(val["nrv"]), "nrv"
            except (TypeError, ValueError):
                pass
        if "g" in val:
            try:
                return float(val["g"]), "g"
            except (TypeError, ValueError):
                pass
        return None, None
    try:
        return float(val), "nrv"
    except (TypeError, ValueError):
        return None, None


def _normalize_nutrition_nrv(data: dict) -> dict:
    """把模型返回的 nutrition_nrv 归一化为 ADR-0001 标准结构.

    识别计量基准（每100g / 每份），统一换算成 "每100g" 口径：
    - 钠/脂肪：保留 NRV%（标签印好，不换算）
    - 糖/反式脂肪/饱和脂肪：用换算后的 g/100g（无 NRV%）
    输出结构：
      {"basis": "per_serving"|"per_100g", "serving_size": float,
       "钠": {"nrv": 20}, "糖": {"g": 12}, ...}
    旧平铺数字（{"钠": 20}）兼容为 NRV%。非 dict 或非法值移除字段。
    """
    nrv = data.get("nutrition_nrv")
    if not isinstance(nrv, dict) or not nrv:
        data.pop("nutrition_nrv", None)
        return data

    # 读取计量基准元数据
    basis = nrv.get("basis", nrv.get("basis_unit", "per_100g"))
    serving_size = nrv.get("serving_size", nrv.get("serving_size_g"))
    if basis not in ("per_100g", "per_serving"):
        basis = "per_100g"
    # 换算系数：per_serving→per_100g = 100/serving_size
    scale = 1.0
    if basis == "per_serving":
        try:
            serving_size = float(serving_size)
            if serving_size <= 0:
                serving_size = None
            else:
                scale = 100.0 / serving_size
        except (TypeError, ValueError):
            serving_size = None

    cleaned: dict = {}
    for raw_key, val in nrv.items():
        if raw_key in ("basis", "basis_unit", "serving_size", "serving_size_g"):
            continue
        key = _NUTRITION_KEY_ALIASES.get(str(raw_key).strip().lower())
        if not key:
            continue
        num, kind = _pop_metric_value(val)
        if num is None:
            continue
        # 糖/反式脂肪/饱和脂肪：统一转成 g/100g（换算）
        if key in ("糖", "反式脂肪", "饱和脂肪"):
            fixed = num * scale if kind == "g" else num
            # g/100g 合理范围 0-100
            if 0 <= fixed <= 100:
                cleaned[key] = {"g": round(fixed, 1)}
        else:
            # 钠/脂肪：NRV% 优先；g 时换算等价 NRV%% 由评分层处理
            if kind == "nrv":
                if 0 <= num <= 200:
                    cleaned[key] = {"nrv": int(round(num))}
            else:
                fixed = num * scale
                if 0 <= fixed <= 100:
                    cleaned[key] = {"g": round(fixed, 1)}

    out = {"basis": basis}
    if serving_size is not None:
        out["serving_size"] = serving_size
    cleaned = {**out, **cleaned}

    if [k for k in cleaned if k in ("钠", "糖", "脂肪", "反式脂肪", "饱和脂肪")]:
        data["nutrition_nrv"] = cleaned
    else:
        data.pop("nutrition_nrv", None)
    return data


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


def _generate_advice(health_groups):
    """根据 health_groups 返回固定模板建议，降低模型随机性."""
    groups = health_groups or []
    matched = [g for g in groups if g in ADVICE_TEMPLATES]
    if matched:
        return " ".join(ADVICE_TEMPLATES[g] for g in matched)
    return ADVICE_TEMPLATES["default"]


def parse_result(raw, health_groups=None):
    """解析模型返回的 JSON 文本，并对 type=food 强制按 GB 2760 库覆盖 level 和 score.

    返回：解析成功返回 dict，失败返回 None（不直接调用 st.error，由调用方处理）。
    """
    s = raw.strip()
    if s.startswith("```"):
        s = s.strip("`")
        if s.lower().startswith("json"):
            s = s[4:].strip()
    try:
        result = json.loads(s)
    except json.JSONDecodeError:
        return None
    if not isinstance(result, dict):
        return None

    # 兜底：纯英文 product_name 强制改成"该产品"（适老化）
    name = str(result.get("product_name", ""))
    if name and re.fullmatch(r"[A-Za-z\s\-\.\&]+", name):
        result["product_name"] = "该产品"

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
        from utils.score import compute_score_from_nutrition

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

    _stage("analyze")
    system_prompt = build_system_prompt(health_groups or [])
    agnes_key = os.getenv("AGNES_API_KEY", "")
    raw, kind = _call_with_fallback(
        api_key,
        image_b64,
        system_prompt,
        agnes_key=agnes_key,
        prefer_primary=prefer_primary,
    )
    if raw is None:
        return RecognitionResult(None, kind or "network")

    _stage("score")
    normalized = normalize_model_output(raw)
    result = parse_result(normalized, health_groups=health_groups)
    if result is None:
        return RecognitionResult(None, "json")

    _stage("done")
    return RecognitionResult(result, None)
