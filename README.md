# cad-drawing-segmenter · 建筑 CAD 图纸分割与识别（可装进各种 AI 的 Skill / Plugin / MCP）

一套装在 **任意 AI** 里的「CAD 图纸分图 + 识图」插件：把一个 DWG/DXF/PDF 文件里混在一起的多专业、多楼层图纸，
**按图框拆成单张图纸**，并判断每张图的 **专业 → 楼层 → 图种 → 构件**——例如：

- 一张「一层平面图」→ `建筑 / 1层 / 建筑平面图`
- 一张「一层梁配筋图」→ `结构 / 1层 / 梁配筋图（梁平法施工图）/ 构件=梁`
- 一张「二层板配筋图」→ `结构 / 2层 / 板配筋图（板平法施工图）/ 构件=板`
- 一张「地下一层墙柱平法施工图」→ `结构 / 地下1层 / 墙柱平法施工图 / 构件=墙柱`

同时输出 **逐张可编辑 DXF**、**`result.json`（含每张图的判定思考链）**、**`relations.json`（跨图关联 + 剖面↔配筋核对）**、**`catalog.csv`（Excel 可直接打开）**、**`report.md`（中文报告）**。
全部本地运行，图纸不上传。

v1.1 起还能回答“图纸之间对不对得上”：

- **系统图 ↔ 平面图**：给水/排水/消防/电气/暖通系统图与同专业平面图按**共同立管/回路编号**（`WL-1`、`PL-1`、`XL-1`、`AL1`、`AP1`…）关联；
- **大样图 ↔ 平面图**：`详见建施-20` 图号引用、`大样A / 节点①` 索引、`楼梯 / 卫生间 / 墙身` 关键词；
- **剖切索引 ↔ 剖面图**：平面图/梁配筋图上的 `1-1`、`2-2`、`A-A` 对应到剖面图，找不到就报缺口；
- **土建剖面图 ↔ 配筋图**：按共同梁编号（`KL1`、`WKL2`…）逐项核对**截面尺寸、箍筋、上部纵筋、下部纵筋、侧面筋**，给出一致 / 不一致 / 待确认（不一致会写明“剖面 5Φ22 ≠ 配筋图 4Φ25”）。

**v1.3 起补齐安装专业的“三图对应”**：给排水 / 电气（强电、弱电、火灾报警）/ 暖通（空调水、空调风、防排烟、通风、采暖）的**系统图 ↔ 安装大样图 ↔ 平面图**三者两两建立关联，并汇总成 `install.chains` 对应链（每条链列出系统图、大样图、平面图及三条边的 link_id，标 `complete` 三方对应完整 / `partial` 部分对应待核对）。

**v2.0 新增 `cad-building-modeler` 技能：从分类后的 CAD 生成完整参数化建筑模型并桥接广联达算量。**  
参考 B 站 AI 算量平台（`BV1FJs46rEHd` 等）的“CAD 分类 → 分专业识别 → 自建三维模型 → 规则校核 → 清单输出”流程，把分割后的建筑/结构/给排水/电气/暖通图纸转成统一模型（`model.json`）：区分框架柱/构造柱/暗柱、框架梁/屋面框架梁/非框架梁/连梁/基础梁、现浇板/楼梯、剪力墙/砌体墙、独立基础/承台/桩、门窗及安装管道/风管/桥架/配管/设备；显式公式计算混凝土、模板、钢筋（含箍筋加密区/弯钩/锚固）、砌体与安装工程量；输出 **IFC4 模型**、**广联达 GTJ/GQI 分层导入 DXF**、**GTJ/GQI 构件明细 CSV+Excel**、钢筋明细、三维示意 DXF、中文报告和预览图。  
**接入广联达的实话**：`.GTJ/.GQI/.gfc2/.gshmd` 是闭源格式且当前无 Windows 广联达客户端，插件不伪造原生文件；走三条官方路径——① GTJ/GQI 直接「添加图纸」导入 `glodon_cad_import.dxf` 识别；② `building_model.ifc` → Revit/BIMMAKE → 广联达插件导出 GFC(`gfc2`) → GTJ「导入GFC」；③ GTJ 左上角 T → 导出 `gshmd` → GQI「导入土建模型」。IFC 已通过 `ifcopenshell` IFC4 schema + EXPRESS 规则校验（0 错误），DXF 通过 ezdxf 审计（0 错误）。

**v2.1.0 新增 Revit 桥接（本机有 Revit 时走这条）**：`building_model.ifc` 升级为 Revit 友好 IFC4——中文 STEP 转义、按「广联达类别 + 图面编号」生成 `IfcXxxType`（如 `框架柱 KZ1`、`框架梁 KL1`、`给水管道 JL-1`）、`IfcMaterial`、墙体 `IfcOpeningElement` 真实开洞、`IfcDistributionSystem` 机电系统、标准 MEP IFC 类；并在 `revit_handoff/` 生成 `revit_import.ifc`、逐构件映射表、IFC 预检报告与逐步指南。流程为：**Revit `文件 → 打开 → IFC` → 另存 `.rvt` → `广联达BIM算量` 导出 GFC → GTJ `导入 GFC`；`Revit to GFC for GQI` 导出 GFC → GQI `导入Revit三维实体`**。

**v2.2.0 用 63 张复杂综合楼图纸重新验证，并加固 GTJ/GQI 识别**：新增四层框架-剪力墙综合楼（5×4 轴网，建筑 5 + 结构 16 + 安装 42 = **63 张**），动态识别 `基础层/1层/2层/3层/4层/屋面层` 共 6 层，提取 **480 个构件、未匹配 0**，覆盖 38 种类别；`glodon_cad/` 改为**逐层 GTJ（6 个）+ 逐层逐专业 GQI（20 个）**，梁改为平法集中标注、板/门窗/桩/设备标签标准化，新增 `glodon_audit.py` 输出 `glodon/glodon_recognition_check.md` 逐文件静态自检（134 根梁标注全覆盖、119 个 GQI 标签 0 缺失、DXF audit 0 错误）。示例见 `skills/cad-building-modeler/examples/complex_building_demo/`。测试：建模 8 项 + 复杂 5 项 + 原分割 29 项 = **42 项通过**。未在 Windows Revit/GTJ/GQI 客户端实测，导入仍以实际客户端为准。


**v2.3.0 按 B 站 CAD 识别/建模公开做法优化识别准确率与建模效率**：
- **识别准确率**（`cad_extract.py`）：① 文本归一化（全角→半角、`*`/`x`→`×`、`%%132`→`C`、空白/紧凑写法）；② 真实中文图层别名推断（原位标注、基础梁、柱/梁/板/墙/门窗、给排水/电气/暖通/消防等）；③ **多行梁平法集中标注聚类**（`KL1(2A) 300×700` + 箍筋/纵筋/侧面筋续行）与**梁原位标注**单独挂接；④ **无 `@轴号` 标注按坐标推断**（柱/基础/桩→最近轴网交点，梁/墙/管线→最近轴线段，板→柱网区格，门窗→最近宿主墙）；⑤ **楼层表解析**覆盖墙高推断（`BASE/1F/2F/RF` 标高、层高）；⑥ 暗柱代号 `GHJ/YBZ/GBZ/AZ`、端柱 `DZ`、构造柱 `GZ` 分类；⑦ 每构件记录 `recognition_method/confidence` 与低置信度清单。
- **建模效率**（`model_builder.py` / `export_revit_bridge.py`）：IFC 校验默认改为快速 schema/基础规则（`express_rules=False`），`--strict-ifc` 才跑完整 EXPRESS；校验结果按 IFC 内容 SHA-256 缓存。63 张复杂模型 `model_builder` 从 v2.2 的约 **11.68 s** 降到约 **5.87 s**（约 −50%）；整个 生成→分割→提取→建模 流程约 **11.6 s**。
- **新增 11 张“真实施工图风格（脏数据）”验证图**：`make_realworld_building_dxf.py` 合成非标准图层、多行梁标注、无轴号标注、全角/`%%132`、端柱/暗柱、原位标注、楼层表、给排水无轴号管段；提取 **26 个构件、未匹配 0、19 类**，新增 `tests/test_realworld_recognition.py` 8 项断言。测试合计：建模 8 + 复杂 5 + 真实施工图 8 + 原分割 29 = **50 项通过**。
- 新增 `scripts/benchmark_v23.py` 可复现基准；示例输出见 `examples/realworld_building_demo/`。B 站/公开参考：BIMMAKE CAD 识别（`av523708486`）、柱大样识别（`BV1se411d7CP`）、柱墙梁板建模顺序（`BV1fy4y1d7nh`）、梁标注提取（`av50040414`）、同名梁/跨号（`BV15N411T7Qq`）、ArchFlow CAD→语义模型（`BV1RDNV6VEyG`）、图框/轴网/图名自动分割（`BV1ue4BeEEnm`、`opus/999145015254974496`）、GTJ 板识别帮助与 CAD 翻模顺序（`aecore.glodon.com`、`m.fwxgx.com/articles/5501`）。仍未在 Windows Revit/GTJ/GQI 客户端实测。

