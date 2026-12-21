---
name: cad-building-modeler
description: 从整套建筑 CAD 图纸（经 cad-drawing-segmenter 分类分割）先做图纸范围门控/误判拦截，再生成参数化三维建筑模型并导出算量成果：区分框架柱/构造柱/暗柱/端柱、框架梁/屋面框架梁/非框架梁/连梁/基础梁、现浇板/楼梯、剪力墙/砌体墙、独立基础/承台/桩、门窗、钢筋，以及给排水/消防/暖通/电气管道、风管、桥架、配管、设备。v2.7 安装专业按 DN/De/dn/Φ×t 识别管径，按 PP-R/PVC-U/镀锌钢管/焊接钢管/PC/JDG/KBG/SC 等识别管材与连接方式，并将平面图立管圆圈+编号与系统图起终标高/规格合并成跨层立管。输出 Revit 友好 IFC4 模型与 `revit_handoff/` 桥接包、逐层 GTJ + 逐层逐专业 GQI 的 `glodon_cad/` 图纸包与识别前格式自检（Revit「文件→打开→IFC」→ 另存 .rvt → 广联达BIM算量 / Revit to GFC for GQI 导出 GFC → GTJ/GQI 导入）、广联达 GTJ/GQI 分层导入 DXF、GTJ/GQI 构件明细 CSV+Excel、钢筋明细、三维示意 DXF、GTJ/GQI 风格三维预览图（`preview_gtj.png`/`preview_gqi.png`）、自然语言算量报告。支持读取 TEXT/MTEXT 与 INSERT 块属性并输出 CAD 读取画像；v2.8 土建柱/墙专项：解析 22G101-1 柱平法（角筋、B/H 边中部筋、全部纵筋、箍筋肢数、节点区箍筋、拉筋）、剪力墙身表（水平/竖向分布筋、拉筋间距与梅花/双向）、结构总说明（C15~C80、P/F 抗渗抗冻、现浇/预制、预拌商品、保护层、抗震等级、锚固查表），区分框架柱/构造柱/暗柱（AZ）/端柱（DZ）/约束（YBZ）与构造（GBZ）边缘构件，输出 gtj_column_rebar_table.csv、gtj_wall_rebar_table.csv、gtj_concrete_grades.csv、gtj_civil_workbook.xlsx，IFC 含柱/墙内部 IfcReinforcingBar 与 Pset_Glodon 土建属性。用于“CAD→建筑模型→Revit→广联达算量/工程量核对”场景。
---

# cad-building-modeler（v2.8.0）

> 配套技能：`cad-drawing-segmenter`（v1.3.0，同一插件仓库）先把整套 CAD 按图框/楼层/专业/图种切成单张图并建立系统图↔大样图↔平面图关联；本技能负责把分类后的图纸变成**可算量、可交换的参数化建筑模型**。

## 何时使用

- 用户要把建筑/结构/安装 CAD 图纸变成完整三维模型，并希望导入 **广联达 GTJ（土建计量）/ GQI（安装计量）**；
- 用户要区分构件种类与结构类型（如框架柱 vs 构造柱，框架梁 vs 屋面框架梁/连梁/基础梁，剪力墙 vs 砌体墙，现浇板 vs 楼梯，独立基础 vs 承台/桩），并要工程量（混凝土/模板/钢筋/砌体/管道风管长度）；
- 用户电脑上有 **Revit**，要求生成的模型能先导入 Revit，再导入广联达 GTJ/GQI；
- 用户要做“图纸 → 构件参数 → 算量核对”，或要把 IFC 模型交给 Revit/BIMMAKE 后再走广联达官方 GFC 通道；
- 用户提到 B 站 AI 算量平台/建模方式时：借鉴其“CAD 图纸分类 → 按专业分智能体识别 → 组装三维模型/校核 → 清单式输出”的流程，但**不冒充该平台**，也不伪造其未公开的文件格式。

## 先看结论：怎么真正进广联达

广联达原生工程文件 `.GTJ` / `.GQI` / `.gfc2` / `.gshmd` 是**闭源格式**，官方没有公开写入 SDK；当前环境是 Linux，也没有广联达客户端。因此本技能**不伪造原生二进制文件**，而是输出三条官方可落地的路径（详见 `references/glodon-import.md` 与输出包里的 `glodon/glodon_import_guide.md`）：

| 路径 | 文件 | 做法 | 适用 |
|---|---|---|---|
| **A. 直接添加图纸**（最快） | `glodon_cad/GTJ-<楼层>.dxf`、`glodon_cad/GQI-<楼层>-<专业>.dxf`（另有全楼层汇总 `glodon_cad_import.dxf`） | GTJ 在对应楼层「添加图纸」导入单层 `GTJ-*.dxf` → 提取轴网/柱/墙/门窗/梁/板/基础；GQI 在对应楼层、对应专业导入单层单专业 `GQI-*.dxf` → 给排水/暖通/电气/消防/消防电识别 | 无 Revit、只要 GTJ/GQI |
| **B. Revit → GTJ（完整三维）** | `revit_handoff/revit_import.ifc` | Revit「文件 → 打开 → IFC」打开（不要用链接 IFC）→ 另存 `.rvt` → `广联达BIM算量` 选项卡：工程设置→楼层转化→构件转化→导出 GFC → GTJ 左上角 T → 导入 → 导入 GFC | 有 Revit，要完整三维/土建/钢筋 |
| **C. Revit → GQI（安装三维）** | `revit_handoff/revit_import.ifc` | Revit 安装 `Revit to GFC for GQI` → 导出安装计量文件 `.gfc` → GQI「导入Revit三维实体 / 导入GFC」 | 有 Revit，要安装三维 |
| **D. 安装联动** | GTJ → `.gshmd` | GTJ 左上角 T → 导出 `gshmd` → GQI「导入土建模型」；也可用路径 A 的 `GQI-*` 图层 | 土建+安装联动 |

