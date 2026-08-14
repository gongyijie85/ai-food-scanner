"""模型识别层评测工具（L3 评测基线）.

量化三个问题：
1. 格式精读衰减：图片越难（小字/密集/反光），VLM 逐字识别准确率（CER）如何下降
2. 长尾召回：罕见添加剂匹配不到，是否影响整体准确率统计
3. 分层评测基线：head 精度 + tail 召回分开报

本模块的纯函数（score_difficulty / compute_cer / classify_head_tail）可被单测，
不依赖真实 API 调用。真实识别流程见 main()，需在 .env 配置 API key。

用法：
    python research/eval_model.py [--limit N] [--features-only] [--report]
"""
from __future__ import annotations

import json
import os
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

# GT 目录与报告输出路径
GOLDEN_DIR = Path(__file__).resolve().parent / "golden"
REPORT_PATH = Path(__file__).resolve().parent / "eval_report.md"

# 难度分档阈值（可调）
DIFF_THRESHOLD_MEDIUM = 35
DIFF_THRESHOLD_HARD = 70


# ---------------------------------------------------------------------------
# Task 1: 难度分档纯函数
# ---------------------------------------------------------------------------
@dataclass
class DifficultyFeatures:
    """难度特征（由 OpenCV 提取或人工给出）."""

    text_len: int = 0          # OCR 文本长度（字符数）
    small_font_score: float = 0.0   # 小字号占比 0-100
    glare_score: float = 0.0        # 反光占比 0-100
    skew_score: float = 0.0         # 倾斜程度 0-100


def score_difficulty(features: DifficultyFeatures) -> float:
    """把难度特征加权成 0-100 总分.

    权重：文字量 30 / 小字号 30 / 反光 20 / 倾斜 20。
    text_len 映射：>60 字给满 30，按比例线性。
    """
    if not isinstance(features, DifficultyFeatures):
        return 0.0
    text_part = min(30.0, features.text_len / 60.0 * 30.0)
    small_part = max(0.0, min(30.0, features.small_font_score))
    glare_part = max(0.0, min(20.0, features.glare_score))
    skew_part = max(0.0, min(20.0, features.skew_score))
    return round(text_part + small_part + glare_part + skew_part, 1)


def difficulty_level(score: float) -> str:
    """把 0-100 总分映射到 easy/medium/hard."""
    if score < DIFF_THRESHOLD_MEDIUM:
        return "easy"
    if score < DIFF_THRESHOLD_HARD:
        return "medium"
    return "hard"


# ---------------------------------------------------------------------------
# Task 2: CER 计算纯函数
# ---------------------------------------------------------------------------
def compute_cer(gt_text: str, pred_text: str) -> float:
    """计算字符错误率（CER），0 表示完全一致，1 表示全错.

    用 Levenshtein 编辑距离 / GT 字符数。空 GT 且预测空 → 0；空 GT 且预测非空 → 1。
    """
    gt = str(gt_text or "")
    pred = str(pred_text or "")
    if not gt:
        return 0.0 if not pred else 1.0
    dist = _levenshtein(gt, pred)
    return round(dist / len(gt), 4)


def _levenshtein(a: str, b: str) -> int:
    """标准编辑距离（迭代 DP，节省空间）."""
    if not a:
        return len(b)
    if not b:
        return len(a)
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(
                min(
                    prev[j] + 1,      # 删除
                    cur[j - 1] + 1,   # 插入
                    prev[j - 1] + (0 if ca == cb else 1),  # 替换
                )
            )
        prev = cur
    return prev[-1]


# ---------------------------------------------------------------------------
# Task 3: head/tail 判定器
# ---------------------------------------------------------------------------
def classify_head_tail(gt_additives: Sequence[str], matcher) -> Dict[str, Any]:
    """按 GB2760 匹配状态把 GT 添加剂切成 head（在库）与 tail（库外）.

    matcher 需提供 match(name) -> 有 status/is_matched 的对象。
    返回 head/tail 列表及计数，供精度/召回分开统计。
    """
    head: List[str] = []
    tail: List[str] = []
    for name in gt_additives or []:
        if _is_in_library(name, matcher):
            head.append(name)
        else:
            tail.append(name)
    return {
        "head": head,
        "tail": tail,
        "head_n": len(head),
        "tail_n": len(tail),
    }


