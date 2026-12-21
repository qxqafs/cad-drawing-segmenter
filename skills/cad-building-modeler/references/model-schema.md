# cad-building-modeler 模型 Schema（v2.8.0）

单位统一：长度 **米(m)**、标高 **米(m)**、角度 **度(°)**、截面/直径标注 **毫米(mm)**（写进字段名，如 `width_mm`、`diameter_mm`）。坐标：X 向右、Y 向上（平面），Z 向上；`z`/`z1` 为绝对标高。

## 1. 顶层结构

```json
{
  "meta": {"tool": "cad-building-modeler/extract", "version": "2.8.0", "project": "项目名", "generated_at": "2026-12-21"},
  "settings": {"region": "江西", "quota_basis": "江西省2024清单计价规范、江西省2017定额",
               "concrete_cover_mm": 25, "stirrup_hook_factor": 11.9, "bar_anchor_factor": 35,
               "rebar_kg_per_m_factor": 0.00617, "dense_zone_min_m": 0.5,
               "dense_zone_height_factor": 1.5, "steel_pipe_thickness_mm": 3.0},
  "storeys": [{"id": "BASE", "name": "基础层", "elevation": -1.8, "height": 1.8},
              {"id": "F1", "name": "一层", "elevation": 0.0, "height": 4.2},
              {"id": "F2", "name": "二层", "elevation": 4.2, "height": 3.6},
              {"id": "RF", "name": "屋面层", "elevation": 15.0, "height": 3.0}],
  "grids": {"x": {"A": 0.0, "B": 4.0, "C": 8.0, "D": 12.0},
            "y": {"1": 0.0, "2": 4.0, "3": 8.0}},
  "elements": [ ... ]
}
```

- `storeys[]`：`id` 唯一，`elevation` 为楼层地面标高，`height` 为层高；梁/板构件的 `storey` 表示“该层顶”（例如 `F1` 梁板 `z = 0 + 4.2 = 4.2`）。v2.2 起支持由图纸动态推断任意层数：`BASE`（基础层，`elevation` 记基础底面 = −基础层高）、`F1…Fn`、`RF`（屋面层）。
- **基础层竖向约定（v2.2）**：DEMO/复杂图纸中的基础平面归入 `BASE` 层。`基础层` 的 `elevation=-1.8` 表示基础底面、层高 1.8；独立/条形/筏板基础、承台 `z = BASE.elevation`（底面）；桩 `z = BASE.elevation − 桩长`；基础梁 `z1 = BASE.elevation + BASE.height = 0.0`（梁顶）。非基础层的其他构件仍按上条常规约定。
- 竖向定位约定（v2.6.0 与 `cad_extract.py`、IFC 导出统一）：梁 `z1` = **梁顶**（梁向下占 `height`）；板 `z` = **板顶**（板向下占 `thickness`）；墙 `bottom_z` = **墙底**；门窗 `z` = **洞口底**；柱/基础/设备 `z` = **底面**。旧版文档写的“梁底/板底”已废止。
- `grids`：可写 `{"x": {"A": 0}, "y": {"1": 0}}`，也可写 `{"A1": [0, 0], ...}`；`cad_extract` 从图纸 `轴网/轴线` 图层上的 `A1` 交点文字反算（取最小 X/Y 为 A/1 原点）。
- `meta.extraction`（自动提取时写入）：`sheets`、`elements`、`parsed_labels`、`unmatched_count`、`unmatched[]`。
- `meta.extraction.recognition`（v2.3 新增）：`normalized_texts`（归一化文本数）、`layer_roles`（图层角色计数）、`methods`（`anchor/multiline_concentrated/inferred_grid_point/inferred_span/inferred_bay/inferred_wall/beam_original` 等定位方式计数）、`confidence_buckets`、`multiline_clusters`、`inferred_positions`、`original_annotations`、`floor_table_rows`、`low_confidence_count`、`low_confidence_sample`。
- `meta.extraction.recognition.sheet_scope`（v2.4 新增，图纸范围门控/误判拦截可追溯）：`policy`、`sheets_by_kind`、`skipped_sheets[]`（被跳过的内装/详图/总说明/门窗表等）、`restricted_sheets[]`（受限系统图）、`rejected_labels`（被拦截标注总数）、`rejected_by_scope{}`、`rejected_by_role{}`、`rejected_samples[]`、`text_inferred_roles`（0/未知图层及混层文字回退数）、`ambiguous_layer_texts`、`ignored_layer_texts`。被拦截标注不会进入 `elements`；`rejected_labels`/`sheets` 等识别数量不是工程量。
- `meta.knowledge_base`（v2.5 新增，由 `kb_bridge.py` 写入）：`source_type`（`sqlite`/`handoff_json`）、`source`、`tables`、`candidate_rows`、`mapped_elements`、`unresolved_rows`、`sheets`、`layers`、`categories`、`wiki_files`、`warnings`。`meta.extraction.recognition.kb_bridge` 记录桥接计数；`meta.extraction.unmatched` 保存未进入模型的待补全示例。知识库桥接只转录显式类别与几何，缺坐标/端点/截面/直径的行不编造，仍走 `validate_model` 与 model_builder 建模/桥接流程。
- `meta.extraction.recognition.mep`（v2.7 新增，安装识图统计）：`plan_markers`（平面立管圆圈标记数）、`system_risers`（系统图范围式立管数）、`risers`（合并后立管数）、`merged`（平面+系统图双侧对应）、`plan_only`、`system_only`、`pipe_types{}`（管材→构件数）、`connections{}`（连接方式→构件数）、`diameter_formats{}`（DN/De/dn/D×t 计数）、`warnings[]`。
- 每个构件可带 `recognition_method`（`anchor`=有 `@轴号` 锚定；`multiline_concentrated`=多行集中标注聚类；`inferred_grid_point`=最近轴网交点；`inferred_span`=最近轴线段；`inferred_bay`=柱网区格；`inferred_wall`=最近宿主墙；`beam_original` 仅计入梁 `rebar.original`）与 `confidence`（0~1，低于 0.85 同时进入 `low_confidence_sample` 供人工复核）。

