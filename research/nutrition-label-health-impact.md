# 食品营养成分表各指标对健康的影响研究

> 用途：校准 ai-food-scanner 营养评分规则，并为界面健康提示文案提供权威依据。
> 版本：v1.0.0 · 撰写日期：2026-08-14
> 说明：本报告汇总权威一手来源（中国国家标准、中国官方膳食与疾病指南、WHO 指南），并对现有"钠/糖/脂肪/反式脂肪 NRV%"评分规则给出校准建议。**本报告仅作研究，不包含任何项目代码。**

---

## 目录

1. [NRV% 的含义与"低/高"分档标准](#1-nrv-的含义与低高分档标准)
2. [各类营养成分对健康的影响](#2-各类营养成分对健康的影响)
3. [现行评分规则校准建议](#3-现行评分规则校准建议)
4. [参考来源汇总](#4-参考来源汇总)

---

## 1. NRV% 的含义与"低/高"分档标准

### 1.1 营养素参考值（NRV）与 NRV% 的含义

- **营养素参考值（NRV, Nutrition Reference Values）**：专用于食品营养标签、用于比较食品营养成分含量高低的参考值。营养成分含量与 NRV 比较，能让消费者理解营养成分含量的高低。
  来源：《预包装食品营养标签通则》（GB 28050-2011）第 2.6 条 [GB 28050-2011 全文（国家卫健委 PDF）](https://www.nhc.gov.cn/sps/c100088/201111/714fdca49f15450580fc03a2ee3163f9/files/1732844863395_24655.pdf)；[《通则》问答（修订版）](http://www.nhc.gov.cn/zwgk/zcjd/201402/6f68ec6692594cf28d190cb47b770c11.shtml)

- **NRV%（营养素参考值百分比）**：食品每 100g（或每 100mL、或每份）中某营养成分含量占其 NRV 的百分比。它表示"吃下这份食品，补充了全天该营养素参考摄入量的百分之几"。能量与核心营养素（蛋白质、脂肪、碳水化合物、钠）为强制标示项。
  来源：GB 28050-2011 第 2.4、2.5、4.1 条 [GB 28050-2011 全文](https://www.nhc.gov.cn/sps/c100088/201111/714fdca49f15450580fc03a2ee3163f9/files/1732844863395_24655.pdf)

### 1.2 关键营养素对应的 NRV 值（GB 28050-2011 附录 A）

| 营养成分 | NRV | 说明 |
|---|---|---|
| 能量 | 8400 kJ（约 2000 kcal） | 相当于成人一日参考能量摄入 |
| 蛋白质 | 60 g | |
| 脂肪 | ≤60 g | |
| 饱和脂肪酸 | ≤20 g | |
| 碳水化合物 | 300 g | |
| 钠 | 2000 mg | 正好对应 WHO/中国"每日钠<2000mg（盐<5g）"的推荐上限 |
| 糖 | **无 NRV** | 2011 版未给糖制定 NRV，故现行标签上"糖"通常不标 NRV% |
| 反式脂肪 | **无 NRV** | 2011 版未给反式脂肪制定 NRV |

来源：GB 28050-2011 附录 A [GB 28050-2011 全文](https://www.nhc.gov.cn/sps/c100088/201111/714fdca49f15450580fc03a2ee3163f9/files/1732844863395_24655.pdf)；[附录 A 数值（海关 PDF）](http://www.customs.gov.cn/spj/fileDir/resource/cms/article/4576901/4648307/2022102815214079268.pdf)

> ⚠️ 重要提示：**糖和反式脂肪在 GB 28050-2011 中没有 NRV**，因此正规标签上这两项通常不标 NRV%。若 AI 识别出的"糖 NRV%"来自某些企业自算或第三方数据，需在评分时注意其口径并非国标参考值。

### 1.3 多少算"低"、多少算"高"？

GB 28050 标准本身**没有给 NRV% 划定"低/高"的绝对分界线**，但行业与科普通行判读约定为：

- **≤5%：属"低"（低盐/低糖/低脂）**，即该营养成分占全天参考摄入比例很小；
- **≥20%：属"高"（高盐/高糖/高脂）**，即一份食品已提供全天参考摄入的五分之一以上，应警惕。

这个"5% 低 / 20% 高"的约俗与国家标准中含量声称的边界一致（如"蛋白质来源"要求每 100g 含量≥10% NRV、"高/富含蛋白质"要求≥20% NRV），也与国际上 FDA 等"20% DV 以上为高"的做法一致。
来源：[广东疾控·三看营养成分表科普](https://news.qq.com/rain/a/20251031A04YNS00)；[北大医院太原医院·营养标签解读](https://www.sxsyyxh.net/m/i/684/7303.html)；GB 28050-2011 附录 C 含量声称要求 [GB 28050-2011 全文](https://www.nhc.gov.cn/sps/c100088/201111/714fdca49f15450580fc03a2ee3163f9/files/1732844863395_24655.pdf)

### 1.4 "低钠/低糖/低脂/无糖/零反式脂肪"等营养声称的判定标准

营养声称不是随便写的，必须满足 GB 28050 附录 C 的数值标准（含量声称）：

| 声称用语 | 含量要求（每 100g 固体 / 每 100mL 液体） | 限制条件 |
|---|---|---|
| **无或不含钠** | ≤5 mg | |
| **极低钠** | ≤40 mg | |
| **低钠（低盐）** | ≤120 mg | |
| **无或不含糖** | ≤0.5 g | |
| **低糖** | ≤5 g | |
| **无或不含脂肪** | ≤0.5 g | |
| **低脂肪** | ≤3 g / ≤1.5 g | |
| **无或不含反式脂肪酸** | ≤0.3 g | |
| **无或不含饱和脂肪** | ≤0.1 g | |
| **低饱和脂肪** | ≤1.5 g / ≤0.75 g | 饱和脂肪供能比≤10% |
| **无或不含胆固醇** | ≤5 mg / | 须同时符合低饱和脂肪要求 |
| **低胆固醇** | ≤20 mg / ≤10 mg | |

来源：GB 28050-2011 附录 C 表 C.1 [GB 28050-2011 全文](https://www.nhc.gov.cn/sps/c100088/201111/714fdca49f15450580fc03a2ee3163f9/files/1732844863395_24655.pdf)；[含量声称要求表（Customs PDF）](http://jckspj.customs.gov.cn/spj/xxfw39/cpjgzyxx/gjg/gjgxgbz/4646858/2022102809554057041.pdf)

> ⚠️ 关键认知：**"0 脂肪""0 反式脂肪""无糖"不等于含量为 0**，而是低于各自的"0 界限值"（脂肪≤0.5g、反式脂肪≤0.3g、糖≤0.5g）。因此 AI 提示语中不要写"完全不含"，而应写"含量极低/符合国标 0 声称"。来源：[央视·"0反式脂肪酸"解读](http://big5.cctv.com/gate/big5/news.cctv.com/2026/04/19/ARTIRrHoqIsHPRfU3q29vjio260419.shtml)

---

## 2. 各类营养成分对健康的影响

### 2.1 钠（核心敏感项：高血压、心脑血管）

**NRV% 含义**：钠 NRV=2000mg。一份食品钠 NRV% 为 X%，即占成人每日推荐上限的 X%。例如 100g 食品含钠 400mg，则 NRV%≈20%，已达全天推荐上限的 1/5。

**每日推荐上限**：
- WHO（强建议）：成人每日钠摄入 **<2000 mg（相当于食盐<5g/日）**。来源：[WHO·Sodium reduction 事实页](https://www.who.int/news-room/fact-sheets/detail/sodium-reduction)
- 中国居民膳食指南（2022）：成人每日食盐 **不超过 5g**。来源：[中国居民膳食指南2022·准则五](http://dg.cnsoc.org/article/04/ApX3_ozGTmSoqQaFFh5z_Q.html)
- 中国高血压防治指南（2024 修订版）：所有高血压患者限制钠盐摄入，建议钠 **<2g/d（氯化钠 5g/d）**（Ⅰ,A）。来源：[中国高血压防治指南2024修订版要点](https://www.cnma.org.cn/nd.jsp?fromColId=104&id=2561)
- 国家卫健委《高血压营养和运动指导原则（2024年版）》：每人每日食盐逐步降至 **5g 以下**。来源：[高血压营养和运动指导原则2024（PDF）](http://www.nhc.gov.cn/ylyjs/pqt/202406/0adffa948a2844f0befa8439178c1d9f/files/35d02ddbd7194c7dba3d2830a9c6843e.pdf)

**与高血压/心脑血管的关系**：
- 钠摄入过多是**高血压最重要且可干预的危险因素**；高钠饮食升血压，进而增加脑卒中、冠心病、胃癌、肥胖、骨质疏松、肾病等风险。来源：[WHO·Sodium reduction](https://www.who.int/news-room/fact-sheets/detail/sodium-reduction)
- 全球每年约 **170 万例死亡**与钠摄入过多相关。来源：[WHO·Sodium reduction](https://www.who.int/news-room/fact-sheets/detail/sodium-reduction)
- 我国居民人均每日食盐约 **10.5g**，远超推荐量；高血压患者超 3.3 亿。来源：[国家卫健委2025高血压日通知](http://www.nhc.gov.cn/ylyjs/gzdt/202509/2db90f506b274a95a25ac4ec701c3416.shtml)
- 机制：过量钠→血容量增加→心脏泵血负担与血管压力升高→血管硬化→高血压；同时损伤血管内皮，加速动脉粥样硬化。来源：[烟台卫健委·减盐防控高血压](https://www.yantai.gov.cn:8443/col/col80428/art/2026/art_24fd8dbe77fe4328bd7a86bd2f6ecf78.html)

**高钠判定参考**：每 100g 钠含量 **>300mg 即属高盐食品**（多数科普口径）；对应 NRV% 约 >15%。来源：[国家卫健委2025高血压日通知](http://www.nhc.gov.cn/ylyjs/gzdt/202509/2db90f506b274a95a25ac4ec701c3416.shtml)

---

### 2.2 糖（含游离糖/添加糖）（核心敏感项：糖尿病、肥胖、龋齿）

**NRV% 含义（注意）**：糖在 GB 28050-2011 中**无正式 NRV**，故 NRV% 并不标准。更常用的是**绝对含量（g/100g）**。若工具得到"糖 NRV%"，需按"糖 g/100g"或"每日游离糖上限"换算校验。

**每日推荐上限**：
- WHO（强建议）：游离糖 **<10% 总能量**（约合 2000kcal 下 **50g/日**）；条件性建议进一步 **<5%（约 25g/日）** 有更多健康益处。来源：[WHO·健康饮食事实页](https://www.who.int/zh/news-room/fact-sheets/detail/healthy-diet)；[WHO·糖摄入指南新闻稿](https://www.who.int/zh/news/item/04-03-2015-who-calls-on-countries-to-reduce-sugars-intake-among-adults-and-children)
- 中国居民膳食指南（2022）：添加糖每日 **不超过 50g，最好控制在 25g 以下**；不喝或少喝含糖饮料。来源：[中国居民膳食指南2022·准则五](http://dg.cnsoc.org/article/04/ApX3_ozGTmSoqQaFFh5z_Q.html)
- 中国 2 型糖尿病防治指南：添加糖推荐每天不超过 50g，最好 25g 以下。来源：[中国2型糖尿病防治指南（转引）](https://www.nutriease.com/cms/article/id/3957)

**与糖尿病/肥胖/龋齿的关系**：
- "游离糖"指生产商/厨师/消费者添加的单糖、双糖，以及蜂蜜、糖浆、果汁和浓缩果汁中天然存在的糖；**不包括蔬菜水果、奶类中天然存在的糖**。来源：[WHO·糖摄入指南](https://www.who.int/zh/news/item/04-03-2015-who-calls-on-countries-to-reduce-sugars-intake-among-adults-and-children)
- 高游离糖摄入与**超重/肥胖、龋齿（蛀牙）**风险增加明确相关（WHO 强建议依据）；超过 10% 能量时龋齿发生率显著升高。来源：[WHO·糖摄入指南](https://www.who.int/zh/news/item/04-03-2015-who-calls-on-countries-to-reduce-sugars-intake-among-adults-and-children)；FDI《减少糖消费》政策声明 [FDI Policy Statement](https://pmc.ncbi.nlm.nih.gov/articles/PMC11806338/pdf/main.pdf)
- 中国居民膳食指南关键事实：添加糖摄入 **<10%能量（约50g）龋齿发病率下降**；**<5%能量（约25g）显著下降**；过多含糖饮料增加儿童青少年龋齿和肥胖风险。来源：[中国居民膳食指南2022](http://dg.cnsoc.org/article/04/ApX3_ozGTmSoqQaFFh5z_Q.html)
- 长期高糖可通过胰岛素抵抗、肥胖等途径增加**2 型糖尿病**和心血管代谢风险（糖本身不直接导致糖尿病，但肥胖是糖尿病最重要的危险因素之一；对糖尿病患者，控糖是医学营养治疗核心）。来源：[FDI 政策声明](https://pmc.ncbi.nlm.nih.gov/articles/PMC11806338/pdf/main.pdf)

---

### 2.3 脂肪（总脂肪、饱和脂肪与胆固醇）（核心敏感项：心血管）

**NRV% 含义**：脂肪 NRV=≤60g。100g 食品脂肪 NRV% 为 X%，即占成人每日参考脂肪摄入的 X%。

**每日推荐上限**：
- WHO：总脂肪限制在每日总能量 **30% 或更少**（有助防止不健康体重增加）；饱和脂肪减至 **≤10% 总能量（强建议）**，进一步 **<10%（条件建议）**。来源：[WHO·健康饮食](https://www.who.int/zh/news-room/fact-sheets/detail/healthy-diet)；[WHO·饱和脂肪与反式脂肪指南（2023）](https://www.ncbi.nlm.nih.gov/books/NBK594769/)
- 中国居民膳食指南（2022）：成人每日烹调油 **25~30g**；**饱和脂肪酸摄入量控制在总能量 10% 以下**。来源：[中国居民膳食指南2022·准则五](http://dg.cnsoc.org/article/04/ApX3_ozGTmSoqQaFFh5z_Q.html)

**与胆固醇/心血管的关系**：
- 饱和脂肪过量→升高血液**低密度脂蛋白胆固醇（LDL-C，"坏胆固醇"）**→动脉粥样硬化→心血管病风险↑。来源：[WHO·饱和脂肪与反式脂肪指南（2023）](https://www.ncbi.nlm.nih.gov/books/NBK594769/)
- 降低饱和脂肪摄入可降低全因死亡与心血管病风险；用多不饱和脂肪酸替代饱和脂肪降 LDL-C 效果最好。来源：[WHO·饱和脂肪与反式脂肪指南（2023）](https://www.ncbi.nlm.nih.gov/books/NBK594769/)
- 膳食胆固醇主要来源为动物性食物；高血压营养指导原则明确"减少饱和脂肪酸和胆固醇摄入，提高不饱和脂肪酸比例"。来源：[国家卫健委·高血压营养和运动指导原则2024](http://www.nhc.gov.cn/ylyjs/pqt/202406/0adffa948a2844f0befa8439178c1d9f/files/35d02ddbd7194c7dba3d2830a9c6843e.pdf)
- ⚠️ 注意：**总脂肪不等于"坏脂肪"**。坚果、橄榄油等富含不饱和脂肪酸，对心血管有益。仅看"总脂肪"会误伤健康食品（这也是 Yuka 评分体系被科学界批评的点）。更应关注**饱和脂肪、反式脂肪**。来源：[WHO·健康饮食](https://www.who.int/zh/news-room/fact-sheets/detail/healthy-diet)；[本项目研究报告·Yuka 争议](https://www.foodnavigator.com/Article/2026/02/09/yuka-drives-reformulation-but-shuts-out-food-makers/)

---

### 2.4 反式脂肪（应尽量为 0）（核心敏感项：心血管、脑梗）

**NRV% 含义**：反式脂肪在 GB 28050-2011 中**无 NRV**，故用绝对含量（g/100g）更合适。"0 反式脂肪"声称的界限值为 **≤0.3g/100g**。

**每日推荐上限（应尽量为 0）**：
- WHO：反式脂肪摄入应限制在总能量的 **1% 以下**（2000kcal 饮食约 **2.2g/日**）；并对摄入>1% 的人群给出"降低摄入"的强建议。来源：[WHO·反式脂肪事实页](https://www.who.int/zh/news-room/fact-sheets/detail/trans-fat)；[WHO·2023 指南](https://www.ncbi.nlm.nih.gov/books/NBK594769/)
- 中国居民膳食指南（2022）：反式脂肪每日摄入 **不超过 2g**。来源：[中国居民膳食指南2022·准则五](http://dg.cnsoc.org/article/04/ApX3_ozGTmSoqQaFFh5z_Q.html)

**与心血管疾病的关系**：
- 反式脂肪**没有任何已知的健康益处**，且会**升高 LDL-C、降低 HDL-C（"好胆固醇"）**，导致动脉粥样硬化，增加心脏病发作与死亡风险。来源：[WHO·反式脂肪事实页](https://www.who.int/zh/news-room/fact-sheets/detail/trans-fat)
- 摄入大量反式脂肪使**全因死亡风险 +34%、冠心病死亡 +28%、冠心病 +21%**；全球每年约 **27.8 万例死亡**与工业反式脂肪相关。来源：[WHO·反式脂肪事实页](https://www.who.int/zh/news-room/fact-sheets/detail/trans-fat)
- 注意两点：① 反式脂肪分**工业来源**（部分氢化油，烘焙/油炸食品）与**天然来源**（反刍动物肉、奶）。工业化合来源应"消除"，天然来源少量摄入风险很低。来源：[央视·反式脂肪酸解读](http://big5.cctv.com/gate/big5/news.cctv.com/2025/09/14/ARTIvJY0oQlCsKXuXzkQX9yU250914.shtml)；[央视·0反式脂肪酸解读](http://big5.cctv.com/gate/big5/news.cctv.com/2026/04/19/ARTIRrHoqIsHPRfU3q29vjio260419.shtml)
- ② 我国居民反式脂肪摄入量总体较低、风险可控，不必过度恐慌；反而更应警惕总脂肪与饱和脂肪。来源：[央视·0反式脂肪酸解读](http://big5.cctv.com/gate/big5/news.cctv.com/2026/04/19/ARTIRrHoqIsHPRfU3q29vjio260419.shtml)
- 我国规定：配料含氢化/部分氢化油脂时**必须标示反式脂肪含量**；含量 **≤0.3g/100g 可标"0"**。来源：GB 28050-2011 第 4.4 条 [GB 28050-2011](https://www.nhc.gov.cn/sps/c100088/201111/714fdca49f15450580fc03a2ee3163f9/files/1732844863395_24655.pdf)

---

### 2.5 能量 / 蛋白质 / 碳水化合物（背景）

- **能量**：NRV=8400kJ（约 2000kcal）。能量本身不"有害"，但能量过剩→超重/肥胖→慢病风险。能量 NRV% 高通常提示高热量密度食品。来源：[GB 28050-2011 附录 A](http://www.customs.gov.cn/spj/fileDir/resource/cms/article/4576901/4648307/2022102815214079268.pdf)
- **蛋白质**：NRV=60g。成人每日应保证适量优质蛋白；膳食指南推荐鱼、禽、蛋、瘦肉适量摄入。来源：[中国居民膳食指南2022·准则四](http://big5.cctv.com/gate/big5/jiankang.cctv.com/2025/08/27/ARTIHoqvSZaF3scrVIm8QVRx250827.shtml)
- **碳水化合物**：NRV=300g。WHO 建议碳水占每日总能量约 45-75%，应以全谷物、蔬菜、水果、豆类等未精制碳水为主。来源：[WHO·健康饮食](https://www.who.int/zh/news-room/fact-sheets/detail/healthy-diet)
- 这三项在营养评分中通常作为"背景/平衡"项，不宜作为"扣分项"（除非用于判断能量密度过高）。

---

## 3. 现行评分规则校准建议

### 3.1 现行规则回顾（`utils/score.py::compute_score_from_nutrition`）

- 钠/糖/脂肪：NRV% **<5 不扣**；**5–20 扣 8**；**>20 扣 25**
- 反式脂肪：**>0 即扣 25**
- 特殊人群额外扣 4：糖尿病→糖、高血压→钠、脑梗/心血管→脂肪+反式脂肪

### 3.2 校准评估（对照权威指南）

| 规则 | 是否符合指南 | 说明 |
|---|---|---|
| 钠/糖/脂肪 NRV% 分档 `5% / 20%` | ✅ 基本符合 | 5%"低"、20%"高"是通行判读，与含量声称边界一致；钠 20%≈400mg/100g 确属"高盐" |
| `5–20 扣 8；>20 扣 25` 的扣分力度 | ✅ 合理（可微调） | 8/25 与添加剂评分 A/B/C 档同构，逻辑自洽；但 5–20 区间跨度大，可考虑细分 |
| **糖用 NRV% 评分** | ⚠️ **需修正** | **糖在 GB 28050-2011 无 NRV**，正规标签糖通常不标 NRV%。建议改用**糖绝对含量 g/100g**（低糖≤5g、WHO 每日 25–50g 上限）判定 |
| **反式脂肪 >0 即扣 25** | ⚠️ **过度严格，需修正** | 反式脂肪"0 界限值"为 **0.3g/100g**。标签显示 0.1g 属"0"声称范围、可忽略。建议：**仅当反式脂肪 >0.3g/100g 才扣 25**；0.1–0.3g 可轻扣或不扣 |
| 反式脂肪也按 NRV% 评分 | ⚠️ 需修正 | 反式脂肪无 NRV，应改用**绝对含量 g/100g** |
| 脑梗/心血管只盯"脂肪+反式脂肪" | ⚠️ 建议补充 | 权威指南更强调**饱和脂肪**对心血管的影响。建议脑梗/心血管敏感项加入"饱和脂肪"（若标签标出） |
| 特殊人群额外扣 4 | ✅ 合理 | 相对 8/25 是"温和的敏感增强"，符合"敏感提示"定位，不喧宾夺主 |

### 3.3 具体修正建议（供评分引擎后续实现参考）

1. **糖改用绝对含量（g/100g）判定**，不再依赖"糖 NRV%"：
   - 糖 <5g/100g：不扣（符合国标"低糖"）；
   - 5–12g/100g：扣 8（介于"低糖"与 WHO 单日上限 50g 的约 1/4 之间）；
   - >12g/100g：扣 25（接近或超过 WHO 单日 1/4 上限，属高糖）。
   - 若只有碳水化合物、无糖数据，可用"碳水化合物"近似但需降低权重并注明口径。

2. **反式脂肪改用绝对含量、以 0.3g/100g 为硬阈值**：
   - ≤0.3g/100g：不扣（符合"0 反式脂肪"声称，可忽略）；
   - >0.3g/100g：扣 25（明确超出"0"界限，提示心血管风险）。
   - 提示文案注明"0 反式脂肪≠绝对不含，而是≤0.3g/100g"。

3. **脂肪评分建议"总脂肪加权、饱和脂肪优先"**：
   - 保留总脂肪 NRV% 分档（5/20）作为基础项；
   - 若标签标出饱和脂肪，对**饱和脂肪**单独按"≤1.5g/100g 低 / >3g/100g 高"或"供能比>10%"加重扣分；
   - 避免仅凭高总脂肪误伤坚果、橄榄油等健康高脂食品。

4. **钠维持现有 NRV% 分档（合理）**，并将"高钠"边界与指南对齐：≥20% NRV（≈400mg/100g）定为高，>15%（≈300mg/100g）可作黄档提示。

5. **脑梗/心血管敏感项补充"饱和脂肪"**：敏感项从"脂肪+反式脂肪"扩展为"脂肪+饱和脂肪+反式脂肪"。

6. **前瞻 GB 28050-2025**：新国标已将**糖、饱和脂肪**列为强制标示项，并增加"儿童青少年应避免过量摄入盐油糖"提示语（2027-03-16 实施）。建议评分引擎预留"饱和脂肪/糖"字段解析能力，为切换新国标做准备。
   来源：[GB 28050-2025 问答](https://www.nhc.gov.cn/sps/c100087/202509/470fa4ff5de14dd38619223cce9da4e7.shtml)

7. **文案口径统一**：所有"低/无/0"类提示，严格按 GB 28050 附录 C 界限值表述（如"无糖"=≤0.5g/100g），避免法律与事实风险。

---

## 4. 参考来源汇总

**中国标准**
- GB 28050-2011《预包装食品营养标签通则》全文（国家卫健委）：https://www.nhc.gov.cn/sps/c100088/201111/714fdca49f15450580fc03a2ee3163f9/files/1732844863395_24655.pdf
- GB 28050-2011 问答（修订版）：http://www.nhc.gov.cn/zwgk/zcjd/201402/6f68ec6692594cf28d190cb47b770c11.shtml
- GB 28050-2011 附录 A/D 数值（海关）：http://www.customs.gov.cn/spj/fileDir/resource/cms/article/4576901/4648307/2022102815214079268.pdf ；http://jckspj.customs.gov.cn/spj/xxfw39/cpjgzyxx/gjg/gjgxgbz/4646858/2022102809554057041.pdf
- GB 28050-2025 问答（新国标，糖/饱和脂肪强制标示）：https://www.nhc.gov.cn/sps/c100087/202509/470fa4ff5de14dd38619223cce9da4e7.shtml

**中国官方膳食/疾病指南**
- 中国居民膳食指南（2022）·准则五（少盐少油控糖限酒）：http://dg.cnsoc.org/article/04/ApX3_ozGTmSoqQaFFh5z_Q.html
- 中国高血压防治指南（2024 修订版）要点：https://www.cnma.org.cn/nd.jsp?fromColId=104&id=2561
- 国家卫健委《高血压营养和运动指导原则（2024年版）》：http://www.nhc.gov.cn/ylyjs/pqt/202406/0adffa948a2844f0befa8439178c1d9f/files/35d02ddbd7194c7dba3d2830a9c6843e.pdf
- 国家卫健委 2025 全国高血压日通知：http://www.nhc.gov.cn/ylyjs/gzdt/202509/2db90f506b274a95a25ac4ec701c3416.shtml

**WHO（世界卫生组织）**
- Sodium reduction（钠）：https://www.who.int/news-room/fact-sheets/detail/sodium-reduction
- 健康饮食（游离糖/脂肪/碳水）：https://www.who.int/zh/news-room/fact-sheets/detail/healthy-diet
- 糖摄入指南（成人和儿童）：https://www.who.int/zh/news/item/04-03-2015-who-calls-on-countries-to-reduce-sugars-intake-among-adults-and-children
- 反式脂肪：https://www.who.int/zh/news-room/fact-sheets/detail/trans-fat
- 饱和脂肪与反式脂肪指南（2023）：https://www.ncbi.nlm.nih.gov/books/NBK594769/

**行业/科普辅助（用于"低/高"判读口径）**
- 广东疾控·三看营养成分表：https://news.qq.com/rain/a/20251031A04YNS00
- 央视·反式脂肪酸解读：http://big5.cctv.com/gate/big5/news.cctv.com/2025/09/14/ARTIvJY0oQlCsKXuXzkQX9yU250914.shtml ；http://big5.cctv.com/gate/big5/news.cctv.com/2026/04/19/ARTIRrHoqIsHPRfU3q29vjio260419.shtml

---

*本报告所有数值均以括号内链接的一手或权威来源为准；涉及"评分修正建议"部分为基于权威指南的方法学建议，供产品/算法团队参考，不构成医学建议。*