> **v2.1.0** 起 IFC 针对 Revit 增强：中文 STEP 转义、`IfcXxxType` 类型名（如 `框架柱 KZ1`）、`IfcMaterial`、墙体 `IfcOpeningElement` 洞口、`IfcDistributionSystem` 机电系统、标准 MEP IFC 类。
>
> **v2.2.0** 新增：① 复杂图纸动态楼层（支持 `基础层/1层/…/屋面层`，基础层 `BASE` 独立建模）；② 逐层 `glodon_cad/` 包（每层一张 GTJ 图、GQI 按给排水/暖通/电气/消防/消防电拆文件）；③ GTJ 标准标注（梁平法集中标注 `KL1(1) 300×700` / `C8@100/200(2)` / `4C25;6C25`、板 `LB1 h=120`、门窗闭合洞口矩形、桩 `D600 L12000`）与 GQI 分系统图层；④ `glodon_audit.py` 对每个 DXF 做 ezdxf audit、图层/标注/标签逐项核对，输出 `glodon/glodon_recognition_check.md`；⑤ 63 张四层框架-剪力墙综合楼复杂验证用例（`tests/test_complex_building.py`）。
>
> **v2.3.0** 参考 B 站 CAD 识别/建模公开做法优化识别准确率与效率：
> - **提取准确率**（`cad_extract.py`）：文本归一化（全角/`*`/`x`/`%%132`）；真实中文图层别名角色推断；**多行梁集中标注聚类**（首行 `KL1(2A) 300×700` + 箍筋/纵筋/侧面筋续行）；**梁原位标注**单独图层挂接不覆盖集中标注；**无 `@轴号` 坐标推断**（点→最近轴网交点、梁/墙/管线→最近轴线段、板→柱网区格、门窗→最近宿主墙）；**楼层表解析**优先于墙高推断；柱别名 `GHJ/YBZ/GBZ/AZ`→暗柱、`DZ`→端柱、`GZ`→构造柱；统计 `recognition_method/confidence/multiline_clusters/original_annotations/floor_table_rows`。
> - **建模效率**（`model_builder.py`/`export_revit_bridge.py`）：默认 IFC 快速校验（`express_rules=False`），`--strict-ifc` 才跑完整 EXPRESS；校验结果按 IFC SHA-256 缓存（`~/.cache/cad-building-modeler/ifc_checks/`，可用 `CAD_MODELER_IFC_CACHE_DIR` 改写）。复杂 63 张模型阶段约 **11.68 s → 5.87 s**（−50%）；报告明确标注校验模式，不把快速模式写成 EXPRESS。
> - **新增 11 张真实施工图风格验证图**（`scripts/make_realworld_building_dxf.py`，26 构件、未匹配 0、19 类）与 `tests/test_realworld_recognition.py` 8 项；`scripts/benchmark_v23.py`（仓库根）可复现耗时/识别统计。
> - 已用 `ifcopenshell` 对示例运行完整 IFC4 schema + EXPRESS 校验（0 错误），DXF 用 ezdxf 审计（0 错误）；**尚未在 Windows Revit/广联达客户端实测**，导入后请按 `revit_handoff/revit_glodon_import_guide.md` 与 `glodon/glodon_import_guide.md` 的核对清单人工复核。

> **v2.8.0 安装专业识图/建模增强（管径 · 管材 · 连接方式 · 立管）**：单一规则真源 `scripts/mep_rules.py`，参考广联达 GQI2021/GQI2026 水系统图、布置立管/变径立管、设计说明信息、给排水 AI 一键识别公开帮助与 19S406 等图集：
> - **管径体系**：解析 `DN`（公称直径）、`De`（塑料管公称外径）、`dn`（外径）、`Φ/D×t`（外径×壁厚）四类写法；给水 PP-R `DN50→外径63`、`De32→DN25/外径32`，排水 PVC-U `De110→dn110/外径110`、`De75→dn75/外径75`，镀锌钢管 `DN65=Φ76.1×4.0`、`DN150=Φ168.3×5.0`，焊接钢管 `DN80=Φ88.9×4.0`；电气管 `PC/JDG/KBG/SC/MT/FPC` 单独走配管规则（PC 阻燃塑料管套管粘接、JDG 紧定、KBG 扣压、SC 焊接钢管等）。修复 `Φ` 被误归一为 `C` 的 bug：管道 `Φ108×4` 保留外径，配筋 `4Φ25→4C25`、`Φ8@200→C8@200` 保持。
> - **管材与连接**：20 种管材/导管目录，按系统+规格自动定材质与连接方式（PP-R 热熔、PVC-U 胶粘、镀锌钢管 ≤DN100 螺纹 / >DN100 沟槽、焊接钢管 ≤DN32 螺纹 / >DN32 焊接）；原图显式材质/连接标注（中文名或类型键均可）优先覆盖默认值；阀门继承同系统管道管材/连接/管径。
> - **立管**：平面图识别圆圈+编号+规格（`WL-1 De110 排水用PVC-U 立管 @B3`），系统图识别竖向起终标高式参数（`JL-1 DN50 0.000~15.000 立管`，拒绝 `水平管` 与 `系统示意`）；同名立管合并为单根跨层立管（`is_riser/riser_source/spans_storeys/riser_grid`），只有单侧来源时如实标“仅平面标记/缺平面标记”并进 warning，不冒充双侧对应。
> - **模型/算量/IFC/Revit**：`model_schema.py` 新增 热水管道/中水管道/采暖管道 类别与安装字段；`quantities.py` 表面积按真实外径、钢管重量按 `0.02466×(D外−t)×t×L`（非钢管为 0），新增 `mep_by_pipe_type`/`mep_by_connection`；`export_ifc.py` 用中文管材名（`给水用PP-R`/`排水用PVC-U`/`镀锌钢管`/`PC阻燃塑料管` 等）作 `IfcMaterial`，管道按外径扫掠、立管为竖向圆柱，`Pset_Glodon` 写入 `Subsystem/PipeType/Connection/DiameterLabel/DN_mm/OuterDiameter_mm/WallThickness_mm/IsRiser/RiserBaseZ/RiserTopZ/RiserHeight_m/SpansStoreys/ConduitType/Wires`；`export_revit_bridge.py` 新增对应列与指南 4.3 核对节。
> - **GQI 落地包**：`export_dxf.py` 水平管保留原图管径标注，立管在平面画 r=120 圆+`编号 管径 立管`+`立管 H=...m`，并新增 `glodon_cad/gqi_system/GQI-系统图-<专业>.dxf`（竖线=起终标高差、顶部圆、`编号 管径 起~终 立管`）；`export_glodon.py` 的 `gqi_components.csv` 扩为 35 列（新增 管材种类/连接方式/原图管径标注/管径体系/DN/外径/壁厚/管道形式/是否立管/起终标高/立管高度/服务楼层/穿线根数/线缆规格 等），新增 `gqi_riser_table.csv`、`gqi_pipe_schedule.csv`、`gqi_design_notes.csv`、`gqi_mep_rules.csv` 与 `gqi_mep_workbook.xlsx`（4 表），原 `glodon_workbook.xlsx` 保持 4 张表不变；`glodon_import_guide.md` 增补设计说明信息→系统图立管→平面圆布置→水平管→阀门的 GQI 流程与 v2.7 专项表；`glodon_audit.py` 增加跨层立管平面圆/系统图/专项表/安装属性全量自检。
> - **验证**：新增 `tests/test_mep_v27.py` 7 项；复杂 63 张图纸实跑 480 构件、7 根立管全部平面+系统图合并（`JL-1 DN50 给水用PP-R 热熔`、`JL-2 De32→DN25`、`WL-1 De110 PVC-U 胶粘`、`WL-2 De75`、`XL-1 DN150 镀锌钢管 沟槽`、`XL-2 DN65 螺纹`、`KT-1 DN80 焊接钢管 焊接`），`glodon_audit ok=True`、0 failures/0 warnings，`gqi_risers_checked=7 / merged=7 / pipe_attr_missing=0 / system_dxf_files=3 / system_dxf_errors=0`；5 个示例重生成并 `--strict-ifc` 复检；合计 **78 项测试通过**。**未在 Windows Revit/GTJ/GQI 客户端实际点击导入**，静态自检不能替代客户端实测。

