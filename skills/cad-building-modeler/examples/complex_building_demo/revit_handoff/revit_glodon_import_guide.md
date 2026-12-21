# Revit → 广联达 GTJ / GQI 逐步导入指南（v2.8.0）

> 适用对象：本插件生成的 `building_model.ifc`（或本目录 `revit_import.ifc`）。
> 核心事实：**Revit 不直接导出 .GTJ/.GQI**；正确链路是 **IFC → Revit 原生模型（.rvt）→ 广联达 Revit 插件导出 GFC → GTJ/GQI 导入 GFC**。
> 本机为 Linux 云主机，**没有在你的 Windows Revit/广联达客户端上实测**；以下按 Autodesk IFC 文档与广联达公开帮助编写，菜单位置可能因版本略有差异。

## 0. 文件与模型概况

- 模型：`四层框架-剪力墙综合楼（CAD 自动提取）`；楼层：基础层(-1.800m)、一层(0.000m)、二层(4.200m)、三层(7.800m)、四层(11.400m)、屋面层(15.000m)
- 构件：480 个（土建/建筑 361，安装 119）
- 算量口径：混凝土 399.73 m³；砌体 67.18 m³；模板 3620.91 m²；钢筋 59726.2 kg；安装长度 2192.20 m
- 预检：IFC schema=`IFC4`；校验模式 `express+basic`；EXPRESS 规则校验 已运行，错误 0 条；空间层级 完整
- 本目录：`revit_import.ifc`（Revit 打开用）、`revit_type_mapping.csv`（逐构件对照）、`revit_ifc_class_map.csv`（类别汇总）、`revit_handoff.json`（预检机器可读）

## 1. 安装两个广联达 Revit 插件（只装一次）

广联达在 Revit 中以**两个独立插件**接入，分别对应 GTJ 与 GQI：

1. 打开 **G+工作台** → 顶部/左侧进入 **软件管家** → 搜索框输入 `revit`。
2. 安装 **GTJ 对应的 Revit 接口插件**：列表中通常名为 `广联达GTJ...与Revit接口软件` 或安装后 Revit 出现 **`广联达BIM算量`** 选项卡（由广联达BIM算量插件导出 GFC）。
3. 安装 **GQI 对应的 Revit 插件**：列表名称为 **`Revit to GFC for GQI`**（说明为“导出Revit模型，给安装计量GQI”）。
4. 安装完成后**关闭并重启 Revit**。打开一个项目，顶部功能区应出现 `广联达BIM算量` 选项卡（以及 GQI 的导出选项卡/面板）。

> 版本注意：广联达公开帮助说明该类 Revit 插件常见支持 Revit 2015–2023 等项目；如果你的 Revit 是 2024/2025/2026，请先在 G+工作台确认有没有对应版本插件。若没有，可走文末“无插件备选路径”。

## 2. Revit 打开 IFC（不是“链接 IFC”）

### 2.1 先设置 IFC 打开选项

1. 打开 Revit → 左上角 **`文件`** → **`打开`** → **`IFC 选项`**。
2. `默认样板`：选择一个**最少族/最少视图的空白项目样板**（或 `建筑样板`；避免选带大量族和图纸的样板，否则导入慢且族混乱）。
3. 检查 `导入 IFC 类映射`，建议确认以下行（若默认表没有，可手动添加或点编辑）：

