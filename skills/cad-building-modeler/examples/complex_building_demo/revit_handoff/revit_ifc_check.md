# Revit / IFC 预检报告（v2.8.0）

- 项目：四层框架-剪力墙综合楼（CAD 自动提取）
- IFC 文件：`revit_import.ifc`（3934710 字节）
- schema：`IFC4`；实体总数：58570
- 校验模式：`express+basic`（`express_rules_checked=True`，缓存命中 `strict`）
- 校验错误：**0** 条（EXPRESS 规则）
- 空间层级（Project/Site/Building/Storey）：完整
- 中文 STEP 转义：已启用（\X2\...\X0\）
- 构件：480 个；类型名命名检查：通过 480 / 待人工 0

## IFC 实体统计

| 实体 | 数量 |
|---|---:|
| IfcBeam | 134 |
| IfcBuilding | 1 |
| IfcBuildingElementProxy | 5 |
| IfcBuildingStorey | 6 |
| IfcCableCarrierSegment | 29 |
| IfcColumn | 84 |
| IfcDistributionSystem | 11 |
| IfcDoor | 13 |
| IfcDuctSegment | 16 |
| IfcElectricDistributionBoard | 16 |
| IfcElementQuantity | 480 |
| IfcFan | 4 |
| IfcFooting | 17 |
| IfcMaterial | 14 |
| IfcOpeningElement | 35 |
| IfcPipeSegment | 47 |
| IfcProject | 1 |
| IfcPropertySet | 480 |
| IfcReinforcingBar | 3270 |
| IfcRelVoidsElement | 35 |
| IfcSite | 1 |
| IfcSlab | 49 |
| IfcStair | 5 |
| IfcValve | 2 |
| IfcWall | 35 |
| IfcWindow | 22 |

## IFC 类 → Revit/广联达去向

| IFC类 | 数量 | Revit建议类别 | 广联达去向 | 说明 |
|---|---:|---|---|---|
| IfcBeam | 134 | 结构框架 / Structural Framing | GTJ 框架梁/屋面框架梁/基础梁/连梁等 | 类型名含类别关键字，按梁类型匹配 |
| IfcColumn | 84 | 柱 / 结构柱（建议在 IFC 选项确认） | GTJ 框架柱/构造柱/暗柱 | Revit 若默认导入为建筑柱，需在 IFC 类映射中改为结构柱，或在广联达构件转化中改类别 |
| IfcSlab | 49 | 楼板 / Floors | GTJ 现浇板/悬挑板 | 类型名含现浇板 |
| IfcPipeSegment | 47 | 管道 / Pipes | GQI 给水/排水/消防/空调水管道 | 系统由 IfcDistributionSystem 分组；Revit 类别映射需支持 Pipes |
| IfcWall | 35 | 墙 / Walls | GTJ 剪力墙/砌体墙 | IfcWall SHEAR → 剪力墙；STANDARD + 砌体材质 → 砌体墙 |
| IfcCableCarrierSegment | 29 | 电缆桥架 / Cable Trays | GQI 电缆桥架 | CONDUITSEGMENT 子类型建议在 IFC 选项映射为电线管 Conduits |
| IfcWindow | 22 | 窗 / Windows | GTJ 窗 | 墙体带 IfcOpeningElement 洞口 |
| IfcFooting | 17 | 结构基础 / Structural Foundations | GTJ 独立基础/条形基础/筏板基础 | 按类别与类型名匹配 |
| IfcDuctSegment | 16 | 风管 / Ducts | GQI 空调风/防排烟/通风风管 | Revit 类别映射需支持 Ducts |
| IfcElectricDistributionBoard | 16 | 电气设备 / Electrical Equipment | GQI 配电箱/弱电箱/消防控制主机 | 按类型名与 IfcDistributionSystem 区分强电/弱电/火灾报警 |
| IfcDoor | 13 | 门 / Doors | GTJ 门 | 墙体带 IfcOpeningElement 洞口 |
| IfcBuildingElementProxy | 5 | 常规模型 / Generic Models | GQI 其他设备（需在构件转化中指定类别） | 空调机组等无更精确 IFC 类的设备 |
| IfcStair | 5 | 楼梯 / Stairs | GTJ 楼梯 | 直跑楼梯 |
| IfcFan | 4 | 机械设备 / Mechanical Equipment | GQI 通风/防排烟风机设备 | 风机（排烟风机/送风机按类型名区分） |
| IfcPile | 2 | 结构基础 / Structural Foundations | GTJ 桩 | 按类型名匹配桩型 |
| IfcValve | 2 | 管道附件 / Pipe Accessories | GQI 阀门 | 闸阀/止回阀按名称映射 |

> 说明：预检只验证 IFC 结构/EXPRESS 规则与命名，不替代 Revit/GTJ/GQI 客户端实际打开测试。
