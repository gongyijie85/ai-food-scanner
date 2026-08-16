"""结果分析 seam 级测试：analyze_result + rescore_result.

analyze_result 是纯函数（依赖经 monkeypatch 注入），可直接 dict 测试；
rescore_result 验证校正路径的 score 不变量。
"""

import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from utils.api import rescore_result


class _FakeWarning:
    def __init__(self, title, severity="high", message=""):
        self.title = title
        self.severity = severity
        self.message = message


class _FakeEngine:
    def __init__(self):
        self.analyzed = None

    def analyze(self, result, profile):
        self.analyzed = (result, profile)
        return [_FakeWarning("测试警告", "high")]


class TestAnalyzeResult:
    """analyze_result：假引擎注入，验证接线与空档案行为."""

    def test_with_profile_runs_engine(self, monkeypatch):
        from utils.result_analysis import analyze_result

        fake = _FakeEngine()
        monkeypatch.setattr("utils.result_analysis._build_engine", lambda: fake)
        result = {"type": "food", "product_name": "测试饼干"}
        warnings, pres = analyze_result(result, {"diseases": ["糖尿病"]})
        assert len(warnings) == 1
        assert warnings[0].title == "测试警告"
        # 引擎收到过滤后的档案形状
        result_seen, profile_seen = fake.analyzed
        assert result_seen == result
        assert profile_seen["groups"] == ["糖尿病"]
        # 呈现契约存在
        assert pres.product_display_name == "测试饼干"

    def test_empty_profile_skips_engine(self, monkeypatch):
        from utils.result_analysis import analyze_result

        called = {"n": 0}

        def _fake_engine():
            called["n"] += 1
            return _FakeEngine()

        monkeypatch.setattr("utils.result_analysis._build_engine", _fake_engine)
        warnings, pres = analyze_result({"type": "food"}, {})
        assert warnings == []
        assert called["n"] == 0
        assert pres is not None

    def test_none_result_does_not_crash(self, monkeypatch):
        from utils.result_analysis import analyze_result

        monkeypatch.setattr(
            "utils.result_analysis._build_engine", lambda: _FakeEngine()
        )
        # 空档案：引擎不跑（不崩溃）；有档案：引擎跑（也不崩溃）
        warnings, pres = analyze_result(None, {})
        assert warnings == []
        assert pres is not None
        warnings2, pres2 = analyze_result(None, {"diseases": ["高血压"]})
        assert pres2 is not None


class TestRescoreResult:
    """rescore_result：校正路径的 score 不变量."""

    def test_supplement_untouched(self):
        result = {"type": "supplement", "product_name": "鱼油", "score": 0}
        out = rescore_result(result)
        assert out is result
        assert out["score"] == 0

    def test_none_returns_none(self):
        assert rescore_result(None) is None

    def test_food_rescore_updates_score(self, monkeypatch):
        """排除 C 级添加剂后重打分应高于原分（或至少不再陈旧）."""

        def _fake_enrich(additives):
            return additives

        def _fake_score(additives, groups):
            return 100 if not additives else 42

        monkeypatch.setattr("utils.api.enrich_additive_levels", _fake_enrich)
        monkeypatch.setattr("utils.api.compute_score_from_additives", _fake_score)

        result = {
            "type": "food",
            "product_name": "薯片",
            "additives": [{"name": "日落黄", "level": "C"}],
            "advice": "旧建议",
        }
        out = rescore_result(result)
        assert out["score"] == 42

        # 校正后：additives 清空 → 重打分应为 100（分数不再陈旧）
        out2 = rescore_result({"type": "food", "product_name": "薯片", "additives": []})
        assert out2["score"] == 100

    def test_advice_fallback_replaces_bad_words(self, monkeypatch):
        def _fake_enrich(additives):
            return additives

        def _fake_score(additives, groups):
            return 80

        monkeypatch.setattr("utils.api.enrich_additive_levels", _fake_enrich)
        monkeypatch.setattr("utils.api.compute_score_from_additives", _fake_score)

        result = {
            "type": "food",
            "product_name": "x",
            "additives": [],
            "advice": "可以治疗高血压",
        }
        out = rescore_result(result)
        assert "治疗" not in out["advice"]
        assert out["advice"]  # 兜底模板非空
