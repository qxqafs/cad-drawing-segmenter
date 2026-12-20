# CAD 图纸分割与识别报告 — {file_name}

- 输入文件：`{input_path}`
- 生成时间：{generated_at}
- 工具版本：cad-drawing-segmenter v{version}
- 图纸总数：{sheet_count} 张（识别方式：{method_summary}）
- 需人工复核：{review_count} 张

## 一、分类汇总

| 专业 | 楼层 | 张数 | 图种 |
|---|---|---:|---|
{summary_rows}

## 二、逐张明细与判定依据

### {sheet_id}. {title}

- **分类**：{discipline} / {floor} / {drawing_type}（构件：{element}）
- **图号 / 比例 / 楼号**：{drawing_no} / {scale} / {building}
- **置信度**：{confidence}　**来源**：{method}　**实体数**：{entity_count}
- **图框范围**：X {x0} ~ {x1}，Y {y0} ~ {y1}
- **导出文件**：`{export_file}`
- **思考链**：
  - ① 图签字段抽取：…
  - ② 图名判定：…
  - ③ 专业判定：…
  - ④ 图种规则：…
  - ⑤ 楼层判定：…
  - ⑥ 冲突检查：…

## 三、需人工复核清单

| 序号 | 图名/图种 | 原因 |
|---:|---|---|
{review_rows}

## 四、口径提醒

- 结构图中的“一层梁配筋图/一层板配筋图”通常表示一层顶（即二层楼面标高）的梁板，楼层命名以图纸原文为准，翻模/算量时请与楼层表核对。
- 建施标高为建筑完成面标高，结施标高为结构面标高，二者可能相差装修层厚度（约 30~50mm）。
- 本报告由规则引擎自动生成，低置信度图纸请结合原图人工确认后再用于翻模或算量。
