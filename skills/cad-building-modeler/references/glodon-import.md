# 广联达 GTJ / GQI 导入事实与操作（v2.6.0）

## 1. 公开资料结论（截至 2026-12）

1. **GTJ 土建计量**：可以从 CAD 图纸（DWG/DXF）识别建模；三维模型导入走 **GFC（`.gfc2`/`.gsm`）**——由 Revit 安装广联达 BIM 算量插件后导出，再在 GTJ 左上角 `T → 导入 → 导入 GFC`；GTJ **不能直接导入 IFC**，IFC 是通用交换格式，可用于 Revit/BIMMAKE 中转。
2. **GQI 安装计量**：可以导入 CAD 图纸识别安装构件；三维导入支持 Revit 经 GFC for GQI 插件导出的 GFC；若已有 GTJ 土建模型，在 GTJ 左上角 `T → 导出 gshmd`，再在 GQI `BIM 模型/GTJ 模型管理 → 导入土建模型` 选择 `.gshmd`。
3. **GFC 标准**：`gfc.glodon.com/GFC2` 公开了 GFC2 的对象模型/格式说明（EXPRESS 风格），但广联达 GTJ/GQI 工程文件及造价领域实体的实际序列化细节并不足以让第三方可靠生成可导入文件，且本机没有 Windows 广联达客户端做闭环验证。因此本插件**不生成 .GTJ/.GQI/.gfc2/.gshmd**，只输出可验证的 DXF/IFC/CSV/XLSX 桥接包。
4. **参考的 AI 算量平台**：B 站 `BV1FJs46rEHd`（Rudy的数字分身，标题「AI 自动算量建模完整演示｜1 小时算完一栋楼」）展示的流程是：CAD 图纸进 → 按专业/子系统拆分（给排水、消防、暖通等）→ 智能体识别并自建三维模型 → 规则校核（如给水环路闭合）→ 导出清单；同账号 `BV1wdkSzTEJK`（暖通水系统自动建模实操）、`BV1s4mfz1Ek5`（AI算量 3D 模型与造价清单，AutoCAD+AI）是同一思路的展开。其平台未公开文件格式，本技能只借鉴“分类→分专业识别→建模→校核→清单”的流程，与其无关联、未合作。

## 2. 本插件输出的导入桥接包

位于输出目录 `glodon/`：

| 文件 | 列/内容 |
|---|---|
| `gtj_components.csv` | 序号、楼层、广联达构件类别、构件名称/编号、构件ID、截面/厚度(mm)、材质/混凝土等级、定位/坐标(m)、长度/高度(m)、配筋信息、体积(m3)、模板/面积(m2)、钢筋量(kg)、数量(樘/个)、来源图号、来源图名、置信度、备注 |
| `gqi_components.csv` | 序号、楼层、专业、子系统/回路、广联达GQI构件类型、构件名称/编号、构件ID、规格/截面、材质、起点、终点、长度(m)、表面积(m2)、数量、主要工程量、单位、来源图号、来源图名、备注 |
| `rebar_schedule.csv` | 序号、楼层、构件类别、构件名称、构件ID、钢筋项目、直径(mm)、重量(kg)、来源图号、备注 |
| `model_elements.csv` | 全部构件 + 几何 JSON + 配筋 JSON + 算量 + 来源 + 置信度 |
| `glodon_workbook.xlsx` | 上述 4 张表的 Excel 版本（带表头样式、冻结首行、筛选） |
| `glodon_bridge.json` | 计数、文件清单、导入路径、`native_binary_written: false`、验证状态 |
| `glodon_import_guide.md` | 按广联达菜单逐步导入 + 楼层表 + 核对清单 + 边界 |
| `glodon_recognition_check.md` / `.json` | 识别前静态格式自检（v2.2 起）：逐 DXF audit、图层、梁集中标注、GQI 标签对齐；不是客户端实测 |

