"""营养成分归一化：计量基准识别、单位换算与清洗（识别管道子模块）."""

# 模型可能返回的别名统一映射（仅保留评分需要的 5 项）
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
    """从某指标的值提取 (数值, 单位kind). 支持 dict {"nrv":20}/{"g":3.6} 或平铺数字."""
    if isinstance(val, dict):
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
    """
    nrv = data.get("nutrition_nrv")
    if not isinstance(nrv, dict) or not nrv:
        data.pop("nutrition_nrv", None)
        return data

    basis = nrv.get("basis", nrv.get("basis_unit", "per_100g"))
    serving_size = nrv.get("serving_size", nrv.get("serving_size_g"))
    if basis not in ("per_100g", "per_serving"):
        basis = "per_100g"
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
        if key in ("糖", "反式脂肪", "饱和脂肪"):
            fixed = num * scale if kind == "g" else num
            if 0 <= fixed <= 100:
                cleaned[key] = {"g": round(fixed, 1)}
        else:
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