def _is_in_library(name: str, matcher) -> bool:
    """判断单个添加剂是否在 GB2760 库中."""
    if matcher is None:
        # 无 matcher 时视为库外（保守），保证纯函数可测
        return False
    try:
        result = matcher.match(name)
    except Exception:
        return False
    # 兼容 AdditiveMatchResult：status 可能是 MatchStatus 枚举或字符串
    status = getattr(result, "status", None)
    if status is not None:
        sval = getattr(status, "value", status)
        # "rated" 表示标准收录且已评级（在库）；其余视为库外
        return sval == "rated"
    matched = getattr(result, "is_matched", None)
    if matched is not None:
        return bool(matched)
    # 无可用信号：视为库外
    return False


# ---------------------------------------------------------------------------
# Task 5: 难度特征提取（OpenCV 可选，未装时启发式回退）
# ---------------------------------------------------------------------------
def extract_features(image_path: str) -> DifficultyFeatures:
    """从图片提取难度特征.

    优先用 OpenCV（需安装 opencv-python）；未装时用 Pillow 亮度/尺寸启发式回退。
    返回 DifficultyFeatures，含 text_len=0（由后续 OCR 文本补充）。
    """
    features = DifficultyFeatures()
    try:
        import cv2  # type: ignore

        img = cv2.imread(str(image_path), cv2.IMREAD_GRAYSCALE)
        if img is None:
            return features
        # 反光：高亮像素占比（>230 亮度）
        high = float((img > 230).mean()) * 100.0
        # 小字号：边缘密度（Canny 边缘像素占比）
        edges = cv2.Canny(img, 100, 200)
        edge_density = float((edges > 0).mean()) * 100.0
        # 倾斜：简单用 Laplacian 方差作为"纹理复杂/模糊"代理
        lap_var = float(cv2.Laplacian(img, cv2.CV_64F).var())
        # 映射到 0-100
        features.glare_score = min(100.0, high * 2.0)
        features.small_font_score = min(100.0, edge_density * 3.0)
        features.skew_score = min(100.0, lap_var / 10.0)
    except Exception:
        _fallback_features(image_path, features)
    return features


def _fallback_features(image_path: str, features: DifficultyFeatures) -> None:
    """无 OpenCV 时的 Pillow 启发式回退（亮度 / 尺寸）. """
    try:
        from PIL import Image, ImageStat

        with Image.open(image_path) as img:
            gray = img.convert("L")
            stat = ImageStat.Stat(gray)
            mean = stat.mean[0]
            # 过亮/过暗 → 可能反光或欠曝
            glare = max(0.0, (mean - 180) * 2.0)
            features.glare_score = min(100.0, glare)
            # 小图放大 → 小字号风险
            features.small_font_score = min(100.0, max(0.0, 60.0 - img.width / 20.0))
    except Exception:
        pass


# ---------------------------------------------------------------------------
# 评测流程
# ---------------------------------------------------------------------------
def load_gt(image_name: str) -> Optional[Dict[str, Any]]:
    """读取 golden/<image_name>_gt.json，不存在返回 None."""
    gt_path = GOLDEN_DIR / f"{image_name}_gt.json"
    if not gt_path.exists():
        return None
    with open(gt_path, encoding="utf-8") as f:
        return json.load(f)


def _parse_json(raw: str) -> Dict[str, Any]:
    """安全解析模型返回的 JSON，失败或非 dict 返回空 dict."""
    if not raw:
        return {}
    try:
        data = json.loads(raw.strip().strip("`").lstrip("json").strip())
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def _ocr_text_from_raw(raw: str) -> str:
    """从模型返回的 JSON 里提取 ocr_text."""
    return str(_parse_json(raw).get("ocr_text", ""))


def _additives_from_raw(raw: str) -> List[str]:
    """从模型返回的 JSON 里提取 additives 名称列表."""
    adds = _parse_json(raw).get("additives", [])
    if not isinstance(adds, list):
        return []
    return [a.get("name") if isinstance(a, dict) else str(a) for a in adds]