## 2. 构件通用字段

| 字段 | 必填 | 说明 |
|---|---|---|
| `id` | 是（否则自动生成） | 模型内唯一；自动提取格式 `F1-COL-01`、`F2-BEAM-03` |
| `category` | 是 | 结构类型（见下表），决定 `kind`/`discipline`/广联达类别 |
| `kind` | 否（自动） | `footing/pile/pile_cap/column/beam/slab/wall/door/window/stair/pipe/duct/cable_tray/conduit/equipment/valve` |
| `discipline` | 否（自动） | `structure`（结构）、`architecture`（建筑）、`mep`（安装） |
| `storey` | 是 | 必须出现在 `storeys[].id` |
| `name` | 否 | 图面编号（KZ1、KL3(1)、LB1、JL-1…） |
| `system` | 安装必填（自动） | 给水/排水/消防/空调水/热水/中水/采暖/空调风/防排烟/通风/强电/弱电/火灾报警 |
| `material` | 否 | `reinforced_concrete`（默认）/`concrete`/`masonry`/`steel`/`galvanized_steel`/`plastic`/`UPVC` 等 |
| `concrete_grade` | 否 | `C30` 等（混凝土/钢筋混凝土构件） |
| `rebar` | 否 | 见第 4 节 |
| `geometry` | 是 | 见第 3 节 |
| `source` | 否 | `{sheet, title, drawing_no, layer}` |
| `confidence` | 否 | 0~1；`< 0.85` 会进入报告“待人工复核项” |
| `system_no` | 否 | 安装系统编号（如 `JL-1`/`WL-1`/`XL-1`/`KT-1`，立管与系统图对应键） |
| `subsystem` | 否 | 子系统/回路：给水、污水、废水、消火栓、喷淋、冷冻水、冷却水、热水、中水、采暖等 |
| `pipe_type` / `pipe_type_key` | 否（自动） | v2.7 管材中文名与类型键（如 `给水用PP-R`/`ppr`、`排水用PVC-U`/`pvc_u`、`镀锌钢管`/`galvanized_steel`、`焊接钢管`/`welded_steel`） |
| `material_cn` / `material_group` | 否（自动） | 中文材质名与材质族（`plastic`/`steel`/`steel_galvanized`/`steel_plastic`/`cast_iron`/`copper` 等） |
| `connection` / `connection_basis` | 否（自动） | 连接方式（`热熔连接`/`胶粘连接`/`螺纹连接`/`沟槽连接`/`焊接连接`/`法兰连接`/`承插连接` 等）与取值依据（默认规则或图纸显式标注） |
| `diameter_source` / `spec_raw` | 否（自动） | 管径来源（`原图标注`/`默认规则`/`继承同系统`）与原图管径原文 |
| `conduit_type` | 配管自动 | `PC/JDG/KBG/SC/MT/FPC`；对应 `material_cn`（如 `PC阻燃塑料管`/`JDG紧定式薄壁钢导管`/`SC焊接钢管`） |
| `is_riser` | 立管自动 | 是否为竖向立管；平面与系统图同名立管合并后为单根跨层构件（`z1`=起点标高，`z2`=终点标高） |
| `riser_source` | 立管自动 | `{"plan": {...}, "system": {...}}`，记录平面圆圈标记与系统图范围式参数的来源，一侧缺失时只写已有侧 |
| `riser_id` / `riser_grid` / `riser_note` | 立管自动/可选 | 立管编号（同 `system_no`）/ 平面立管所在轴网（如 `B3`）/ 合并说明（如“缺平面立管标记（已按系统图坐标兜底）”） |
| `riser_base_z` / `riser_top_z` / `riser_height_m` | 立管自动 | 起点标高、终点标高、立管高度（m），与 `geometry.z1/z2` 同步，供 GQI 立管表与 IFC `Pset_Glodon` 使用 |
| `spans_storeys` | 立管自动 | 服务楼层 id 列表（按起终标高与楼层标高区间计算，如 `["F1","F2","F3","F4"]`） |
| `tags` | 否 | 附加标签（如设备型号） |