上级目录同时有：`glodon_cad/`（**v2.3 推荐**：逐层 GTJ + 逐层逐专业 GQI，见下）、`glodon_cad_import.dxf`（全楼层汇总兼容图，单位 mm，1m=1000；1:100）与 `building_model.ifc`。

### 2.1 `glodon_cad/` 逐层逐专业文件包（v2.6.0）

| 文件 | 内容 |
|---|---|
| `GTJ-BASE.dxf` / `GTJ-F1.dxf` … / `GTJ-RF.dxf` | 每层一张，**只含该层土建/建筑构件**；独立基础/条形基础/筏板/承台/桩/基础梁放 `GTJ-BASE.dxf`（对应基础层）；原点与轴网统一、单位 mm |
| `GQI-F1-给排水.dxf`、`GQI-F1-暖通.dxf`、`GQI-F1-电气.dxf`、`GQI-F1-消防.dxf`、`GQI-F1-消防电.dxf` | 每层按 5 个安装专业拆分（屋面层无安装构件不出文件）；无该专业构件时也不出空文件 |
| `glodon_cad_package.json` | 每个文件对应的软件、楼层、专业、构件数、图层清单 |
| `layer_mapping.csv` | **v2.6 新增**：软件/适用文件/图层/对应构件/建议识别操作/备注，共 19 行 |

> 为什么拆：GTJ 按楼层识别构件，全楼层叠在一张 DXF 容易串层/遮挡；GQI 按专业识别，给排水/电气/消防/消防电混在一张图会增加选层与系统归属错误。逐层逐专业文件让每次“添加图纸→提取”→ 只面对一个楼层、一个专业。
>
> **成品视图对照（v2.6）**：`preview_gtj.png` 模拟 GTJ 深色三维成品（柱紫/梁黄/板粉/墙橙/门窗蓝/基础绿/桩蓝 + 轴网）；`preview_gqi.png` 模拟 GQI 安装三维成品（给水/排水/消防/暖通/电气分色，风管矩形实体、设备/阀门盒体、建筑淡参照）；`preview.png` 为浅色双联报告图。均为 `model.json` 同源渲染，**不是广联达客户端截图**。
>
> **推荐识别顺序（GTJ）**：提取轴网并定位 → 柱 → 墙 → 门窗洞 → 梁 → 板 → 基础/承台/桩/基础梁 → 楼梯 → 二次结构；识别后切三维核对轴网/标高/层间连续。**GQI**：先按楼层+专业拆图，再识别设备/管线/阀门，切「实体模型」三维校验立管与系统闭合。

## 3. 图层与标注约定（v2.6.0）

### GTJ 图层

| 图层 | 内容 | 标注示例 |
|---|---|---|
| `GTJ-轴网` | 轴线 + A1 交点文字 + 单层标题 | `A1`、`楼层：一层 标高 0.000m` |
| `GTJ-柱边线` / `GTJ-柱标注` | 柱截面矩形 / 柱编号+截面 | `KZ1 500×500` |
| `GTJ-梁边线` / `GTJ-梁标注` | 梁平面矩形 / **多行平法集中标注**：`KL1(1) 300×700`、`C8@100/200(2)`、`4C25;6C25`（有侧面筋加 `G4C12`） | 对应 GTJ「提取边线」+「提取集中标注/自动提取标注」 |
| `GTJ-基础梁` | 基础梁矩形 + 多行集中标注（同上） | `JCL1(1) 300×700` / `C8@100/200(2)` / `4C25;4C25` |
| `GTJ-板边线` / `GTJ-板标注` | 板区格 / 板编号+厚度 | `LB1 h=120`（悬挑 `XB1 h=100`，屋面板 `WB1 h=120`） |
| `GTJ-墙边线` / `GTJ-墙标注` | 墙线 / 编号+厚度+类型 | `Q1 200 剪力墙`、`MQ1 200 砌体墙` |
| `GTJ-基础` | 独立基础/条形基础/筏板/承台/桩轮廓 + 编号尺寸；桩带直径与桩长 | `DJ01 2000×2000×600`、`CT1 2400×2400×1000`、`ZH1 D600 L12000` |
| `GTJ-门` / `GTJ-窗` / `GTJ-楼梯` | 闭合洞口矩形 + 编号尺寸 / 楼梯轮廓+尺寸 | `M1021 1000×2100`、`C1518 1500×1800`、`LT1 2600×4800` |

