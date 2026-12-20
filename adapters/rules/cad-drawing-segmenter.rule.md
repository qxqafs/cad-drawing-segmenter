# 通用规则文件（Cline / Roo Code / Windsurf / Trae / Qwen Code 等）

当用户要求分割/分类建筑 CAD 图纸（DWG/DXF/PDF）、识别某层平面图或梁板柱配筋图、整理图纸目录时，使用 `cad-drawing-segmenter` Skill：

1. 定位 Skill 目录（如 `.clinerules` 同级或 `~/.roo/skills/cad-drawing-segmenter/`、`.windsurf/skills/cad-drawing-segmenter/`）；
2. `python3 -c "import ezdxf" || pip install -r requirements.txt`；
3. 运行 `python3 <skill_dir>/scripts/cad_segmenter.py --input "<图纸或目录>" --out "<输出目录>"`；
4. 读取 `result.json` / `report.md`，汇报「专业 × 楼层 × 图种」汇总、置信度与 `needs_review` 清单，并用 `reasoning` 解释判定依据；
5. 低置信度图纸让用户确认后，用 `--overrides overrides.json` 覆写重跑。

核心规则：图签字段 > 图名 > 图号前缀 > 平法标注特征（KL/WKL/KZ/YBZ/LB/Φ@/B X Y）> 图层/块名 > 正文；
`配筋/平法/施工图` 是结构强信号，“平面图”不等于建筑专业；`3#楼 / ±0.000 / 1:100 / 图号` 不是楼层；
总说明、门窗表、节点详图楼层记为“通用”；结构图“一层梁配筋图”通常表示一层顶（二层楼面）梁板。

完整说明见 `skills/cad-drawing-segmenter/SKILL.md`。
