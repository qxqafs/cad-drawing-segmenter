# GEMINI.md 片段（Gemini CLI）

> 用法：追加到项目根目录 `GEMINI.md`（全局可用 `~/.gemini/GEMINI.md`）。
> 更推荐直接安装 Skill：`npx skills add qxqafs/cad-drawing-segmenter --agent gemini --global`

---

## CAD 图纸分割与识别（cad-drawing-segmenter）

当用户要求分割/分类建筑 CAD 图纸（DWG/DXF/PDF）、识别某层平面图或梁板柱配筋图、整理图纸目录时：

1. 找到 Skill 目录（`~/.gemini/skills/cad-drawing-segmenter/` 或 `.gemini/skills/cad-drawing-segmenter/`）。
2. 检查依赖：`python3 -c "import ezdxf" || pip install -r requirements.txt`。
3. 运行：`python3 <skill_dir>/scripts/cad_segmenter.py --input "<图纸或目录>" --out "<输出目录>"`。
4. 读取 `result.json` / `report.md`，按 `reasoning` 解释每张图的「专业 / 楼层 / 图种 / 构件」，列出 `needs_review` 的图纸。
5. 用户确认后可用 `--overrides overrides.json` 覆写并重跑。

判定顺序：图签字段（图名/图号/专业/层数）> 图名 > 图号前缀 > 平法标注特征 > 图层/块名 > 正文文字。
注意：`配筋/平法/施工图`=结构信号；`平面图`≠建筑专业；`3#楼/标高/图号`不是楼层；结构图“一层梁配筋图”通常指一层顶梁。
完整规则见 `skills/cad-drawing-segmenter/SKILL.md` 与 `references/`。

---
