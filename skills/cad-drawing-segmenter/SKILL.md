---
name: cad-drawing-segmenter
description: 将建筑 CAD 图纸（DWG/DXF/PDF）按图框、布局、楼层、专业与图种准确分割，识别某层的平面图、梁/板/柱配筋图（平法施工图）、墙柱平法图、系统图、大样图、剖面图、楼梯详图、基础图等；并识别系统图↔平面图、安装大样图↔平面图、系统图↔安装大样图、剖切索引↔剖面图的跨图关联，输出安装专业（给排水/电气/暖通）系统图↔大样图↔平面图三图对应链，按共同梁编号核对剖面图与配筋图的截面/箍筋/上下部纵筋/侧面筋是否一致。输出逐张 DXF、result.json（含可追溯的判定思考链）、relations.json、catalog.csv 和 report.md。当用户提到 CAD 图纸分割、分图、拆图、拆分楼层、图纸分类、配筋图/平面图识别、系统图与大样图对应、剖面图与配筋图核对、图纸整理、翻模前图纸处理、BIM 识图、图纸目录时使用。
---

# CAD 图纸分割与识别（cad-drawing-segmenter）

把一套装在一起、包含多个楼层和多个专业的 CAD 图纸，**按图框拆成单张图纸**，并准确判断每一张图的：
**专业 → 楼层 → 图种 → 构件**（例如：结构 / 一层 / 梁配筋图（梁平法施工图） / 梁），同时输出判定依据（思考链）和置信度，低置信度的图明确标出交人工复核。

v1.1 起还会做**跨图关联与一致性核对**：系统图 ↔ 平面图（共同立管/回路编号）、大样图 ↔ 平面图（图号引用/大样索引/关键词）、剖切索引 ↔ 剖面图（1-1、2-2…），并按共同梁编号逐项核对**土建剖面图 ↔ 配筋图**的截面尺寸、箍筋、上部/下部纵筋、侧面筋 G/N 是否对应。v1.2 起支持多楼栋同图号隔离、同层优先、乱序拆分标注按空间归属，并用 46 张两栋楼复杂图纸做回归测试。**v1.3 起补齐安装专业三图对应**：给排水/电气/暖通 的 系统图 ↔ 安装大样图 ↔ 平面图 两两建立关联并生成 `install.chains` 对应链（`system_detail`、`install_detail_plan`）。

脚本位于本 Skill 目录下的 `scripts/`，全部本地运行，**不上传图纸**。

---

## 一、先做环境自检（每次任务开头）

```bash
# 1) 确认 Python 与依赖（需要 Python 3.9+、ezdxf）
python3 -c "import ezdxf; print('ezdxf', ezdxf.__version__)" || pip install -r requirements.txt
# 2) 确认文件类型
#    .dxf → 直接处理；.dwg → 需要 ODA File Converter 或 LibreDWG（见 scripts/dwg_convert.py --check）
#    .pdf → 需要 pymupdf（无文字扫描件转人工/视觉复核）
```

如果缺依赖，先安装再继续；无法安装时，明确告诉用户缺什么、怎么装，**不要假装已经处理**。

---

## 二、标准工作流

### 第 1 步：看清输入

- 输入是单个文件还是目录？什么格式？文件大小？
- 优先问清楚（若用户已说明则不重复问）：**要按什么口径分类**（默认：专业 + 楼层 + 图种 + 构件）、**输出到哪里**。

### 第 2 步：一条命令完成分割与识别

```bash
# 单个 DXF / DWG / PDF（脚本路径按本 Skill 安装位置解析）
python3 scripts/cad_segmenter.py --input "图纸.dxf" --out "./cad_output"

# 整个目录批量
python3 scripts/cad_segmenter.py --input "./图纸目录" --out "./cad_output"

# 只识别不导出（只需要图纸目录/分类清单时）
python3 scripts/cad_segmenter.py --input "图纸.dxf" --out "./cad_output" --no-export

# 人工确认后覆写个别图纸（overrides.json 为数组，按图纸序号给出修正）
python3 scripts/cad_segmenter.py --input "图纸.dxf" --out "./cad_output" --overrides overrides.json
```

