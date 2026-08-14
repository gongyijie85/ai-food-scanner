# Spec: 模型识别层评测工具 eval_model.py

## Objective
构建 L3 模型层评测工具，量化三个问题：
1. **格式精读衰减**：图片越难（小字/密集/反光），VLM 逐字识别准确率（CER）如何下降
2. **长尾召回**：罕见添加剂匹配不到，是否影响整体准确率统计
3. **分层评测基线**：head 精度 + tail 召回分开报，供提示词/模型改动做回归门

用户：AI 食品扫描工具开发者。成功 = 跑一次脚本，输出难度衰减曲线 + head/tail 分层指标，
能据此判断"改提示词是否让识别变好"。

## 决策汇总（来自 grill 设计树）
- Q1 评**模型识别层**（VLM 的 ocr_text + 结构化提取），不混入 GB2760 本地匹配
- Q2 手工建 **GT 文件**（每图一个 json）
- Q3 按**图片特征**标记难度（文字量/字号/反光/倾斜）
- Q4 落点 `research/eval_model.py` + `research/golden/` + `research/eval_report.md`
- Q5 难度**规则打分**（OpenCV 特征）+ 人工复核字段
- Q6 head/tail 按 **GB2760 库匹配状态**切：在库=head（测精度），库外=tail（测召回）
- Q7 指标：字符 CER、项级召回、head 精度、tail 召回、按难度分档的衰减曲线

## Tech Stack
- Python 3.10+（与项目一致）
- 依赖：Pillow（已有）、opencv-python（新增，用于难度特征检测）、现有 utils/api.py、utils/score.py
- 复用：`encode_image_to_base64`、`call_api_with_fallback`、`build_system_prompt`、`normalize_model_output`、`parse_result`

## Commands
```
评测全部：  .venv\Scripts\python.exe research/eval_model.py
评测子集：  .venv\Scripts\python.exe research/eval_model.py --limit 5
难度检测：  .venv\Scripts\python.exe research/eval_model.py --features-only
生成报告：  .venv\Scripts\python.exe research/eval_model.py --report
```

## Project Structure
```
research/
├── eval_model.py          # 主评测脚本（新）
├── golden/                # GT 标注文件（新）
│   ├── README.md          # GT 格式说明
│   └── <image>_gt.json    # 每图一个 GT
├── eval_report.md         # 评测报告输出（新，可被脚本覆写）
└── ocr_compare.py         # 现有，保留不动
```

## GT 文件格式（golden/<image>_gt.json）
```json
{
  "image": "test_images/taobao_001.jpg",
  "source": "乳茶饮料",
  "gt_ocr_text": "配料：水、白砂糖、红茶粉、柠檬酸、食用香精",
  "gt_ingredients": ["水", "白砂糖", "红茶粉", "柠檬酸", "食用香精"],
  "gt_additives": ["柠檬酸"],
  "difficulty_auto": 0,        // 规则打分，脚本填
  "difficulty_label": "easy",  // easy/medium/hard，人工复核
  "note": ""
}
```

## 难度分档算法（Q5）
用 OpenCV 对图片算特征分，映射到 easy/medium/hard：
- 文字量：OCR 文本长度（>60 字更密）
- 小字号：边缘密度 / 连通域平均尺寸
- 反光：高亮像素占比
- 倾斜：文本行角度标准差
分档规则：总分 <35 → easy，35-70 → medium，>70 → hard（阈值可调）
脚本算 `difficulty_auto`，人工在 `difficulty_label` 复核，两者冲突时以 label 为准。

## 指标口径（Q7）
统一按"模型识别层"评测，不混入 GB2760 本地匹配。指标对**单图**计算，报告聚合到难度档与全图。
项级匹配一律用宽松子串（`name in x or x in name`）。

- **CER（字符错误率）**：对 `ocr_text`，`CER = 编辑距离(gt, pred) / len(gt)`（Levenshtein，允许插入/删除/替换）。
  - 0 = 逐字全对，1 = 全错。
  - 边界：gt 空且 pred 空 → 0；gt 空且 pred 非空 → 1；gt 非空且 pred 空 → 1。
- **项级召回（item_recall）**：GT 全部添加剂被识别出的比例，
  `item_recall = |{a ∈ gt_additives : a 被识别}| / |gt_additives|`。
  - 边界：gt_additives 为空 → None（不参与聚合）。
- **head 精度（head_precision）**：识别结果的**真 precision**（Q6 推荐 A：在库=head 测精度）。
  `head_precision = TP / (TP + FP)`：
  - `pred_lib = {x ∈ pred_additives : x 在 GB2760 库}`；
  - `TP = |{x ∈ pred_lib : x 匹配某 gt_head 项}|`；`FP = |{x ∈ pred_lib : 不匹配任何 gt_head 项}|`。
  - 边界：gt_head 为空 或 pred_lib 为空 → None。
- **tail 召回（tail_recall）**：GT 库外项被识别出的比例，
  `tail_recall = |{a ∈ gt_tail : a 被识别}| / |gt_tail|`。
  - 边界：gt_tail 为空 → None。
- **衰减曲线**：按 `difficulty_label`（easy/medium/hard）分档，聚合平均 CER / head 精度 / tail 召回，输出三档对比，观察精读衰减拐点。

## head/tail 判定（Q6）
用现有 `get_additive_matcher()` / `normalize_additive` 判断 GT additive 是否在库：
- 在库 → head（可测精度）
- 库外 → tail（只测召回）
输出按 head/tail 分开统计，不混算。

## Testing Strategy
- 评测脚本为工具，不进 pytest（不消耗真实 API）
- 但**纯函数**（难度打分、CER 计算、head/tail 判定）抽成可测单元，放 `tests/test_eval.py`
- 这些纯函数测试在 CI 跑，不调 API

## Boundaries
- **Always**: 纯函数可单测；GT 文件有 README 说明格式；报告含难度和 head/tail 维度
- **Ask first**: opencv-python 依赖新增；难度阈值调整；GT 文件加入版本控制
- **Never**: 不在 CI 里跑真实 API 调用；评测脚本不修改项目业务代码；不把 GT 当医疗建议

## Success Criteria
- [ ] `eval_model.py --features-only` 能对 12 张测试图算出难度分档
- [ ] 对带 GT 的图跑评测，输出 CER、head 精度、tail 召回
- [ ] 报告 `eval_report.md` 含按难度分档的衰减曲线数据
- [ ] 纯函数（CER/难度/head-tail）有 pytest 覆盖
- [ ] 不修改现有业务代码（utils/*、pages/*）

## Open Questions
- 12 张图里有多少能建完整 GT（additives 可识别）？待首轮标注确认
- opencv-python 是否已装？若未装需 Ask first