| IFC 类 / 类型 | Revit 类别（目标） | 用途 |
|---|---|---|
| `IfcColumn` | 结构柱 / Structural Columns | GTJ 框架柱/构造柱/暗柱 |
| `IfcBeam` | 结构框架 / Structural Framing | GTJ 梁 |
| `IfcSlab` | 楼板 / Floors | GTJ 现浇板 |
| `IfcWall` | 墙 / Walls（SHEAR 可为结构墙） | GTJ 剪力墙/砌体墙 |
| `IfcFooting`、`IfcPile` | 结构基础 / Structural Foundations | GTJ 基础/桩 |
| `IfcDoor`、`IfcWindow` | 门 / Doors、窗 / Windows | GTJ 门窗 |
| `IfcStair` | 楼梯 / Stairs | GTJ 楼梯 |
| `IfcPipeSegment` | 管道 / Pipes | GQI 水管道 |
| `IfcDuctSegment` | 风管 / Ducts | GQI 风管 |
| `IfcCableCarrierSegment`（`.CABLETRAYSEGMENT.`） | 电缆桥架 / Cable Trays | GQI 桥架 |
| `IfcCableCarrierSegment`（`.CONDUITSEGMENT.`） | 电线管 / Conduits（如默认是 Cable Trays，改成 Conduits） | GQI 配管 |
| `IfcValve` | 管道附件 / Pipe Accessories | GQI 阀门 |
| `IfcFan` | 机械设备 / Mechanical Equipment | GQI 风机 |
| `IfcElectricDistributionBoard` | 电气设备 / Electrical Equipment | GQI 配电箱/弱电箱 |
| `IfcBuildingElementProxy` | 常规模型 / Generic Models | 其他设备，导入后按需改类别 |

4. 若某些行没有，保持默认即可，Revit 会把未识别的 MEP 类放到常规模型；后续可用广联达『构件转化』改类别，或直接走 GQI 的 DXF 路径。
5. 点击 `确定` 保存。

### 2.2 打开 IFC 并另存为 .rvt

1. 回到 Revit 左上角 **`文件`** → **`打开`** → **`IFC`**（注意：不是 `插入 → 链接 IFC`；链接是只读参照，不能作为可编辑原生模型导出 GFC）。
2. 选择本目录下 **`revit_import.ifc`** → 点击 `打开`。
3. 等待导入完成（文件内含 480 个构件、3270 个钢筋实体；如提示缺少族/模板，选择允许/确定）。
4. 在左侧 **项目浏览器 → 楼层平面** 中应看到 `基础层`、`一层`、`二层`、`三层`、`四层`、`屋面层`；打开首层和 `{3D}` 检查：
   - 柱/梁/板/墙/基础/门窗是否在正确标高（基础层 -1.800m / 层高 1.800m、一层 0.000m / 层高 4.200m、二层 4.200m / 层高 3.600m、三层 7.800m / 层高 3.600m、四层 11.400m / 层高 3.600m、屋面层 15.000m / 层高 3.000m）；
   - 墙体上的门/窗位置是否出现洞口（本 IFC 已用 `IfcOpeningElement + IfcRelVoidsElement` 开洞）；
   - 在 `属性` 里查看类型名是否为 `框架柱 KZ1`、`框架梁 KL1`、`屋面框架梁 WKL1`、`基础梁 JCL1`、`现浇板 LB1`、`剪力墙 Q1`、`砌体墙 MQ1`、`给水管道 JL-1` 等中文类别名。
5. 左上角 **`文件`** → **`另存为`** → **`项目`** → 保存为 `revit_import.rvt`（建议放在本目录同一文件夹）。

> 如果打开后类型名是 `IFC Column`/`IfcBeam` 而非中文类别名：先不要慌，打开 `revit_type_mapping.csv` 对照，在广联达『构件转化』中按表手工指定算量类别即可；也可以在 Revit 中选中类型 → 属性 → 重命名，或通过 `批处理/族名称` 统一改为表里的“Revit类型名（建议）”。

## 3. Revit → GTJ（广联达BIM算量插件导出 GFC）

### 3.1 在 Revit 中导出 GFC

1. 保持 `revit_import.rvt` 打开，点击顶部 **`广联达BIM算量`** 选项卡。
2. 点击 **`登录`** → 输入广联云账号密码（或创建账户）→ 登录。
3. 点击 **`工程设置`**（在工程设置完成前，后续按钮通常为灰色）：
   - **`工程概况`**：填写工程名称（如“二层框架教学楼”）、结构类型（框架结构）、设防烈度、檐高、抗震等级、室外地坪标高（本示例 0.000）；右侧“链接模型导出范围”若使用本模型（非链接）可跳过；点击 **`下一步`**。
   - **`楼层转化`**：左栏勾选 `基础层`、`一层`、`二层`、`三层`、`四层`、`屋面层`，右栏核对标高与层高（基础层 -1.800m / 层高 1.800m、一层 0.000m / 层高 4.200m、二层 4.200m / 层高 3.600m、三层 7.800m / 层高 3.600m、四层 11.400m / 层高 3.600m、屋面层 15.000m / 层高 3.000m）；在楼层表中将 **`首层`** 设为第一条楼层；选中楼层可改混凝土标号（按模型混凝土强度等级表；未注明默认 C30）；点击 **`下一步`**。
   - **`构件转化`**：逐行核对，重点看以下类型（其余见 `revit_type_mapping.csv`）：