输出目录内容：

| 文件 | 内容 |
|---|---|
| `segments/*.dxf` | 逐张拆出来的可编辑 DXF（保持原图层/块/文字，文件名含 专业_楼层_图种） |
| `result.json` | 完整结果：每张图的 bbox、分类、置信度、证据、**reasoning 思考链**、导出文件 |
| `catalog.csv` | 图纸目录（UTF-8-BOM，可直接用 Excel 打开）：序号/专业/楼层/图种/构件/图名/图号/比例/置信度/需复核/输出文件 |
| `relations.json` | 跨图关联与一致性核对：`links`（系统图↔平面图、大样图↔平面图、剖切索引↔剖面图）、`missing`（缺口提示）、`consistency`（剖面图↔配筋图逐项核对）、`summary` |
| `report.md` | 中文报告：分类汇总、逐张明细与思考链、需人工复核清单、口径提醒、跨图关联关系、剖面图↔配筋图一致性核对 |

### 第 3 步：审阅 `result.json`（不要只读 stdout）

- 逐张检查 `classification.needs_review`、`conflicts`、`confidence`。
- 打开 `reasoning` 看判定链是否站得住：图签字段 → 图名 → 专业 → 图种 → 楼层 → 冲突。
- 对 `needs_review=true` 的图纸，按第五节处理。

### 第 4 步：把分类结果讲清楚

向用户汇报时至少包含：
1. 共识别多少张图纸，按「专业 × 楼层 × 图种」汇总的表格；
2. 哪些图需要人工复核以及原因；
3. 输出文件的路径（`report.md` / `catalog.csv` / `relations.json` / `segments/`）；
4. 读 `relations.json` 汇报：哪些系统图对上了哪张平面图（列出共同编号）、哪些大样图被哪张平面图引用、哪些剖切索引找到了剖面图；有无 `missing` 缺口；剖面图与配筋图核对是「一致 / 不一致 / 待确认」——**不一致时必须列出具体项（如 下部纵筋：剖面 5Φ22 ≠ 配筋图 4Φ25）并提醒核对原图**，`weak`/`unverified` 不能当已核实结论。

### 第 5 步：低置信度 / 冲突的处理顺序

1. **先看 `conflicts`**：是楼层来源不一致、图号与图名专业矛盾，还是图种候选接近？
2. **视觉复核**：把对应 DXF 图框范围渲染/截图（或用 CAD 打开），人工确认图名、图签、轴网、配筋标注。
3. **人工确认后写 `overrides.json` 重新运行**（保持记录，confidence 会被置为 1.0 并在 reasoning 中标注“人工覆写”）：

```json
[
  {},
  {"floor": "2层", "note": "人工确认：一层顶梁即二层楼面梁"},
  {"discipline": "结构", "drawing_type": "板配筋图（板平法施工图）", "element": "板"}
]
```

数组按图纸序号（从 1 开始）一一对应，空对象 `{}` 表示不改。

---

## 三、判定优先级（核心规则，详细版见 references/）

判定证据按权重从高到低：

1. **图签明确字段**：图名 > 图号 > 专业 > 比例 > 层数（TEXT/MTEXT/ATTRIB 均可识别）。
2. **图名文字**：大字标题（位于图纸下方居中，字高明显大于其他文字）。
3. **图号前缀**：建施/结施/水施/电施/暖施/总施/装施 + 编号。
4. **专业关键词与平法特征**：`KL/WKL/KZ/YBZ/GBZ/LB/Φ@/平法/配筋/施工图` 等是**结构**强信号。
5. **图层名 / 块名**：如“梁平法标注”“板钢筋”“柱配筋”“建筑-墙体”。
6. **正文文字 / 布局名 / 文件名**（最低，只做佐证）。

### 关键区分：平面图 vs 配筋图