def run_eval(image_path: str, matcher=None, use_api: bool = True) -> Dict[str, Any]:
    """对单张图跑评测，返回指标 dict.

    use_api=False 时跳过真实 API（用于 --features-only 结构验证）。
    """
    name = Path(image_path).stem
    gt = load_gt(name)
    features = extract_features(image_path)
    auto_score = score_difficulty(features)
    auto_level = difficulty_level(auto_score)

    result: Dict[str, Any] = {
        "image": image_path,
        "name": name,
        "difficulty_auto_score": auto_score,
        "difficulty_auto_level": auto_level,
        "difficulty_label": gt.get("difficulty_label", "unknown") if gt else "no_gt",
        "has_gt": gt is not None,
    }
    if gt is None:
        return result

    # 真实 API 识别（可选）
    pred_text, pred_additives = "", []
    if use_api:
        pred_text, pred_additives = _call_recognition(image_path)

    # 指标
    gt_text = str(gt.get("gt_ocr_text", ""))
    result["cer"] = compute_cer(gt_text, pred_text)
    result["pred_ocr_text"] = pred_text

    # 项级召回：GT additives 被识别出的比例
    gt_adds = [str(a) for a in gt.get("gt_additives", [])]
    if gt_adds:
        hit = sum(1 for a in gt_adds if _name_in_list(a, pred_additives))
        result["item_recall"] = round(hit / len(gt_adds), 3)
    else:
        result["item_recall"] = None

    # head/tail 分层
    ht = classify_head_tail(gt_adds, matcher)
    result["head_n"] = ht["head_n"]
    result["tail_n"] = ht["tail_n"]
    # head 精度（真 precision）：识别出的在库项里确属 GT head 的比例
    result["head_precision"] = compute_head_precision(
        ht["head"], pred_additives, matcher
    )
    # tail 召回：GT 库外项被识别出的比例
    if ht["tail"]:
        tail_hit = sum(1 for a in ht["tail"] if _name_in_list(a, pred_additives))
        result["tail_recall"] = round(tail_hit / len(ht["tail"]), 3)
    else:
        result["tail_recall"] = None
    return result


def compute_head_precision(
    gt_head: Sequence[str],
    pred_additives: Sequence[str],
    matcher,
) -> Optional[float]:
    """head 精度（真 precision）= TP / (TP + FP).

    pred_lib = 识别结果中在 GB2760 库的项；
    TP = pred_lib 中确属 GT head 的项；FP = pred_lib 中不在 GT head 的项。
    gt_head 为空 或 pred_lib 为空 → None（无法定义精度）。
    """
    if not gt_head:
        return None
    pred_lib = [x for x in pred_additives or [] if _is_in_library(x, matcher)]
    if not pred_lib:
        return None
    tp = sum(1 for x in pred_lib if _name_in_list(x, list(gt_head)))
    return round(tp / len(pred_lib), 3)


def _name_in_list(name: str, names: List[str]) -> bool:
    """判断 name 是否在识别结果列表（子串宽松匹配）."""
    if not names:
        return False
    return any(name in x or x in name for x in names)


def _call_recognition(image_path: str) -> Tuple[str, List[str]]:
    """调用真实 API 识别（复用 utils.api），返回 (ocr_text, additives). """
    from dotenv import load_dotenv

    load_dotenv(_PROJECT_ROOT / ".env", override=True)
    from utils.api import (
        build_system_prompt,
        call_api_with_fallback,
        encode_image_to_base64,
        get_api_key,
    )

    mimo_key = get_api_key()
    if not mimo_key:
        return "", []
    with open(image_path, "rb") as f:
        img_b64 = encode_image_to_base64(f)
    sys_prompt = build_system_prompt(groups=[])
    raw = call_api_with_fallback(mimo_key, img_b64, sys_prompt)
    return _ocr_text_from_raw(raw), _additives_from_raw(raw)


def _get_matcher():
    """获取真实 matcher（屏蔽 streamlit，复用 get_additive_matcher）."""
    try:
        import streamlit as st  # noqa

        # 屏蔽 UI 调用，避免纯脚本触发 RuntimeError
        st.cache_resource = lambda f: f
        from utils.data import get_additive_matcher

        return get_additive_matcher()
    except Exception:
        return None


