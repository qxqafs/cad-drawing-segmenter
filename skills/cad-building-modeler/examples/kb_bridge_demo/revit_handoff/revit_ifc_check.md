# Revit / IFC 预检报告（v2.8.0）

- 项目：CAD 知识库导入（cad_knowledge.sqlite）
- IFC 文件：`revit_import.ifc`（31078 字节）
- schema：`IFC4`；实体总数：423
- 校验模式：`express+basic`（`express_rules_checked=True`，缓存命中 `None`）
- 校验错误：**0** 条（EXPRESS 规则）
- 空间层级（Project/Site/Building/Storey）：完整
- 中文 STEP 转义：已启用（\X2\...\X0\）
- 构件：11 个；类型名命名检查：通过 11 / 待人工 0

## IFC 实体统计

| 实体 | 数量 |
|---|---:|
| IfcBeam | 1 |
| IfcBuilding | 1 |
| IfcBuildingElementProxy | 0 |
| IfcBuildingStorey | 2 |
| IfcCableCarrierSegment | 0 |
| IfcColumn | 3 |
| IfcDistributionSystem | 3 |
| IfcDoor | 1 |
| IfcDuctSegment | 1 |
| IfcElectricDistributionBoard | 1 |
| IfcElementQuantity | 11 |
| IfcFan | 0 |
| IfcFooting | 0 |
| IfcMaterial | 5 |
| IfcOpeningElement | 0 |
| IfcPipeSegment | 1 |
| IfcProject | 1 |
| IfcPropertySet | 11 |
| IfcReinforcingBar | 0 |
| IfcRelVoidsElement | 0 |
| IfcSite | 1 |
| IfcSlab | 1 |
| IfcStair | 0 |
| IfcValve | 0 |
| IfcWall | 1 |
| IfcWindow | 1 |

## IFC 类 → Revit/广联达去向

| IFC类 | 数量 | Revit建议类别 | 广联达去向 | 说明 |
|---|---:|---|---|---|
| IfcColumn | 3 | 柱 / 结构柱（建议在 IFC 选项确认） | GTJ 框架柱/构造柱/暗柱 | Revit 若默认导入为建筑柱，需在 IFC 类映射中改为结构柱，或在广联达构件转化中改类别 |
| IfcBeam | 1 | 结构框架 / Structural Framing | GTJ 框架梁/屋面框架梁/基础梁/连梁等 | 类型名含类别关键字，按梁类型匹配 |
| IfcDoor | 1 | 门 / Doors | GTJ 门 | 墙体带 IfcOpeningElement 洞口 |
| IfcDuctSegment | 1 | 风管 / Ducts | GQI 空调风/防排烟/通风风管 | Revit 类别映射需支持 Ducts |
| IfcElectricDistributionBoard | 1 | 电气设备 / Electrical Equipment | GQI 配电箱/弱电箱/消防控制主机 | 按类型名与 IfcDistributionSystem 区分强电/弱电/火灾报警 |
| IfcPipeSegment | 1 | 管道 / Pipes | GQI 给水/排水/消防/空调水管道 | 系统由 IfcDistributionSystem 分组；Revit 类别映射需支持 Pipes |
| IfcSlab | 1 | 楼板 / Floors | GTJ 现浇板/悬挑板 | 类型名含现浇板 |
| IfcWall | 1 | 墙 / Walls | GTJ 剪力墙/砌体墙 | IfcWall SHEAR → 剪力墙；STANDARD + 砌体材质 → 砌体墙 |
| IfcWindow | 1 | 窗 / Windows | GTJ 窗 | 墙体带 IfcOpeningElement 洞口 |

> 说明：预检只验证 IFC 结构/EXPRESS 规则与命名，不替代 Revit/GTJ/GQI 客户端实际打开测试。
