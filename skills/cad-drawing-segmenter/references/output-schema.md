# 输出结构与命令行参数（output-schema）

## 1. 输出目录

```
<out>/
├── result.json            # 完整结果（与 <stem>.result.json 相同；v1.1 起内嵌 relations（v1.2、v1.3 同））
├── relations.json         # 跨图关联 + 剖面↔配筋一致性核对（与 <stem>.relations.json 相同）
├── catalog.csv            # 图纸目录（UTF-8-BOM，Excel 可直接打开）
├── report.md              # 中文报告（与 <stem>.report.md 相同）
├── <stem>.result.json     # 带源文件名的副本
├── <stem>.relations.json
├── <stem>.catalog.csv
├── <stem>.report.md
└── segments/              # 逐张导出的 DXF / PDF（--no-export 时无）
    ├── 01_建筑_1层_建筑平面图.dxf
    ├── 02_结构_1层_梁配筋图（梁平法施工图）.dxf
    └── ...
```

批量模式（`--input` 为目录）时，每个文件输出到 `<out>/<文件名>/`，并生成 `<out>/batch_summary.json`。

## 1.1 relations.json（v1.1 起，v1.2 加固，v1.3 增加 install）

详见 `references/relations-and-consistency.md`。顶层字段：

| 字段 | 说明 |
|---|---|
| `links[]` | 跨图关联：`link_id`、`type`（`system_plan` / `system_detail` / `install_detail_plan` / `drawing_ref` / `detail_index` / `detail_keyword` / `section_cut`）、`from_sheet`、`to_sheet`、`from_title`、`to_title`、`status`（`linked` / `weak`）、`confidence`、`keys`（共同编号/图号/索引/关键词）、`evidence[]` |
| `missing[]` | 缺口提示：`type`（`section_missing` / `section_origin_missing` / `section_index_missing` / `system_plan_missing` / `system_missing` / `install_plan_missing` / `rebar_plan_missing` / `drawing_ref_missing`）、`severity`（`warn` / `info`）、`sheet_id`、`expected`、`evidence` |
| `consistency[]` | 剖面图 ↔ 配筋图核对：`check_id`、`rule`、`section_sheet`、`section_title`、`plan_sheet`、`plan_title`、`beam`（梁基名如 `KL1`）、`basis`（`剖切索引 1-1 对应` / `同层推断`）、`status`（`pass` / `mismatch` / `unverified`）、`items[]`（`item`、`section`、`plan`、`ok`：true/false/null，可带 `note`）、`evidence[]` |
| `install` | v1.3 安装专业三图对应：`install.summary`（`system_sheets`、`detail_sheets`、`plan_sheets`、`links{system_plan,install_detail_plan,system_detail}`、`chains`、`complete`、`partial`）；`install.chains[]`（`chain_id`、`discipline`、`subsystem`、`building`、`system_sheet/title`、`detail_sheet/title`、`plan_sheet/title`、`status`：`complete`/`partial`、`confidence`、`links{system_plan,install_detail_plan,system_detail}`、`basis[]`） |
| `summary` | `links`（按类型计数）、`link_total`、`weak_links`、`missing`、`missing_warn`、`consistency.{pass,mismatch,unverified,total}`、`install`（与 `install.summary` 相同） |

> v1.3 口径：新增 `system_detail`（系统图↔安装大样图）、`install_detail_plan`（安装大样图↔安装平面图）、`install.chains`（系统图↔大样图↔平面图三图对应链）；安装专业限给排水/电气/暖通；未注明楼层的大样不得仅凭立管编号跨层关联；子系统互斥不硬凑链。

> v1.2 口径：`section_cut` 按楼栋隔离且同层优先；`drawing_ref` / `detail_index` / `detail_keyword` 均做楼栋隔离；`detail_keyword` 不指向梁/板配筋图与平法图；`pass` 要求四项核心全部双方有值且一致，否则 `unverified`；侧面筋按 `(G/N, 根数, 直径)` 比对。`missing.section_missing` 的 evidence 会区分“整套图都没有 / 仅其他楼层有 / 仅其他楼栋有”。

`result.json` 中的 `relations` 字段是 `{summary, links, missing, consistency, install}` 的副本；`--no-relations` 时不生成 `relations.json`，`result.json` 里也没有 `relations` 字段。

## 2. result.json