**v2.4.0 按 B 站 `BV1AAkpzZEJb` 简介的 CAD 应用做法优化识别准确率（图纸范围门控 + 误判拦截可追溯）**：  
该视频用 AI 把 4 张结构施工图（116,312 个图元、109,999 个构件、72 张内装子图）按图层语义归类，发现误判后改规则重跑（办公柱 761→632、楼梯图 682 个“柱”归零），并强调“识别数量不等于工程量”。插件落地为：
- **图种/图名范围门控**（`cad_extract.py::_sheet_scope`）：内装子图（内装/天花/铺装/家具/立面）、楼梯/节点详图、大样图、门窗表、结构总说明不产出主模型构件；柱/梁/板/基础平面只接收与图种匹配的角色，跨图种混入的标注被拦截。
- **系统图限制**：系统图只保留带轴线/标高差的竖向立管与设备，拒绝水平管段和“系统示意”文字，避免安装重复或错位；仅含设备的消防 GQI 文件不再被静态自检误报“缺 GQI-消防 图层”。
- **图层语义与文字回退**：内装/详图/说明图层返回 `ignore` 哨兵；`GTJ-墙柱`、梁板混层与 `0`/`平法标注` 等未知图层按标注语法保守回退识别柱/墙/梁/板，不武断归错角色；层高推断只读取允许墙体角色的图种，避免内装墙标注污染层高。
- **可追溯、可重跑**：`meta.extraction.recognition.sheet_scope` 输出跳过图纸、限制图纸、被拦截标注数（按范围/按角色/样例）、文字回退与忽略图层统计；`report.md` 新增第九章“识别质量与误判拦截（图纸范围门控）”并提示“识别量 ≠ 工程量”。
- **重新验证土建 + 安装**：新增 26 张范围门控验证图（`make_scope_guard_dxf.py`：土建 10 + 安装 6 + 内装/详图/门窗表陷阱 10），提取 **35 个构件、未匹配 0、22 类**，拦截 **60 条**误判标注（内装 24、楼梯/节点详图 25、跨图种 6、系统图水平段 4 等），楼梯详图 12 个柱标注归零；GTJ 3 个 + GQI 4 个静态自检通过、IFC EXPRESS 0 错误。新增 `tests/test_scope_guard.py` 8 项断言，全部测试合计 **58 项通过**；示例 `examples/scope_guard_building_demo/`；基准 `scripts/benchmark_v24.py`。

**v2.5.0 把「CAD 识图知识库」接成建模的前置输入（`kb_bridge.py`）**：  
WorkBuddy 技能分享页《CAD 图纸知识库》（`skill_2124778957772251136` v1.0.0）的定位是先把 DWG/DXF 读成梁/板/柱/墙/门窗/机电构件条目，写入 SQLite 知识库并生成 Markdown Wiki；本插件新增 `kb_bridge.py` 把它作为建模前置层，而不是另起一套建模：
- `kb_bridge.py --kb <知识库目录或.sqlite> --out ./kb_import`：自动探查 SQLite 表/列，识别构件表，读取 `geometry/attributes/properties` JSON、bbox 或直接坐标/端点列；同目录 `*.md` Wiki 生成 `comprehension.md` 识图理解底稿与 `kb_digest.json`；输出可直接建模的 `knowledge_spec.json`（model_spec）。
- **不编造几何**：类别按 KZ/GZ/AZ/DZ、KL/WKL/L/LL/JCL、LB、MQ/Q、M/JL/KT/ZJF 等前缀及中文类别词映射；只接受显式坐标/端点/截面/直径，并解析 `300×700`、`h=120`、`DN100`、`M1021` 等标注；缺类别或关键几何的行进入 `unresolved_samples` 待补全，不进入模型。
- **单位/楼层处理**：表级统计自动 mm→m（坐标绝对值 >200 或尺寸中位数 >20 → ×0.001，z 标高单独按 |z|>200 判 mm）；读取知识库 `storeys/floor` 表标高/层高，无楼层表时采用默认层高并明确警告；柱/墙缺省高度按所在楼层高记录假设。
- `--handoff <model_spec.json>` 支持人工/AI 补全后的标准 `storeys + elements` JSON 校验透传；`model_builder.py --spec kb_import/knowledge_spec.json --out out` 继续走建模、Revit IFC4、GTJ/GQI 桥接，报告新增“识图知识库桥接”来源块。
- **验证**：合成知识库演示（SQLite 13 行 + Wiki，含 JSON geometry、mm 平面 + m 标高、楼层表）→ **11 个构件、10 类、2 行待补全（未映射 1、缺截面 1）**；GTJ F1/F2 与 GQI 给排水/暖通/电气静态自检通过、IFC 0 错误；`tests/test_kb_bridge.py` 7 项，全部测试合计 **65 项通过**；示例 `skills/cad-building-modeler/examples/kb_bridge_demo/`。
- **边界**：分享页只公开技能说明，未提供内部 SQLite 表结构与技能包；自动探查按常见列名/JSON 几何工作，真实技能包接入后需用实际数据库再跑一次回归。

**v2.6.0 针对“看懂 CAD + 像 GTJ/GQI 成品一样建模”做优化（参考 B 站/抖音 GTJ、GQI 公开成品画面）**：
- **看图更全（`cad_extract.py`）**：除 `TEXT/MTEXT` 外，新增读取块参照 `INSERT` 的 `ATTRIB` 属性文字（不少结构图把柱号/轴号写在图块属性里；0 层属性按 CAD 惯例继承 INSERT 图层，隐藏属性跳过）；轴网解析同步支持块属性；`report.md` 新增「CAD 读取画像」（实体计数、图层数、INSERT 与属性文字数量），便于排查“图上有字但没读到”。
- **建模成品可视化（`render_views.py`）**：不再只有一张白底单色轴测图，新增 `preview_gtj.png`（GTJ 风格深色视图：柱紫/梁黄/板粉/墙橙/门窗蓝/基础绿/桩蓝、轴网、整楼三维）、`preview_gqi.png`（GQI 风格深色视图：给水/排水/消防/暖通/电气按系统分色，风管矩形实体、设备/阀门盒体、建筑淡参照）与 `preview.png`（浅色 2 联报告图）；**均为 `model.json` 同源渲染，不是广联达客户端截图**。
- **进广联达更顺（`export_dxf.py` / `export_glodon.py`）**：`glodon_cad/` 新增 `layer_mapping.csv`（GTJ/GQI 每个图层→对应构件→识别命令→标注说明，共 19 行），`glodon_import_guide.md` 增加“GTJ/GQI 成品模型对照 + 识别/建模顺序 + 三维核对”和 v2.6 CAD 识图增强说明；`glodon_bridge.json` 登记预览图与图层映射表。
- **验证**：新增 `tests/test_cad_reading_and_views.py` 6 项（块属性采集/归一化、块属性轴网、读取画像、隐藏属性过滤、GTJ/GQI 视图三图生成、`layer_mapping.csv`）；全部 5 个示例以 v2.6.0 重新生成并通过 `--strict-ifc` 与广联达包静态自检；全部测试合计 **71 项通过**。仍未在 Windows Revit/GTJ/GQI 客户端实测，导入以客户端复核为准。

**v2.8.0 安装专业识图/建模增强（管径 · 管材种类 · 连接方式 · 立管）**：针对“安装算量先看懂管径、管材、立管”做专项优化，规则单一真源 `skills/cad-building-modeler/scripts/mep_rules.py`，参考广联达 GQI2021/GQI2026 水系统图、布置立管/变径立管、设计说明信息、给排水 AI 一键识别公开帮助，以及 GB 50015-2019、CJJ/T154-2020、19S406 等公开规范/图集：
- **四类管径写法全部解析**：`DN`（公称直径）、`De`（塑料管公称外径）、`dn`（外径）、`Φ/D×t`（外径×壁厚）；给水 PP-R `DN50→外径63`、`De32→DN25/外径32`，排水 PVC-U `De110→dn110/外径110`、`De75→dn75/外径75`，镀锌钢管 `DN65→Φ76.1×4.0`、`DN150→Φ168.3×5.0`，焊接钢管 `DN80→Φ88.9×4.0`；电气管 `PC/JDG/KBG/SC/MT/FPC` 单独走配管规则（PC25→PC阻燃塑料管/套管粘接，JDG 紧定、KBG 扣压、SC 焊接钢管等）。修复 `Φ` 被误归一成 `C` 的 bug：管道 `Φ108×4` 保留外径，配筋 `4Φ25→4C25`、`Φ8@200→C8@200` 不变。
- **管材与连接方式**：内置 20 种管材/导管目录（给水用PP-R、排水用PVC-U、镀锌钢管、焊接钢管、无缝钢管、不锈钢管、铜管、PSP/PE-RT/PE-X/PB/PEX-AL/PC/SC/JDG/KBG/MT/FPC）；默认连接按公开规则：PP-R 热熔、PVC-U 胶粘、镀锌钢管 ≤DN100 螺纹 / >DN100 沟槽、焊接钢管 ≤DN32 螺纹 / >DN32 焊接；原图显式材质/连接标注（中文名或类型键均可）优先覆盖默认值；阀门继承同系统管道管材、连接与管径。
- **立管平面 ↔ 系统图合并**：平面图识别**圆圈 + 编号 + 规格 + 立管**（如 `WL-1 De110 排水用PVC-U 立管 @B3`），系统图识别**范围式起终标高立管**（如 `JL-1 DN50 0.000~15.000 立管`，拒绝 `水平管` 与 `系统示意`）；同名立管合并为单根跨层立管，记录 `is_riser/riser_source/spans_storeys/riser_grid/riser_base_z/riser_top_z/riser_height_m`；仅平面或仅系统图单侧来源时进入 warning 并在立管表如实标“仅平面标记/缺平面标记”，不伪造双侧对应。
- **模型 / 算量 / IFC / Revit**：`model_schema.py` 新增 热水管道/中水管道/采暖管道 类别与安装字段；`quantities.py` 管道表面积按**真实外径**计算，钢管重量按 `0.02466×(D外−t)×t×L`（非钢管为 0），汇总 `mep_by_pipe_type` / `mep_by_connection`；`export_ifc.py` 以中文管材名作 `IfcMaterial`（如 `给水用PP-R`/`排水用PVC-U`/`镀锌钢管`/`PC阻燃塑料管`），管道按真实外径扫掠、立管为 z1→z2 竖向圆柱，`Pset_Glodon` 写入 `Subsystem/PipeType/Connection/DiameterLabel/DN_mm/OuterDiameter_mm/WallThickness_mm/IsRiser/RiserBaseZ/RiserTopZ/RiserHeight_m/SpansStoreys/ConduitType/Wires`；`export_revit_bridge.py` 逐构件表新增 管材种类/连接方式/原图管径标注/公称直径DN/外径/壁厚/是否立管/立管起终标高/服务楼层，并在指南新增 4.3 节核对步骤。
- **GQI 落地包（可直接对照操作）**：`export_dxf.py` 水平管保留原图管径；立管在平面画 r=120 圆 + `编号 规格 立管` + `立管 H=...m`（跨层立管在服务楼层均出现）；新增 `glodon_cad/gqi_system/GQI-系统图-给排水/消防/暖通.dxf`（竖线高度=起终标高差、顶部圆、`编号 规格 起~终 立管`）；`export_glodon.py` 把 `gqi_components.csv` 扩为 35 列，新增 `gqi_riser_table.csv`（立管表）、`gqi_pipe_schedule.csv`（管道规格与管材表）、`gqi_design_notes.csv`（设计说明建议）、`gqi_mep_rules.csv`（管材/导管规则目录）与 `gqi_mep_workbook.xlsx`（4 表；原 `glodon_workbook.xlsx` 保持 4 张表不变）；`glodon_import_guide.md` 改写为 GQI 十步流程并新增“v2.7 安装专业专项表”；`glodon_audit.py` 增加安装属性完整性、跨层立管平面圆/系统示意图/专项表全量自检。
- **验证**：新增 `tests/test_mep_v27.py` 7 项；63 张复杂综合楼实跑 **480 构件、7 根立管全部平面+系统图合并**、`glodon_audit ok=True`（0 failures / 0 warnings）、`gqi_risers_checked=7 / merged=7 / pipe_attr_missing=0 / system_dxf_files=3 / system_dxf_errors=0 / label_missing=0`、管道规格表 9 行、设计说明 5 行、立管表 7 行；5 个示例全部重生成并用 `--strict-ifc` 复检（0 错误）；合计 **78 项测试通过**。仍未在 Windows Revit/GTJ/GQI 客户端实际点击导入，静态自检不能替代客户端实测。

