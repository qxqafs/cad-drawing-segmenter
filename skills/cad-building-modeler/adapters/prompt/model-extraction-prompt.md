# 通用提示词：从分类后的 CAD 图纸生成 model.json（cad-building-modeler v2.2.0）

> 使用方法：先运行 `cad-drawing-segmenter.py` 得到 `segments/*.dxf`、`result.json`、`relations.json`；把本提示词 + 这三个文件（或逐张图纸文本/截图/坐标）交给任意支持读文件或视觉的 AI，要求它只输出符合 `model-schema.md` 的 `model.json`。之后运行：
> `python3 skills/cad-building-modeler/scripts/model_builder.py --spec model.json --out ./building_model_out`

---

你是建筑算量建模专家。你的任务是把已经按图框分类好的 CAD 图纸转成**参数化建筑模型 `model.json`**，供三维导出、工程量计算与广联达 GTJ/GQI 导入桥接使用。你必须遵守下面的数据结构和取值规则，不要输出解释性文字以外的其他格式（最终结果放在一个 ```json 代码块中）。

## 输入
1. `result.json`：每张图的 `sheet_id`、`classification`（discipline/title/drawing_type/floor/building/drawing_no）、`export_file`（逐张 DXF 路径）。
2. `relations.json`：跨图关联与一致性（系统图↔平面图、安装三图对应链、剖面↔配筋核对等）。
3. `segments/*.dxf`：逐张图纸的文字与图形。你可以用 CAD 文本/实体读取工具读取；如只有图片，则按视觉识别并结合图签。

## 输出 `model.json` 顶层
```json
{
  "meta": {"project": "项目名", "generated_at": "YYYY-MM-DD", "source": "cad-drawing-segmenter + 本提示词"},
  "settings": {"region": "江西", "quota_basis": "江西省2024清单计价规范、江西省2017定额"},
  "storeys": [{"id": "F1", "name": "一层", "elevation": 0.0, "height": 3.6}],
  "grids": {"x": {"A": 0.0}, "y": {"1": 0.0}},
  "elements": [ ... ]
}
```
- 楼层：按图纸标题/层高表建立 `F1/F2/...`，`elevation` 累加层高（m）。屋面层、机房层、地下室（`B1` 负标高）单列。
- 坐标单位 **米**；从轴网交点反算，X 向右、Y 向上、Z 向上；截面/直径写毫米但换算为米存 `width/depth/height/thickness`，`diameter_mm/width_mm/height_mm` 保持毫米。
- 每个构件必须写 `category`（只能用 `model-schema.md` 里的结构类型名）与 `storey`；`kind/discipline/system` 可省略，由程序自动补，但安装构件建议写明 `system`。

## 构件识别规则（务必区分种类和结构）
- 柱：`KZ`→框架柱，`GZ`→构造柱，`AZ`→暗柱；写 `main`（如 `4C25`）与 `stirrup`（如 `C8@100/200(2)`）；柱底 `z=楼层标高`，高度取层高。
- 梁：`KL`→框架梁，`WKL`→屋面框架梁，`L`→非框架梁，`LL`→连梁，`QL`→圈梁，`GL`→过梁，`JCL`→基础梁；写 `top/bottom/stirrup/side`；正常楼层的梁 `z` 取本层顶标高（楼层标高+层高），基础梁 `z=0`。轴线交点给出 `x1,y1,x2,y2`。
- 板：`LB`/`WB`→现浇板，`XB`→悬挑板；`thickness` 取 `h=xxx`（mm→m）；板 `z` 取本层顶标高；由梁轴线/板边线围成的矩形写 `x,y,width,depth`（左下角 + X/Y 尺寸）。板筋写 `bottom_x/bottom_y/top_x/top_y`。
- 墙：`Q/JLQ/QZ`→剪力墙（`discipline=structure`），`MQ/FQ/QQ`→砌体墙（`discipline=architecture, material=masonry`）；写 `thickness/height/bottom_z`，剪力墙写 `rebar.vertical/horizontal`。
- 门窗：按图例/门窗表区分门/窗；写 `width,height,angle_deg,x,y,z`；能判断宿主墙时写 `geometry.host_id`（同层墙 id），无法判断时留空并在 `tags` 写“未匹配宿主墙”。窗的 `z` 为楼层标高+窗台高（无窗台表则默认 0.9m）。
- 基础/桩：`DJ/TJB/FB/CT` 分别独立基础/条形基础/筏板基础/承台；`ZJ`/桩表为桩；写 `width/depth/height`（桩 `diameter/height`）。
- 楼梯：`LT`→楼梯，写 `width/depth/thickness`、`x,y,z`（起步角点）。
- 安装：按图层/图名/系统图分 `给水/排水/消防/空调水/空调风/防排烟/通风/强电/弱电/火灾报警`；管道 `diameter_mm`，风管/桥架 `width_mm/height_mm`，配管 `diameter_mm` + `wires`；设备写 `category`（配电箱/给水设备/消防设备/弱电设备/暖通设备/其他）与外形尺寸。**系统图上的立管**用 `x1=x2,y1=y2,z1<z2` 的三维线段；平面图上的水平支管按轴网坐标连成段；编号/规格必须来自图面文字，禁止凭经验编造。
- 安装三图对应：使用 `relations.json` 的 `install.chains`：若同一链的系统图、大样图、平面图出现不一致的编号/规格/数量，不要悄悄合并，在对应构件的 `tags` 写入“与 xxx 不一致，待复核”，置信度降到 0.6 以下。

## 质量控制
- 任何尺寸/编号无法从图纸读到时：不要编造；省略该构件并在 `meta.extraction.unmatched` 写 `{sheet,title,reason}`；若只是部分字段缺失，填合理默认值并在 `confidence` 降分、`tags` 写“默认值”。
- `confidence`：图签+标注清晰 0.9~0.95；需推断宿主/位置 0.7~0.85；图面模糊或跨图不一致 ≤0.6。
- `source`：尽量写 `{sheet, title, drawing_no, layer}`，便于回溯。
- 生成后自行检查：每个构件 `category` 合法、`storey` 存在、`id` 唯一、`host_id` 存在；统计各楼层/各专业构件数量并用一段简短说明汇报（放在 JSON 之外）。

## 最小示例（一根柱 + 一段给水管）
```json
{
  "meta": {"project": "示例", "generated_at": "2026-12-21"},
  "settings": {"region": "江西", "quota_basis": "江西省2024清单计价规范、江西省2017定额"},
  "storeys": [{"id": "F1", "name": "一层", "elevation": 0.0, "height": 3.6}],
  "grids": {"x": {"A": 0.0, "B": 4.0}, "y": {"1": 0.0, "2": 4.0}},
  "elements": [
    {"id": "F1-COL-01", "category": "框架柱", "storey": "F1", "name": "KZ1",
     "geometry": {"x": 0, "y": 0, "z": 0, "width": 0.5, "depth": 0.5, "height": 3.6},
     "rebar": {"main": "4C25", "stirrup": "C8@100/200(2)"},
     "source": {"title": "一层柱平法施工图"}, "confidence": 0.92},
    {"id": "F1-PIPE-01", "category": "给水管道", "storey": "F1", "name": "JL-1", "system": "给水",
     "geometry": {"x1": 0, "y1": 0, "z1": 0.3, "x2": 4, "y2": 0, "z2": 0.3, "diameter_mm": 50},
     "material": "steel", "source": {"title": "一层给排水平面图"}, "confidence": 0.9}
  ]
}
```