### 结构类型表（`category` → `kind` / 专业 / 广联达类别）

| category | kind | discipline | GTJ/GQI 类别 |
|---|---|---|---|
| 独立基础、条形基础、筏板基础 | footing | structure | 独立基础/条形基础/筏板基础 |
| 桩 | pile | structure | 桩 |
| 承台 | pile_cap | structure | 承台 |
| 基础梁 | beam | structure | 基础梁 |
| 框架柱、构造柱、暗柱、端柱 | column | structure | 框架柱/构造柱/暗柱/端柱 |
| 框架梁、屋面框架梁、非框架梁、连梁、圈梁、过梁 | beam | structure | 对应梁类型 |
| 现浇板、悬挑板 | slab | structure | 现浇板 |
| 楼梯 | stair | structure | 楼梯 |
| 剪力墙 | wall | structure | 剪力墙 |
| 砌体墙 | wall | architecture | 砌体墙 |
| 门、窗 | door / window | architecture | 门/窗 |
| 给水管道、排水管道、消防管道、空调水管道 | pipe | mep | 给水管/排水管/消防管/空调水管 |
| 热水管道、中水管道、采暖管道 | pipe | mep | 给水管（热水/中水）/空调水管（采暖） |
| 空调风管、防排烟风管、通风风管 | duct | mep | 风管 |
| 电缆桥架 | cable_tray | mep | 桥架 |
| 电气配管 | conduit | mep | 配管 |
| 给水设备、消防设备、配电箱、弱电设备、消防电设备、暖通设备、其他 | equipment | mep | 设备/配电箱 |
| 阀门 | valve | mep | 阀门 |

未知 `category` 会被 `validate_model` 拒绝（`ModelValidationError`）。

## 3. 几何约定