> **v2.8.0 土建柱/墙内部钢筋与混凝土专项（22G101-1 / GB50010-2010(2015年版) / 广联达 GTJ 公开帮助）**：规则单一真源 `scripts/civil_rules.py`
> - **柱**：`parse_column_rebar` 拆解 `角筋4C25 B边2C20 H边2C20 箍筋C8@100/200(2)`，支持 `全部纵筋`、复合箍 `(4×4)`、节点区箍筋 `节点区C12@100(4×4)`、拉筋 `C6@400`；`parse_wall_edge_member_type` 识别 AZ/DZ/YBZ/GBZ 并标出约束/构造边缘构件；柱类别保留框架柱/构造柱/暗柱/端柱。
> - **剪力墙**：`parse_wall_rebar` 读水平/竖向分布筋、`C6@600×600(梅花)`、`C8@600×600(双向)`、未注明（默认矩形并写复核提示）；拉筋根数按墙净面积/(sx·sy)×(梅花2.0/双向1.0) 估算；墙表列同层暗柱/端柱。
> - **混凝土**：`parse_concrete_notes` 从结构总说明读 C15~C80、`C35(P8)`/`C35P8` 抗渗、抗冻 F、现浇/预制、预拌商品/现场搅拌、保护层、楼层强度表；`resolve_concrete` 优先级为原位标注 > 分层专项 > 构件专项（圈梁/过梁/构造柱 C25、框架柱 C40）> 通用说明 > 默认 C30；工程量 `concrete_by_grade` 按 `等级 + 抗渗` 分桶，`civil_summary.concrete_grades` 仅列纯强度等级。
> - **算量**：`quantities.py` 柱纵筋/箍筋/节点区箍筋/拉筋逐项公式；锚固按 `LAB_TABLE`/`SEISMIC_FACTOR` 查表；箍筋加密区 `max(Hn/6,hc,500mm)` 并用容差取整（`floor(x/spacing+1e-9)+1`，避免 0.6/0.1 浮点少一根）；节点区箍筋按 0.5m 高、复合箍 (4×4) 展开；墙分布筋与拉筋公式写入 `quantities.json`。
> - **导出**：`export_ifc.py` 新增柱/墙内部钢筋实体（`IfcReinforcingBar` PredefinedType `.MAIN./.RING./.SHEAR./.LIGATURE.`）与 `C25/C30/C35/C35 P8/C40 混凝土`、`HRB400 钢筋` 材质，`Pset_Glodon` 增 `ConcreteDurability/ConcreteType/ConcreteGradeSource/ConcreteCover_mm/WallMemberType/RebarSummary` 等；`export_glodon.py` 新增 6 个土建专项 CSV 与 6 表 `gtj_civil_workbook.xlsx`；`export_revit_bridge.py` 映射表增 6 列与指南 4.4 节；`report.md` 增 6.6 节；`glodon_audit.py` 校验 84 柱/9 墙/16 混凝土等级行及 6 个工作表。
> - **验证**：`tests/test_civil_v28.py` 15 项（规则单测 + 63 张复杂综合楼全链路 9 项），全套 93 项通过；示例全量重生成至 v2.8.0（`--strict-ifc` 0 错误、`glodon_audit` 0 errors）。
> - **边界**：节点区箍筋高度 0.5m、拉筋/墙拉筋根数为估算；墙水平筋计入边缘构件体积配箍率、柱箍筋隔一布一高版本格式仅导出提示不默认计入；不伪造 `.GTJ/.GQI/.gfc2/.gshmd`，GTJ/GQI 客户端导入需在 Windows 实测复核。

