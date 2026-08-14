# Golden（基真标注）目录

本目录存放模型识别层评测的 ground truth（GT）标注文件，格式：`<图片名>_gt.json`。

## GT 文件格式

```json
{
  "image": "test_images/taobao_001.jpg",
  "source": "乳茶饮料",
  "gt_ocr_text": "配料：水、白砂糖、红茶粉、柠檬酸、食用香精",
  "gt_ingredients": ["水", "白砂糖", "红茶粉", "柠檬酸", "食用香精"],
  "gt_additives": ["柠檬酸"],
  "difficulty_auto": 0,
  "difficulty_label": "easy",
  "note": ""
}
```

## 字段说明
- `image`：相对项目根目录的图片路径（应与文件名对应）
- `source`：商品来源（可选）
- `gt_ocr_text`：配料表区域的地基真原文（用于 CER 逐字比对）。**必须逐字准确**，含标点
- `gt_ingredients`：配料成分列表（GT）
- `gt_additives`：其中属于 GB 2760 食品添加剂的项（用于 head/tail 分层与召回）
- `difficulty_auto`：脚本自动算的难度分（0-100），运行 `--features-only` 时回填
- `difficulty_label`：人工复核难度档 easy/medium/hard，**与 auto 冲突时以本字段为准**
- `note`：备注（反光/倾斜/小字等）

## 标注约定
1. `gt_ocr_text` 必须逐字准确，这是 CER 的基准
2. `gt_additives` 只列 GB 2760 添加剂，基础配料（水/糖/盐等）不列入
3. 难度默认 easy，人工根据图片清晰度复核升档
4. 长尾（罕见添加剂）正常列入 gt_additives，脚本会按库匹配状态自动切 head/tail