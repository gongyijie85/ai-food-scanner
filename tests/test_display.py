"""展示层工具函数测试."""

from utils.display import (
    filter_history_entries,
    format_scan_time,
    history_band_for_score,
    history_needs_attention,
    is_attention_additive,
    short_product_name,
    split_additives_by_attention,
)


class TestShortProductName:
    def test_strip_english_brand_and_category(self):
        raw = "PEI TIEN北田99+能量蛋白棒无糖黑芝麻口味(膨化食品)"
        short = short_product_name(raw, max_len=22)
        assert "PEI" not in short.upper() or short.startswith("北")
        assert "膨化" not in short
        assert "北田" in short or "蛋白" in short

    def test_empty(self):
        assert short_product_name("") == "未知产品"


class TestFormatScanTime:
    def test_iso(self):
        assert format_scan_time("2026-07-27T01:27:46") == "2026年7月27日 01:27"

    def test_empty(self):
        assert "未知" in format_scan_time("")


class TestHistoryBandAndFilter:
    def test_band_copy_legacy_score(self):
        assert history_band_for_score(90)[1] == "暂无高关注"
        assert history_band_for_score(70)[1] == "有关注项"
        assert history_band_for_score(40)[1] == "需重点看"
        assert history_needs_attention(79) is True
        assert history_needs_attention(80) is False

    def test_filter_prefers_needs_attention_flag(self):
        hist = [
            {"product_name": "A饼干", "score": 10, "needs_attention": False},
            {"product_name": "B薯片", "score": 95, "needs_attention": True},
            {"product_name": "C糖", "score": 72, "needs_attention": True},
        ]
        att = filter_history_entries(hist, band="要注意")
        assert [x[1]["product_name"] for x in att] == ["B薯片", "C糖"]
        safe = filter_history_entries(hist, band="较省心")
        assert [x[1]["product_name"] for x in safe] == ["A饼干"]
        q = filter_history_entries(hist, search="薯", band="全部")
        assert len(q) == 1 and q[0][1]["product_name"] == "B薯片"


class TestSplitAdditives:
    def test_a_is_friendly_b_is_attention(self):
        assert is_attention_additive({"name": "x", "level": "A"}) is False
        assert is_attention_additive({"name": "y", "level": "B"}) is True
        att, fri = split_additives_by_attention(
            [
                {"name": "山梨酸钾", "level": "A"},
                {"name": "阿斯巴甜", "level": "B"},
                {"name": "胭脂红", "level": "C"},
            ]
        )
        names_att = [a["name"] for a in att]
        names_fri = [a["name"] for a in fri]
        assert names_fri == ["山梨酸钾"]
        assert names_att[0] == "胭脂红"
        assert "阿斯巴甜" in names_att
