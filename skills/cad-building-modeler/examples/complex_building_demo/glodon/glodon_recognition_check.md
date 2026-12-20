# 广联达 GTJ / GQI 识别前格式自检（v2.4.0）

- 结果：**通过**
- 性质：静态 DXF 格式自检（ezdxf audit + 图层/标注/逐构件对齐），**不是** Windows GTJ/GQI 客户端实测。
- 自检文件：GTJ 单层 6 个；GQI 单层单专业 20 个；GQI 构件标签核对 119 个；缺标签 0 个。
- 梁集中标注：覆盖 134 根梁（首行缺失 0）。
- DXF audit 错误：GTJ 0；GQI 0。

## GTJ 识别约定（对应官方帮助）

- 推荐在**对应楼层**导入 `GTJ-<楼层>.dxf`（如 `GTJ-F1.dxf`），原点与轴网统一，避免多楼层叠在一张图。
- 梁/基础梁标注为多行平法集中标注：`KL1(1) 300×700` / `C8@100/200(2)` / `4C25;6C25`（有侧面筋时追加 `G4C12`），GTJ 用「提取边线」+「提取集中标注」/「自动提取标注」识别。
- 柱标注 `KZ2 600×600`；板 `LB1 h=120`；墙 `MQ1 200 砌体墙`；门窗为闭合洞口矩形并带 `M1021 1000×2100` 标签；基础/承台/桩/基础梁均有编号尺寸标注。
- 识别顺序建议：轴网 → 柱 → 墙 → 门窗洞 → 梁 → 板 → 基础（梁自动延伸到已识别柱墙）。

## GQI 识别约定

- 每层按专业拆分为 `GQI-<楼层>-<专业>.dxf`：给排水、暖通、电气、消防（消防水）、消防电。
- 管道标签 `JL-1 DN50`；风管/桥架 `KT-F1 1000×400`；配管：强电 `GQI-配管`、弱电 `GQI-弱电配管`、火灾报警 `GQI-火灾报警配管`，标签 `AL1-WL PC25`。
- 桥架：强电 `GQI-强电`、弱电 `GQI-弱电`、火灾报警 `GQI-火灾报警`；阀门 `GQI-阀门` 带 `DN` 标签；设备 `GQI-设备` 带名称+类别+外形尺寸。
- 消防电单独文件便于使用「报警管线提量」按同图层/同颜色/同标识选择；消防水在消防专业用「水专业管线识别/标识识别」。

## 逐文件统计

| 文件 | 构件数 | 图层 |
|---|---:|---|
| `GQI-F1-暖通.dxf` | 9 | GQI-空调水、GQI-空调风、GQI-设备、GQI-通风、GQI-防排烟 |
| `GQI-F1-消防.dxf` | 5 | GQI-消防、GQI-设备 |
| `GQI-F1-消防电.dxf` | 3 | GQI-火灾报警、GQI-火灾报警配管、GQI-设备 |
| `GQI-F1-电气.dxf` | 9 | GQI-弱电、GQI-弱电配管、GQI-强电、GQI-设备、GQI-配管 |
| `GQI-F1-给排水.dxf` | 11 | GQI-排水、GQI-给水、GQI-设备、GQI-阀门 |
| `GQI-F2-暖通.dxf` | 8 | GQI-空调水、GQI-空调风、GQI-设备、GQI-通风、GQI-防排烟 |
| `GQI-F2-消防.dxf` | 3 | GQI-消防、GQI-设备 |
| `GQI-F2-消防电.dxf` | 3 | GQI-火灾报警、GQI-火灾报警配管、GQI-设备 |
| `GQI-F2-电气.dxf` | 8 | GQI-弱电、GQI-弱电配管、GQI-强电、GQI-设备、GQI-配管 |
| `GQI-F2-给排水.dxf` | 6 | GQI-排水、GQI-给水、GQI-阀门 |
| `GQI-F3-暖通.dxf` | 8 | GQI-空调水、GQI-空调风、GQI-设备、GQI-通风、GQI-防排烟 |
| `GQI-F3-消防.dxf` | 3 | GQI-消防、GQI-设备 |
| `GQI-F3-消防电.dxf` | 3 | GQI-火灾报警、GQI-火灾报警配管、GQI-设备 |
| `GQI-F3-电气.dxf` | 8 | GQI-弱电、GQI-弱电配管、GQI-强电、GQI-设备、GQI-配管 |
| `GQI-F3-给排水.dxf` | 5 | GQI-排水、GQI-给水 |
| `GQI-F4-暖通.dxf` | 8 | GQI-空调水、GQI-空调风、GQI-设备、GQI-通风、GQI-防排烟 |
| `GQI-F4-消防.dxf` | 3 | GQI-消防、GQI-设备 |
| `GQI-F4-消防电.dxf` | 3 | GQI-火灾报警、GQI-火灾报警配管、GQI-设备 |
| `GQI-F4-电气.dxf` | 8 | GQI-弱电、GQI-弱电配管、GQI-强电、GQI-设备、GQI-配管 |
| `GQI-F4-给排水.dxf` | 5 | GQI-排水、GQI-给水 |
| `GTJ-BASE.dxf` | 25 | GTJ-基础、GTJ-基础梁、GTJ-轴网 |
| `GTJ-F1.dxf` | 80 | GTJ-墙标注、GTJ-墙边线、GTJ-板标注、GTJ-板边线、GTJ-柱标注、GTJ-柱边线、GTJ-梁标注、GTJ-梁边线、GTJ-楼梯、GTJ-窗、GTJ-轴网、GTJ-门 |
| `GTJ-F2.dxf` | 80 | GTJ-墙标注、GTJ-墙边线、GTJ-板标注、GTJ-板边线、GTJ-柱标注、GTJ-柱边线、GTJ-梁标注、GTJ-梁边线、GTJ-楼梯、GTJ-窗、GTJ-轴网、GTJ-门 |
| `GTJ-F3.dxf` | 80 | GTJ-墙标注、GTJ-墙边线、GTJ-板标注、GTJ-板边线、GTJ-柱标注、GTJ-柱边线、GTJ-梁标注、GTJ-梁边线、GTJ-楼梯、GTJ-窗、GTJ-轴网、GTJ-门 |
| `GTJ-F4.dxf` | 80 | GTJ-墙标注、GTJ-墙边线、GTJ-板标注、GTJ-板边线、GTJ-柱标注、GTJ-柱边线、GTJ-梁标注、GTJ-梁边线、GTJ-楼梯、GTJ-窗、GTJ-轴网、GTJ-门 |
| `GTJ-RF.dxf` | 16 | GTJ-墙标注、GTJ-墙边线、GTJ-板标注、GTJ-板边线、GTJ-柱标注、GTJ-柱边线、GTJ-梁标注、GTJ-梁边线、GTJ-楼梯、GTJ-窗、GTJ-轴网、GTJ-门 |

## 自检问题

- 无（全部文件 audit 0 错误；图层、标注、构件标签逐项对齐）。
