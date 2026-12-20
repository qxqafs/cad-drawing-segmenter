# Revit / IFC 预检报告（v2.6.0）

- 项目：两层框架建筑（CAD 自动提取）
- IFC 文件：`revit_import.ifc`（118206 字节）
- schema：`IFC4`；实体总数：1718
- 校验模式：`express+basic`（`express_rules_checked=True`，缓存命中 `strict`）
- 校验错误：**0** 条（EXPRESS 规则）
- 空间层级（Project/Site/Building/Storey）：完整
- 中文 STEP 转义：已启用（\X2\...\X0\）
- 构件：35 个；类型名命名检查：通过 35 / 待人工 0

## IFC 实体统计

| 实体 | 数量 |
|---|---:|
| IfcBeam | 4 |
| IfcBuilding | 1 |
| IfcBuildingElementProxy | 1 |
| IfcBuildingStorey | 3 |
| IfcCableCarrierSegment | 2 |
| IfcColumn | 5 |
| IfcDistributionSystem | 8 |
| IfcDoor | 1 |
| IfcDuctSegment | 3 |
| IfcElectricDistributionBoard | 2 |
| IfcElementQuantity | 35 |
| IfcFan | 1 |
| IfcFooting | 2 |
| IfcMaterial | 6 |
| IfcOpeningElement | 0 |
| IfcPipeSegment | 3 |
| IfcProject | 1 |
| IfcPropertySet | 35 |
| IfcReinforcingBar | 40 |
| IfcRelVoidsElement | 0 |
| IfcSite | 1 |
| IfcSlab | 3 |
| IfcStair | 1 |
| IfcValve | 1 |
| IfcWall | 4 |
| IfcWindow | 1 |

## IFC 类 → Revit/广联达去向

| IFC类 | 数量 | Revit建议类别 | 广联达去向 | 说明 |
|---|---:|---|---|---|
| IfcColumn | 5 | 柱 / 结构柱（建议在 IFC 选项确认） | GTJ 框架柱/构造柱/暗柱 | Revit 若默认导入为建筑柱，需在 IFC 类映射中改为结构柱，或在广联达构件转化中改类别 |
| IfcBeam | 4 | 结构框架 / Structural Framing | GTJ 框架梁/屋面框架梁/基础梁/连梁等 | 类型名含类别关键字，按梁类型匹配 |
| IfcWall | 4 | 墙 / Walls | GTJ 剪力墙/砌体墙 | IfcWall SHEAR → 剪力墙；STANDARD + 砌体材质 → 砌体墙 |
| IfcDuctSegment | 3 | 风管 / Ducts | GQI 空调风/防排烟/通风风管 | Revit 类别映射需支持 Ducts |
| IfcPipeSegment | 3 | 管道 / Pipes | GQI 给水/排水/消防/空调水管道 | 系统由 IfcDistributionSystem 分组；Revit 类别映射需支持 Pipes |
| IfcSlab | 3 | 楼板 / Floors | GTJ 现浇板/悬挑板 | 类型名含现浇板 |
| IfcCableCarrierSegment | 2 | 电缆桥架 / Cable Trays | GQI 电缆桥架 | CONDUITSEGMENT 子类型建议在 IFC 选项映射为电线管 Conduits |
| IfcElectricDistributionBoard | 2 | 电气设备 / Electrical Equipment | GQI 配电箱/弱电箱/消防控制主机 | 按类型名与 IfcDistributionSystem 区分强电/弱电/火灾报警 |
| IfcFooting | 2 | 结构基础 / Structural Foundations | GTJ 独立基础/条形基础/筏板基础 | 按类别与类型名匹配 |
| IfcBuildingElementProxy | 1 | 常规模型 / Generic Models | GQI 其他设备（需在构件转化中指定类别） | 空调机组等无更精确 IFC 类的设备 |
| IfcDoor | 1 | 门 / Doors | GTJ 门 | 墙体带 IfcOpeningElement 洞口 |
| IfcFan | 1 | 机械设备 / Mechanical Equipment | GQI 通风/防排烟风机设备 | 风机（排烟风机/送风机按类型名区分） |
| IfcPile | 1 | 结构基础 / Structural Foundations | GTJ 桩 | 按类型名匹配桩型 |
| IfcStair | 1 | 楼梯 / Stairs | GTJ 楼梯 | 直跑楼梯 |
| IfcValve | 1 | 管道附件 / Pipe Accessories | GQI 阀门 | 闸阀/止回阀按名称映射 |
| IfcWindow | 1 | 窗 / Windows | GTJ 窗 | 墙体带 IfcOpeningElement 洞口 |

> 说明：预检只验证 IFC 结构/EXPRESS 规则与命名，不替代 Revit/GTJ/GQI 客户端实际打开测试。