| 你看到的 | 判定 | 依据 |
|---|---|---|
| 一层平面图 + 建施 + 门窗/房间名/±0.000 | 建筑 / 一层 / 建筑平面图 | 建筑专业词 + 建筑图号 |
| 一层梁配筋图 + 结施 + `KL1(2) 300×600` `Φ8@100/200(2)` | 结构 / 一层 / 梁配筋图（梁平法施工图），构件=梁 | “梁 + 配筋/平法”+ 平法标注 |
| 二层板配筋图 + 结施 + `LB1 h=120` `B X Y Φ8@150` | 结构 / 二层 / 板配筋图（板平法施工图），构件=板 | “板 + 配筋”+ 板筋标注 |
| 二层柱平法施工图 + `KZ1 400×400` `4Φ25` | 结构 / 二层 / 柱平法施工图（柱配筋图），构件=柱 | “柱 + 平法”+ 柱标注 |
| 地下一层墙柱平法施工图 + `YBZ1` `Q1` | 结构 / 地下1层 / 墙柱平法施工图，构件=墙柱 | “墙柱 + 平法” |
| 屋面梁板配筋图 | 结构 / 屋面层 / 梁板配筋图，构件=梁板 | “屋面”优先判楼层，“梁板”判构件 |
| 结构设计总说明 / 建筑设计总说明 | 对应专业 / 通用（不区分楼层） | 总说明类不挂楼层 |
| 基础平面布置图 / 桩位图 / 承台图 | 结构 / 基础层（推断） | 基础类图默认基础层 |

### 楼层判定的坑（务必遵守）

- 只认**图名/图签/楼层表**里的楼层词；`3#楼` 是楼号不是楼层，`3.600` 是标高不是楼层。
- 支持：`一层 / 3层 / 3F / 地下一层 / 负二层 / B1 / 2~11层 / 二~十一层 / 标准层 / 屋面层 / 机房层 / 转换层 / 避难层 / 夹层 / 架空层 / 基础层 / 通用`。
- `标准层` 应去正文找**楼层表**线索（如“3~10层为标准层”），写入 `floor_standard_range`。
- **结构口径提醒**：结构图中“一层梁配筋图/一层板配筋图”通常指**一层顶（二层楼面标高）**的梁板。分类以图纸原文为准，但交付时要把这条口径提醒用户。
- **建施 vs 结施标高**：建施是建筑完成面标高，结施是结构面标高，可能相差装修层厚度（30~50mm）。

---

## 四、分割是怎么做的（模型空间 / 布局 / 无图框兜底）

1. **布局（Paper Space）优先**：每个非空布局视为一张图纸；通过布局内图签文字分类；导出布局内容 + 视口覆盖的模型空间几何。此时模型空间底稿不再单独当成图纸（除非模型空间自己也有图框）。
2. **模型空间图框**：识别闭合矩形多段线（比例接近标准图幅）与图框块（块名含 图框/图签/A0~A4/FRAME/BORDER/TITLE 或带“图名/图号”ATTRIB）。支持“总外框套多张子图框”的集合框剔除。
3. **无图框兜底**：按空白间隙做占用网格 + 连通域聚类，把唯一成簇的图名/说明文字就近并入最近图纸。
4. **导出**：逐张复制到新 DXF（保留图层/线型/文字样式/块定义），实体按图框范围归属，输出可独立打开的单张图纸。

局限（要在交付时说清）：
- 加密图纸、天正/TArch 自定义对象（ezdxf 读不到代理实体）需要先在 CAD 里“导出为 T3/分解对象/另存 DXF”。
- 外部参照（XREF）未绑定、光栅底图、纯扫描 PDF 无法靠文字规则判断 → 转人工/视觉复核。
- DWG 需要本机安装 ODA File Converter 或 LibreDWG，或者让用户另存为 DXF。

---

## 五、跨图关联与剖面↔配筋一致性（v1.3，详见 references/relations-and-consistency.md）