| 类型 | kind | geometry 字段 |
|---|---|---|
| 点式 | column / footing / pile_cap / equipment / valve | `x, y, z`（底面中心）；`width`（X 向）、`depth`（Y 向）、`height`（Z 向），单位 m |
| 圆柱桩 | pile | `x, y, z, diameter, height` |
| 线式梁/墙 | beam / wall | `x1,y1,z1,x2,y2,z2`；梁：`width`（水平宽）、`height`（竖向高），**`z1` 为梁顶**；墙：`thickness`、`height`、`bottom_z`（墙底）、`z1/z2` 兼容字段 |
| 面式板/楼梯 | slab / stair | 板：`x,y,z`（左下角、**板顶**）、`width`（X 向）、`depth`（Y 向）、`thickness`；楼梯：`x,y,z`（左下角、底面）、`thickness` |
| 门窗 | door / window | `x,y,z`（底边中心）、`width,height,angle_deg`、可选 `host_id`（宿主墙 id，用于扣洞口）；窗 `z` 默认含 0.9m 窗台 |
| 管道/配管 | pipe / conduit | `x1,y1,z1,x2,y2,z2`、`diameter_mm`（GQI 数值口径，给水 PP-R `De32` 时 `diameter_mm=25` 且 `diameter_label="De32"`）、`diameter_label`（原图标注，如 `DN50`/`De32`/`dn110×3.2`/`Φ108×4`）、`diameter_system`（`DN`/`De`/`dn`/`D×t`）、`dn_mm`（公称直径）、`outer_diameter_mm`（真实外径）、`wall_thickness_mm`（壁厚，钢管默认对照值，可空）；配管另有 `wires`（穿线根数）、`wire_spec`（线缆规格）。立管 `x1=x2,y1=y2`，`z1/z2` 为起终标高 |
| 风管/桥架 | duct / cable_tray | `x1,y1,z1,x2,y2,z2`、`width_mm,height_mm`；风管可选 `thickness_mm`（默认 0.75） |

- 线式段 `z` 可以用不同值形成立管/竖井；给水/排水立管示例：`A1(0.0)-A1(7.2)`。v2.7 自动提取时，同一编号的平面圆圈标记（`WL-1 De110 排水用PVC-U 立管 @B3`）与系统图范围式立管（`JL-1 DN50 0.000~15.000 立管`）合并成一根 `is_riser=true` 构件；仅一侧存在时保留单侧来源并记 warning。
- 宿主墙扣洞：门/窗的 `geometry.host_id` 指向同层 `wall` 的 `id`，墙体积/模板按 `width×height` 扣减；`source` 不参与计算。

## 4. 配筋（`rebar`）写法

| 构件 | 字段 | 示例 |
|---|---|---|
| 柱 | `main`、`stirrup`；v2.8 另 `layout`（`corner/b_side/h_side`）、`joint_stirrup`、`tie` | `4C25`、`C8@100/200(2)`；`KZ2` 可 `角筋4C25 B边2C22 H边2C22 箍筋C10@100/200(4×4) 节点区C12@100(4×4) 拉筋C6@400` |
| 梁 | `top`、`bottom`、`stirrup`、`side` | `4C25`、`6C25`、`C8@100/200(2)`、`G4C12` 或 `N2C16` |
| 板/楼梯 | `bottom_x`、`bottom_y`、`top_x`、`top_y`（或 `bottom`/`top` 同向简写） | `C8@150` |
| 基础/承台 | `bottom_x`、`bottom_y`（或 `bottom`） | `C12@150` |
| 剪力墙 | `vertical`、`horizontal`、`faces`（默认 2）；v2.8 另 `tie`、`tie_spacing_x_mm/tie_spacing_y_mm`、`tie_layout` | `C10@200`、`C8@200`、`C6@600×600(梅花)` |

钢筋符号：`A/Φ`→HPB300，`B`→HRB335，`C`→HRB400，`D`→HRB500；`4C25+2C20` 可解析为两组。v2.3 归一化会把 `%%130/%%131/%%132/%%133`、`Φ/φ/Ф/Ø/ø/⌀` 统一为 `A/B/C/D`，把 `*`/`x`（数字间）统一为 `×`。

**v2.3 梁原位标注**：梁 `rebar.original` 为字符串数组（如 `["4C25"]`），来自单独“原位标注”图层、按文字到梁中心线距离≤1.5m 挂到最近梁；**不覆盖**集中标注的 `top/bottom/stirrup/side`。梁可带 `span_count`（如 `KL1(2A)`→2）与 `cantilever`（悬挑跨数，`A`=1、`B`=2）；柱别名映射：`GZ`→构造柱、`AZ/AZZ/GHJ/YBZ/GBZ`→暗柱、`DZ`→端柱，其余→框架柱。`parse_main_bars()` 与 `parse_stirrup()` 见 `scripts/quantities.py`。