def main(argv: Optional[List[str]] = None) -> int:
    """主入口：解析参数并执行评测."""
    argv = sys.argv[1:] if argv is None else argv
    limit = None
    features_only = "--features-only" in argv
    want_report = "--report" in argv
    for i, a in enumerate(argv):
        if a == "--limit" and i + 1 < len(argv):
            try:
                limit = int(argv[i + 1])
            except ValueError:
                limit = None

    # 收集测试图片：test_images/ + 项目根目录的 test_label*.jpg（已知样例）
    test_dir = _PROJECT_ROOT / "test_images"
    images = sorted(test_dir.glob("*.jpg")) + sorted(test_dir.glob("*.png"))
    images += sorted(_PROJECT_ROOT.glob("test_label*.jpg"))
    # 去重（保留路径）
    seen = set()
    unique = []
    for p in images:
        if str(p) not in seen:
            seen.add(str(p))
            unique.append(p)
    images = unique
    if limit:
        images = images[:limit]

    matcher = None if features_only else _get_matcher()
    print(f"共 {len(images)} 张图片待评测（features_only={features_only}）")

    rows = []
    for img in images:
        r = run_eval(str(img), matcher=matcher, use_api=not features_only)
        rows.append(r)
        print(
            f"  {r['name']}: auto={r['difficulty_auto_level']}"
            f"({r['difficulty_auto_score']:.0f}) "
            f"label={r['difficulty_label']}"
            + (f" CER={r['cer']}" if r.get("has_gt") and features_only is False else "")
        )

    if features_only:
        print("\nfeatures-only：难度分档完成（未调 API）")
        return 0

    if want_report:
        _write_report(rows)
        print(f"\n报告已写入 {REPORT_PATH}")
    return 0


def _write_report(rows: List[Dict[str, Any]]) -> None:
    """生成 eval_report.md，含难度衰减曲线 + head/tail 分层."""
    lines = ["# 模型识别层评测报告", "", "评测日期：自动生成", ""]
    lines.append("## 难度衰减（格式精读）")
    lines.append("按 GT 难度档（easy/medium/hard）聚合平均 CER，观察精读衰减拐点：")
    lines.append("")
    lines.append("| GT难度 | 样本数 | 平均CER | head精度 | tail召回 |")
    lines.append("|--------|--------|---------|-----------|---------|")
    for level in ("easy", "medium", "hard"):
        subset = [r for r in rows if r.get("difficulty_label") == level]
        if not subset:
            continue
        cer = [r["cer"] for r in subset if r.get("cer") is not None]
        hp = [r["head_precision"] for r in subset if r.get("head_precision") is not None]
        tr = [r["tail_recall"] for r in subset if r.get("tail_recall") is not None]
        cer_s = f"{sum(cer)/len(cer):.3f}" if cer else "-"
        hp_s = f"{sum(hp)/len(hp):.3f}" if hp else "-"
        tr_s = f"{sum(tr)/len(tr):.3f}" if tr else "-"
        lines.append(f"| {level} | {len(subset)} | {cer_s} | {hp_s} | {tr_s} |")
    lines.append("")
    lines.append("## 逐图明细")
    lines.append("| 图片 | 难度(auto) | GT难度 | CER | head精度 | tail召回 |")
    lines.append("|------|-----------|--------|-----|-----------|---------|")
    for r in rows:
        if not r.get("has_gt"):
            continue
        lines.append(
            f"| {r['name']} | {r['difficulty_auto_level']}"
            f"({r['difficulty_auto_score']:.0f}) | {r['difficulty_label']} | "
            f"{r.get('cer','-')} | {r.get('head_precision','-')} | "
            f"{r.get('tail_recall','-')} |"
        )
    lines.append("")
    lines.append("## 分层汇总")
    lines.append("| 层 | 指标 | 值 |")
    lines.append("|----|------|----|")
    cer_vals = [r["cer"] for r in rows if r.get("has_gt") and r.get("cer") is not None]
    if cer_vals:
        lines.append(f"| 全图 | 平均 CER | {sum(cer_vals)/len(cer_vals):.3f} |")
    hp = [r["head_precision"] for r in rows if r.get("head_precision") is not None]
    if hp:
        lines.append(f"| head | 平均精度 | {sum(hp)/len(hp):.3f} |")
    tr = [r["tail_recall"] for r in rows if r.get("tail_recall") is not None]
    if tr:
        lines.append(f"| tail | 平均召回 | {sum(tr)/len(tr):.3f} |")
    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    sys.exit(main())