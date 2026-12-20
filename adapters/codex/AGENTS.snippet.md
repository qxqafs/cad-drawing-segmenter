# AGENTS.md 片段（OpenAI Codex / 通用 .agents 约定）

> 用法：把下面分割线内的内容追加到项目根目录的 `AGENTS.md`（全局可用 `~/.codex/AGENTS.md`）。
> 更推荐直接安装 Skill：`npx skills add qxqafs/cad-drawing-segmenter --agent codex --global`

---

## CAD 图纸分割与识别（cad-drawing-segmenter）

当用户要求分割/分类建筑 CAD 图纸（DWG/DXF/PDF）、识别某层平面图或梁板柱配筋图、整理图纸目录时：

- 脚本：`skills/cad-drawing-segmenter/scripts/cad_segmenter.py`（若通过 skills CLI 安装，位于 `~/.codex/skills/cad-drawing-segmenter/scripts/` 或项目 `.agents/skills/cad-drawing-segmenter/scripts/`）
- 依赖：`python3 -c "import ezdxf" || pip install -r requirements.txt`
- 命令：`python3 cad_segmenter.py --input "<图纸或目录>" --out "<输出目录>"`
- 运行后读取 `<输出目录>/result.json`、`report.md`：检查 `needs_review`、`conflicts`、`confidence`，按 `reasoning` 向用户解释判定依据；低置信度标出来让用户确认，可用 `--overrides overrides.json` 覆写。
- 判定优先级：图签字段 > 图名 > 图号前缀（建施/结施/…）> 平法标注特征（KL/KZ/YBZ/LB/Φ@）> 图层/块名 > 正文。
- 口径：结构图“一层梁配筋图”通常指一层顶（二层楼面）梁；`3#楼/±0.000/1:100` 不是楼层；总说明/门窗表楼层为“通用”。
- 完整 Skill 说明：`skills/cad-drawing-segmenter/SKILL.md`

---
