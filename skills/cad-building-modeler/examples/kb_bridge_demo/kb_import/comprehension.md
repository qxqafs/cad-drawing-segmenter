# CAD 识图知识库理解底稿（cad-building-modeler kb_bridge）

> 工具：kb_bridge v2.8.0｜生成日期：2026-12-21｜来源：/tmp/regen_examples/kb_bridge_demo/kb_source/kb_source/cad_knowledge.sqlite

## 一、识图概况

- 数据源类型：sqlite
- 扫描数据表：3 个；候选构件表：elements
- 候选构件行：13 行；成功映射为可建模构件：**11** 个；待补全：**2** 行
- 楼层：F1、F2
- 图纸/来源数：8；图层数：9；Wiki 文件：2 个

## 二、已识别构件类别

| 构件类别 | 数量 |
|---|---:|
| 框架柱 | 2 |
| 构造柱 | 1 |
| 框架梁 | 1 |
| 现浇板 | 1 |
| 砌体墙 | 1 |
| 窗 | 1 |
| 给水管道 | 1 |
| 通风风管 | 1 |
| 配电箱 | 1 |
| 门 | 1 |

## 三、图纸/文件线索

- 一层柱平法施工图
- 二层柱平法施工图
- 一层梁平法施工图
- 一层板平法施工图
- 一层建筑平面图
- 一层给水平面图
- 一层通风平面图
- 一层强电平面图

## 四、Markdown Wiki 索引

- **comprehension.md**（1546 字）
  - 标题：CAD 识图知识库理解底稿（cad-building-modeler kb_bridge） / 一、识图概况 / 二、已识别构件类别 / 三、图纸/文件线索 / 四、Markdown Wiki 索引 / 五、待补全 / 未拦截记录（不编造几何） / 六、假设与注意事项 / 七、如何接到建模
  - 摘要：> 工具：kb_bridge v2.8.0｜生成日期：2026-12-21｜来源：/tmp/regen_examples/kb_bridge_demo/kb_source/kb_source/cad_knowledge.sqlite
- **结构说明.md**（187 字）
  - 标题：一层结构施工图说明 / 混凝土强度与钢筋 / 建模注意
  - 摘要：- 柱混凝土强度等级 C30，梁板 C30；钢筋 HRB400（C）。

## 五、待补全 / 未拦截记录（不编造几何）

以下记录未进入模型，原因见 `reason`；可由人工或 AI 按 `handoff` 格式补全后重新导入。

| 序号 | 来源表 | 类别原文 | 名称/标注 | 楼层 | 原因 |
|---:|---|---|---|---|---|
| 1 | elements | 幕墙 | XX1 | F1 | unmapped_category |
| 2 | elements | 框架柱 | KZ3 | F2 | missing_section |

## 六、假设与注意事项

- 表 `elements`：坐标按毫米识别并换算为米（×0.001）。
- 表 `elements`：截面/尺寸按毫米识别并换算为米（×0.001）。
- 2 行未进入模型（类别未映射或缺少显式几何/尺寸），见 unresolved_samples，禁止把识别数量直接当工程量。
- 本桥接只转录知识库中的显式类别与几何；冲突记录以原始来源复核为准，不替代 GTJ/GQI 客户端识别。

## 七、如何接到建模

```bash
python3 kb_bridge.py --kb <知识库目录或.sqlite> --out ./kb_import
python3 model_builder.py --spec ./kb_import/knowledge_spec.json --out ./building_out
```

- 桥接只接受**显式几何**；缺少坐标/端点/截面/直径的记录不会被猜尺寸，而是保留在 `kb_digest.json` 的 `unresolved_samples` 供补全；
- 生成 `model.json` 后仍走 `model_builder.py` 的范围门控、构件分类、Revit IFC4 与 GTJ/GQI 桥接；
- 识别数量与模型构件数不等于工程量，最终算量以 GTJ/GQI 内置规则与江西省2024清单/2017定额复核为准。