> **v2.6.0** 对照 B 站/抖音公开的 GTJ、GQI 建模成品画面做三项优化：
> - **CAD 读取增强**（`cad_extract.py`）：新增 `_iter_text_entities` 读取 `INSERT` 块参照的 `ATTRIB` 属性文字（0 层属性继承 INSERT 图层，隐藏属性跳过；轴网解析同步支持块属性）；新增 `cad_reading_profile` 统计实体/图层/块/属性文字数，写入 `meta.extraction.recognition.reading_profile` 与 `report.md`「CAD 读取画像」。
> - **GTJ/GQI 风格视图**（`render_views.py`）：`preview_gtj.png`（深色 GTJ 风格：柱紫/梁黄/板粉/墙橙/门窗蓝/基础绿/桩蓝，带轴网，整楼三维）、`preview_gqi.png`（深色 GQI 风格：给水/排水/消防/暖通/电气分色，风管矩形实体、设备/阀门盒体、建筑淡参照）、`preview.png`（浅色双联）；均由 `model.json` 同源渲染，**不是广联达客户端截图**。
> - **广联达识别对照**：`glodon_cad/layer_mapping.csv`（图层→构件→识别命令→备注）；`glodon/glodon_import_guide.md` 增加 GTJ 成品特征与“轴网→柱→墙→门窗→梁→板→基础”识别顺序、GQI 专业分层与“实体模型”校验说明；`glodon_bridge.json` 登记预览图与图层映射表。
> - **验证**：`tests/test_cad_reading_and_views.py` 6 项；全部示例重生成至 v2.6.0（`--strict-ifc` 0 错误、广联达静态自检通过）；合计 **71 项测试通过**。
> **v2.5.0** 新增 **识图知识库桥接（`kb_bridge.py`）**：把 WorkBuddy「CAD 图纸知识库」类前置识图技能的产出（DWG/DXF → 构件条目 SQLite + Markdown Wiki）接成建模输入，而不是另起一套建模：
> - `kb_bridge.py --kb <知识库目录或.sqlite> --out ./kb_import`：自动探查 SQLite 表/列，识别含构件类别/名称的构件表；支持直接几何列、bbox、`geometry/attributes/properties` JSON；读取同目录 `*.md` Wiki 标题/摘要生成 `comprehension.md`；输出 `knowledge_spec.json`（即 `cad-building-modeler` 的 model_spec，可直接交给 `model_builder.py --spec`）。
> - **显式几何才建模**：类别映射到 `CATEGORY_MAP`（KZ/GZ/AZ/DZ、KL/WKL/L/LL/JCL、LB、MQ/Q、M/JL/KT/ZJF 等前缀 + 中文类别词）；只接受显式坐标/端点/截面/直径（可解析 `300×700`、`h=120`、`DN100`、`M1021` 等标注），缺几何或缺类别不编造，进入 `kb_digest.json` 的 `unresolved_samples` 与 `comprehension.md` 待补全表。
> - **单位与楼层**：按表统计自动识别 mm→m（坐标绝对值 >200 或尺寸中位数 >20 → ×0.001；标高/竖向 z 单独按 |z|>200 视为 mm），读取知识库 `storeys/floor` 表标高/层高；无楼层表时采用默认假设并明确警告；柱/墙缺省高度取所在楼层高并记录假设。
> - **handoff JSON**：`--handoff <model_spec.json>` 可把人工或 AI 按 `references/model-schema.md` 补全后的标准 `storeys + elements` JSON 直接校验透传；`model_builder.py --spec kb_import/knowledge_spec.json --out out` 继续走范围门控→建模→Revit IFC4→GTJ/GQI 桥接，报告新增“识图知识库桥接（CAD Knowledge Base → model_spec）”来源块。
> - **验证**：`make_kb_bridge_demo.py` 合成 SQLite（13 行，含 JSON geometry、mm 平面 + m 标高混合、楼层表）+ Wiki → **11 个构件、10 类、2 行待补全（未映射类别 1 / 缺截面 1）**；柱/梁/板/墙/门窗/给水管道/风管/配电箱均进入模型；GTJ F1/F2 与 GQI 给排水/暖通/电气静态自检通过、IFC 0 校验错误。`tests/test_kb_bridge.py` 7 项；全部测试合计 **65 项通过**（58 + 7）。
> - **边界**：公开的 WorkBuddy 分享页（`skill_2124778957772251136`，v1.0.0）只提供技能说明，没有 SQLite 表结构与技能包；桥接按常见列名自动探查并支持 handoff JSON，真实技能输出的表结构需拿到实际知识库后再回归验证，不能假定字段完全一致。
>
> **v2.4.0** 按 B 站 `BV1AAkpzZEJb` 简介的 CAD 应用做法（116,312 图元/72 张内装子图、按图层语义归类、发现误判改规则重跑、楼梯图 682 柱归零、识别量≠工程量）新增**图纸范围门控 + 误判拦截可追溯**：
> - **图种/图名门控**（`_sheet_scope`）：内装子图（内装/天花/铺装/家具/立面）、楼梯/节点详图、大样图、门窗表、结构总说明不产出主模型构件；柱/梁/板/基础平面只接收匹配角色，跨图种混入的门/板/柱/墙/管道标注被拦截。
> - **系统图限制**：系统图仅保留带轴线/标高差的竖向立管与设备，拒绝水平管段与“系统示意”文字；只有设备的消防 GQI 文件不再被静态自检误报缺 `GQI-消防` 图层。
> - **图层语义 + 文字回退**：内装/详图/说明图层返回 `ignore` 哨兵；`GTJ-墙柱`、梁板混层、`0`/`平法标注` 未知图层按标注语法保守回退（柱/墙/梁/板）；层高推断只读取允许墙体角色的图种。
> - **可追溯**：`meta.extraction.recognition.sheet_scope`（`skipped_sheets/restricted_sheets/rejected_labels/rejected_by_scope/rejected_by_role/rejected_samples/text_inferred_roles/ambiguous_layer_texts/ignored_layer_texts`）；`report.md` 第九章“识别质量与误判拦截（图纸范围门控）”并提示识别量≠工程量。
> - **验证**：`make_scope_guard_dxf.py` 26 张（土建 10 + 安装 6 + 内装/详图/系统图/门窗表陷阱 10）→ **35 构件、未匹配 0、22 类**；拦截 **60 条**（内装 24、楼梯/节点详图 25、跨图种 6、系统图水平段 4、总说明 1），楼梯详图 12 个柱标注归零；`tests/test_scope_guard.py` 8 项；示例 `examples/scope_guard_building_demo/`；基准 `scripts/benchmark_v24.py`；全部测试 **58 项通过**（含原 50 项）。

## 标准流程（对应 AI 算量平台建模方式）