### GQI 图层

| 图层 | 专业/系统 | 标注示例 |
|---|---|---|
| `GQI-给水` | 给水 | `JL-1 DN50 给水` |
| `GQI-排水` | 排水 | `WL-1 DN100 排水` |
| `GQI-消防` | 消防 | `XL-1 DN100 消防` |
| `GQI-空调水` | 暖通水 | `KT-1 DN80 空调水` |
| `GQI-空调风` | 空调风管 | `KT-F1 800×400` |
| `GQI-防排烟` | 防排烟风管 | `PY-1 800×500` |
| `GQI-通风` | 通风风管 | `TF-1 630×320` |
| `GQI-强电` / `GQI-弱电` / `GQI-火灾报警` | 桥架（矩形双线 + 规格） | `AL1-TR 200×100`、`RD1-TR 100×50` |
| `GQI-配管` / `GQI-弱电配管` / `GQI-火灾报警配管` | 电气配管（按强电/弱电/火灾报警分层，单线 + 管材管径） | `AL1-WL PC25`、`RD1-WL PC20`、`FAS-WL PC20` |
| `GQI-设备` / `GQI-阀门` | 设备/配电箱/风机/阀门，标签带类别与外形尺寸 | `AL1 配电箱 600×400`、`KT1 空调机组 1200×600`、`ZJF1 DN100` |

> 标注去掉了系统后缀（如 `JL-1 DN50`，不再写 `给水`），系统归属由所在图层表达；GQI 识别时按图层/颜色选管线即可。消防电（火灾报警）从电气专业中单独拆出 `GQI-消防电` 文件与 `GQI-火灾报警配管` 图层，便于用报警管线提量。

> GTJ/GQI 的 CAD 识别对图层名没有强制唯一约定（可在软件内“提取边线/标注”时手动指定），以上图层是为了让自动提取逻辑明确、人工选层方便；识别不全时直接对照 `glodon_workbook.xlsx` 的坐标/截面手工补画。

## 4. 导入步骤

### 路径 A：GTJ + GQI 直接添加 DXF

1. GTJ 新建工程 → 选择地区（默认江西）及清单/定额、平法规则（22G）；工程设置→楼层设置按 `glodon_import_guide.md` 楼层表输入（含 `基础层 -1.800`、`一层 0.000` … `屋面层 15.000`）。
2. **切到对应楼层**（如一层）→ 图纸管理 → 添加图纸 → `glodon_cad/GTJ-F1.dxf` → 定位/对齐 → 识别轴网。
3. 依次提取柱边线+柱标注识别柱；墙边线+墙标注识别墙；门窗识别门窗洞；梁边线+梁标注（多行集中标注）识别梁；板边线+板标注（`h=`）识别板；楼梯识别楼梯。识别规则提示选层时按上表选 `GTJ-*` 图层。
4. 切到基础层 → 添加 `glodon_cad/GTJ-BASE.dxf` → 识别基础/承台/桩（`GTJ-基础`）、基础梁（`GTJ-基础梁`）。
5. 其余楼层重复 2–4；汇总计算，与 `report.md` 按楼层/构件对账；差异来自规则（扣减、锚固、节点）属正常，以 GTJ 内置为准。
6. GQI 新建工程 → 按楼层、按专业分别添加 `glodon_cad/GQI-<楼层>-<专业>.dxf` → 在给排水/暖通/电气/消防/消防电专业中识别对应图层；对照 `glodon_workbook.xlsx` 的「GQI安装构件」表核对规格与系统编号。
7. 有 GTJ 模型时：GTJ 左上角 T → 导出 gshmd → GQI 导入土建模型。
8. 若某构件识别不理想，可回退到全楼层汇总 `glodon_cad_import.dxf` 手动选层；两种图的坐标原点一致。