```jsonc
{
  "meta": {
    "tool": "cad-drawing-segmenter",
    "version": "1.3.0",
    "generated_at": "2026-12-21 01:50:38",
    "file_name": "demo_project.dxf",
    "input_path": "/path/demo_project.dxf",
    "dxf_version": "AC1024",
    "insunits": 4,                       // 4=mm, 6=m
    "sheet_count": 7,
    "method_summary": "frame:rectangle×6，frame:frame_block×1"
  },
  "sheets": [
    {
      "sheet_id": 2,                     // 从 1 开始，与 overrides 数组下标对应
      "source": "modelspace",            // modelspace | paperspace | pdf_page
      "method": "frame:rectangle",       // frame:rectangle | frame:frame_block | layout | grid_cluster | whole_modelspace | outside_frames
      "layout_name": "",
      "in_frame": true,
      "bbox": [68000.0, 0.0, 128000.0, 40000.0],   // 图框范围 x0,y0,x1,y1
      "entity_count": 24,
      "text_count": 21,
      "layers": ["图框", "图签", "轴网", "图名", "梁平法标注"],
      "blocks": [],
      "export_file": "segments/02_结构_1层_梁配筋图（梁平法施工图）.dxf",
      "classification": {
        "discipline": "结构",                         // 建筑/结构/给排水/电气/暖通/总图/装配式/未识别
        "title": "一层梁配筋图",
        "drawing_type": "梁配筋图（梁平法施工图）",
        "drawing_type_code": "struct_beam_plan",
        "element": "梁",                             // 柱/墙柱/梁/板/梁板/楼梯/基础/桩/承台/节点/总说明/…
        "floor": "1层",
        "floor_key": "1",
        "floor_kind": "explicit",                    // explicit|range|standard|roof|basement|special|foundation|universal|unknown
        "floor_source": "图名",
        "floor_sort": 1.0,
        "floor_standard_range": null,                // 例如 "3~10层"（标准层）
        "building": null,                            // "3#楼"
        "drawing_no": "结施-05",
        "scale": "1:100",
        "elevations": ["±0.000"],
        "fields": { "图名": "一层梁配筋图", "图号": "结施-05", "专业": "结构", "比例": "1:100" },
        "confidence": 0.95,
        "needs_review": false,
        "conflicts": [],
        "reasoning": [
          "① 图签字段抽取：图名='一层梁配筋图'，图号='结施-05'，专业='结构'，比例='1:100'",
          "② 图名判定：图签字段“图名”='一层梁配筋图'（最高优先级）",
          "③ 专业判定：结构（得分 18.0；图签专业字段='结构'(+5)；图号前缀 '结施-05' 命中 结构(+4)；…）",
          "④ 图种规则：图名/正文命中 struct_beam_plan（匹配 '梁配筋图'，来源=图名，加权分 88.0）→ 梁配筋图（梁平法施工图），构件=梁",
          "⑤ 楼层判定：'一层' → 1层（来源：图名；类型：explicit）",
          "⑥ 冲突检查：未发现冲突；置信度=0.95（高）"
        ],
        "stats": { "entities": 24, "texts": 21, "layers": 5, "blocks": 0 },
        "layers_top": [["图框", 1], ["图签", 1], ...],
        "bbox": [68000.0, 0.0, 128000.0, 40000.0],
        "source": "frame:rectangle"
      }
    }
  ]
}
```

### 常用字段说明

| 字段 | 说明 |
|---|---|
| `discipline` | 专业。证据不足时为 `未识别` |
| `drawing_type` / `drawing_type_code` | 图种中文名 / 规则编码（稳定，适合程序筛选） |
| `element` | 构件：柱、墙柱、梁、板、梁板、楼梯、基础、桩、承台、节点、总说明、平面、立面… |
| `floor` / `floor_key` | 展示楼层 / 排序键（基础层=-99，地下n=-n，n层=n，屋面=100，通用=200） |
| `floor_kind` | `explicit` 明确 / `range` 区间 / `standard` 标准层 / `roof` 屋面 / `basement` 地下 / `special` 特殊层 / `foundation` 基础层 / `universal` 通用 / `unknown` 未识别 |
| `confidence` | 0.25~0.98；`overrides` 覆写后为 1.0 |
| `needs_review` | 是否必须人工复核 |
| `conflicts` | 冲突/提示列表 |
| `reasoning` | 判定思考链（可直接展示给用户） |
| `bbox` | 图框范围 `[x0,y0,x1,y1]`（图纸单位） |

## 3. catalog.csv 列

`序号, 专业, 楼层, 图种, 构件, 图名, 图号, 比例, 楼号, 置信度, 需复核, 来源, 图框X0, 图框Y0, 图框X1, 图框Y1, 实体数, 输出文件`

## 4. overrides.json

数组，按 `sheet_id` 顺序（从 1 开始）对应每张图；每项可为空对象 `{}` 或包含要覆写的字段：

```json
[
  {},
  {"floor": "2层", "note": "人工确认：一层顶梁即二层楼面梁"},
  {"discipline": "结构", "drawing_type": "板配筋图（板平法施工图）", "element": "板", "title": "二层板配筋图"}
]
```

可覆写字段：`discipline`、`floor`、`drawing_type`、`element`、`title`、`drawing_no`。

## 5. 命令行参数

| 参数 | 说明 | 默认 |
|---|---|---|
| `--input, -i` | 输入 DXF/DWG/PDF 文件或目录（必填） | — |
| `--out, -o` | 输出目录 | `./cad_output` |
| `--no-export` | 只识别不导出逐张 DXF | 关闭 |
| `--no-grid` | 无图框时不做网格聚类兜底（整文件当一张图） | 关闭 |
| `--min-frame-size` | 图框最小边长（图纸单位） | mm 图 5000；m 图 5；cm 图 500；inch 图 200 |
| `--name-template` | 导出文件名模板 | `{seq:02d}_{discipline}_{floor}_{drawing_type}` |
| `--overrides` | 人工覆写 JSON 路径 | 无 |
| `--no-relations` | 关闭跨图关联（系统图/大样图/平面图/剖面图）与剖面↔配筋一致性核对 | 关闭 |
| `--quiet` | 不打印逐张摘要 | 关闭 |

`--name-template` 可用字段：`seq`、`discipline`、`floor`、`drawing_type`、`element`、`title`、`drawing_no`、`building`。

## 6. 退出码

- `0`：处理完成（个别文件失败会写在结果/`batch_summary.json` 的 `error` 字段中）
- `2`：输入路径不存在

## 7. PDF 模式

`--input xxx.pdf` 或 `python3 scripts/pdf_segmenter.py --input xxx.pdf --out out/`：
- 每页按 `pdf_page` 处理，文字来自页面全文 + 右下角图签区域（45%×35%）；
- 导出 `segments/xx_专业_楼层_图种.pdf`（单页 PDF）；
- 无文字页面会标记 `needs_review=true` 并提示“可能为扫描件”。