脚本 `scripts/cad_relations.py` 在分割分类之后自动运行（`--no-relations` 可关闭），输出 `relations.json` 并把结论追加到 `report.md`。

### 5.1 关联类型

| 类型 | 怎么关联 | 证据（写入 evidence） |
|---|---|---|
| 系统图 ↔ 平面图 `system_plan` | 给排水/电气/暖通同专业；系统图与平面图出现**共同立管/回路/设备编号**（`JL-1`、`WL-1`、`XL-1`、`AL1`、`AP1`、`HL1`、`KT1`、`PY1`…）；系统图楼层通常为“通用”，与任意楼层平面图兼容 | 共同编号列表；仅同专业同层且子系统不互斥时为 `weak`，必须提示人工核对 |
| 系统图 ↔ 安装大样图 `system_detail` | v1.3：给排水/电气/暖通同专业同楼栋；优先按**共同编号**（如给水系统图 `JL1/SB1` ↔ 生活水泵房大样图；强电系统图 `AL1/AP1` ↔ 配电箱/配电间大样图；防排烟系统图 `PY1/PF1` ↔ 风机房大样图）；无共同编号时按同子系统关联并提示人工核对；子系统互斥（排水系统图 vs 生活水泵房大样图、强电系统图 vs 弱电间大样图）不连 | 共同编号 / 子系统 + 楼层兼容说明 |
| 安装大样图 ↔ 平面图 `install_detail_plan` | v1.3：给排水/电气/暖通同专业同楼栋 + 共同编号；安装房间关键词（生活水泵房、消防泵房、配电间、弱电间、消防控制室、空调机房、风机房、管道井…）只取最具体词；未注明楼层的通用大样：只有立管编号（`JL/WL/FL/XL…`）不能跨层硬连，需命中关键词或共享设备/回路编号（`AL/AP/RD/HL/KT…`） | 共同编号 / 关键词 / 子系统 + 楼层说明；找不到平面图 → `missing.install_plan_missing` |
| 图号引用 `drawing_ref` | 图内文字 `详见/参见/见 + 图号`（如 `详见建施-20`），按归一化图号匹配目标图 | 引用原文 + 目标图图号；找不到目标图 → `missing.drawing_ref_missing` |
| 大样/详图索引 `detail_index` | `大样A / 详图A / 节点① / A大样` 等索引与大样图图名中的索引一致 | 命中原文 + 大样图名 |
| 大样关键词 `detail_keyword` | 大样图图名关键词（楼梯、卫生间、厨房、墙身、门窗、屋面…）出现在平面图文字/图名中；只指向平面类图（排除梁/板配筋图、平法图、说明）；同层优先；未注明楼层的大样连接同楼各层平面并提示人工确认；已用图号引用的图对不重复 | 关键词 + 命中图名/文字 |
| 剖切索引 → 剖面图 `section_cut` | 平面图/梁配筋图文字中的 `1-1`、`2-2`、`A-A` 与剖面图标题/文字索引一致；**楼栋不同不连；同层优先，本层没有时不串层**，若只有其他楼层/楼栋有则报缺口 | 两侧索引 + 楼层兼容说明 |

缺口会写入 `missing`：`section_missing`（有剖切符号没剖面图；evidence 写明“本层没有、仅其他楼层/其他楼栋存在”）、`section_origin_missing`（剖面图找不到出处）、`section_index_missing`、`system_plan_missing`（系统图没有同专业平面图）、`system_missing`（平面图没有系统图，info）、`install_plan_missing`（安装大样图没有匹配平面图）、`rebar_plan_missing`、`drawing_ref_missing`。

### 5.2 安装专业三图对应（v1.3）

同一平面图上同时有系统图（`system_plan`）和安装大样图（`install_detail_plan`）时，脚本会核对系统图↔大样图是否直接相连（`system_detail`），写入 `relations.json` 的 `install.chains`：