**v2.8.0 土建柱/墙配筋与混凝土字段**（`cad_extract.py` 写入，`civil_rules.py` 解析）：
- 柱 `rebar`：`layout`（`corner` 角筋、`b_side` B 边每侧中部筋、`h_side` H 边每侧中部筋，或 `main` 全部纵筋）、`main` 汇总字符串（如 `4C25+8C20`）、`stirrup`、`stirrup_legs_b/stirrup_legs_h`（复合箍肢数，如 4×4）、`stirrup_type`（2肢/复合箍）、`stirrup_dense_mm/stirrup_normal_mm`、`joint_stirrup`（节点区箍筋）、`tie`（拉筋）、`grade`、`stirrup_grade`、`tie_grade`；柱另有 `wall_member_type`（`约束边缘构件`/`构造边缘构件`/`端柱`/`非边缘暗柱`）。
- 剪力墙 `rebar`：`horizontal`、`vertical`、`faces`、`tie`、`tie_spacing_x_mm/tie_spacing_y_mm`、`tie_layout`（`梅花布置`/`矩形/双向布置`/`未注明（默认按矩形/双向，需按图纸核对）`）、`grade`、`tie_grade`。
- 混凝土/保护层：`concrete_grade`（C15~C80）、`concrete_durability`（P8/F 等）、`concrete_type`（现浇混凝土/预制混凝土）、`concrete_mix`（预拌混凝土（商品混凝土）/现场搅拌混凝土）、`concrete_cover_mm`、`concrete_grade_source`（命中规则依据）、`seismic_level`。
- `meta.civil_notes`：`concrete_rules[]`（楼层范围/构件组/等级/抗渗/种类/拌制/依据）、`cover_rules[]`、`default_concrete_grade`、`seismic_level`、`concrete_mix`、`table_rows[]`；`settings` 新增 `bar_anchor_mode="code_table"`、`seismic_level`、`civil_rules_version="2.8.0"`。
- 工程量：`civil_summary.concrete_grades` 仅纯强度等级；`concrete_by_grade["C35 P8"]` 存 `grade="C35"`、`durability="P8"`、`categories[]`、`concrete_m3`；`rebar_by_grade[牌号]` 与 `rebar_by_role` 汇总纵筋/主筋、箍筋、拉筋、分布筋。

## 5. 算量公式（写入 `quantities.json`）

| 项 | 公式/口径 |
|---|---|
| 柱混凝土 | `V = width × depth × height`；模板 `2×(width+depth)×height` |
| 梁混凝土 | `V = width × height × 段长`；模板 `(2×height + width) × 段长` |
| 板/楼梯混凝土 | `V = width × depth × thickness`；模板 `width×depth + 2×(width+depth)×thickness` |
| 独立基础/承台 | `V = width×depth×height`；模板 `2×(width+depth)×height` |
| 桩 | `V = π×(diameter/2)²×height` |
| 墙 | `V = (L×H − 洞口面积)×thickness`；剪力墙计混凝土，砌体墙计 `masonry_m3`；模板/抹灰 `2×L×H − 2×洞口面积` |
| 柱纵筋 | 单根 `H + 2×35d`；重量 `根数×单根长×0.00617d²` |
| 梁纵筋 | 单根 `L + 2×35d`；侧面筋 `G/N` 同公式 |
| 柱/梁箍筋 | 端部加密区：柱 `max(0.5, H/6)`，梁 `max(0.5, 1.5×梁高)`；每端 `floor(加密区/加密间距)+1` 根，中部 `ceil(中部长/非加密间距)−1` 根；单根 `2×[(b−2c)+(h−2c)] + 2×11.9d + (肢数−2)×长边` |
| 板筋 | 每向 `floor(垂直跨度/间距)+1` 根；单根 `跨度 + 2×35d` |
| 基础底筋 | 每向 `floor(另一向尺寸/间距)+1` 根；单根 `该向尺寸 − 2c` |
| 墙分布筋 | 每向 `(floor(跨度/间距)+1) × faces` 根；单根 `跨度 + 2×35d` |
| 管道 | 三维中心线长度 `L`；表面积按**真实外径** `π×D外×L`（如给水 PP-R `De32` 用 `outer_diameter_mm=32`，不用 DN25）；钢管重 `0.02466×(D外−t)×t×L`（材质族为钢/镀锌/不锈钢时，`t` 取 `wall_thickness_mm`）；非钢材质（PP-R/PVC-U/PC 等）钢管重为 0；`quantities.json` 另输出 `by_element.diameter_label/diameter_system/dn_mm/outer_diameter_mm/pipe_type/pipe_type_key/connection` 与汇总 `mep_by_pipe_type`/`mep_by_connection`（`count/length_m/riser_count/riser_length_m/surface_m2/weight_kg`） |
| 风管 | 展开面积 `2×(宽+高)×L`；镀锌钢板重 `面积×0.75mm×7850` |
| 桥架/配管 | 长度 `L`；配管穿线 `wires×L`（`wires` 取标注或默认 3）；桥架 `weight_kg_per_m` 可选 |
| 设备/阀门/门窗 | 按数量 `count=1`；门窗另计面积 `width×height` |