| Revit 中的类型名（应显示） | 算量类型/类别（GTJ） | 说明 |
|---|---|---|
| `独立基础 DJ01` 等 | 独立基础/条形基础/筏板基础 | 按实际类别 |
| `基础梁 JCL1` 等 | 基础梁 | 名称含 JCL |
| `框架柱 KZ1`、`框架柱 KZ2` 等 | 框架柱 | 名称含 KZ |
| `框架梁 KL1` 等 | 楼层框架梁 / 框架梁 | 名称含 KL |
| `屋面框架梁 WKL1` 等 | 屋面框架梁 | 名称含 WKL |
| `现浇板 LB1` 等 | 现浇板 | 名称含现浇板/板 |
| `剪力墙 Q1` | 剪力墙 | 混凝土墙 |
| `砌体墙 MQ1` | 砌体墙 | 材质应为砌体 |
| `门 M1021`、`窗 C...` | 门 / 窗 | 按编号识别 |
| `楼梯 LT1` 等 | 楼梯 | 直跑楼梯 |

     若某行显示“未知/通用/常规模型”或类别不对：选中该行，在右侧 `算量类型` / `类别` / `混凝土标号` 单元格手动改为目标值；如果大量族名不对，可用界面的批量修改族名称/转化规则。完成后 **`下一步`**。
   - **`构件楼层归属`**：按默认规则，勾选/确认 **按楼层分割柱**（使 KZ 归属对应楼层）；点击 **`完成`**。
4. 点击 **`导出全部图元`**（或 `导出可见图元`，如只需部分楼层请先设置消隐）→ 勾选需要的楼层和构件（土建/建筑；安装构件可不勾，留给 GQI）→ 点击 **`导出`** → 选择保存路径，文件名如 `building_model_gtj.gfc`（部分版本为 `.gfc2`）→ 确定。
5. 导出完成后可查看导出报告；若报告有失败类型，回到 `构件转化` 修正后重新导出。

### 3.2 在 GTJ 中导入 GFC

1. 打开 **广联达土建计量平台 GTJ** → **`新建工程`**（地区选江西；清单/定额规则按你的课程或项目要求选择）→ 创建。
2. 在 GTJ 左上角点击橙色 **`T`** 图标（或 `文件` 菜单）→ **`导入`** → **`导入 GFC`**。
3. 选择上一步导出的 `building_model_gtj.gfc`（或 `.gfc2`）→ 打开。
4. 弹出定位/楼层匹配时，选择 **原点对齐/轴网定位**，确认楼层：一层→首层，二层→二层 → 确定。
5. 导入后 **逐层检查**：柱截面、梁截面与标高、板厚、墙厚、门窗洞口、基础尺寸；点击 **`汇总计算`**，与 `report.md` 的工程量对量。
6. GTJ 的最终工程量按 GTJ 内置计算规则和本地定额重新汇总，可能与本插件参数化口径有差异；以 GTJ 结果为准，并核对差异来源（支座扣减、板洞、门窗洞口、梁柱重叠等）。

## 4. Revit → GQI（Revit to GFC for GQI 导出 GFC）

### 4.1 在 Revit 中导出 GQI 用的 GFC