0. **（可选）前置识图知识库**：若环境中有 WorkBuddy「CAD 图纸知识库」类技能，先用它把 DWG/DXF 读成构件条目 SQLite + Markdown Wiki；再 `kb_bridge.py --kb <知识库目录或.sqlite> --out ./kb_import` 得到 `knowledge_spec.json` / `comprehension.md` / `kb_digest.json`，直接 `model_builder.py --spec ./kb_import/knowledge_spec.json --out out` 建模；缺几何/类别未映射的记录按 `comprehension.md` 补全为 handoff JSON 后再导入。没有该技能时跳过本步，走下面 1–2 的 DXF 规则提取。
1. **图纸分类**：`cad-drawing-segmenter.py --input 整套图.dxf --out seg_out`  
   得到 `segments/*.dxf`、`result.json`、`relations.json`；系统图/平面图/大样图关联和安装三图对应链已在 `relations.json`。
2. **构件识别 → `model.json`**：
   - 演示/标准标注语法：`cad_extract.py --segment-dir seg_out --out model_spec.json`；
   - 真实施工图：由 AI 按 `adapters/prompt/model-extraction-prompt.md` 阅读分割后的逐张图纸（图形 + 文字 + 系统图/平面图/大样图关系），输出同结构 `model.json`（坐标用米，详见 `references/model-schema.md`）。
3. **规则校核**：`validate_model` 校验楼层 id、构件 id 唯一、`category` 属于内置结构类型表、洞口 `host_id` 存在；不可识别标注进入 `meta.extraction.unmatched`。
4. **三维建模与算量**：`model_builder.py` 计算逐构件工程量（每个数都有 `formulas`），输出 Revit 友好 IFC4、`revit_handoff/` 桥接包、广联达分层 DXF、三维示意 DXF、`glodon/` 桥接包、报告、预览图。
5. **导入 Revit 与广联达**：
   - Revit：`文件 → 打开 → IFC 选项` 检查类映射 → `文件 → 打开 → IFC` 打开 `revit_handoff/revit_import.ifc` → 另存为 `.rvt`；
   - GTJ：`广联达BIM算量` 选项卡登录 → 工程设置 → 楼层转化 → 构件转化（对照 `revit_handoff/revit_type_mapping.csv`）→ 构件楼层归属 → 导出 GFC → GTJ 左上角 T → 导入 → 导入 GFC；
   - GQI：安装 `Revit to GFC for GQI` → 导出安装计量文件 `.gfc` → GQI「导入Revit三维实体 / 导入GFC」；或路径 A/D。
   - 详见 `revit_handoff/revit_glodon_import_guide.md`；算量差异逐项对账（GTJ/GQI 内置规则优先）。

## 快速开始（演示：两层框架 + 基础层，23 张图纸）

```bash
# 1) 生成 23 张演示图纸并分割
python3 skills/cad-building-modeler/scripts/make_demo_building_dxf.py --out /tmp/demo_building.dxf
python3 skills/cad-drawing-segmenter/scripts/cad_segmenter.py --input /tmp/demo_building.dxf --out /tmp/building_seg_out --quiet

# 2) 一键从分割目录提取构件并生成模型（推荐）
python3 skills/cad-building-modeler/scripts/model_builder.py --segment-dir /tmp/building_seg_out --out /tmp/building_out

# 或分步：
python3 skills/cad-building-modeler/scripts/cad_extract.py --segment-dir /tmp/building_seg_out --out /tmp/model_spec.json
python3 skills/cad-building-modeler/scripts/model_builder.py --spec /tmp/model_spec.json --out /tmp/building_out

# 3) 单独重建 Revit 桥接包（通常 model_builder 已自动生成）
python3 skills/cad-building-modeler/scripts/export_revit_bridge.py --model /tmp/building_out/model.json --out /tmp/building_out

# 4) 测试
python3 tests/test_model_builder.py    # 8 项（v2.4 演示模型/Revit/广联达包）
python3 tests/test_complex_building.py # 5 项（63 张复杂综合楼端到端验证）
python3 tests/test_realworld_recognition.py # 8 项（11 张真实施工图风格/脏数据验证）
python3 tests/test_scope_guard.py      # 8 项（26 张图纸范围门控/误判拦截验证）
python3 tests/test_kb_bridge.py        # 7 项（识图知识库 SQLite+Wiki 桥接→建模验证）
python3 tests/test_cad_reading_and_views.py # 6 项（v2.6 块属性识图/读取画像/GTJ-GQI 视图/图层映射）
python3 tests/test_mep_v27.py          # 7 项（v2.7 管径/管材/连接方式/立管合并/GQI 专项表）
python3 tests/test_segmenter.py        # 29 项（原能力回归）
python3 scripts/benchmark_v24.py       # 可选：复现 v2.4 耗时/识别统计基准（合计 78 项测试通过）
```

实测演示输出（`examples/building_demo/`）：23 张图纸全部正确分类；楼层 `BASE -1.8/1.8`、`F1 0.0/3.6`、`F2 3.6/3.6`；提取 150 个构件、未匹配标注 0；土建/建筑 109 个（框架柱 24、框架梁 17、屋面框架梁 17、基础梁 5、现浇板 12、独立基础 12、剪力墙 2、砌体墙 8、门 4、窗 6、楼梯 2），安装 41 个；混凝土 122.484 m³、砌体 47.658 m³、模板 1310.98 m²、钢筋 15303.774 kg、安装长度 572.2 m；IFC 含 458 个 `IfcReinforcingBar` 实体，ifcopenshell 校验 0 错误；`glodon_cad/` 含 3 个单层 GTJ 文件 + 8 个单层单专业 GQI 文件，审计全部通过。