**v2.8.0 土建柱/墙内部钢筋与混凝土专项（与 v2.7 安装专业同等力度）**：规则单一真源 `skills/cad-building-modeler/scripts/civil_rules.py`（依据 22G101-1 柱/剪力墙平法、GB50010-2010（2015 年版）、广联达 GTJ2025/2026 公开帮助）：
- **柱配筋全拆解**：解析 `KZ1 500×500 角筋4C25 B边2C20 H边2C20 箍筋C8@100/200(2)`、`KZ2 ... 箍筋C10@100/200(4×4) 节点区C12@100(4×4) 拉筋C6@400`；区分框架柱/构造柱/暗柱（AZ）/端柱（DZ）/约束边缘构件（YBZ）/构造边缘构件（GBZ）；输出角筋/ B边一侧中部筋/ H边一侧中部筋/纵筋汇总/箍筋肢数/加密区与非加密区间距/节点区箍筋/柱拉筋；箍筋加密区 `max(Hn/6, hc, 500mm)`，复合箍 `(4×4)` 按外箍 + 内 b 箍 + 内 h 箍展开，节点区箍筋按 0.5m 高单独计；纵筋锚固按 22G101-1 `lab/laE` 表随混凝土等级/钢筋牌号/抗震等级查表。
- **剪力墙与边缘构件**：解析墙身表 `水平分布筋 / 竖向分布筋 / 拉筋`（`C6@600×600(梅花)`、`C8@600×600(双向)`、未注明按矩形并标记复核）；拉筋按墙净面积/(sx·sy)×系数（梅花 2.0、双向 1.0）计；边缘构件按暗柱/端柱建模并在墙表列同层边缘构件。
- **混凝土种类/强度/抗渗/保护层**：从结构总说明读 C15~C80（不误吃 `4C25`）、`C35(P8)`/`C35P8` 抗渗、抗冻 F、现浇/预制、预拌商品混凝土/现场搅拌、抗震等级、保护层；支持“楼层 墙柱 梁板 楼梯”分层强度表。优先级：原位标注 > 分层专项 > 构件专项（圈梁/过梁/构造柱 C25、框架柱 C40）> 通用说明 > 默认 C30；承台/独基/条基/筏板命中“基础 C35(P8)”；工程量 `concrete_by_grade` 按 `等级 + 抗渗` 分桶（如 `C35 P8`、`C35`）。
- **算量、IFC、GTJ、Revit 全链路**：柱/墙钢筋逐条公式与明细；IFC 生成 `IfcReinforcingBar` 内部钢筋实体（`.MAIN./.RING./.SHEAR./.LIGATURE.` 共 3270 个，柱角筋/B边/H边、箍筋、节点箍筋、柱拉筋、墙双面分布筋与梅花拉筋）与材质 `C25/C30/C35/C35 P8/C40 混凝土`、`HRB400 钢筋`；`Pset_Glodon` 新增 `ConcreteDurability/ConcreteType/ConcreteGradeSource/ConcreteCover_mm/WallMemberType/RebarSummary` 等；GTJ 新增 6 个专项 CSV 与 6 表 `glodon/gtj_civil_workbook.xlsx`（混凝土强度等级表/工程量汇总/柱配筋表/剪力墙配筋表/钢筋牌号汇总/土建规则依据）；`glodon_import_guide.md` 增加“识别柱大样/柱属性录入/剪力墙拉筋梅花与双向/混凝土标号抗渗/Revit 内部钢筋核对”操作；报告新增 6.6 节；`glodon_audit.py` 新增土建 84 柱 + 9 墙字段完整性与 6 表校验。
- **复杂 63 张图纸 v2.8 验证**：480 构件、未匹配 0；84 柱全部拆解配筋（框架柱 64、构造柱 4、暗柱 12、端柱 4；边缘构件 16）、9 段剪力墙全部有分布筋+拉筋；混凝土 C40 82.392 m³ / C30 223.089 m³ / C35 22.084 m³ / C35 P8 63.756 m³ / C25 8.406 m³，合计 399.727 m³；钢筋合计 59726.248 kg；F1 KZ2 手算 331.3378 kg、F1 Q1 手算 328.5 kg 与插件结果一致；`glodon_audit` 0 errors；新增 `tests/test_civil_v28.py` 15 项，全套 93 项通过。
- **边界**：节点区箍筋按 0.5m 高、拉筋/墙拉筋根数为公开规则估算；墙水平筋计入边缘构件体积配箍率、柱箍筋隔一布一高版本格式仅给出提示不默认计入；本机无 Windows 广联达客户端，GTJ/GQI 导入仍为静态格式自检 + 官方文档步骤，未做客户端点击实测。

**v1.2 起针对复杂整套图纸加固**：多楼栋同图号隔离（按图名/图内 `1#楼`、`2#楼` 区分）、跨层同名剖面按同层优先不串层、乱序拆行梁标注按空间最近归属（不再依赖 DXF 文字创建顺序）、侧面筋 G/N 类型必须一致才判一致、结论 `pass` 要求四项核心（截面/箍筋/上筋/下筋）全部双方有值且一致；并内置 46 张、两栋楼的复杂压力测试图纸（`make_stress_dxf.py`）。