1. 确认已安装 `Revit to GFC for GQI` 并重启 Revit；在顶部功能区找到它的选项卡（不同版本名称可能为 `广联达安装算量GQI` / `Revit to GFC for GQI`）。
2. 在 `revit_import.rvt` 中点击该选项卡的 **`导出安装计量文件`** / **`导出GFC`**（或 `导出全部/选中`）。
3. 勾选楼层与安装专业（给排水、消防、暖通、电气等）→ 确认 → 保存为 `building_model_gqi.gfc`。
4. 导出时若提示“仅支持三维视图/需当前三维视图”，先切换到 `{3D}` 视图再导出。

### 4.2 在 GQI 中导入

1. 打开 **广联达BIM安装计量 GQI** → 新建工程（地区、专业按需）。
2. 在 `BIM模型` / `图纸管理`/`模型` 相关入口点击 **`导入Revit三维实体`**（不同版本也可能叫 `导入GFC` / `导入BIM模型`）。
3. 选择 `building_model_gqi.gfc`（或包含它的文件夹）→ 打开。
4. 在楼层匹配窗口选择 `一层`/`二层` 与 GQI 楼层对应 → 确认/定位 → 完成导入。
5. 导入后在 `给排水`、`消防`、`暖通`、`电气` 专业中核对：管道原图管径/公称直径、管材种类、连接方式、立管起终标高与服务楼层、风管宽×高、桥架宽×高、配管 PC/JDG/KBG 管型、设备/阀门数量；再执行 **汇总计算**。
6. 备选：若 GQI 的 Revit 插件不可用，可先在 GTJ 左上角 T → `导出` → `导出 gshmd`，再在 GQI 点击 `导入土建模型` → 选择 `.gshmd`；或直接使用本插件 `glodon_cad_import.dxf` 在 GQI 中按 `GQI-*` 图层识别。

### 4.3 v2.7 安装管径 / 管材 / 连接方式 / 立管在 Revit 与 GQI 中的核对

1. **材质与类型名**：IFC 中管道/配管的材质名取中文管材（如 `给水用PP-R`、`排水用PVC-U`、`镀锌钢管`、`焊接钢管`、`PC阻燃塑料管`、`JDG紧定式薄壁钢导管`）；Revit 类型名由插件按 `系统类别 + 编号` 生成（如 `给水管道 JL-1`、`排水管道 WL-1`、`消防管道 XL-1`、`空调水管道 KT-1`），`revit_type_mapping.csv` 的「材质/混凝土标号、规格、管材种类、连接方式、原图管径标注、公称直径DN、外径、壁厚、是否立管、立管起终标高/服务楼层」列可逐行对照。
2. **几何口径**：管道与配管的三维实体按真实外径扫掠（如 DN50 镀锌钢管外径 60.3mm、De32 给水 PP-R 外径 32mm、DN150 消防镀锌钢管外径 168.3mm、PC25 配管外径 25mm）；立管为从起点标高 z1 到终点标高 z2 的竖向圆柱（本示例 0.000→15.000m），在 Revit 的 `{3D}` 视图应能看到立管从一层连续贯通到四层。
3. **属性集**：每个安装构件带 `Pset_Glodon` 属性集，字段含 `System`/`Subsystem`/`PipeType`/`Material`/`Connection`/`DiameterLabel`/`DN_mm`/`OuterDiameter_mm`/`WallThickness_mm`/`IsRiser`/`RiserBaseZ`/`RiserTopZ`/`RiserHeight_m`/`SpansStoreys`/`ConduitType`/`Wires` 等；在 Revit `属性` 面板或 `管理 → 项目参数/明细表` 中查看，导出 GFC 前据此核对。
4. **Revit → GQI 导出**：点击 `Revit to GFC for GQI` → `导出安装计量文件`（`.gfc`）→ GQI `导入Revit三维实体`/`导入GFC`；导入后逐项核对：① 管道类型（管材）与连接方式是否按 `给排水→PP-R 热熔 / PVC-U 胶粘`、`消防→镀锌钢管 ≤DN100 螺纹 / >DN100 沟槽`、`空调水→焊接钢管 ≤DN32 螺纹 / >DN32 焊接` 带到构件；② 立管是否位于平面圆坐标并在各层连续；③ De32 给水管的公称直径/外径是否按 DN25/外径 32mm 识别。若 GFC 未携带管材或连接方式，按 `glodon/gqi_design_notes.csv` 在 GQI「设计说明信息」中补设，按 `glodon/gqi_riser_table.csv` 核对/补录立管起终标高与管径。
5. **与 DXF 路径对量**：Revit/GFC 路径与 `glodon_cad/` DXF 路径的构件数量、管径、管材、立管标高应一致；`report.md` 第六章 6.2~6.5 与 `glodon/gqi_mep_workbook.xlsx` 可作为对账底稿。