**复杂验证（`examples/complex_building_demo/`，63 张图纸）**：四层框架-剪力墙综合楼（5×4 轴网，18.0×12.6 m），建筑 5 张、结构 16 张、安装 42 张；楼层 `BASE -1.8/1.8`、`F1 0.0/4.2`、`F2 4.2/3.6`、`F3 7.8/3.6`、`F4 11.4/3.6`、`RF 15.0/3.0`；提取 **480 个构件、未匹配 0**，覆盖 **38 种构件类别**（筏板/条形/独立基础、承台、桩、6 类梁、3 类柱、板/悬挑板、剪力墙/砌体墙、门/窗、楼梯；给排水/排水/消防/空调水/空调风/防排烟/通风/强电/弱电/火灾报警管线与设备、阀门）；`glodon_cad/` 含 **6 个单层 GTJ 文件**（BASE/F1/F2/F3/F4/RF）+ **20 个单层单专业 GQI 文件**（F1~F4 × 5 专业）；134 根梁/基础梁集中标注全覆盖，119 个 GQI 构件标签 0 缺失，全部 DXF audit 0 错误。**v2.7 安装复核**：7 根立管（`JL-1/JL-2/WL-1/WL-2/XL-1/XL-2/KT-1`）全部由平面圆圈+系统图范围式参数合并，`glodon_cad/gqi_system/` 生成给排水/消防/暖通 3 张系统示意图，新增 `gqi_riser_table.csv` 7 行、`gqi_pipe_schedule.csv` 9 行、`gqi_design_notes.csv` 5 行、`gqi_mep_rules.csv` 与 `gqi_mep_workbook.xlsx`，安装属性缺失 0、立管平面圆/系统图错误 0。

**范围门控验证（`examples/scope_guard_building_demo/`，26 张图纸）**：`BASE -1.8/1.8、F1 0.0/4.2、F2 4.2/3.6`；提取 **35 个构件**（土建/建筑 22、安装 13）、未匹配 0、覆盖 **22 类**；跳过 11 张非主模型图、限制 3 张系统图，拦截 **60 条**误判标注；楼梯结构详图 12 个柱标注归零；系统图仅保留 `JL-1`、`AL1-WL`、`PY-2` 竖向立管与设备，`JL-9/JL-99/AL1-TR/PY-3` 水平段与详图 `JL-8` 全部拦截；GTJ 3 个 + GQI 4 个静态自检通过、IFC EXPRESS 0 错误。

## 输出文件

| 文件 | 内容 |
|---|---|
| `model.json` | 规范化参数模型（storeys / grids / elements，含来源图号与置信度） |
| `quantities.json` | 逐构件工程量、`formulas` 公式、按楼层/专业/结构类型汇总 |
| `building_model.ifc` | IFC4（Revit 友好）：IfcColumn/Beam/Slab/Wall/Footing/Pile/Stair/Door/Window + IfcReinforcingBar + IfcPipeSegment/DuctSegment/CableCarrierSegment/Valve/Fan/ElectricDistributionBoard + IfcXxxType 类型定义 + IfcMaterial + IfcOpeningElement 洞口 + IfcDistributionSystem + `Pset_Glodon` + IfcElementQuantity |
| `revit_handoff/revit_import.ifc` | 专供 Revit「文件→打开→IFC」的模型（与 `building_model.ifc` 相同） |
| `revit_handoff/revit_type_mapping.csv` | 150 个构件的「Revit类型名（如 框架柱 KZ1）→ IFC 类 → Revit 建议类别 → GTJ/GQI 去向 → 规格/材质」逐条对照表 |
| `revit_handoff/revit_ifc_class_map.csv` | IFC 类 → Revit 类别 → 广联达去向汇总 |
| `revit_handoff/revit_glodon_import_guide.md` | Revit 打开 IFC、GTJ 导入 GFC、GQI 导入 GFC 的详细逐步指南与常见问题 |
| `revit_handoff/revit_handoff.json` | 预检结果（IFC schema、`validation_mode`、`express_rules_checked`、错误数、命名检查、`ready_for_revit`）、文件清单 |
| `revit_handoff/revit_ifc_check.md` | 中文 IFC 预检报告（实体统计、类映射、警告） |
| `glodon_cad/GTJ-<楼层>.dxf` | **推荐 GTJ 识别文件**：每层一张（BASE/F1/…/RF），只含该层土建/建筑构件，原点为统一轴网、单位 mm；图层 `GTJ-轴网/柱边线/柱标注/梁边线/梁标注/板边线/板标注/墙边线/墙标注/基础/基础梁/门/窗/楼梯`；梁为多行平法集中标注 |
| `glodon_cad/GQI-<楼层>-<专业>.dxf` | **推荐 GQI 识别文件**：每层按给排水/暖通/电气/消防/消防电拆文件；图层 `GQI-给水/排水/消防/空调水/空调风/防排烟/通风/强电/弱电/火灾报警/配管/弱电配管/火灾报警配管/设备/阀门`；v2.7 水平管保留原图管径（DN/De/dn/Φ×t/PC/JDG/KBG），跨层立管在服务楼层均以 r=120 圆圈+`编号 规格 立管`+`立管 H=...m` 表示 |
| `glodon_cad/gqi_system/GQI-系统图-<专业>.dxf` | **v2.7 新增**：按给排水/消防/暖通输出的系统示意图（立管竖线=起终标高差、顶部圆、`编号 规格 起~终 立管`，楼层标高参考线在 `GTJ-轴网`），对应 GQI「水系统图」布置立管/核对起终标高 |
| `glodon_cad/glodon_cad_package.json` | 逐层逐专业文件清单、构件数、软件去向 |
| `glodon_cad/layer_mapping.csv` | 每图层→构件/对象→GTJ/GQI 建议识别命令→标注备注（v2.6 建表，v2.7 增补 管道水平段/立管圆圈/系统示意图/配管 PC·SC·JDG·KBG 行，导入时照表逐项核对） |
| `glodon_cad_import.dxf` | 全楼层汇总图（兼容旧流程；复杂工程建议优先用逐层文件） |
| `model_3d.dxf` | 三维示意 DXF（按专业与钢筋分层，非广联达原生格式） |
| `glodon/gtj_components.csv` | GTJ 构件表（楼层/构件类别/名称/截面/标高/配筋/体积/模板/钢筋量/来源图） |
| `glodon/gqi_components.csv` | GQI 安装构件表 35 列（专业/子系统/构件类型/规格/材质/管材种类/连接方式/原图管径标注/管径体系/DN/外径/壁厚/管道形式/是否立管/起终标高/立管高度/服务楼层/穿线根数/线缆规格/起终点/长度/表面积/数量） |
| `glodon/gqi_riser_table.csv` | **v2.7 新增**：立管表（系统编号/系统/立管名称/管材/规格/原图管径/DN/外径/壁厚/连接/起终标高/高度/服务楼层/平面标记/系统图立管/对应状态/轴网） |
| `glodon/gqi_pipe_schedule.csv` | **v2.7 新增**：GQI 管道规格与管材表（按系统/子系统/GQI 系统类型/管材/连接/管径体系聚合段数、水平/立管长度、GQI 新建构件建议名称） |
| `glodon/gqi_design_notes.csv` | **v2.7 新增**：设计说明建议（各系统材质、管径条件、连接方式、依据与建议文字） |
| `glodon/gqi_mep_rules.csv` | **v2.7 新增**：管材/导管规则目录（类型键、名称、默认连接、管径标注默认值、依据） |
| `glodon/gqi_mep_workbook.xlsx` | **v2.7 新增**：`GQI立管表`/`GQI管道规格与管材`/`GQI设计说明建议`/`GQI规则依据` 4 个工作表的专项工作簿（与 `glodon_workbook.xlsx` 分开） |
| `glodon/rebar_schedule.csv` | 钢筋明细（构件/钢筋项目/直径/重量） |
| `glodon/model_elements.csv` | 全部构件（含几何 JSON、配筋 JSON、来源与置信度） |
| `glodon/glodon_workbook.xlsx` | 上述四张表的 Excel 工作簿 |
| `glodon/glodon_bridge.json` | 机器可读清单（计数、映射、导入路径、`native_binary_written: false`） |
| `glodon/glodon_import_guide.md` | GTJ/GQI 逐步导入、楼层表、对账清单、边界 |
| `glodon/glodon_recognition_check.md` / `.json` | **识别前格式自检**：每个 GTJ/GQI DXF 的 audit 结果、图层/构件数、梁集中标注覆盖、逐构件标签对齐；性质是静态格式自检，不是 Windows 客户端实测 |
| `report.md` | 中文算量报告（概览、分类统计、楼层汇总、构件明细、钢筋、**第六章 安装专业汇总 v2.7**：按专业/子系统/构件类型、管材与连接方式、立管表、管道规格与管材表、设计说明建议；广联达路径、待复核、识别质量与误判拦截、口径） |
| `preview.png` | 浅色双联预览：左 GTJ 风格土建、右 GQI 风格安装（v2.6 起） |
| `preview_gtj.png` | 深色 GTJ 风格土建三维视图：分色构件+轴网+整楼（v2.6 新增） |
| `preview_gqi.png` | 深色 GQI 风格安装三维视图：分专业管线/风管/设备/阀门+建筑淡参照（v2.6 新增） |

