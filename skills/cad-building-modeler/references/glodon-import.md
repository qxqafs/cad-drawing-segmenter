# 广联达 GTJ / GQI 导入事实与操作（v2.0.0）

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

上级目录同时有 `glodon_cad_import.dxf`（每层一张平面，单位 mm，1m=1000；1:100）与 `building_model.ifc`。

## 3. 图层约定（`glodon_cad_import.dxf`）

### GTJ 图层

| 图层 | 内容 | 标注示例 |
|---|---|---|
| `GTJ-轴网` | 轴线 + A1 交点文字 + 每层标题 | `A1`、`楼层：一层 标高 0.000m` |
| `GTJ-柱边线` / `GTJ-柱标注` | 柱截面矩形 / 柱编号+截面 | `KZ1 500×500` |
| `GTJ-梁边线` / `GTJ-梁标注` | 梁平面矩形 / 编号+截面+类型 | `KL1 300×700 框架梁` |
| `GTJ-基础梁` | 基础梁矩形 + 标注 | `JCL1 300×700 基础梁` |
| `GTJ-板边线` / `GTJ-板标注` | 板区格 / 板编号+厚度+类型 | `LB1 h=120 现浇板` |
| `GTJ-墙边线` / `GTJ-墙标注` | 墙线 / 编号+厚度+类型 | `Q1 200 剪力墙`、`MQ1 200 砌体墙` |
| `GTJ-基础` | 独立基础/承台/桩轮廓 + 标注 | `DJ01 2000×2000×600` |
| `GTJ-门` / `GTJ-窗` / `GTJ-楼梯` | 门窗线、楼梯轮廓 + 标注 | `M1021`、`C1518`、`LT1` |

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
| `GQI-配管` | 电气配管（单线 + PC 管径） | `AL1-WL PC25` |
| `GQI-设备` / `GQI-阀门` | 设备/配电箱/风机/阀门 | `AL1 配电箱`、`KT1 空调机组` |

> GTJ/GQI 的 CAD 识别对图层名没有强制唯一约定（可在软件内“提取边线/标注”时手动指定），以上图层是为了让自动提取逻辑明确、人工选层方便；识别不全时直接对照 `glodon_workbook.xlsx` 的坐标/截面手工补画。

## 4. 导入步骤

### 路径 A：GTJ + GQI 直接添加 DXF

1. GTJ 新建工程 → 选择地区（默认江西）及清单/定额、平法规则（22G）；工程设置→楼层设置按 `glodon_import_guide.md` 楼层表输入。
2. 图纸管理 → 添加图纸 → `glodon_cad_import.dxf` → 定位/对齐 → 识别轴网。
3. 依次提取柱边线+柱标注识别柱；梁边线+梁标注识别梁；板边线+板标注识别板；墙边线识别墙；识别门窗；识别基础。识别规则若提示选层，按上表选 `GTJ-*`。
4. 汇总计算，与 `report.md` 按楼层/构件对账；差异来自规则（扣减、锚固、节点）属正常，以 GTJ 内置为准。
5. GQI 新建工程 → 添加同一 DXF → 分给排水/电气/暖通/消防专业识别或绘制；对照 `glodon_workbook.xlsx` 的「GQI安装构件」表核对规格与系统编号。
6. 有 GTJ 模型时：GTJ 左上角 T → 导出 gshmd → GQI 导入土建模型。

### 路径 B：GTJ 导入 GFC（保留三维）

1. Revit（或 BIMMAKE）打开 `building_model.ifc`；按 IFC 的 `ObjectType`（中文结构类型）与 `Pset_Glodon` 核对柱/梁/板/墙/基础/门窗/管道/风管归属。
2. 在 Revit 的「广联达 BIM 算量」插件完成工程设置，导出 GFC（`.gfc2`/`.gsm`）。
3. GTJ 新建工程（同地区规则）→ 左上角 T → 导入 → 导入 GFC → 选择导出文件。
4. 逐层复核截面、标高、材质、钢筋；钢筋在 GFC 转换中可能只保留参数/需重配，以 GTJ 配筋输入为准。

### 路径 C：GQI 导入 GFC（安装三维）

1. 安装广联达 G+ 工作台的 Revit 插件（Revit to GFC for GQI）；
2. Revit 打开 `building_model.ifc`，运行 GQI 导出插件生成 GFC；
3. GQI 新工程 → 导入 GFC（Revit 三维实体）→ 分专业核对系统/规格；或直接用路径 A 的 DXF。

## 5. 已做验证与未做验证

| 项 | 状态 |
|---|---|
| `building_model.ifc` 文本结构 | `ifcopenshell.open` 成功；`validate(..., express_rules=True)` 0 条记录 |
| IFC 构件/属性/工程量 | 24 柱、39 梁、12 板、10 墙、12 基础、2 楼梯、4 门、6 窗、458 钢筋实体；`NetVolume` 合计 = 混凝土 + 砌体 = 170.142 m³ |
| `glodon_cad_import.dxf` | `ezdxf.audit()` 0 errors / 0 fixes；图层齐全（GTJ-*/GQI-*） |
| `model_3d.dxf` | `ezdxf.audit()` 0 errors / 0 fixes |
| Excel/CSV | openpyxl 读取 4 个工作表；行数 109 / 41 / 245 / 150 |
| Windows 广联达客户端实测 | **未做**（当前 Linux 云主机无 GTJ/GQI/加密锁）；导入后的人工核对不可省略 |
| 原生 `.GTJ/.GQI/.gfc2/.gshmd` 写入 | **不支持**（闭源，无官方写入 SDK） |

## 6. 参考链接

- B 站视频：`https://www.bilibili.com/video/BV1FJs46rEHd/`（同账号：`BV1wdkSzTEJK`、`BV1s4mfz1Ek5`）
- 广联达 GFC 标准公开页：`https://gfc.glodon.com/GFC2/`
- 广联达官方帮助/服务新干线关于 GTJ 导入 GFC、GQI 导入 GTJ gshmd 与 Revit 插件的公开问答（具体菜单名以所用 2021/2025/2026 版本为准，版本间入口可能略有差异）。