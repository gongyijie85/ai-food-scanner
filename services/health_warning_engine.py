"""健康风险提示引擎：统一生成药物冲突、过敏原、人群敏感、原料风险警告."""

from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence

from services.additive_matcher import AdditiveMatcher, MatchStatus
from services.health_rules import (
    SATURATED_FAT_PRESENT,
    SODIUM_HIGH_NRV,
    SUGAR_HIGH_G,
    TRANS_FAT_HIGH_G,
    get_nutrition_value,
    group_hits_warnings,
    sensitivity_keys_for_group,
)


@dataclass(frozen=True)
class HealthWarning:
    """单条健康警告.

    Attributes:
        category: 类别，如 drug_conflict / allergen / disease / ingredient_risk
        severity: high / medium / low
        title: 短标题
        description: 详细说明
        unconfirmed: 该警告是否基于未在包装原文中确认的配料（AI 推断），默认 False
    """

    category: str
    severity: str
    title: str
    description: str
    unconfirmed: bool = False


# 食品原料风险规则配置
# 触发条件：ingredients 列表中匹配关键词（按顺序，前 N 位）
INGREDIENT_RISK_RULES: List[Dict] = [
    {
        "id": "hydrogenated_oil",
        "keywords": ["氢化植物油", "氢化棕榈油", "氢化大豆油", "人造奶油", "植脂末"],
        "position_limit": None,  # 任意位置命中即触发
        "severity": "medium",
        "title": "可能含反式脂肪酸",
        "description": "配料表出现氢化植物油/植脂末，可能含反式脂肪酸。建议查看营养成分表中的反式脂肪含量，心血管/脑梗人群应限制摄入。",
        "groups": ["脑梗/心血管"],
    },
    {
        "id": "high_sugar",
        "keywords": [
            "白砂糖",
            "葡萄糖浆",
            "麦芽糖浆",
            "果葡糖浆",
            "冰糖",
            "红糖",
            "绵白糖",
        ],
        "position_limit": 3,  # 排在前 3 位才触发
        "severity": "medium",
        "title": "糖分较高",
        "description": "配料表中糖排名靠前，通常糖分较高；具体含量请查看营养成分表。糖尿病患者请注意控制摄入量。",
        "groups": ["糖尿病"],
    },
    {
        "id": "high_sodium",
        "keywords": [
            "食用盐",
            "食盐",
            "海盐",
            "精盐",
            "岩盐",
            "氯化钠",
            "酱油",
            "生抽",
            "老抽",
            "味精",
            "谷氨酸钠",
            "呈味核苷酸二钠",
            "焦磷酸钠",
            "三聚磷酸钠",
        ],
        "position_limit": 3,
        "severity": "medium",
        "title": "钠含量可能较高",
        "description": "配料表中出现盐/酱油/味精等钠来源，钠含量可能较高，高血压朋友建议关注。",
        "groups": ["高血压"],
    },
    {
        "id": "chronic_kidney",
        "keywords": [
            "磷酸",
            "焦磷酸钠",
            "三聚磷酸钠",
            "六偏磷酸钠",
            "多聚磷酸钠",
            "磷酸氢二钠",
            "磷酸二氢钠",
            "氯化钾",
        ],
        "position_limit": None,
        "severity": "medium",
        "title": "磷酸盐/钾盐提示",
        "description": "配料表中出现磷酸盐/钾盐，肾病患者建议咨询医生或营养师。",
        "groups": ["肾病"],
    },
]


