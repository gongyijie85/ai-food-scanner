# Implementation Plan: 模型识别层评测工具 eval_model.py

## Overview
构建 L3 模型层评测工具，量化格式精读衰减（难度→CER）、长尾召回（head/tail 分层）、
分层评测基线。纯函数（CER/难度/head-tail 判定）可单测，真实 API 调用不进 CI。

## Architecture Decisions
- 纯函数与 API 调用分离：`eval_model.py` 内含可测纯函数，单测放 `tests/test_eval.py`
- 依赖注入：评测脚本通过函数参数传入配好的 matcher，避免耦合 Streamlit 缓存
- 难度打分用 OpenCV（需新增依赖，Ask first 已确认未装）
- 复用现有 `utils/api.py` 的识别函数，不修改业务代码

## Task List

### Phase 1: 纯函数基础（可单测，不调 API）
- [ ] Task 1: 难度特征打分函数 `score_difficulty(features)` + 分档映射
- [ ] Task 2: CER 计算函数 `compute_cer(gt_text, pred_text)`
- [ ] Task 3: head/tail 判定器 `classify_head_tail(gt_additives, matcher)`

### Checkpoint 1: 纯函数
- [ ] tests/test_eval.py 通过（不调 API）
- [ ] 难度分档、CER、head/tail 边界正确

### Phase 2: 评测主脚本
- [ ] Task 4: `eval_model.py` 主入口（读 GT、跑识别、算指标、输出）
- [ ] Task 5: 难度特征提取（OpenCV 读图算特征）

### Checkpoint 2: 主脚本
- [ ] `--features-only` 对 12 图算难度分档
- [ ] 对带 GT 图评测输出 CER/精度/召回

### Phase 3: 报告与文档
- [ ] Task 6: 报告生成 `eval_report.md`（难度衰减曲线 + head/tail 分层）
- [ ] Task 7: golden/README.md 说明 GT 格式

### Checkpoint 3: 完成
- [ ] 全部 success criteria 达成
- [ ] 不修改业务代码

## Risks and Mitigations
| Risk | Impact | Mitigation |
|------|--------|------------|
| opencv 未装 | Med | Ask first 确认，装到 .venv |
| 12 图建 GT 工作量 | Med | 先建 3-4 张完整 GT 验证，其余后续补 |
| Streamlit 缓存干扰纯脚本 | Low | 评测脚本用注入方式拿 matcher，不用 st.cache |
| 难度阈值不准 | Low | 阈值可调，label 人工复核兜底 |

## Open Questions
- 12 张图可用性待首轮标注确认（已列入 spec Open Questions）