### 4.4 v2.8 土建柱/墙内部钢筋与混凝土在 Revit / GTJ 中的核对

1. **材质名**：IFC 混凝土材质按 `强度等级+抗渗` 生成（如 `C40 混凝土`、`C35 P8 混凝土`、`C25 混凝土`），钢筋材质按标注牌号生成（`HRB400 钢筋`、`HPB300 钢筋` 等）。Revit 打开 IFC 后，在 `管理 → 材质` 或构件属性中核对；`revit_type_mapping.csv` 的「材质/混凝土标号、混凝土种类、抗渗/抗冻、混凝土等级依据、保护层(mm)、结构子类/边缘构件类型、纵筋/箍筋/拉筋摘要」列可逐构件对照。
2. **内部钢筋三维**：柱内可见 `IfcReinforcingBar`：角筋/B边一侧中部筋/H边一侧中部筋（或全部纵筋）按截面布置，另含代表性闭合箍筋（标注肢数/间距，如 `C10@100/200(4×4)`）、节点区箍筋与柱拉筋；剪力墙含双面竖向/水平分布筋与拉筋网格（梅花错位/双向）。IFC 为**代表性抽样**（例如墙分布筋每面最多 12 根/10 道、柱箍筋 5 道代表），用于在 Revit 三维核对位置/层次；完整根数与重量以 `quantities.json`、`glodon/gtj_column_rebar_table.csv`、`glodon/gtj_wall_rebar_table.csv` 为准。
3. **属性集 `Pset_Glodon`**：v2.8 新增 `ConcreteDurability`、`ConcreteType`、`ConcreteMix`、`ConcreteGradeSource`、`ConcreteCover_mm`、`WallMemberType`、`RebarLongitudinalGrade`、`RebarStirrupGrade`、`RebarTieGrade`，`RebarSummary` 输出中文摘要（如 `纵筋(角筋4C25；B边每侧2C22；H边每侧2C22)=4C25+8C22；箍筋=C10@100/200(4×4)（复合箍筋（4×4））；拉筋=C6@400`）。Revit 中可用 `管理 → 项目参数/明细表` 查看，导出 GFC 前据此核对。
4. **Revit → GTJ 复核**：GFC 导入 GTJ 后，混凝土标号/柱墙配筋字段可能只保留部分，必须按 `glodon/gtj_column_rebar_table.csv`（角筋/B边一侧中部筋/H边一侧中部筋/箍筋类型/肢数/节点区箍筋/拉筋/保护层）与 `glodon/gtj_wall_rebar_table.csv`（水平/竖向分布筋/拉筋/拉筋布置方式/排数）逐柱逐墙回填属性；混凝土强度等级按 `glodon/gtj_concrete_grades.csv` 复核。
5. **IFC 检查**：若运行 `--strict-ifc`，报告会校验 IfcReinforcingBar/IfcMaterial 关系；钢筋实体抽样数量与 `report.md` 第六章 6.6 土建专项一致。

## 5. 导入前后核对清单

