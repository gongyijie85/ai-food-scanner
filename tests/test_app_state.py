"""会话状态（Session State）访问器测试：用 dict 假容器注入，不依赖 Streamlit."""

import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from utils.app_state import (
    get_detail_fallback_record,
    get_device_type,
    get_health_groups,
    get_health_profile,
    get_history_session_id,
    get_last_result,
    get_onboarding_groups,
    get_onboarding_step,
    get_page,
    get_prev_page,
    get_scan_fail_kind,
    get_selected_history_index,
    get_selected_model,
    is_demo_history_seeded,
    is_demo_mode,
    is_legal_agreed,
    is_onboarded,
    is_url_deep_link_applied,
    pop_hp_clear_trigger,
    set_demo_history_seeded,
    set_demo_mode,
    set_detail_fallback_record,
    set_device_type,
    set_hp_clear_trigger,
    set_last_result,
    set_legal_agreed,
    set_onboarded,
    set_onboarding_groups,
    set_onboarding_step,
    clear_scan_fail_kind,
    has_onboarding_groups,
    init_selected_model,
    set_page,
    set_prev_page,
    set_scan_fail_kind,
    set_selected_history_index,
    set_selected_model,
    set_url_deep_link_applied,
)


class TestDefaults:
    """空会话容器的缺省值."""

    def test_page_defaults_home(self):
        assert get_page({}) == "home"
        assert get_prev_page({}) == "home"

    def test_gates_default_false(self):
        assert is_legal_agreed({}) is False
        assert is_onboarded({}) is False

    def test_onboarding_defaults(self):
        assert get_onboarding_step({}) == 1
        assert get_onboarding_groups({}) == ["脑梗/心血管", "高血压"]

    def test_model_and_device_defaults(self):
        assert get_selected_model({}) == "mimo"
        assert get_device_type({}) is None

    def test_scan_defaults(self):
        assert get_scan_fail_kind({}) is None
        assert get_last_result({}) is None
        assert get_selected_history_index({}) == -1
        assert get_detail_fallback_record({}) == {}

    def test_demo_defaults(self):
        assert is_demo_mode({}) is False
        assert is_demo_history_seeded({}) is False
        assert is_url_deep_link_applied({}) is False


class TestRoundTrip:
    """写后读一致."""

    def test_page_roundtrip(self):
        s = {}
        set_page("scan", s)
        assert get_page(s) == "scan"

    def test_prev_page_roundtrip(self):
        s = {}
        set_prev_page("profile", s)
        assert get_prev_page(s) == "profile"

    def test_gates_roundtrip(self):
        s = {}
        set_legal_agreed(True, s)
        set_onboarded(True, s)
        assert is_legal_agreed(s) is True
        assert is_onboarded(s) is True

    def test_onboarding_roundtrip(self):
        s = {}
        set_onboarding_step(3, s)
        set_onboarding_groups(["糖尿病"], s)
        assert get_onboarding_step(s) == 3
        assert get_onboarding_groups(s) == ["糖尿病"]

    def test_model_roundtrip(self):
        s = {}
        set_selected_model("agnes", s)
        assert get_selected_model(s) == "agnes"

    def test_device_roundtrip(self):
        s = {}
        set_device_type("desktop", s)
        assert get_device_type(s) == "desktop"

    def test_scan_fail_kind_clear(self):
        s = {}
        set_scan_fail_kind("auth", s)
        assert get_scan_fail_kind(s) == "auth"
        set_scan_fail_kind(None, s)
        assert get_scan_fail_kind(s) is None

    def test_last_result_roundtrip(self):
        s = {}
        set_last_result({"product_name": "测试"}, s)
        assert get_last_result(s) == {"product_name": "测试"}

    def test_history_nav_roundtrip(self):
        s = {}
        set_selected_history_index(2, s)
        set_detail_fallback_record({"product_name": "x"}, s)
        assert get_selected_history_index(s) == 2
        assert get_detail_fallback_record(s) == {"product_name": "x"}

    def test_demo_roundtrip(self):
        s = {}
        set_demo_mode(True, s)
        set_demo_history_seeded(True, s)
        set_url_deep_link_applied(s)
        assert is_demo_mode(s) is True
        assert is_demo_history_seeded(s) is True
        assert is_url_deep_link_applied(s) is True

    def test_hp_clear_trigger_is_one_shot(self):
        s = {}
        assert pop_hp_clear_trigger(s) is False
        set_hp_clear_trigger(s)
        assert pop_hp_clear_trigger(s) is True
        assert pop_hp_clear_trigger(s) is False


class TestHealthProfile:
    """单档案：user_profile 已并入 health_profile."""

    def test_default_profile_created_lazily(self):
        s = {}
        assert get_health_profile(s) == {}
        assert get_health_groups(s) == []

    def test_profile_roundtrip(self):
        s = {}
        get_health_profile(s).update(
            {
                "diseases": ["糖尿病"],
                "drugs": [{"id": "d1"}],
                "allergens": [],
            }
        )
        assert get_health_groups(s) == ["糖尿病"]

    def test_diseases_are_groups(self):
        s = {"health_profile": {"diseases": ["高血压", "脑梗/心血管"]}}
        assert get_health_groups(s) == ["高血压", "脑梗/心血管"]


class TestHistorySessionId:
    def test_stable_within_session(self):
        s = {}
        a = get_history_session_id(s)
        b = get_history_session_id(s)
        assert a == b
        assert len(a) == 12

    def test_distinct_across_sessions(self):
        assert get_history_session_id({}) != get_history_session_id({})


class TestScanFailKindClear:
    """clear_scan_fail_kind：扫描失败分类清除（评审回归：曾缺失导致 ImportError）."""

    def test_clear_removes_key(self):
        s = {}
        set_scan_fail_kind("auth", s)
        assert get_scan_fail_kind(s) == "auth"
        clear_scan_fail_kind(s)
        assert get_scan_fail_kind(s) is None

    def test_clear_on_missing_key_is_safe(self):
        s = {}
        clear_scan_fail_kind(s)  # 不应抛异常
        assert get_scan_fail_kind(s) is None

    def test_set_none_equivalent_to_clear(self):
        s = {}
        set_scan_fail_kind("busy", s)
        set_scan_fail_kind(None, s)
        assert get_scan_fail_kind(s) is None


class TestInitSelectedModel:
    """init_selected_model：仅缺失时初始化，保留用户已选值."""

    def test_missing_sets_default(self):
        s = {}
        init_selected_model("mimo", s)
        assert get_selected_model(s) == "mimo"

    def test_existing_value_preserved(self):
        s = {}
        set_selected_model("agnes", s)
        init_selected_model("mimo", s)
        assert get_selected_model(s) == "agnes"


class TestHasOnboardingGroups:
    """has_onboarding_groups：区分「缺失」与「用户清空」."""

    def test_missing_false(self):
        assert has_onboarding_groups({}) is False

    def test_set_true(self):
        s = {}
        set_onboarding_groups(["糖尿病"], s)
        assert has_onboarding_groups(s) is True

    def test_cleared_to_empty_still_set(self):
        """用户清空人群后键仍存在：不应被误判为缺失而重填默认值."""
        s = {}
        set_onboarding_groups([], s)
        assert has_onboarding_groups(s) is True
        assert get_onboarding_groups(s) == []