### 路径 B：Revit → GTJ（保留三维；**文档主推路径**）

1. **Revit 打开 IFC 前的准备**：`文件 → 打开 → IFC 选项`，模板选最少族/视图的空白或建筑样板；核对 `导入 IFC 类映射`：IfcColumn→结构柱、IfcBeam→结构框架、IfcSlab→楼板、IfcWall→墙、IfcFooting/IfcPile→结构基础、IfcDoor/IfcWindow→门/窗、IfcStair→楼梯、IfcPipeSegment→管道、IfcDuctSegment→风管、IfcCableCarrierSegment→电缆桥架（`.CONDUITSEGMENT.` 映射电线管）、IfcValve→管道附件、IfcFan→机械设备、IfcElectricDistributionBoard→电气设备。
2. **打开（不是链接）**：`文件 → 打开 → IFC`，选择 `revit_handoff/revit_import.ifc`；`插入 → 链接 IFC` 生成的是只读参照，不能作为可编辑原生模型导出 GFC。
3. 等待导入后检查楼层（一层 0.000、二层 3.600）、构件类型名（`框架柱 KZ1`、`框架梁 KL1`、`屋面框架梁 WKL1`、`基础梁 JCL1`、`现浇板 LB1`、`剪力墙 Q1`、`砌体墙 MQ1` 等），并 `文件 → 另存为 → 项目` 保存 `.rvt`。
4. **安装插件**：G+工作台 → 软件管家 → 搜 `revit`，安装 GTJ 对应的接口插件（Revit 出现 `广联达BIM算量` 选项卡）；安装完成后重启 Revit。
5. **导出 GFC**：`广联达BIM算量` 选项卡 → `登录` → `工程设置` → `工程概况`（工程名称/结构类型/设防烈度/檐高/抗震等级/室外地坪标高）→ 下一步 → `楼层转化`（勾选一层/二层，设首层为一层，改砼标号）→ 下一步 → `构件转化`（逐行核对类别，对照 `revit_handoff/revit_type_mapping.csv`）→ 下一步 → `构件楼层归属`（可按楼层分割柱）→ 完成 → `导出全部图元`（或可见图元）→ 选楼层/构件 → `导出`，保存 `.gfc`/`.gfc2`。
6. **GTJ 导入**：GTJ 新建工程（同地区/规则）→ 左上角橙色 T → `导入` → `导入 GFC` → 选择文件 → 原点对齐/楼层匹配 → 逐层复核截面、标高、材质、钢筋 → 汇总计算。
7. 钢筋说明：GFC 不保证携带完整国标钢筋，需在 GTJ 中复核/重配；本插件 `quantities.json`/`rebar_schedule.csv` 可作为对量依据。

### 路径 C：Revit → GQI（安装三维）

1. G+工作台 → 软件管家 → 搜 `Revit to GFC for GQI` → 一键安装 → 重启 Revit（支持版本以 G+工作台实际显示为准；公开帮助常见 Revit 2015–2023）。
2. Revit 打开 `revit_handoff/revit_import.ifc` 并另存 `.rvt`（同路径 B 的步骤 1–3）；确认管道/风管/桥架/配管/设备在 Revit 中分别属于 `管道`、`风管`、`电缆桥架`、`电线管`、`机械设备/电气设备`等类别（若在 `常规模型`，回到 `IFC 选项` 调整类映射重开）。
3. 在 Revit 顶部 GQI 插件选项卡点击 `导出安装计量文件`/`导出GFC`（不同版本名称略有差异），选楼层与安装专业 → 保存 `building_model_gqi.gfc`。
4. GQI 新建工程 → `导入Revit三维实体`（部分版本叫 `导入GFC`/`导入BIM模型`）→ 选择 `.gfc` → 楼层匹配/定位 → 分专业核对系统、管径、风管截面、桥架/配管规格、设备数量 → 汇总计算。
5. 备选：路径 A 的 DXF；或 GTJ 左上角 T → `导出` → `导出 gshmd` → GQI `导入土建模型`。