> 它同时是：① [Agent Skills](https://skills.sh) 标准 Skill（SKILL.md）；② Claude Code 插件市场插件；③ MCP stdio 服务。
> 一次编写，Claude Code / Codex / Cursor / Gemini CLI / GitHub Copilot / Windsurf / Roo Code / Trae / Qwen Code 等都能装。

---

## 零、v2.0 ~ v2.8 建筑建模与 Revit / 广联达桥接（`cad-building-modeler`）

新技能位于 [`skills/cad-building-modeler/`](skills/cad-building-modeler/)，与本插件同仓库、同安装方式（`npx skills add qxqafs/cad-drawing-segmenter --skill cad-building-modeler`）。

### 一分钟跑通演示（23 张两层框架建筑图纸）

```bash
python3 skills/cad-building-modeler/scripts/make_demo_building_dxf.py --out /tmp/demo_building.dxf
python3 skills/cad-drawing-segmenter/scripts/cad_segmenter.py --input /tmp/demo_building.dxf --out /tmp/building_seg_out --quiet
python3 skills/cad-building-modeler/scripts/model_builder.py --segment-dir /tmp/building_seg_out --out /tmp/building_out
```

**演示实测（Linux，2026-12-21）**
- 23 张图纸全部正确分类，识别 150 个构件、未匹配标注 0；
- 土建/建筑 109 个：框架柱 24、框架梁 17、屋面框架梁 17、基础梁 5、现浇板 12、独立基础 12、剪力墙 2、砌体墙 8、门 4、窗 6、楼梯 2；
- 安装 41 个：给水/排水/消防/空调水管道、空调风/防排烟风管、电缆桥架、电气配管、配电箱/弱电箱/空调机组/排烟风机/阀门等；
- 工程量：混凝土 **122.484 m³**、砌体 **47.658 m³**、模板 **1310.98 m²**、钢筋 **15326.867 kg**（15.30 t）、安装长度 **572.20 m**；
- `building_model.ifc`：IFC4 校验 **0 错误**，含 24 柱、39 梁、12 板、10 墙、12 基础、2 楼梯、4 门、6 窗、**666 个 IfcReinforcingBar 物理钢筋实体**（458 主筋 + 120 箍筋 + 88 墙分布筋），每个构件带 `Pset_Glodon` 与 `IfcElementQuantity`；v2.1 另含 10 个 `IfcOpeningElement` 墙体洞口、9 个 `IfcDistributionSystem`；v2.7 为 9 种中文 `IfcMaterial`（C30 混凝土、砌体、钢、给水用PP-R、排水用PVC-U、镀锌钢管、PC阻燃塑料管、焊接钢管、镀锌钢板）、23 个 `IfcPipeSegment`、4 个 `IfcDuctSegment`、8 个 `IfcCableCarrierSegment`、`IfcValve`/`IfcElectricDistributionBoard` 及 `IfcXxxType` 类型对象；`revit_handoff/` 6 个文件预检 `ready_for_revit=true`、命名检查 150/150 通过；
- `glodon_cad_import.dxf` / `model_3d.dxf` ezdxf 审计 0 错误；`glodon/glodon_workbook.xlsx` 含 4 张表（GTJ 109 行、GQI 41 行、钢筋 245 行、全部 150 行）；
- 测试：`python3 tests/test_model_builder.py` **8 项通过**；`python3 tests/test_segmenter.py` **29 项通过**；加复杂 5 项、真实风格 8 项、范围门控 8 项、知识库桥接 7 项、v2.6 识图/视图/图层映射 6 项、v2.7 安装专业 7 项共 **78 项通过**（v2.8.0）。
- 三维成品预览：`preview_gtj.png`（GTJ 风格土建）、`preview_gqi.png`（GQI 风格安装）、`preview.png`（双联报告图），为参数模型同源渲染，不是广联达客户端截图。

### 输出怎么进广联达

| 路径 | 文件 | 导入方法 |
|---|---|---|
| A 直接识别（最快，v2.6 推荐） | `glodon_cad/GTJ-<楼层>.dxf`、`glodon_cad/GQI-<楼层>-<专业>.dxf`、`glodon_cad/layer_mapping.csv` | GTJ 在对应楼层「添加图纸」导入单层 `GTJ-*.dxf` → 识别轴网/柱/墙/门窗/梁/板/基础；GQI 在对应楼层/专业导入单层单专业 `GQI-*.dxf` → 给排水/暖通/电气/消防/消防电；全楼层汇总仍在 `glodon_cad_import.dxf` |
| B Revit → GTJ（完整三维） | `revit_handoff/revit_import.ifc` | Revit `文件 → 打开 → IFC 选项` 检查类映射 → `文件 → 打开 → IFC` 打开 → 另存 `.rvt` → `广联达BIM算量` 选项卡：工程设置→楼层转化→构件转化→导出 GFC → GTJ 左上角 T → 导入 → 导入 GFC |
| C Revit → GQI（安装三维） | `revit_handoff/revit_import.ifc` | Revit 安装 `Revit to GFC for GQI` → 导出安装计量文件 `.gfc` → GQI `导入Revit三维实体` / `导入GFC` |
| D 安装联动 | GTJ `.gshmd` | GTJ「左上角 T → 导出 gshmd」→ GQI「导入土建模型」；GQI 安装也可用路径 A 的 `GQI-*` 图层 |

### 复杂图纸验证（v2.3.0，63 张图纸）

```bash
python3 skills/cad-building-modeler/scripts/make_complex_building_dxf.py --out /tmp/complex_building.dxf
python3 skills/cad-drawing-segmenter/scripts/cad_segmenter.py --input /tmp/complex_building.dxf --out /tmp/complex_seg_out --quiet
python3 skills/cad-building-modeler/scripts/model_builder.py --segment-dir /tmp/complex_seg_out --out /tmp/complex_out
python3 tests/test_complex_building.py   # 5 项端到端断言
```

**复杂验证实测（`examples/complex_building_demo/`，Linux，2026-12-21）**

| 项目 | 结果 |
|---|---|
| 图纸 | 63 张：建筑 5、结构 16、安装 42（4 层×9 专业 + 6 张系统图） |
| 楼层 | `BASE -1.8/1.8`、`F1 0.0/4.2`、`F2 4.2/3.6`、`F3 7.8/3.6`、`F4 11.4/3.6`、`RF 15.0/3.0` |
| 构件提取 | 480 个、解析标注 480、未匹配 0，覆盖 38 种类别（基础 6 类、柱 3 类、梁 7 类、板 2 类、墙 2 类、门/窗/楼梯、16 类安装构件） |
| 工程量 | 混凝土 407.53 m³、模板 3650.91 m²、钢筋 53383.9 kg、安装长度 2192.20 m |
| GTJ 文件 | 6 个单层：`GTJ-BASE/F1/F2/F3/F4/RF.dxf`；134 根梁/基础梁多行平法集中标注全覆盖（首行缺失 0） |
| GQI 文件 | 20 个单层单专业（F1~F4 × 给排水/暖通/电气/消防/消防电）+ **v2.7 3 个系统示意图** `glodon_cad/gqi_system/GQI-系统图-给排水/消防/暖通.dxf`，119 个构件标签 0 缺失；7 根立管跨层合并、安装属性缺失 0、系统图标签缺失 0 |
| 静态自检 | `glodon/glodon_recognition_check.md`：GTJ/GQI DXF audit 均 0 错误，图层/标注/标签逐项对齐 |
| IFC | 35,087 实体，schema + EXPRESS 0 错误；`IfcBeam 134`、`IfcColumn 84`、`IfcSlab 49`、`IfcWall 35`、`IfcFooting 17`、`IfcPile 2`、`IfcDoor 13`、`IfcWindow 22`、`IfcStair 5`、`IfcPipeSegment 47`、`IfcDuctSegment 16`、`IfcCableCarrierSegment 29`、`IfcFan 4`、`IfcElectricDistributionBoard 16`、`IfcValve 2`、`IfcOpeningElement 35`、`IfcDistributionSystem 11` |

### 安装专业验证（v2.8.0，管径 / 管材 / 连接方式 / 立管）

**复杂综合楼 63 张图纸实测**见 `skills/cad-building-modeler/examples/complex_building_demo/`（`report.md` 第六章 6.1–6.5、`glodon/gqi_riser_table.csv`、`glodon/gqi_pipe_schedule.csv`、`glodon/gqi_design_notes.csv`、`glodon/gqi_mep_rules.csv`、`glodon/gqi_mep_workbook.xlsx`、`glodon_cad/gqi_system/`）：

| 立管编号 | 系统/子系统 | 管材 | 连接方式 | 原图管径 | 公称直径DN(mm) | 外径(mm) | 壁厚(mm) | 起终标高(m) | 服务楼层 | 轴网 | 平面+系统图 |
|---|---|---|---|---|---:|---:|---:|---|---|---|---|
| JL-1 | 给水/给水 | 给水用PP-R | 热熔连接 | DN50 | 50 | 63 | — | 0.000~15.000 | 一层/二层/三层/四层 | A1 | 双侧已合并 |
| JL-2 | 给水/给水 | 给水用PP-R | 热熔连接 | De32 | 25 | 32 | — | 0.000~15.000 | 一层/二层/三层/四层 | B1 | 双侧已合并 |
| WL-1 | 排水/污水 | 排水用PVC-U | 胶粘连接 | De110 | 110 | 110 | — | 0.000~15.000 | 一层/二层/三层/四层 | B3 | 双侧已合并 |
| WL-2 | 排水/污水 | 排水用PVC-U | 胶粘连接 | De75 | 75 | 75 | — | 0.000~15.000 | 一层/二层/三层/四层 | E2 | 双侧已合并 |
| XL-1 | 消防/消火栓 | 镀锌钢管 | 沟槽连接 | DN150 | 150 | 168.3 | 5.0 | 0.000~15.000 | 一层/二层/三层/四层 | E1 | 双侧已合并 |
| XL-2 | 消防/消火栓 | 镀锌钢管 | 螺纹连接 | DN65 | 65 | 76.1 | 4.0 | 0.000~15.000 | 一层/二层/三层/四层 | A2 | 双侧已合并 |
| KT-1 | 空调水/冷冻水 | 焊接钢管 | 焊接连接 | DN80 | 80 | 88.9 | 4.0 | 0.000~15.000 | 一层/二层/三层/四层 | D2 | 双侧已合并 |

- **立管对应自检**：平面立管圆圈 28 个（含跨层重复）/系统图立管 7 根 → 合并为 7 根跨层立管；`gqi_risers_checked=7`、`gqi_risers_merged=7`、`plan_only=0`、`system_only=0`、`gqi_riser_missing_storey=0`、`gqi_riser_missing_circle=0`、`gqi_riser_table_rows=7`。
- **管道规格与管材表（9 行）**：DN100 PVC-U 胶粘 4 段、De110 PVC-U 立管 1 段、De75 PVC-U 5 段、DN150 镀锌沟槽 5 段、DN65 镀锌螺纹 5 段、DN50 焊接 4 段、DN80 焊接 9 段、DN50 PP-R 热熔 9 段、De32 PP-R 热熔 5 段。
- **设计说明建议（5 行）**：冷冻水焊接钢管 >DN32 焊接（13 件）；污水 PVC-U 全部管径胶粘（10 件）；消火栓镀锌钢管 >DN100 沟槽（5 件）、≤DN100 螺纹（5 件）；给水 PP-R 全部管径热熔（14 件）。
- **规则单测**：除上表外，还覆盖给水 `Φ108×4→焊接钢管/焊接/DN100/外径108/壁厚4.0`、采暖 `DN32→焊接钢管/螺纹/外径42.4`、排水 `De110→PVC-U/胶粘/外径110`、显式材质/连接覆盖默认值，以及配管 `PC25/JDG20/KBG20/SC32/MT20/FPC20` 与 `4根 WDZ-BYJ-3×2.5` 穿线解析。
- **审计结果**：`glodon/glodon_recognition_check.json` → `ok=True`、`failures=0`、`warnings=0`；`gqi_elements_checked=140`、`gqi_missing_labels=0`、`gqi_pipe_attr_missing=0`、`gqi_system_dxf_files=3`、`gqi_system_dxf_errors=0`、`gqi_system_label_missing=0`。演示示例（23 张）5 根立管仅有系统图来源，`gqi_risers_system_only=5`，审计保留 5 条 warning 并如实标“缺平面立管标记”。
- **边界**：以上为规则/静态格式自检 + IFC4 `--strict-ifc`（express+basic）校验，不是 Windows Revit/GTJ/GQI 客户端点击导入实测；`.GTJ/.GQI/.gfc2/.gshmd` 仍不伪造。

### 真实施工图风格（脏数据）验证（v2.3.0，11 张图纸）

```bash
python3 skills/cad-building-modeler/scripts/make_realworld_building_dxf.py --out /tmp/realworld_building.dxf
python3 skills/cad-drawing-segmenter/scripts/cad_segmenter.py --input /tmp/realworld_building.dxf --out /tmp/realworld_seg --quiet
python3 skills/cad-building-modeler/scripts/cad_extract.py --segment-dir /tmp/realworld_seg --out /tmp/realworld_spec.json
python3 skills/cad-building-modeler/scripts/model_builder.py --spec /tmp/realworld_spec.json --out /tmp/realworld_out
python3 tests/test_realworld_recognition.py   # 8 项断言
python3 scripts/benchmark_v23.py               # 可复现耗时/识别统计基准
```

| 验证点 | 结果 |
|---|---|
| 图纸分类 | 11 张（结构总说明含楼层表、建筑/结构平面、柱/梁/板平法、基础、给排水平面），全部正确分类、无需复核 |
| 楼层表 | 解析 4 行：`BASE -1.800/1.800`、`1F 0.000/4.500`、`2F 4.500/3.600`、`RF 8.100/3.000`，覆盖墙高推断 |
| 构件提取 | 26 个、未匹配 0、19 类；多行集中标注聚类 2 组（KL1、JCL1）、原位标注 2 条、轴网/轴线/板区格/宿主墙推断 24 处 |
| 关键断言 | `KL1(2A)` 解析跨数 2/悬挑 1 且 `<原位 4C25>`；`GHJ1/YBZ2`→暗柱、`DZ1`→端柱、`GZ1`→构造柱；全角 `ＫＺ２ ６００＊６００`→600×600；`MQ1/C1518` 门窗按最近墙推断宿主；`JL-1 DN50`、`WL-1 DN100` 按最近轴线生成管段；悬挑板/承台/桩/基础梁齐全 |
| 建模/桥接 | 26 构件生成 IFC4、逐层 GTJ（4 个）+ GQI（1 个）；`glodon_audit` 通过；`revit_handoff` `ready_for_revit=true`；IFC 快速模式 0 错误（`--strict-ifc` 可跑 EXPRESS，按 IFC SHA-256 缓存） |

### 图纸范围门控 / 误判拦截验证（v2.4.0，26 张图纸）

```bash
python3 skills/cad-building-modeler/scripts/make_scope_guard_dxf.py --out /tmp/scope_guard.dxf
python3 skills/cad-drawing-segmenter/scripts/cad_segmenter.py --input /tmp/scope_guard.dxf --out /tmp/scope_guard_seg --quiet
python3 skills/cad-building-modeler/scripts/model_builder.py --segment-dir /tmp/scope_guard_seg --out /tmp/scope_guard_out
python3 tests/test_scope_guard.py   # 8 项断言
```

| 验证点 | 结果 |
|---|---|
| 图纸与范围 | 26 张：土建正例 10、安装正例+系统图 6、内装子图 6、楼梯/节点详图/给水大样/门窗表 4；跳过 11 张、限制型系统图 3 张 |
| 构件提取 | **35 个**（土建/建筑 22、安装 13）、未匹配 0、覆盖 22 类（框架柱 5、框架梁 3、现浇板 3、剪力墙 2、砌体墙 2、门/窗/楼梯、独立基础/承台/桩/基础梁、给排水/排水/电气配管/阀门/配电箱/弱电设备/空调风管/防排烟风管/暖通设备/消防设备） |
| 误判拦截 | **60 条**：内装子图 24、楼梯/节点详图+大样+门窗表 25、跨图种混入 6（柱图 2/梁图 2/板图 1/基础图 1）、系统图水平段/示意 4、总说明 1；楼梯结构详图 12 个“柱”标注全部归零 |
| 文字回退 | 未知/0 图层与 `GTJ-墙柱` 混层共回退 6 条（其中混层 2 条）：`KZ2`/`KZ3`→框架柱、`KL2`→框架梁、`LB2`→现浇板、`Q2`→剪力墙、`KZ4`→框架柱；忽略非模型图层文字 137 条 |
| 土建正例 | `KZ1~KZ5`、`Q1/Q2`、`MQ1/MQ2`、`KL1/KL2/KL5`、`LB1/LB2/LB5`（6000×5000 对角跨）、`M1021/C1518/LT1`、`DJ01/CT1/ZH1/JCL1`；楼层表 `BASE -1.8/1.8、F1 0.0/4.2、F2 4.2/3.6` |
| 安装正例 | 平面：`JL-1`、`WL-1`、`ZJF1`、`AL1-WL`、`AL1`、`RD1`、`KT-F1`、`PY-1`、`KT1`、`PYF1`；系统图只保留竖向：`JL-1`（0→8.0）、`AL1-WL`（1.4→7.8）、`PY-2`（3.1→8.1）；水平 `JL-9/JL-99/AL1-TR/PY-3` 与详图 `JL-8` 全部拦截 |
| 建模/桥接 | 35 构件 IFC4 **EXPRESS 0 错误**；GTJ 3 个（BASE/F1/F2）+ GQI 4 个（给排水/暖通/电气/消防）静态自检通过；`revit_handoff` 命名检查 35/35 通过；报告含拦截统计表与“识别量≠工程量”提示 |

**v2.4.0 基准实测（Linux 云主机，`python3 scripts/benchmark_v24.py`，2026-12-21，默认快速 IFC 校验）**

| 图纸集 | 张数 | 构件 | 拦截标注 | 跳过图 | 类别 | 分割 s | 提取 s | 建模 s | 合计 s |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 真实施工图风格（脏数据） | 11 | 26 | 0 | 1 | 19 | 1.421 | 1.234 | 2.447 | 6.197 |
| 复杂综合楼 | 63 | 480 | 0 | 0 | 38 | 2.816 | 1.795 | 4.414 | 10.299 |
| 范围门控验证图 | 26 | 35 | 60 | 11 | 22 | 1.624 | 1.660 | 2.511 | 6.879 |

> v2.3 对比基线（`benchmark_v23.py`）：真实风格 6.758 s、复杂综合楼 11.571 s；v2.4 同机实测为 6.197 s / 10.299 s（建模阶段 2.447 s / 4.414 s）。需要完整 EXPRESS 时加 `--strict-ifc`（结果按 IFC 内容哈希缓存）。

> 说明：`glodon_recognition_check` 是**静态 DXF 格式自检**（结构合法性、图层约定、标注语法、逐构件标签），不是 Windows GTJ/GQI 客户端实测；当前环境无广联达客户端，实际识别率需在 GTJ/GQI 中按 `glodon/glodon_import_guide.md` 复核。

> 详细菜单、图层表、Excel 列、对账清单见输出目录 `revit_handoff/revit_glodon_import_guide.md`、`glodon/glodon_import_guide.md` 与 [`skills/cad-building-modeler/references/glodon-import.md`](skills/cad-building-modeler/references/glodon-import.md)。  
> **边界**：自动提取 `cad_extract.py` 除演示标准标注（如 `KZ1 500×500 4C25 C8@100/200(2) @A1`）外，v2.3/v2.4 已支持常见施工图风格：多行梁集中标注、无 `@轴号` 坐标推断、原位标注、全角/乘号/`%%132`、真实中文图层别名、楼层表、暗柱/端柱别名、图种/图层范围门控与混层文字回退（见 11 张真实风格 + 26 张范围门控验证图）；但它仍是**基于文字/轴网坐标的规则引擎**，不读取梁墙几何边线，遇到异形平面、无轴网、编号重复或未注明楼层的图纸会落入低置信度/未匹配，需用 [`adapters/prompt/model-extraction-prompt.md`](skills/cad-building-modeler/adapters/prompt/model-extraction-prompt.md) 让 AI 复核并补全 `model.json`。门控采用“零误判优先”的保守策略：非平面/详图/内装图中的有效构件会被跳过，需在 AI 提示词/人工复核阶段从对应详图补充；系统图只保留竖向立管与设备，不替代系统水力计算。本插件未在 Windows Revit/广联达客户端实测，不生成 `.GTJ/.GQI/.gfc2/.gshmd`；`revit_handoff/` 为 IFC 预检与公开文档整理的 Revit→GFC 步骤，导入后需按指南人工复核；IFC 为参数化直棱柱/圆柱模型，配筋为估算核对口径（公式全部写在 `quantities.json`），最终以 GTJ/GQI 内置规则和江西省2024清单/2017定额为准。参考视频：[BV1FJs46rEHd](https://www.bilibili.com/video/BV1FJs46rEHd/)、[BV1AAkpzZEJb](https://www.bilibili.com/video/BV1AAkpzZEJb/)、[GFC 标准公开页](https://gfc.glodon.com/GFC2/)。

---

## 一、它是怎么“区分”平面图和配筋图的（思考方式）

规则引擎按 **证据优先级** 判定，每一条结论都能追溯到原文（写入 `reasoning`）：

| 优先级 | 证据 | 例子 |
|---:|---|---|
| 1 | 图签明确字段 | `图名：一层梁配筋图`、`图号：结施-05`、`专业：结构`（TEXT/MTEXT/ATTRIB 都能读） |
| 2 | 图名文字 | 图框下部居中的大字标题，按字高+后缀打分 |
| 3 | 图号前缀 | `建施-`→建筑、`结施-`→结构、`水施-`→给排水、`电施-`→电气、`暖施-`→暖通 |
| 4 | 平法/配筋特征 | `KL1(2) 300×600`、`Φ8@100/200(2)`、`LB1 h=120`、`B X Y Φ8@150`、`KZ1`、`YBZ1` → 结构强信号 |
| 5 | 图层名 / 块名 | `梁平法标注`、`板钢筋`、`柱配筋`、`建筑-墙体` |
| 6 | 正文 / 布局名 / 文件名 | 只做佐证 |

**核心原则**
- “配筋 / 平法 / 施工图”是结构专业强信号；“平面图”三个字本身**不等于**建筑专业（结构也有“结构平面图”）。
- 楼层只认图名/图签里的楼层词：`3#楼` 是楼号、`±0.000` 是标高、`1:100` 是比例、`建施-03` 是图号，**都不是楼层**。
- 结构图“一层梁配筋图/一层板配筋图”通常指**一层顶（二层楼面标高）**的梁板；建施标高是完成面、结施标高是结构面（差约 30~50mm）——报告里会给出这条口径提醒。
- 有冲突就写进 `conflicts` 并降置信度；低置信度标 `needs_review=true`，不硬判，人工确认后用 `overrides.json` 覆写重跑。

规则细节见 [`skills/cad-drawing-segmenter/references/classification-rules.md`](skills/cad-drawing-segmenter/references/classification-rules.md)，
从 B 站建筑 AI 建模内容提炼的思考流程（含来源链接）见
[`references/cad-thinking-playbook.md`](skills/cad-drawing-segmenter/references/cad-thinking-playbook.md)。

### 分割是怎么做的

1. **布局（Paper Space）优先**：每个非空布局 = 一张图，按布局图签分类；模型空间底稿不会再被误当一张图。
2. **模型空间图框**：识别闭合矩形多段线图框、图框块（`A1图框` / `图框` / `FRAME`…）及带 ATTRIB 的图签；支持剔除“总外框套多张子图框”的集合框。
3. **无图框兜底**：按空白间隙做占用网格 + 连通域聚类，把独立成行的图名/说明文字就近并入最近图纸。
4. **逐张导出**：复制到新 DXF（保留图层/线型/文字样式/块定义），实体按图框范围归属，可独立用 CAD 打开。

---

## 二、快速开始（本地 CLI，先验证效果）

要求：Python 3.9+。

```bash
git clone https://github.com/qxqafs/cad-drawing-segmenter.git
cd cad-drawing-segmenter
pip install -r requirements.txt          # ezdxf；处理 PDF 再 pip install pymupdf

# 1) 生成 7 张演示图纸，验证环境
python3 skills/cad-drawing-segmenter/scripts/make_demo_dxf.py --out /tmp/demo.dxf
python3 skills/cad-drawing-segmenter/scripts/cad_segmenter.py --input /tmp/demo.dxf --out /tmp/demo_out

# 2) 处理自己的图纸（DXF / DWG / PDF / 目录）
python3 skills/cad-drawing-segmenter/scripts/cad_segmenter.py --input "你的图纸.dxf" --out "./cad_output"
```

期望看到 7 张图纸：`建筑/1层/建筑平面图`、`结构/1层/梁配筋图`、`结构/2层/板配筋图`、`结构/2层/柱平法施工图`、
`结构/通用/结构设计总说明`、`结构/屋面层/梁板配筋图`、`结构/地下1层/墙柱平法施工图`。

跨图关联 + 剖面↔配筋核对演示（10 张）：

```bash
python3 skills/cad-drawing-segmenter/scripts/make_demo_relations_dxf.py --out /tmp/demo_rel.dxf
python3 skills/cad-drawing-segmenter/scripts/cad_segmenter.py --input /tmp/demo_rel.dxf --out /tmp/demo_rel_out --no-export
# 期望：[关联] 链接 9 条（弱关联 0）｜一致性核对：一致 2 / 不一致 1 / 待确认 0｜缺口提示 0 条
# 其中 C03：一层2-2剖面图 ↔ 一层梁配筋图 · KL1 下部纵筋 剖面 5Φ22 ≠ 配筋图 4Φ25
```

安装专业“系统图 ↔ 大样图 ↔ 平面图”演示（30 张，给排水/电气/暖通）：

```bash
python3 skills/cad-drawing-segmenter/scripts/make_demo_install_dxf.py --out /tmp/install_demo.dxf
python3 skills/cad-drawing-segmenter/scripts/cad_segmenter.py --input /tmp/install_demo.dxf --out /tmp/install_out --no-export
# 期望：30 张图纸；链接 46 条（系统图↔平面图 15、安装大样图↔平面图 15、系统图↔安装大样图 13、图号引用 3）
# 安装三图对应链 21 条，全部“三方对应完整”；弱关联 0｜缺口提示 0
```

DWG 需要本机有免费转换器（ODA File Converter 或 LibreDWG）：
`python3 skills/cad-drawing-segmenter/scripts/dwg_convert.py --check`。

---

## 三、安装到各个 AI

### 方式 A：一行命令（推荐，覆盖 Claude Code / Codex / Cursor / Gemini CLI 等 20+ 客户端）

```bash
# 查看仓库里的 skill
npx skills add qxqafs/cad-drawing-segmenter --list

# 自动探测本机 AI 并全局安装
npx skills add qxqafs/cad-drawing-segmenter --skill cad-drawing-segmenter --global

# 指定客户端（可多个）
npx skills add qxqafs/cad-drawing-segmenter --skill cad-drawing-segmenter \
  --agent claude-code --agent codex --agent cursor --agent gemini-cli --global --yes
```

> `npx skills` 是 Vercel Labs 的 Agent Skills 安装器（`skills.sh`），会自动把 Skill 复制到各客户端认的目录（见下表）。
> 装完重开 AI 会话即可；当你说“把这份 CAD 图纸按楼层和图种分割一下”时会自动触发。

### 方式 B：Claude Code 插件市场

在 Claude Code 里依次输入：

```text
/plugin marketplace add qxqafs/cad-drawing-segmenter
/plugin install cad-drawing-segmenter@cad-drawing-segmenter
```

本地开发调试：`claude --plugin-dir ./cad-drawing-segmenter`。

（Codex CLI 若支持插件市场：`codex plugin marketplace add qxqafs/cad-drawing-segmenter` → `codex plugin add cad-drawing-segmenter@cad-drawing-segmenter`；否则用方式 A。）

### 方式 C：手动复制（所有客户端通用）

```bash
# macOS / Linux / Git Bash —— 自动探测或指定客户端
bash scripts/install.sh --agent claude-code --agent cursor --global
bash scripts/install.sh --all --project --project-dir /path/to/your/project

# Windows PowerShell
powershell -ExecutionPolicy Bypass -File .\scripts\install.ps1 -Agents claude-code,cursor -Global
```

各客户端 Skill 目录（把 `skills/cad-drawing-segmenter/` 整个文件夹放进去，文件夹名保持 `cad-drawing-segmenter`）：

| 客户端 | 项目级目录 | 用户全局目录 |
|---|---|---|
| Claude Code | `.claude/skills/` | `~/.claude/skills/` |
| Codex (OpenAI) | `.agents/skills/` | `~/.codex/skills/` |
| Cursor | `.cursor/skills/`（也识别 `.agents/skills/`） | `~/.cursor/skills/` |
| Gemini CLI | `.gemini/skills/` | `~/.gemini/skills/` |
| GitHub Copilot | `.github/skills/` | `~/.copilot/skills/` |
| Windsurf | `.windsurf/skills/` | `~/.codeium/windsurf/skills/` |
| Roo Code | `.roo/skills/` | `~/.roo/skills/` |
| Trae / Trae CN | `.trae/skills/` | `~/.trae/skills/` |
| Qwen Code | `.qwen/skills/` | `~/.qwen/skills/` |
| 通用 (`agents`) | `.agents/skills/` | `~/.config/agents/skills/` |

### 方式 D：Claude.ai / Claude Desktop（上传 Skill zip）

```bash
python3 scripts/build_skill_zip.py     # 生成 dist/cad-drawing-segmenter.zip
```

在 Claude 设置 → Capabilities / Skills → 上传 `dist/cad-drawing-segmenter.zip`（需开启代码执行/本地文件工具）。
其他支持“上传 Skill 文件夹/zip”的客户端同理。

### 方式 E：MCP（任何支持 Model Context Protocol 的 AI）

`mcp/server.py` 是纯标准库实现的 MCP stdio 服务，提供 5 个工具：
`segment_cad_drawing`、`list_cad_sheets`、`classify_drawing_text`、`list_cad_layers`、`link_cad_sheets`（跨图关联 + 剖面↔配筋核对）。

把 [`mcp/mcp.example.json`](mcp/mcp.example.json) 的配置合并进客户端的 MCP 配置（Claude Desktop / Cursor / Cline / Cherry Studio 等），
把路径改成你本机的绝对路径（Windows 把 `python3` 改成 `python`，路径用双反斜杠）：

```json
{
  "mcpServers": {
    "cad-drawing-segmenter": {
      "command": "python3",
      "args": ["/absolute/path/to/cad-drawing-segmenter/mcp/server.py"],
      "env": {}
    }
  }
}
```

### 方式 F：没有工具能力的网页 AI（豆包 / Kimi / ChatGPT 网页版等）

把 [`adapters/prompt/standalone-prompt.md`](adapters/prompt/standalone-prompt.md) 粘贴到“系统提示词 / 自定义指令”，
再把本地跑出的 `result.json` / `report.md` / `catalog.csv` 上传给它整理即可。

Cursor 规则：`adapters/cursor/cad-drawing-segmenter.mdc`；Codex：`adapters/codex/AGENTS.snippet.md`；Gemini：`adapters/gemini/GEMINI.snippet.md`；通用规则：`adapters/rules/`。

更详细的安装与排错见 [`docs/INSTALL.md`](docs/INSTALL.md)。

---

## 四、跨图关联与剖面↔配筋一致性（v1.1 起，v1.2 加固，v1.3 补齐安装三图对应）

| 关联/核对 | 判定依据 | 输出 |
|---|---|---|
| 系统图 ↔ 平面图 | 同专业（给排水/电气/暖通）+ 共同编号 `JL1/WL1/XL1/AL1/AP1/HL1/KT1/PY1…`；系统图楼层为“通用”自动兼容；仅同专业且子系统不互斥时才给 `weak` | `links[type=system_plan]` |
| 系统图 ↔ 安装大样图（v1.3） | 同专业同楼栋 + 共同编号（强证据），或同子系统（给水/排水/消防/强电/弱电/火灾报警/空调水/空调风/防排烟…）；子系统互斥（如排水系统图 vs 生活水泵房大样图）不建立关联 | `links[type=system_detail]` |
| 安装大样图 ↔ 平面图（v1.3） | 同专业同楼栋 + 共同编号 / 安装房间关键词（生活水泵房、消防泵房、配电间、弱电间、消防控制室、空调机房、风机房、管道井…）；只保留最具体关键词（“风机房”不会用“机房”去连空调机房）；未注明楼层的大样只有立管编号（JL/WL/FL/XL…）不跨层硬连，需命中关键词或共享设备回路编号（AL/AP/RD/HL/KT…） | `links[type="install_detail_plan"]`；找不到平面图报 `missing.install_plan_missing` |
| 三图对应链（v1.3） | 同一平面图上同时存在 `system_plan` 与 `install_detail_plan`，再核对系统图↔大样图是否直连；三者两两对应=complete，缺一边=partial（不硬凑互斥子系统） | `install.chains[]` + `summary.install` |
| 大样图 ↔ 平面图 | `详见建施-20` 图号引用（按楼栋隔离）；`大样A / 节点①` 索引；`楼梯/卫生间/墙身…` 关键词（只指向平面类图，不指向梁/板配筋图；未注明楼层的大样连接同楼各层平面） | `links[type=drawing_ref / detail_index / detail_keyword]` |
| 剖切索引 ↔ 剖面图 | 平面图/梁配筋图文字中的 `1-1 / 2-2 / A-A` ↔ 剖面图标题索引；**同楼栋优先、同层优先**，本层没有时不串层，改报缺口 | `links[type=section_cut]`；缺剖面报 `missing.section_missing`（evidence 写明“仅其他楼层/其他楼栋存在”） |
| 剖面图 ↔ 配筋图 | `section_cut` 配对 → 按共同梁编号（`KL1(2)`≡`KL1`）核对截面 `b×h`、箍筋 `Φ8@100/200(2)`、上部/下部纵筋（集中标注 `2Φ25;4Φ25` 分号前上、后下）、侧面筋 `G/N`（G 构造 ≠ N 抗扭） | `consistency[]`：`pass` / `mismatch` / `unverified`；`pass` 要求四项核心全部双方有值且一致 |

演示（10 张图）：`make_demo_relations_dxf.py` 生成 给水系统图↔一层给排水平面图（共同 `WL1/WL2/PL1`）、配电系统图↔一层照明平面图（`AL1/AL2`）、
一层平面图 `详见建施-20` → 一层卫生间大样图、剖切 `1-1/2-2` → 两张剖面图；剖面 `1-1` 的 KL1、WKL2 与一层梁配筋图**一致**，剖面 `2-2` 的 KL1 下部纵筋 `5Φ22` 与配筋图 `4Φ25` **不一致**。

### 安装专业三图对应（v1.3）

`scripts/make_demo_install_dxf.py` 生成一套 30 张的安装专业演示图纸（1#楼、1~2 层），覆盖：

- **给排水**：给水/排水/消防给水系统图、一层/二层给排水平面图、一层消防给水平面图；大样含卫生间给排水、生活水泵房、消防泵房、管道井给排水；
- **电气**：强电配电、弱电、火灾自动报警系统图；一层/二层照明、一层动力、弱电、火灾报警平面图；大样含配电箱安装、配电间、弱电间、消防控制室；
- **暖通**：空调水、空调风、防排烟系统图；一层空调水管/风管、防排烟平面图；大样含空调机房、风机房。

实测结果：30 张全部正确分类（仅 3 张未注明楼层的通用大样标需复核）；**链接 46 条**（系统图↔平面图 15、安装大样图↔平面图 15、系统图↔安装大样图 13、图号引用 3），弱关联 0、缺口 0；**安装三图对应链 21 条，全部三方对应完整**。专门验证的负例：生活水泵房大样图虽含 `JL-1/JL-2`，但不能用立管号跨层连到二层平面、也不与排水系统图硬凑三角链；风机房大样图不能连到空调机房平面图；强电系统图不连弱电间大样图。

### 规则细节与局限

规则细节、平法口径、`relations.json` 字段与局限见 [`references/relations-and-consistency.md`](skills/cad-drawing-segmenter/references/relations-and-consistency.md)。

### 复杂整套图纸压力测试（v1.2）

`scripts/make_stress_dxf.py` 内置一套 46 张图、两栋楼（1#/2#）、4 个楼层、5 个专业的压力测试 DXF，专门覆盖真实项目里的坑：

- 两栋楼**复用同一批图号**（建施-03 / 建施-20 / 结施-04 / 结施-06 / 水施-04 / 电施-05）；
- 一层/二层/三层各自都有 `1-1`、`2-2` 剖面；屋面也有 `1-1` 但无对应剖面；
- 一根梁的集中标注拆成 4 行 TEXT（编号+截面 / 箍筋 / 纵筋 / 腰筋），且**实体创建顺序打乱**；
- 剖面纵筋靠图面上下位置区分，同样打乱创建顺序；
- 不一致类型：下部纵筋不同（5Φ22 vs 4Φ25）、箍筋肢数不同（4 肢 vs 2 肢）、侧面筋 `G4Φ12` vs `N4Φ12`、剖面多出配筋图没有的 `L4`；
- 系统图共享编号（给水/排水共享 `WL1/WL2`）、一层/二层/屋面照明共享 `AL`/`AP`、给排水管线 `FL-1` 不得被误读成“2F 楼层”。

```bash
python3 skills/cad-drawing-segmenter/scripts/make_stress_dxf.py --out /tmp/complex_project.dxf
python3 skills/cad-drawing-segmenter/scripts/cad_segmenter.py --input /tmp/complex_project.dxf --out /tmp/complex_out --no-export
# 期望：46 张图纸（仅 1 张“楼梯结构详图”因未注明楼层需人工复核）
# [关联] 链接 39 条（弱关联 0）｜一致性核对：一致 5 / 不一致 4 / 待确认 0｜缺口提示 7 条
```

压力测试实际抓出并修掉的问题（均已写成单元测试）：① `FL-1` 被正则拆出 `2F` → 2 层；② `1#楼` 平面图引用 `建施-20` 同时连到 `2#楼` 大样图；③ 三层平面图的 `2-2` 串连到一、二层剖面图；④ 乱序标注被顺次挂到上一根梁；⑤ `G4Φ12` 与 `N4Φ12` 被当成相同；⑥ 只有截面一项匹配就报 `pass`。

---

## 五、用法示例

对安装好的 AI 直接说：

- “把 `D:\项目\结构施工图.dxf` 按图框拆成单张图纸，并告诉我每张图是哪个专业、哪一层、什么图。”
- “这套图纸里哪些是一层平面图、哪些是一层梁配筋图？分出来并给我一张目录表。”
- “只识别不导出：`结构.dxf` 里一共多少张图？按专业和楼层列个表。”
- “第 2 张图人工确认是二层梁配筋图（一层顶梁），写进 overrides 重新导出。”
- “`整套图纸.pdf` 每页拆成一个 PDF，文件名带专业_楼层_图种。”
- “给水系统图和给排水平面图对得上吗？系统图的立管编号在平面图里都有吗？”
- “检查一下 1-1 剖面图和一层梁配筋图对不对应：KL1 的截面、箍筋、上下部纵筋是否一致，不一致的列出来。”
- “这套图里大样图分别被哪些平面图引用？有没有大样图没有出处？”

### 输出示例

```
cad_output/
├── result.json             # 每张图的 bbox、分类、置信度、证据、reasoning 思考链（内嵌 relations 摘要与明细）
├── relations.json          # 跨图关联 links / 缺口 missing / 剖面↔配筋核对 consistency / summary
├── catalog.csv             # 序号,专业,楼层,图种,构件,图名,图号,比例,置信度,需复核,输出文件
├── report.md               # 中文报告：分类汇总 / 逐张思考链 / 需复核清单 / 口径提醒 / 跨图关联 / 剖面↔配筋核对
└── segments/
    ├── 01_建筑_1层_建筑平面图.dxf
    ├── 02_结构_1层_梁配筋图（梁平法施工图）.dxf
    ├── 03_结构_2层_板配筋图（板平法施工图）.dxf
    └── ...
```

报告样例见 [`skills/cad-drawing-segmenter/examples/sample_report.md`](skills/cad-drawing-segmenter/examples/sample_report.md)，
关联与核对样例见 [`examples/sample_relations_report.md`](skills/cad-drawing-segmenter/examples/sample_relations_report.md)、
[`examples/sample_relations.json`](skills/cad-drawing-segmenter/examples/sample_relations.json)；安装专业三图对应（30 张安装演示）见 [`examples/sample_install_report.md`](skills/cad-drawing-segmenter/examples/sample_install_report.md) 和 [`examples/sample_install_relations.json`](skills/cad-drawing-segmenter/examples/sample_install_relations.json)，
完整输出结构见 [`references/output-schema.md`](skills/cad-drawing-segmenter/references/output-schema.md)，
核对口径与局限见 [`references/relations-and-consistency.md`](skills/cad-drawing-segmenter/references/relations-and-consistency.md)。

### 常用 CLI 参数

| 参数 | 说明 |
|---|---|
| `--input, -i` | DXF/DWG/PDF 文件或目录 |
| `--out, -o` | 输出目录（默认 `./cad_output`） |
| `--no-export` | 只识别不导出逐张 DXF |
| `--no-grid` | 无图框时不做网格聚类兜底 |
| `--min-frame-size` | 图框最小边长（mm 图默认 5000，m 图自动 5） |
| `--name-template` | 导出文件名模板，默认 `{seq:02d}_{discipline}_{floor}_{drawing_type}` |
| `--overrides` | 人工复核覆写 JSON（按图纸序号） |
| `--no-relations` | 关闭跨图关联与剖面↔配筋一致性核对（不生成 `relations.json`） |

### 人工复核覆写（overrides.json）

```json
[
  {},
  {"floor": "2层", "note": "人工确认：一层顶梁即二层楼面梁"},
  {"discipline": "结构", "drawing_type": "板配筋图（板平法施工图）", "element": "板"}
]
```

```bash
python3 skills/cad-drawing-segmenter/scripts/cad_segmenter.py --input 结构.dxf --out out --overrides overrides.json
```

---

## 六、验证与测试

```bash
python3 tests/test_segmenter.py
# 29 项测试：规则（结构剖面图/系统图通用/FL-1 不误判楼层）、带图框演示、无图框网格聚类、布局出图、
# overrides、跨图关联（系统图↔平面图/大样图↔平面图/剖切索引↔剖面图）、剖面↔配筋一致性（一致+不一致）、
# --no-relations、MCP 握手与 link_cad_sheets 工具调用、46 张两栋楼复杂压力测试（楼栋隔离/同层优先/乱序空间归属/
# G/N 类型/部分核对不得报一致）、30 张安装专业三图对应（系统图↔大样图↔平面图 21 条完整链）
python3 tests/test_model_builder.py      # 8 项：23 张演示→建模→IFC/Revit/GTJ/GQI 包
python3 tests/test_complex_building.py   # 5 项：63 张复杂综合楼→480 构件→GTJ/GQI 自检
python3 tests/test_realworld_recognition.py  # 8 项：11 张真实施工图风格脏数据→26 构件
python3 tests/test_scope_guard.py        # 8 项：26 张范围门控/误判陷阱→35 构件、拦截 60 条
# 合计 58 项通过（Linux 云主机，2026-12-21）
```

---

## 七、边界与限制（请先读）

- **DWG 不能直接读**：依赖本机 ODA File Converter / LibreDWG，或让用户在 CAD 里另存 DXF。脚本会给出明确提示。
- **天正/TArch 自定义对象**：ezdxf 读不到代理实体，请先在 CAD/天正中“导出 T3/分解对象/另存 DXF”。
- **外部参照（XREF）**未绑定时，图框/图名可能不在本文件内。
- **扫描版 PDF / 图片**没有文字层，分类会标 `needs_review=true`，需要视觉模型或人工复核。
- 规则引擎擅长“整套施工图”的常规命名；遇到非常规图名、英文图纸、非标图框时会落兜底规则并标低置信度——**不要跳过人工复核**。
- **跨图关联与核对只基于文字标注**：不读取几何尺寸；剖切符号/大样索引若是块内图形或自定义符号而非文字，可能识别不到；扫描件、天正代理对象、外部参照同样受限。
- 剖面↔配筋核对只比对**标注值**是否一致（截面、箍筋、上下部纵筋、侧面筋）；`weak` 关联、`unverified` 待确认项必须人工核对；不判断钢筋构造或规范满足性。
- 同一根梁存在原位标注（某跨单独加筋）时可能与集中标注不同，属正常现象，需结合剖面图画的是哪一跨判断。
- 多楼栋放在同一个 DXF 里且图号重复时，需要图名或图内文字出现 `1#楼 / 2#楼` 这类楼号才能自动隔离；整套图完全没有楼号文字时无法区分楼栋，请按楼栋拆文件后再运行。
- 梁标注的“空间归属”按文字坐标最近原则（同列上下优先、同行左右次之）；若一张图上同一个梁编号出现多次（如多个剖面/多跨分别标注），当前会合并为一根梁，需结合 overrides 或人工复核。
- 剖面图与配筋图的 `pass` 仅表示四项核心（截面、箍筋、上/下部纵筋）双方都有标注且一致；任一项缺失会降为 `unverified`，不冒充一致。
- 安装三图对应只看**图名/正文文字与编号**（立管/设备/回路编号、房间关键词、子系统词典），不追踪管线几何走向，也不校验设备选型或水力计算；编号命名不规范的图纸可能只能给 `partial`/弱关联。
- 安装大样图未注明楼层时属于通用大样：可同时连到同楼栋多张平面图（最多 8 张）并在 evidence 写“需人工确认适用楼层”；`system_detail` 系统图↔大样图最多保留 12 条候选。
- 子系统词典目前覆盖给排水（给水/排水/消防）、电气（强电/弱电/火灾报警/防雷接地）、暖通（空调水/空调风/防排烟/通风/采暖）；方言式命名（如“动力配电”与“强电”是否同系统）按内置同义词判断，特殊项目可用 overrides 修正后再重跑。
- 分类与核对结果用于图纸整理、翻模/算量前处理；不替代施工图审查与专业判断。

---

## 八、参考来源（B 站及公开资料）

- B 站：CAD设计利器：图框分割功能 — <https://www.bilibili.com/opus/1010256142873395222>
- B 站：CAD图纸分割助手 — <https://www.bilibili.com/opus/999145015254974496>
- B 站：CAD图形导入软件后的识别的详细步骤 — <https://www.bilibili.com/read/cv7450850/>
- B 站：钢筋识图-配筋信息含义 — <https://www.bilibili.com/opus/732320915174457397>
- B 站：建筑图纸识图教程 — <https://www.bilibili.com/read/cv27634799/>
- B 站：工程图纸这么看 — <https://www.bilibili.com/opus/592499684900264090>
- B 站：平法识图实训（22G101） — <https://www.bilibili.com/video/av946292504/>
- B 站：AI建模翻车6轮实录 — <https://www.bilibili.com/video/BV1U9sJ6NEvi/>
- B 站：CrownCAD AI 拆解总装结构与零件详图 — <https://www.bilibili.com/video/BV1Gy4F64EH8/>
- B 站：帮图Mind 上线（工程图纸专家模型 + 智能体分工） — <https://www.bilibili.com/video/BV13tyWz7EvA/>
- B 站：把 CAD 图纸喂给 workbuddy（图层语义归类/误判改规则重跑/知识库追问） — <https://www.bilibili.com/video/BV1AAkpzZEJb/>
- B 站：ezdxf 工具介绍 — <https://www.bilibili.com/opus/1281209764027564041>
- 广联达 BIMMAKE CAD识别帮助 — <http://bimhelp.glodon.com/@bimmake/CADshibie-1.html>
- 广联达睿图 IQCAD 图纸解析引擎 — <https://aecore.glodon.com/docs/iqcad/product_1_info.html>
- B 站：广联达 BIMMAKE CAD 识别/楼层表/分割图纸 — <https://www.bilibili.com/video/av523708486/>
- B 站：识别柱大样的条件与操作技巧 — <https://www.bilibili.com/video/BV1se411d7CP/>、<https://www.bilibili.com/video/av235093427/>
- B 站：GTJ 建模顺序（先柱、主梁后次梁、集中/原位标注） — <https://www.bilibili.com/video/BV1fy4y1d7nh/>
- B 站：梁识别提取边线/集中标注/原位标注 — <https://m.bilibili.com/video/av50040414.html>
- B 站：同名梁/高低跨/起始跨与原位标注注意点 — <https://www.bilibili.com/video/BV15N411T7Qq/>
- B 站：ArchFlow 开源 CAD→建筑语义模型工作流 — <https://www.bilibili.com/video/BV1RDNV6VEyG/>
- B 站：图框/轴网/图名自动分割与 DWG 导出 — <https://www.bilibili.com/video/BV1ue4BeEEnm/>、<https://www.bilibili.com/opus/999145015254974496>
- B 站：GTJ 柱大样与暗柱/端柱识别 — <https://m.bilibili.com/opus/936004726788456483>
- B 站：平法标注与悬挑跨号 — <https://m.bilibili.com/opus/641494146449670200>
- 广联达 GTJ2025 板识别帮助 — <https://aecore.glodon.com/doc/GTJ2025/0950b3c00572441f901995db0588e5dc>
- 广联达 CAD 翻模顺序（添加/比例/分割/定位/识别） — <https://m.fwxgx.com/articles/5501>

本插件为独立实现，与上述任何机构/产品无隶属关系。

---

## License

MIT © 2026 qxqafs