## 支持的构件种类（`category`）

- **基础/桩**：独立基础、条形基础、筏板基础、桩、承台、基础梁；
- **柱**：框架柱、构造柱、暗柱、端柱；
- **梁**：框架梁、屋面框架梁、非框架梁、连梁、圈梁、过梁、基础梁；
- **板/楼梯**：现浇板、悬挑板、楼梯；
- **墙/门窗**：剪力墙、砌体墙、门、窗；
- **安装**：给水管道、排水管道、消防管道、空调水管道、热水管道、中水管道、采暖管道、空调风管、防排烟风管、通风风管、电缆桥架、电气配管、给水设备、消防设备、配电箱、弱电设备、消防电设备、暖通设备、阀门。管道构件按 v2.7 规则携带 `pipe_type/material_cn/connection/diameter_label/dn_mm/outer_diameter_mm/wall_thickness_mm`，立管另带 `is_riser/riser_source/spans_storeys/riser_grid` 与起终标高。

详细字段与每种构件的几何约定见 `references/model-schema.md`。

## 算量口径（全部显式可溯源）

- 混凝土 V = 截面面积 × 长度/高度；墙扣减同层宿主门窗洞口；砌体墙计 `masonry_m3` 不计混凝土；模板：柱周长×高、梁(2h+b)×L、板底+侧边、墙 2×L×H−2×洞口、基础侧周长×高。
- 钢筋：主筋 `count×d`、箍筋 `grade d@加密/非加密(肢数)`；纵筋长=构件长+2×35d；箍筋单根=2×[(b−2c)+(h−2c)]+2×11.9d+(肢数−2)×长边；kg/m=0.00617d²；柱端加密区 max(0.5m,H/6)，梁端 max(0.5m,1.5hb)。
- 安装：管道三维中心线长度；表面积按**真实外径** π·D外·L；钢管（镀锌/焊接/无缝/不锈钢）理论重量 0.02466×(D外−t)×t×L（非钢管为 0，不套用钢管理论重量）；风管展开面积 2×(w+h)×L（镀锌板 0.75mm 估重）；桥架/配管长度，配管默认 3 线（标注 `4根 WDZ-BYJ-3×2.5` 时按显式根数/线缆规格）；`quantities.json` 汇总 `mep_by_pipe_type` 与 `mep_by_connection`（段数/长度/立管数/立管长/表面积/重量）。
- 所有数字在 `quantities.json` 的 `by_element[id].formulas` 中带算式；最终结算以 **江西省2024清单计价规范、江西省2017定额** 及广联达 GTJ/GQI 内置规则为准。

## 脚本与文件

