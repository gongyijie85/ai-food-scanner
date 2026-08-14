# Tasks: 模型识别层评测工具 eval_model.py

- [ ] Task 1: 难度分档纯函数 `score_difficulty` / `difficulty_level`
  - Acceptance: 输入特征 dict 返回 0-100 分档；映射到 easy/medium/hard；阈值可调
  - Verify: `pytest tests/test_eval.py -k difficulty`
  - Files: `research/eval_model.py`, `tests/test_eval.py`

- [ ] Task 2: CER 计算纯函数 `compute_cer`
  - Acceptance: 逐字符比对 GT 与预测，返回 0-1 错误率；空 GT 边界安全
  - Verify: `pytest tests/test_eval.py -k cer`
  - Files: `research/eval_model.py`, `tests/test_eval.py`

- [ ] Task 3: head/tail 判定器 `classify_head_tail`
  - Acceptance: 用 matcher 判定 GT 添加剂在库与否；head 测精度、tail 测召回
  - Verify: `pytest tests/test_eval.py -k head_tail`
  - Files: `research/eval_model.py`, `tests/test_eval.py`

- [ ] Task 4: 主评测脚本 `eval_model.py` 入口
  - Acceptance: 读 GT、跑识别、算指标、输出摘要；支持 --limit/--features-only/--report
  - Verify: 对带 GT 图手动跑，输出合理
  - Files: `research/eval_model.py`, `research/golden/`

- [ ] Task 5: OpenCV 难度特征提取
  - Acceptance: 读图算文字量/小字号/反光/倾斜特征，喂给 score_difficulty
  - Verify: `eval_model.py --features-only` 对 12 图分档
  - Files: `research/eval_model.py`

- [ ] Task 6: 报告生成 `eval_report.md`
  - Acceptance: 含难度衰减曲线数据 + head/tail 分层指标
  - Verify: 跑 --report 生成文件
  - Files: `research/eval_report.md`

- [ ] Task 7: golden/README.md GT 格式说明
  - Acceptance: 说明每图 GT json 字段与标注约定
  - Verify: 文档可读
  - Files: `research/golden/README.md`

Checkpoints:
- [ ] Checkpoint 1（Task 1-3）: 纯函数 pytest 通过，不调 API
- [ ] Checkpoint 2（Task 4-5）: 主脚本可跑，--features-only 分档正确
- [ ] Checkpoint 3（Task 6-7）: 报告生成，不修改业务代码