- [ ] IFC 预检：schema=`IFC4`，模式=`express+basic`，错误 0 条（已完成 EXPRESS 规则校验）
- [ ] 构件数量：Revit 中可见构件约 480 个（土建/建筑 361，安装 119）
- [ ] 楼层：一层 0.000 / 二层 3.600；柱、梁、板、墙的竖向位置正确
- [ ] 类型名：`框架柱 KZ1`、`框架梁 KL1`、`屋面框架梁 WKL1`、`基础梁 JCL1`、`现浇板 LB1`、`剪力墙 Q1`、`砌体墙 MQ1`、`门 M1021`、`窗 …`、`楼梯 LT1` 等
- [ ] 墙洞口：门窗处墙已开洞；如未开洞，在 Revit 手工 `编辑墙 → 洞口` 或检查 IFC 类映射
- [ ] GTJ：`构件转化` 中每类均有正确算量类别；导出报告无错误
- [ ] GQI：水/风/桥架/配管/设备/阀门均归入对应专业；管径/截面未丢失
- [ ] v2.7 安装：`revit_type_mapping.csv` 与 `glodon/gqi_components.csv` 的管材种类、连接方式、原图管径标注（DN/De/Φ）、公称直径/外径/壁厚逐行一致；每根立管（如 JL-1 DN50、WL-1 De110、XL-1 DN150、KT-1 DN80）在 Revit 三维与 GQI 各层连续贯通，起终标高与服务楼层见 `glodon/gqi_riser_table.csv`
- [ ] v2.8 土建：Revit 材质含 `C40 混凝土`/`C35 P8 混凝土`/`HRB400 钢筋` 等；柱墙内部钢筋实体可见；`gtj_column_rebar_table.csv`、`gtj_wall_rebar_table.csv`、`gtj_concrete_grades.csv` 与 GTJ 属性逐项一致
- [ ] 对量：GTJ/GQI 汇总后与 `report.md` 对比，差异有解释

## 6. 常见问题

1. **Revit 找不到 `IFC` 打开项**：确认是 `文件 → 打开 → IFC`（不是 `导入` 或 `链接`）；Revit 2018+ 均内置 IFC 导入器，若缺失可安装 Autodesk IFC 插件。
2. **Revit 打开 IFC 报错/空模型**：确认使用的是 `revit_import.ifc`（v2.1 已通过 IFC4 schema + EXPRESS 校验），不要用被其他软件改过的 IFC；若提示版本，选择 IFC4。
3. **Revit 中类型名是英文/IFC Column**：IFC 类型对象已写入 `框架柱 KZ1` 等名称，但 Revit 版本/样板可能用 IFC 类名做族名；用 `revit_type_mapping.csv` 在广联达 `构件转化` 里手动映射，或批量重命名族/类型。
4. **广联达BIM算量选项卡不显示**：插件未安装或与 Revit 版本不匹配；G+工作台 → 软件管家 → 搜 `revit` 重装，重启 Revit；检查 `附加模块` 中是否被禁用。
5. **GQI 看不到管道/风管**：先检查 Revit 中这些构件是否为 `管道/Pipes`、`风管/Ducts`、`电缆桥架/Cable Trays` 而非 `常规模型`；回到 `文件→打开→IFC 选项` 改类映射后重新打开 IFC，或使用 DXF 路径。
6. **墙体积对不上**：确认 Revit 中门窗洞口切割了墙体；若 GFC 导出时墙体未扣洞，GTJ 侧可按门窗洞口自动扣减（取决于规则），或改用 DXF 导入。
7. **钢筋量差异**：IFC 中柱（角筋/B边/H边纵筋、复合箍、节点区箍筋、拉筋）、梁纵筋、剪力墙分布筋/拉筋为可视化代表实体，完整钢筋量以 `quantities.json` / `glodon/gtj_column_rebar_table.csv` / `glodon/gtj_wall_rebar_table.csv` / `glodon/rebar_schedule.csv` 为准；GTJ 中需要在构件属性里重新输入/识别配筋，GFC 不保证携带完整国标钢筋。

## 7. 无插件备选路径（插件版本不兼容时）

1. **GTJ**：直接用 `glodon_cad_import.dxf`（`GTJ-*` 图层）在 GTJ 中「添加图纸 → 识别轴网/柱/梁/板/墙/门窗/基础」，参考 `glodon/glodon_import_guide.md`。
2. **GQI**：用 `glodon_cad_import.dxf`（`GQI-*` 图层）在 GQI 中按图层识别管道/风管/桥架/配管；或由 GTJ 导出 `gshmd` 后在 GQI「导入土建模型」。

---
*本指南由 cad-building-modeler v2.8.0 自动生成。*