> 详细逐步指南（含常见问题）见输出目录 `revit_handoff/revit_glodon_import_guide.md`。

## 5. 已做验证与未做验证

| 项 | 状态 |
|---|---|
| `building_model.ifc` 文本结构 | `ifcopenshell.open` 成功；示例已用 `--strict-ifc` 运行 `validate(..., express_rules=True)` 0 条记录；默认快速模式仅 schema/基础规则，报告标注 `validation_mode=basic`；结果按 IFC SHA-256 缓存（v2.6.0） |
| IFC 构件/属性/工程量（演示） | 3 层（BASE/F1/F2）：24 柱、39 梁、12 板、10 墙、12 基础、2 楼梯、4 门、6 窗、458 钢筋实体；`NetVolume` 合计 = 混凝土 + 砌体 = 170.142 m³ |
| v2.1 Revit 增强 | 中文 `\X2\` 转义；10 个 `IfcOpeningElement`+`IfcRelVoidsElement`；9 个 `IfcDistributionSystem`；5 种 `IfcMaterial`；各构件 `IfcXxxType`（如 `框架柱 KZ1`）；MEP：23 `IfcPipeSegment`、4 `IfcDuctSegment`、8 `IfcCableCarrierSegment`、1 `IfcValve`、2 `IfcElectricDistributionBoard`、1 `IfcFan`、2 代理设备；`ifcopenshell.geom` 抽检无异常 |
| `revit_handoff/` | 6 个文件齐全：`revit_import.ifc`、`revit_type_mapping.csv`（150 行）、`revit_ifc_class_map.csv`、`revit_glodon_import_guide.md`、`revit_handoff.json`（`ready_for_revit: true`，命名检查 150/150 通过）、`revit_ifc_check.md` |
| `glodon_cad/`（演示） | 3 个单层 GTJ（BASE/F1/F2）+ 8 个单层单专业 GQI；`glodon_recognition_check`：audit 0 错误、39 根梁集中标注全覆盖、41 个 GQI 标签 0 缺失 |
| 复杂验证（63 张） | 480 构件、38 类、6 层；`glodon_cad/` 6 个 GTJ + 20 个 GQI；134 根梁集中标注全覆盖、119 个 GQI 标签 0 缺失、audit 0 错误；IFC 34,650 实体、EXPRESS 0 错误 |
| 真实施工图风格/脏数据（11 张） | 26 构件、未匹配 0、19 类；多行梁集中标注 2 组、原位标注 2 条、楼层表 4 行；`glodon_audit` 通过；快速 IFC 校验 0 错误（v2.6.0） |
| v2.3 性能基准（同机 63 张） | `model_builder` 11.68 s → 5.87 s（约 −50%）；生成→分割→提取→建模整流程 16.49 s → 11.57 s（约 −30%）；原因：默认 `express_rules=False` + IFC 哈希缓存 |
| Windows Revit 实测 | **未做**（当前 Linux 云主机无 Revit/Windows）；IFC 通过 schema/EXPRESS/几何抽检，不替代客户端打开实测 |
| `glodon_cad_import.dxf` | `ezdxf.audit()` 0 errors / 0 fixes；图层齐全（GTJ-*/GQI-*） |
| `model_3d.dxf` | `ezdxf.audit()` 0 errors / 0 fixes |
| Excel/CSV | openpyxl 读取 4 个工作表；行数 109 / 41 / 245 / 150 |
| Windows 广联达客户端实测 | **未做**（当前 Linux 云主机无 GTJ/GQI/加密锁）；导入后的人工核对不可省略 |
| 原生 `.GTJ/.GQI/.gfc2/.gshmd` 写入 | **不支持**（闭源，无官方写入 SDK） |

## 6. 参考链接

- GTJ2025 识别梁/提取集中标注官方帮助：`https://aecore.glodon.com/doc/GTJ2025/8241bfeb559b48d4acc3b49a908e6bfb`
- GTJ 识别梁操作帮助：`https://www.kancloud.cn/glodon_mojia/gmj_help/1490927`
- GQI 消防报警管线（报警管线提量）：`https://m.fwxgx.com/articles/232858`
- GQI 识别功能索引：`https://aecos.glodon.com/ext-product/help/tn8x76ct/zomfejw4/v1/w52nh67m`
- GQI2021 消防专项：`https://aecore.glodon.com/doc/GQI2021/44ee55894e1f4320b521e6e2006777ee`
- B 站视频：`https://www.bilibili.com/video/BV1FJs46rEHd/`（同账号：`BV1wdkSzTEJK`、`BV1s4mfz1Ek5`）
- B 站 CAD 识别/建模优化参考：BIMMAKE CAD 识别 `https://www.bilibili.com/video/av523708486/`；柱大样 `https://www.bilibili.com/video/BV1se411d7CP/`；建模顺序 `https://www.bilibili.com/video/BV1fy4y1d7nh/`；梁标注提取 `https://m.bilibili.com/video/av50040414.html`；同名梁/跨号 `https://www.bilibili.com/video/BV15N411T7Qq/`；ArchFlow `https://www.bilibili.com/video/BV1RDNV6VEyG/`；图框分割 `https://www.bilibili.com/video/BV1ue4BeEEnm/`、`https://www.bilibili.com/opus/999145015254974496`；暗柱/端柱 `https://m.bilibili.com/opus/936004726788456483`；平法悬挑跨号 `https://m.bilibili.com/opus/641494146449670200`
- 广联达 GTJ2025 板识别帮助：`https://aecore.glodon.com/doc/GTJ2025/0950b3c00572441f901995db0588e5dc`；CAD 翻模顺序：`https://m.fwxgx.com/articles/5501`
- 广联达 GFC 标准公开页：`https://gfc.glodon.com/GFC2/`
- 广联达官方帮助/服务新干线关于 GTJ 导入 GFC、GQI 导入 GTJ gshmd 与 Revit 插件的公开问答（具体菜单名以所用 2021/2025/2026 版本为准，版本间入口可能略有差异）：
  - Autodesk：在 Revit 中使用 IFC 文件（文件→打开→IFC vs 插入→链接 IFC）：`https://www.autodesk.com.cn/support/technical/article/caas/tsarticles/tsarticles/CHS/ts/15wosBcKG2bZBu4NU5VcIT.html`
  - 广联达 BIMMAKE 帮助：导入 Revit（广联达BIM算量插件 GFC 导出流程，支持 revit2015–2023）：`http://bimhelp.glodon.com/@bimmake/daoruRevit.html`
  - 广联达服务新干线：Revit 图怎么导入安装计量 GQI（安装 `Revit to GFC for GQI`，GQI `导入Revit三维实体`）：`https://m.fwxgx.com/articles/231595`
  - 广联达服务新干线：GQI 软件中如何导入 GTJ 模型（gshmd）：`https://www.fwxgx.com/questions/4628321`
  - 广联达 AECORE：安装计量 GQI2021 土建模型共享（GTJ 导出 gshmd）：`https://aecore.glodon.com/doc/GQI2021/ca78ba8882d446beac2451cc8d549a7d`
  - 广联达《Revit 导入广联达 GTJ 建模交互规范》（梁/柱族类型命名关键字）：`http://np.gov.cn/cms/pages/40480284615250000/attachments/%E5%B9%BF%E8%81%94%E8%BE%BE%E7%AE%97%E9%87%8F%E6%A8%A1%E5%9E%8B%E4%B8%8ERevit%E5%9C%9F%E5%BB%BA%E4%B8%89%E7%BB%B4%E8%AE%BE%E8%AE%A1%E6%A8%A1%E5%9E%8B%E5%BB%BA%E6%A8%A1%E4%BA%A4%E4%BA%92%E8%A7%84%E8%8C%83-GTJ.pdf`