class HealthWarningEngine:
    """统一的健康风险提示引擎.

    输入：识别结果 + 用户健康档案
    输出：按严重级别排序的 HealthWarning 列表
    """

    def __init__(
        self,
        additive_matcher: AdditiveMatcher,
        conflicts: Optional[Sequence[Dict]] = None,
        allergens: Optional[Sequence[Dict]] = None,
    ):
        self.additive_matcher = additive_matcher
        self.conflicts = list(conflicts or [])
        self.allergens = list(allergens or [])

    def analyze(
        self,
        result: Dict,
        health_profile: Optional[Dict] = None,
    ) -> List[HealthWarning]:
        """根据识别结果和健康档案生成全部警告."""
        profile = health_profile or {}
        warnings: List[HealthWarning] = []

        warnings.extend(self._check_drug_conflicts(result, profile))
        warnings.extend(self._check_allergens(result, profile))
        warnings.extend(self._check_disease_warnings(result, profile))
        warnings.extend(self._check_ingredient_risks(result, profile))
        warnings.extend(self._check_nutrition_risks(result, profile))

        # 按严重级别排序：high > medium > low
        severity_order = {"high": 0, "medium": 1, "low": 2}
        warnings.sort(key=lambda w: severity_order.get(w.severity, 99))
        return warnings

    def _check_drug_conflicts(self, result: Dict, profile: Dict) -> List[HealthWarning]:
        """检查用户用药与配料是否存在冲突."""
        user_drugs = profile.get("drugs", [])
        ingredients = result.get("ingredients", [])
        if not user_drugs or not ingredients:
            return []

        user_drug_ids = {d.get("id") for d in user_drugs if d.get("id")}
        if not user_drug_ids:
            return []

        unconfirmed = set(result.get("ingredients_unconfirmed", []))

        warnings = []
        for c in self.conflicts:
            if c.get("drug_id") not in user_drug_ids:
                continue
            hit = self._first_kw_hit(ingredients, c.get("food_keywords", []))
            if hit is None:
                continue
            ing_str, fk = hit  # 每个冲突只算一次（取首个命中配料与关键词）
            recommendation = c.get("recommendation", "请咨询医生或药师")
            warnings.append(
                HealthWarning(
                    category="drug_conflict",
                    severity=c.get("severity", "medium"),
                    title="您吃的药可能与这种食物有冲突",
                    description=f"{c.get('drug_name', '')} 与 {fk} "
                    f"可能存在相互作用：{c.get('description', '')} "
                    f"建议：{recommendation}。"
                    f"请勿自行停药或改变饮食，请先咨询医生或药师。",
                    unconfirmed=ing_str in unconfirmed,
                )
            )
        return warnings

    def _check_allergens(self, result: Dict, profile: Dict) -> List[HealthWarning]:
        """检查配料中是否包含用户过敏原."""
        user_allergens = profile.get("allergens", [])
        if not user_allergens:
            return []

        ingredients = [str(i) for i in result.get("ingredients", [])]
        additive_names = [
            a.get("name", "")
            for a in result.get("additives", [])
            if isinstance(a, dict)
        ]
        # 候选按单条配料/添加剂名称逐一比对，而不是拼接成一个长字符串再做子串
        # 查找——拼接后跨条目边界的子串匹配（例如两条相邻配料被空格连接后
        # 恰好拼出过敏原关键词）会产生误判，逐条比对可避免该问题。
        candidates = ingredients + additive_names
        # 与 _check_drug_conflicts 一致，使用精确集合成员判断（而非在拼接
        # 文本中做子串查找）来确定某条候选是否来自未确认配料。
        unconfirmed = set(result.get("ingredients_unconfirmed", []))

        matched = []
        any_confirmed_match = False
        for allergen in user_allergens:
            name = allergen.get("name", "")
            keywords = [kw for kw in [name, *allergen.get("examples", [])] if kw]
            if not keywords:
                continue

            hit = False
            for cand in candidates:
                if self._first_kw_hit([cand], keywords) is not None:
                    hit = True
                    if cand not in unconfirmed:
                        any_confirmed_match = True
            if hit:
                matched.append(name or keywords[0])

        if not matched:
            return []

        # 只要存在任意一条“已确认”的过敏原匹配，整体就不应因另一条未确认匹配
        # 而被降级为 unconfirmed——对健康安全类提示，宁可多提示也不能漏提示。
        # 只有当全部命中都来自未确认配料时，才整体标记为 unconfirmed。
        return [
            HealthWarning(
                category="allergen",
                severity="high",
                title="过敏原提示",
                description=f"可能含有您过敏的配料：{'、'.join(sorted(set(matched)))}，建议确认后再食用。",
                unconfirmed=not any_confirmed_match,
            )
        ]

    def _check_disease_warnings(
        self, result: Dict, profile: Dict
    ) -> List[HealthWarning]:
        """基于添加剂风险库中的 warnings 字段，检查特定人群敏感性."""
        groups = set(profile.get("groups", []))
        if not groups:
            return []

        warnings = []
        seen: set = set()
        for additive in result.get("additives", []):
            if not isinstance(additive, dict):
                continue
            name = additive.get("name", "")
            if not name or name in seen:
                continue
            seen.add(name)

            match = self.additive_matcher.match(name)
            # 只对已评级且等级为 B/C 的添加剂检查人群敏感
            if match.status != MatchStatus.RATED or match.level not in ("B", "C"):
                continue

            risk = self.additive_matcher.override_repo.find(match.canonical_name)
            if risk and risk.warnings:
                hit_groups, _parsed = group_hits_warnings(risk.warnings, groups)
                if hit_groups:
                    severity = "high" if match.level == "C" else "medium"
                    groups_str = "、".join(hit_groups)
                    title = f"{groups_str}朋友注意"
                    warnings.append(
                        HealthWarning(
                            category="disease",
                            severity=severity,
                            title=title,
                            description=f"{match.canonical_name}（{risk.note or '食品添加剂'}）："
                            f"{groups_str}朋友建议少吃或先问医生。",
                        )
                    )
        return warnings

    def _check_ingredient_risks(
        self, result: Dict, profile: Dict
    ) -> List[HealthWarning]:
        """检查食品原料级风险（如氢化植物油、高糖、高钠）."""
        ingredients = result.get("ingredients", [])
        if not ingredients:
            return []

        user_groups = set(profile.get("groups", []))
        warnings = []
        for rule in INGREDIENT_RISK_RULES:
            # 如果规则有关联人群且用户已指定人群，但无交集，则跳过；
            # 用户未指定人群时仍提示（首期即使无人群也提示）
            rule_groups = set(rule.get("groups", []))
            if rule_groups and user_groups and not (rule_groups & user_groups):
                continue

            matched = self._match_ingredient_rule(ingredients, rule)
            if matched:
                warnings.append(
                    HealthWarning(
                        category="ingredient_risk",
                        severity=rule["severity"],
                        title=rule["title"],
                        description=rule["description"],
                    )
                )
        return warnings

    def _check_nutrition_risks(
        self, result: Dict, profile: Dict
    ) -> List[HealthWarning]:
        """基于营养成分表（nutrition_nrv）给特定人群强化提示（ADR-0001）.

        支持新结构 {"钠": {"nrv": 20}, "糖": {"g": 12}} 与旧平铺数字。
        提示口径统一为"每100克"。
        """
        nrv = result.get("nutrition_nrv")
        if not isinstance(nrv, dict) or not nrv:
            return []
        user_groups = set(profile.get("groups", []))
        warnings: List[HealthWarning] = []

        def _val(key):
            """返回指标数值（g/100g 或 NRV%），自动兼容新旧结构."""
            value, _kind = get_nutrition_value(nrv, key)
            return value

        def _group_sensitive(group: str, *keys: str) -> bool:
            """人群是否对该营养键敏感（共享 NUTRITION_SENSITIVITY 映射）."""
            return group in user_groups and any(
                k in sensitivity_keys_for_group(group) for k in keys
            )

        # 高糖：糖尿病人群 + 糖 > 12g/100g（国标高糖阈值，共享常量 + 共享映射）
        sugar = _val("糖")
        if (
            sugar is not None
            and sugar > SUGAR_HIGH_G
            and _group_sensitive("糖尿病", "糖")
        ):
            warnings.append(
                HealthWarning(
                    category="ingredient_risk",
                    severity="high",
                    title="营养成分糖分较高",
                    description=(
                        f"营养成分表显示每100克含糖 {sugar:.1f} 克，偏高。"
                        "糖尿病患者请注意控制摄入量，具体请咨询医生或营养师。"
                    ),
                )
            )
        # 高钠：高血压人群 + 钠 NRV% > 20（或换算等价，共享常量 + 共享映射）
        sodium = _val("钠")
        if (
            sodium is not None
            and sodium > SODIUM_HIGH_NRV
            and _group_sensitive("高血压", "钠")
        ):
            na_item = nrv.get("钠")
            is_nrv = isinstance(na_item, dict) and na_item.get("nrv") is not None
            label = (
                f"钠的 NRV 为 {sodium:.0f}%"
                if is_nrv
                else f"每100克含钠 {sodium:.1f} 克"
            )
            warnings.append(
                HealthWarning(
                    category="ingredient_risk",
                    severity="high",
                    title="营养成分钠含量较高",
                    description=(
                        f"营养成分表显示{label}，偏高。"
                        "高血压朋友建议限制摄入，具体请咨询医生或营养师。"
                    ),
                )
            )
        # 反式脂肪：>0.3g/100g 才提示（符合国标"0"声称不提示，共享常量）
        trans = _val("反式脂肪")
        if trans is not None and trans > TRANS_FAT_HIGH_G:
            severity = (
                "high" if _group_sensitive("脑梗/心血管", "反式脂肪") else "medium"
            )
            warnings.append(
                HealthWarning(
                    category="ingredient_risk",
                    severity=severity,
                    title="营养成分反式脂肪偏高",
                    description=(
                        f"营养成分表显示每100克含反式脂肪 {trans:.1f} 克，"
                        "长期摄入对心血管健康不利。脑梗/心血管人群应限制摄入。"
                    ),
                )
            )
        # 饱和脂肪：心血管人群 + >0 提示（共享常量 + 共享映射）
        sat = _val("饱和脂肪")
        if (
            sat is not None
            and sat > SATURATED_FAT_PRESENT
            and _group_sensitive("脑梗/心血管", "饱和脂肪")
        ):
            warnings.append(
                HealthWarning(
                    category="ingredient_risk",
                    severity="medium",
                    title="营养成分含饱和脂肪",
                    description=(
                        f"营养成分表显示每100克含饱和脂肪 {sat:.1f} 克。"
                        "饱和脂肪会升高坏胆固醇，脑梗/心血管朋友建议限制摄入。"
                    ),
                )
            )
        return warnings

    @staticmethod
    def _first_kw_hit(candidates: Sequence[Any], keywords: Sequence[str]):
        """返回首个命中 (候选文本, 关键词)；无命中返回 None.

        供药物冲突 / 过敏原 / 原料风险三处共享的“候选集命中关键词”核心判断。
        """
        for cand in candidates:
            s = str(cand)
            for kw in keywords or []:
                if kw in s:
                    return s, kw
        return None

    @staticmethod
    def _match_ingredient_rule(ingredients: Sequence[str], rule: Dict) -> bool:
        """判断配料列表是否命中某条原料风险规则."""
        limit = rule.get("position_limit")
        candidates = ingredients if limit is None else ingredients[:limit]
        return (
            HealthWarningEngine._first_kw_hit(candidates, rule.get("keywords", []))
            is not None
        )
