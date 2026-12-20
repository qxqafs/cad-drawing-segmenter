# Revit / IFC 预检报告（v2.6.0）

- 项目：2层建筑（含屋面层）（CAD 自动提取）
- IFC 文件：`revit_import.ifc`（109048 字节）
- schema：`IFC4`；实体总数：1708
- 校验模式：`express+basic`（`express_rules_checked=True`，缓存命中 `strict`）
- 校验错误：**0** 条（EXPRESS 规则）
- 空间层级（Project/Site/Building/Storey）：完整
- 中文 STEP 转义：已启用（\X2\...\X0\）
- 构件：26 个；类型名命名检查：通过 26 / 待人工 0

## IFC 实体统计

| 实体 | 数量 |
|---|---:|
| IfcBeam | 6 |
| IfcBuilding | 1 |
| IfcBuildingElementProxy | 0 |
| IfcBuildingStorey | 4 |
| IfcCableCarrierSegment | 0 |
| IfcColumn | 7 |
| IfcDistributionSystem | 2 |
| IfcDoor | 1 |
| IfcDuctSegment | 0 |
| IfcElectricDistributionBoard | 0 |
| IfcElementQuantity | 26 |
| IfcFan | 0 |
| IfcFooting | 2 |
| IfcMaterial | 4 |
| IfcOpeningElement | 2 |
| IfcPipeSegment | 2 |
| IfcProject | 1 |
| IfcPropertySet | 26 |
| IfcReinforcingBar | 61 |
| IfcRelVoidsElement | 2 |
| IfcSite | 1 |
| IfcSlab | 3 |
| IfcStair | 0 |
| IfcValve | 0 |
| IfcWall | 3 |
| IfcWindow | 1 |

## IFC 类 → Revit/广联达去向

| IFC类 | 数量 | Revit建议类别 | 广联达去向 | 说明 |
|---|---:|---|---|---|
| IfcColumn | 7 | 柱 / 结构柱（建议在 IFC 选项确认） | GTJ 框架柱/构造柱/暗柱 | Revit 若默认导入为建筑柱，需在 IFC 类映射中改为结构柱，或在广联达构件转化中改类别 |
| IfcBeam | 6 | 结构框架 / Structural Framing | GTJ 框架梁/屋面框架梁/基础梁/连梁等 | 类型名含类别关键字，按梁类型匹配 |
| IfcSlab | 3 | 楼板 / Floors | GTJ 现浇板/悬挑板 | 类型名含现浇板 |
| IfcWall | 3 | 墙 / Walls | GTJ 剪力墙/砌体墙 | IfcWall SHEAR → 剪力墙；STANDARD + 砌体材质 → 砌体墙 |
| IfcFooting | 2 | 结构基础 / Structural Foundations | GTJ 独立基础/条形基础/筏板基础 | 按类别与类型名匹配 |
| IfcPipeSegment | 2 | 管道 / Pipes | GQI 给水/排水/消防/空调水管道 | 系统由 IfcDistributionSystem 分组；Revit 类别映射需支持 Pipes |
| IfcDoor | 1 | 门 / Doors | GTJ 门 | 墙体带 IfcOpeningElement 洞口 |
| IfcPile | 1 | 结构基础 / Structural Foundations | GTJ 桩 | 按类型名匹配桩型 |
| IfcWindow | 1 | 窗 / Windows | GTJ 窗 | 墙体带 IfcOpeningElement 洞口 |

> 说明：预检只验证 IFC 结构/EXPRESS 规则与命名，不替代 Revit/GTJ/GQI 客户端实际打开测试。