| 字段 | 含义 |
|---|---|
| `chain_id` | `IC01`… |
| `discipline` / `subsystem` / `building` | 专业 / 子系统（给水、排水、消防、强电、弱电、火灾报警、空调水、空调风、防排烟…）/ 楼栋 |
| `system_sheet`、`detail_sheet`、`plan_sheet` | 系统图、大样图、平面图序号 |
| `links` | 三条边的 link_id：`system_plan`、`install_detail_plan`、`system_detail`（缺失为 null） |
| `status` | `complete` = 三条边均为 linked；`partial` = 缺一条，需人工核对 |
| `basis` / `confidence` | 对应依据 / 三条边最低置信度 |

口径：系统图与大样图属于互斥子系统时，不因共用一张“给排水/电气”综合平面图硬凑链；`summary.install` 给出 `system_sheets / detail_sheets / plan_sheets / links / chains / complete / partial`。汇报安装对应时优先引用 `install.chains` 表，并同时列出每条边的 `keys`（共同编号或关键词）作为依据。

### 5.3 剖面图 ↔ 配筋图核对口径

1. 优先用 `section_cut` 把剖面图配到出处图（梁配筋图）；没有索引时按同楼层同楼号找梁/梁板配筋图（basis=“同层推断”）。
2. 按**共同梁编号**（`WKL / KL / KZL / JZL / JSL / LL / XL / L` + 序号；`KL1(2)` 与 `KL1` 视为同梁，`KL01`→`KL1`）逐根核对：
   - 截面 `b×h`；
   - 箍筋 `Φ8@100/200(2)`（直径、加密/非加密区间距、双方都写了肢数才比肢数）；
   - 上部纵筋、下部纵筋：集中标注 `2Φ25;4Φ25` 分号前=上部、分号后=下部；`2Φ25+(2Φ12)` 括号内架立筋剔除；剖面图有“上部/下部”文字按文字，没有则按图面 y 坐标高者为上部、低者为下部（evidence 会写明）；
   - 侧面筋 `G/N`：类型 + 根数 + 直径一起比（`G4Φ12` ≠ `N4Φ12`，构造筋与抗扭筋不能混）；仅一方标注时该项记 `ok=null`。
3. 结论：`pass` 仅当四项核心（截面、箍筋、上部纵筋、下部纵筋）**双方都有值且全部一致**；任一项 `ok=false` → `mismatch`（含剖面标了某梁而配筋图找不到该梁编号）；其余（核心项缺失/仅一方标注）→ `unverified`，不等于错误。
4. 汇报时引用逐项明细与 evidence；不要替用户改图或改标注，提示核对原图（可能是剖面画错、原位标注另有取值、或不是同一层/同一根梁）。

---

## 六、让判定更准的“思考法”（详见 references/cad-thinking-playbook.md）

参考 B 站建筑 AI 建模内容提炼出的可执行步骤：

1. **先框后图**：先找图框/图签确定边界与身份，再看图形内容；不允许“看图形像平面图就下结论”。
2. **先名后形**：图名 + 图号是最高优先级证据；图形只做交叉验证。
3. **数字说话**：像“一像素=15mm→验证墙高 3000”那样，把判定依据量化记录（命中词、得分、字高、来源），能复现、能拿给用户核对。
4. **交叉验证**：专业、图种、楼层三个维度互相校验；发现矛盾写进 `conflicts`，不掩盖。
5. **低置信度不硬判**：宁可标“未识别/需复核”，也不要编造楼层或图种。

---

## 七、脚本清单