可配置项均在 `settings`，`quantities.json.meta.settings` 原样回写，`note` 说明“参数化估算口径，最终以广联达内置规则及地方定额为准”。

## 6. IFC 导出约定（`export_ifc.py`，v2.8.0 Revit 友好）

- `FILE_SCHEMA(('IFC4'))`，单位：m、m²、m³、kg、rad；Body 使用 `IfcGeometricRepresentationSubContext`（`Body/Model/MODEL_VIEW`）。
- STEP 字符串中的中文等非 ASCII 字符按 ISO-10303-21 转义为 `\X2\...\X0\`，保证 Revit 正确显示中文类型名。
- 空间层级：`IfcProject → IfcSite → IfcBuilding → IfcBuildingStorey → 构件`（`IfcRelAggregates` / `IfcRelContainedInSpatialStructure`）；两层示例：`一层 0.000m`、`二层 3.600m`。
- 每个构件生成 `IfcXxxType`（`IfcColumnType`/`IfcBeamType`/`IfcSlabType`/`IfcWallType`/`IfcDoorType`/`IfcWindowType`/`IfcPipeSegmentType`/`IfcDuctSegmentType` 等）并通过 `IfcRelDefinesByType` 关联；类型名 = **广联达类别 + 图面编号**（如 `框架柱 KZ1`、`框架梁 KL1`、`屋面框架梁 WKL1`、`基础梁 JCL1`、`现浇板 LB1`、`剪力墙 Q1`、`砌体墙 MQ1`、`门 M1021`、`窗 C…`、`楼梯 LT1`、`给水管道 JL-1`、`电缆桥架 AL1-TR`），便于广联达 Revit 插件的「构件转化」识别；构件 `Name` 与 `Pset_Glodon/RevitTypeName` 同步写入该类型名。
- 构件映射：footing/pile_cap→`IfcFooting`（条形 `.STRIP_FOOTING.` / 其他 `.PAD_FOOTING.` / 承台 `.PILE_CAP.`）、pile→`IfcPile(.BORED.)`、column→`IfcColumn(.COLUMN.)`、beam→`IfcBeam(.BEAM.)`、slab→`IfcSlab(.FLOOR.)`、wall→`IfcWall(.SHEAR./.STANDARD.)`、stair→`IfcStair(.STRAIGHT_RUN_STAIR.)`、door→`IfcDoor(.DOOR.)`、window→`IfcWindow(.WINDOW.)`、pipe→`IfcPipeSegment(.RIGIDSEGMENT.)`、conduit→`IfcCableCarrierSegment(.CONDUITSEGMENT.)`、duct→`IfcDuctSegment(.RIGIDSEGMENT.)`、cable_tray→`IfcCableCarrierSegment(.CABLETRAYSEGMENT.)`、valve→`IfcValve(.CHECK./.ISOLATING./.NOTDEFINED.)`、配电箱→`IfcElectricDistributionBoard(.DISTRIBUTIONBOARD.)`、风机→`IfcFan(.TUBEAXIAL.)`、其他设备→`IfcBuildingElementProxy(.NOTDEFINED.)`。
- 材料：按 `material` / `concrete_grade` 生成 `IfcMaterial`（如 `C30 混凝土`、`砌体`、`钢`、`镀锌钢板`）；v2.7 管道/配管优先用中文管材名 `material_cn`（如 `给水用PP-R`、`排水用PVC-U`、`镀锌钢管`、`焊接钢管`、`PC阻燃塑料管`、`JDG紧定式薄壁钢导管`），通过 `IfcRelAssociatesMaterial` 关联。
- 门窗洞口：门窗 `geometry.host_id` 指向同层 `wall` 时生成 `IfcOpeningElement(.OPENING.)` + `IfcRelVoidsElement`，Revit 打开 IFC 后墙体真实开洞；墙体工程量仍按尺寸扣洞口。
- 机电系统：按 `system` 生成 `IfcDistributionSystem`（给水 `.DOMESTICCOLDWATER.`、排水 `.DRAINAGE.`、消防 `.FIREPROTECTION.`、空调水 `.CHILLEDWATER.`（当前导出仅匹配“空调水”，采暖等未匹配系统落到 `.NOTDEFINED.`）、热水 `.DOMESTICHOTWATER.`、中水 `.DOMESTICCOLDWATER.`（当前导出与给水同用冷水枚举）、空调风/通风 `.VENTILATION.`、防排烟 `.EXHAUST.`、弱电 `.COMMUNICATION.`、强电 `.ELECTRICAL.`）并用 `IfcRelAssignsToGroup` 分组；`PredefinedType` 按系统映射需以 `export_ifc.py` 实际写出为准。
- 几何：由 `IfcRectangleProfileDef`/`IfcCircleProfileDef` + `IfcExtrudedAreaSolid` 或 `IfcSweptDiskSolid` 构成；竖向定位按第 3 节约定；风管/桥架截面围绕中心线；v2.7 管道扫掠半径用真实外径/2（无外径时退回 `diameter_mm/2`），立管为 `z1→z2` 竖向圆柱（高度=立管高度）。
- 属性：每个构件一个 `Pset_Glodon`（`GlodonCategory/GlodonDiscipline/GlodonSystem/RevitTypeName/StoreyId/StoreyName/ConcreteGrade/Material/RebarSummary/SourceSheet/SourceTitle/Confidence/ExportNote`）；v2.8 增 `ConcreteDurability/ConcreteType/ConcreteMix/ConcreteGradeSource/ConcreteCover_mm/WallMemberType/RebarLongitudinalGrade/RebarStirrupGrade/RebarTieGrade/RebarSummary`；v2.7 管道/配管/阀门额外写入 `Subsystem/PipeType/Connection/DiameterLabel/DN_mm/OuterDiameter_mm/WallThickness_mm/IsRiser/RiserBaseZ/RiserTopZ/RiserHeight_m/SpansStoreys/ConduitType/Wires`（空值不写或写空串，以 `export_ifc.py` 为准）；另有一个 `IfcElementQuantity`（`NetVolume/FormworkArea/RebarWeight/Length/SurfaceArea/Weight/Count`，只写非零项）。
- 钢筋（v2.8）：`IfcReinforcingBar.PredefinedType` 区分 `.MAIN.`（柱角筋/B边/H边或全部纵筋汇总、梁纵筋）、`.RING.`（柱箍筋、节点区箍筋）、`.SHEAR.`（剪力墙双面竖向/水平分布筋）、`.LIGATURE.`（柱拉筋、墙梅花/双向拉筋）；复杂综合楼共 3270 个（MAIN 2088 / RING 444 / SHEAR 396 / LIGATURE 342），代表性根数按抽样可视化，完整数量以工程量表为准。钢筋材质按牌号生成（`HRB400 钢筋` 等），混凝土材质按 `强度等级 + 抗渗` 生成（`C35 P8 混凝土`、`C40 混凝土` 等）；其余钢筋以 `RebarSummary`/`RebarWeight` 表达，完整明细在 `rebar_schedule.csv`。
- Revit 桥接：`export_revit_bridge.py` 另生成 `revit_handoff/`（`revit_import.ifc`、逐构件映射 CSV、IFC 类映射 CSV、逐步导入指南、预检 JSON/MD）。
- `GlobalId` 由 `uuid5` 压缩为 22 位 IFC 字符生成，同一构件稳定可复现。