| 脚本 | 作用 |
|---|---|
| `scripts/kb_bridge.py` | **v2.5 识图知识库桥接**：SQLite（自动表/列探查）+ Markdown Wiki + handoff JSON → `knowledge_spec.json` / `comprehension.md` / `kb_digest.json`；只转录显式几何，缺项待补全 |
| `scripts/make_kb_bridge_demo.py` | 生成合成识图知识库演示（SQLite 13 行 + Wiki）用于桥接回归 |
| `scripts/mep_rules.py` | **v2.7 安装规则单一真源**：管径解析（DN/De/dn/Φ×t）、20 种管材/导管目录、系统细分、默认连接规则、立管平面/系统图解析与 `riser_rows/pipe_schedule_rows/design_note_rows` |
| `scripts/model_schema.py` | 构件分类表 `CATEGORY_MAP`、校验、几何约定、默认设置（v2.7 新增热水/中水/采暖管道与安装字段） |
| `scripts/quantities.py` | 钢筋解析、逐构件工程量与公式 |
| `scripts/cad_extract.py` | 从 `cad_segmenter` 输出目录提取 `model.json`（v2.3：归一化/多行梁聚类/无轴号坐标推断/原位标注/楼层表/端柱暗柱别名） |
| `scripts/model_builder.py` | 主入口：校验→算量→IFC/DXF/桥接包/报告/预览 |
| `scripts/export_ifc.py` | 自研 Revit 友好 IFC4 STEP 写出器（无 ifcopenshell 运行时依赖；中文转义/类型/材料/洞口/机电系统） |
| `scripts/export_revit_bridge.py` | 生成 `revit_handoff/`（Revit 打开用 IFC、逐构件映射表、逐步指南、IFC 预检报告与 JSON） |
| `scripts/export_dxf.py` | 广联达分层二维 DXF（v2.7 原样管径、立管圆圈+标注、系统示意图 `export_gqi_system_schematics`）、三维示意 DXF |
| `scripts/export_glodon.py` | GTJ/GQI CSV（v2.7 GQI 35 列 + 立管表/管道规格表/设计说明/规则依据 + `gqi_mep_workbook.xlsx`）、Excel、桥接 JSON、导入指南 |
| `scripts/make_demo_building_dxf.py` | 23 张两层建筑演示图纸生成器（含标准标注语法） |
| `scripts/make_complex_building_dxf.py` | 63 张四层框架-剪力墙综合楼复杂验证图纸生成器（建筑/结构/安装系统图） |
| `scripts/make_realworld_building_dxf.py` | 11 张“真实施工图风格（脏数据）”验证图纸生成器（非标准图层/多行梁标注/无轴号/全角/%%132/端柱暗柱/楼层表/给排水推断） |
| `scripts/glodon_audit.py` | 广联达图纸包静态识别审计（DXF audit、必需图层、梁集中标注、GQI 标签；v2.7 增加立管平面圆/系统示意图/安装属性/专项表自检） |
| `references/model-schema.md` | 数据字段、几何、配筋、GUID/单位 |
| `references/glodon-import.md` | 广联达格式支持事实、三条导入路径、v2.7 管径/管材/立管口径与核对、限制 |
| `adapters/prompt/model-extraction-prompt.md` | 给任意 AI 的“读分割图纸→输出 model.json”提示词 |

## 边界与注意事项

1. **自动提取语法与边界**：`cad_extract.py` 支持演示标准标注（如 `KZ1 500×500 4C25 C8@100/200(2) @A1`）与 v2.3 常见施工图风格（多行梁集中标注、无 `@轴号` 坐标推断、原位标注、全角/乘号/`%%132`、中文图层别名、楼层表、暗柱/端柱别名；见 11 张真实风格验证图）。但它仍是**文字+轴网坐标规则引擎**，不读取梁/墙几何边线；异形平面、无轴网、编号重复或未注明楼层的图纸可能漏识/位置不准，低置信度项必须人工复核，必要时用 AI 提取提示词产出 `model_spec.json`。
2. **模型精度**：参数化直棱柱/圆柱模型，不处理异形梁板、斜屋面、曲面、复杂节点；墙体洞口仅扣宿主门洞窗洞；板/梁重叠未做自动扣减（与 GTJ 的扣减规则不同，差异需在 GTJ 中复核）。
3. **配筋**：是估算/核对口径，不做钢筋翻样、搭接分区、弯起筋、拉筋、措施筋；IFC 物理钢筋只展示柱/梁主要纵筋，完整钢筋信息在 `rebar_schedule.csv` 与 `Pset_Glodon/RebarSummary`。
4. **Revit 与广联达**：没有 Windows Revit/GTJ/GQI 客户端实测；`glodon_recognition_check` 是静态格式自检（DXF 结构、图层、标注语法），只能证明文件“按公开帮助格式准备就绪”，不能替代在 GTJ/GQI 中实际点选识别，不承诺“导入即 100% 正确”；Revit 插件 `广联达BIM算量`、`Revit to GFC for GQI` 的可用性与版本相关（公开帮助常见支持 Revit 2015–2023），请先在 G+工作台→软件管家确认；IFC 走 GFC 的保真度取决于 Revit/样板/广联达插件版本。`.GTJ/.GQI/.gfc2/.gshmd` 不会生成。IFC 默认只做 schema/基础规则快速校验，需要 EXPRESS 时在 `model_builder.py`/`export_revit_bridge.py` 加 `--strict-ifc`；结果按 IFC 哈希缓存，报告会如实写校验模式。
5. **识图知识库桥接边界（v2.5）**：`kb_bridge.py` 只做“结构化转录 + 单位/楼层/类别映射 + 待补全记录”，不替代前置识图技能的 DWG 解析；公开分享页未提供 WorkBuddy 技能包的 SQLite 表结构/源码，自动探查覆盖常见列名与 JSON 几何，真实技能包接入后仍需用实际数据库做一次回归；缺少坐标/端点/截面/直径的条目不会进入模型，禁止把知识库记录数当构件数或工程量。
6. **参考来源**：B 站 `BV1FJs46rEHd`（Rudy的数字分身「AI 自动算量建模完整演示」）及同账号的 `BV1wdkSzTEJK`、`BV1s4mfz1Ek5` 展示的是其 AI 算量平台的流程（CAD 分类、多专业并行识别、自建三维模型、导出清单）；v2.3 另参考 B 站 BIMMAKE CAD 识别 `av523708486`、柱大样 `BV1se411d7CP`、建模顺序 `BV1fy4y1d7nh`、梁标注提取 `av50040414`、同名梁/跨号 `BV15N411T7Qq`、ArchFlow `BV1RDNV6VEyG`、图框分割 `BV1ue4BeEEnm`，以及 GTJ2025 板识别帮助与广联达 CAD 翻模顺序公开文章。本技能只借鉴流程与操作要点，不复刻其软件，也不声称与其有合作。v2.4 参考 `BV1AAkpzZEJb`（元知同学《我把CAD图纸喂给workbuddy，从此再没一张张翻过图》）简介；v2.5 另参考其简介中的 WorkBuddy 技能分享页「CAD 图纸知识库」（`https://www.workbuddy.cn/share/asset?shareCode=w9i1MRkK4VDeGrcsmOJV7h&sig=dc8x04H3iQ7U5JzE`，仅公开说明，未获取内部源码）。广联达格式与导入方式来自公开帮助/服务新干线与 `gfc.glodon.com` 公开 GFC 标准说明。