| 脚本 | 用途 |
|---|---|
| `scripts/cad_segmenter.py` | 主程序：分割 + 分类 + 跨图关联 + 导出 DXF + 报告（DXF/DWG/PDF 均可） |
| `scripts/cad_rules.py` | 规则引擎（专业/图种/楼层/构件/思考链），可单独 `python3 scripts/cad_rules.py` 自测 |
| `scripts/cad_relations.py` | 跨图关联（系统图/大样图/平面图/剖面图、安装三图对应链）与剖面↔配筋一致性核对 |
| `scripts/pdf_segmenter.py` | PDF 按页分类 + 拆分为单页 PDF（依赖 PyMuPDF） |
| `scripts/dwg_convert.py` | DWG→DXF 转换（ODA File Converter / LibreDWG） |
| `scripts/make_demo_dxf.py` | 生成 7 张演示图纸，用于验证安装是否成功 |
| `scripts/make_demo_relations_dxf.py` | 生成 10 张“跨图关联 + 剖面↔配筋核对”演示图纸 |
| `scripts/make_demo_install_dxf.py` | 生成 30 张安装专业（给排水/电气/暖通）系统图↔大样图↔平面图三图对应演示图纸 |
| `scripts/make_stress_dxf.py` | 生成 46 张、两栋楼、多楼层的复杂压力测试图纸（楼栋/楼层隔离、乱序标注、G/N、多类不一致） |

### 验证安装是否成功

```bash
python3 scripts/make_demo_dxf.py --out /tmp/demo.dxf
python3 scripts/cad_segmenter.py --input /tmp/demo.dxf --out /tmp/demo_out
# 期望看到 7 张图纸：建筑/1层/建筑平面图、结构/1层/梁配筋图、结构/2层/板配筋图、
# 结构/2层/柱平法施工图、结构/通用/结构设计总说明、结构/屋面层/梁板配筋图、结构/地下1层/墙柱平法施工图

# 跨图关联 + 剖面↔配筋一致性演示（10 张）
python3 scripts/make_demo_relations_dxf.py --out /tmp/demo_rel.dxf
python3 scripts/cad_segmenter.py --input /tmp/demo_rel.dxf --out /tmp/demo_rel_out --no-export
# 期望：[关联] 链接 9 条（弱关联 0）｜一致性核对：一致 2 / 不一致 1 / 待确认 0｜缺口提示 0 条
# 不一致项：C03「一层2-2剖面图 ↔ 一层梁配筋图 · KL1」下部纵筋 剖面 5Φ22 ≠ 配筋图 4Φ25

# 复杂整套图纸压力测试（46 张、1#/2# 两栋楼）
python3 scripts/make_stress_dxf.py --out /tmp/complex_project.dxf
python3 scripts/cad_segmenter.py --input /tmp/complex_project.dxf --out /tmp/complex_out --no-export
# 期望：46 张图纸（仅“1#楼楼梯结构详图”未注明楼层需复核）
# [关联] 链接 39 条（弱关联 0）｜一致性核对：一致 5 / 不一致 4 / 待确认 0｜缺口提示 7 条

# 安装专业三图对应（30 张：给排水/电气/暖通）
python3 scripts/make_demo_install_dxf.py --out /tmp/install_demo.dxf
python3 scripts/cad_segmenter.py --input /tmp/install_demo.dxf --out /tmp/install_out --no-export
# 期望：30 张图纸（3 张未注明楼层的通用大样需复核）
# 链接 46 条（系统图↔平面图 15、安装大样图↔平面图 15、系统图↔安装大样图 13、图号引用 3）
# 安装三图对应链 21 条，全部“三方对应完整”；弱关联 0｜缺口提示 0
```

---

## 八、参考文件（按需读取）

- `references/classification-rules.md` — 完整判定规则：专业词典、图种规则表、楼层语法、置信度与冲突规则
- `references/cad-thinking-playbook.md` — 从 B 站建筑 AI 建模内容与工程识图实践提炼的“思考流程”与来源
- `references/layer-and-symbol-conventions.md` — 图层/块/平法符号/图框/标题栏的识别特征
- `references/output-schema.md` — result.json 字段、relations.json、catalog.csv 列、overrides.json 格式、CLI 参数
- `references/relations-and-consistency.md` — 跨图关联规则（系统图/大样图/平面图/剖面图）与剖面↔配筋核对口径、局限
- `assets/report_template.md` — 报告模板
- `examples/sample_report.md` — 演示图纸生成的报告样例
- `examples/prompt-usage.md` — 对 AI 说话的话术示例