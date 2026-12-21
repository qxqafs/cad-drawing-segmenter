# 安装指南（各 AI 客户端）

本插件有三种形态，按你的客户端选一种即可：

| 形态 | 适合 | 安装方式 |
|---|---|---|
| **Agent Skill**（`SKILL.md` + `scripts/`） | Claude Code、Codex、Cursor、Gemini CLI、GitHub Copilot、Windsurf、Roo、Trae、Qwen Code、Claude.ai | 方式 A / B / C / D |
| **MCP 服务**（`mcp/server.py`，stdio） | Claude Desktop、Cursor、Cline、Cherry Studio、豆包工作 等支持 MCP 的客户端 | 方式 E |
| **提示词**（`adapters/prompt/standalone-prompt.md`） | 豆包/Kimi/ChatGPT 网页版等无工具 AI | 方式 F |

---

## 0. 前置依赖

```bash
# Python 3.9+
python3 --version        # Windows 用 python --version
git clone https://github.com/qxqafs/cad-drawing-segmenter.git

# 运行依赖（ezdxf、openpyxl）；preview.png 可选 matplotlib；PDF 可选 pymupdf
pip install -r cad-drawing-segmenter/requirements.txt
pip install pymupdf       # 可选：处理 PDF 图纸
# 可选：仅测试用 IFC 校验 pip install ifcopenshell pytest
```

DWG 需要本机安装免费转换器之一（否则请先在 CAD 里另存为 DXF）：

- **ODA File Converter**（Windows/macOS/Linux）：<https://www.opendesign.com/guestfiles/oda_file_converter>
- **LibreDWG**（`dwg2dxf` 命令）：<https://www.gnu.org/software/libredwg/>
- 或用环境变量指定：`export ODA_FILE_CONVERTER=/path/to/ODAFileConverter`

检查：`python3 skills/cad-drawing-segmenter/scripts/dwg_convert.py --check`

---

## 方式 A：`npx skills add`（一行装进 20+ 个 AI 客户端）

`npx skills` 是 Vercel Labs 的 Agent Skills 安装器（<https://skills.sh>），会按客户端自动放到正确目录。

```bash
# 1) 看仓库里有哪些 skill
npx skills add qxqafs/cad-drawing-segmenter --list

# 2) 交互式安装（按提示选择客户端和全局/项目范围）
npx skills add qxqafs/cad-drawing-segmenter --skill cad-drawing-segmenter
npx skills add qxqafs/cad-drawing-segmenter --skill cad-building-modeler   # v2.7 安装管径/管材/连接/立管 + 识图知识库桥接 + 范围门控 + 建筑建模 + Revit 桥接 + 广联达逐层 GTJ/GQI 图纸包

# 3) 非交互式：指定多个客户端 + 全局 + 自动确认
npx skills add qxqafs/cad-drawing-segmenter \
  --skill cad-drawing-segmenter --skill cad-building-modeler \
  --agent claude-code --agent codex --agent cursor --agent gemini-cli \
  --global --yes

# 4) 查看已安装
npx skills list
```

常见 `--agent` 取值：`claude-code`、`codex`、`cursor`、`gemini-cli`、`github-copilot`、`windsurf`、`roo`、`trae`、`qwen-code`。
不加 `--global` 时安装在当前项目的客户端 skills 目录（随项目走）。

安装完成后：**重开一个新会话**，对 AI 说“把 `xxx.dxf` 按图框和楼层分割并识别配筋图”即可。

升级：`npx skills update`；卸载：`npx skills remove cad-drawing-segmenter`。

---

## 方式 B：Claude Code 插件市场

在 Claude Code 会话中输入：

```text
/plugin marketplace add qxqafs/cad-drawing-segmenter
/plugin install cad-drawing-segmenter@cad-drawing-segmenter
```

- 验证：`/plugin list` 或 `/help` 中应出现 `cad-drawing-segmenter` 与 `cad-building-modeler` 两个技能（插件版本 2.8.0）。
- 本地开发：`claude --plugin-dir /path/to/cad-drawing-segmenter`
- 校验清单：`claude plugin validate /path/to/cad-drawing-segmenter`

Codex CLI 若你的版本支持插件市场：

```bash
codex plugin marketplace add qxqafs/cad-drawing-segmenter
codex plugin add cad-drawing-segmenter@cad-drawing-segmenter
codex plugin list
```

Cursor 2.5+ 的 Agent 对话框也可以试：

```text
/add-plugin cad-drawing-segmenter@https://github.com/qxqafs/cad-drawing-segmenter
```

> 以上命令随客户端版本变化，若不可用请用方式 A 或方式 C。

---

## 方式 C：手动复制 / 仓库自带安装脚本

### 一键脚本

```bash
# macOS / Linux / Git Bash
bash scripts/install.sh                               # 自动探测已装客户端 + 全局
bash scripts/install.sh --agent claude-code --agent cursor --global
bash scripts/install.sh --all --project --project-dir /path/to/project
bash scripts/install.sh --agent codex --global --link  # 符号链接，跟随仓库更新

# Windows PowerShell
powershell -ExecutionPolicy Bypass -File .\scripts\install.ps1 -Agents claude-code,cursor -Global
powershell -ExecutionPolicy Bypass -File .\scripts\install.ps1 -All -ProjectDir D:\project
```

### 手动：把 `skills/cad-drawing-segmenter/` 与 `skills/cad-building-modeler/` 复制到对应目录

> v2.0 起安装脚本会自动安装两个技能；v2.1 新增 `revit_handoff/` 输出；v2.2 新增逐层 `glodon_cad/` 图纸包与 `glodon/glodon_recognition_check.md` 静态自检；v2.3 新增多行梁集中标注/无轴号坐标推断/原位标注/楼层表/端柱暗柱别名与 IFC 快速校验+缓存（默认快速模式，`--strict-ifc` 跑 EXPRESS）；v2.4 新增图纸范围门控与误判拦截；v2.5 新增 `kb_bridge.py` 识图知识库（SQLite+Wiki）桥接；v2.6 新增块属性识图、CAD 读取画像、GTJ/GQI 风格三维预览（`preview_gtj.png`/`preview_gqi.png`）与 `glodon_cad/layer_mapping.csv`；v2.7 新增安装专业管径（DN/De/dn/Φ×t）、管材种类（20 种目录）、连接方式、平面立管圆圈↔系统图起终标高合并（`mep_rules.py`），输出 `glodon/gqi_riser_table.csv`、`gqi_pipe_schedule.csv`、`gqi_design_notes.csv`、`gqi_mep_rules.csv`、`gqi_mep_workbook.xlsx` 与 `glodon_cad/gqi_system/GQI-系统图-*.dxf`（无需额外安装依赖，仍只需 Python 3.9+ 与 `ezdxf`；`ifcopenshell`/`openpyxl` 可选，用于更严格的 IFC 预检与 Excel 输出）。若手动复制，请把两个目录都放到对应客户端的 skills 目录。

| 客户端 | 项目级 | 用户全局 |
|---|---|---|
| Claude Code | `.claude/skills/cad-drawing-segmenter/` | `~/.claude/skills/cad-drawing-segmenter/` |
| Codex | `.agents/skills/cad-drawing-segmenter/` | `~/.codex/skills/cad-drawing-segmenter/` |
| Cursor | `.cursor/skills/cad-drawing-segmenter/` 或 `.agents/skills/` | `~/.cursor/skills/cad-drawing-segmenter/` |
| Gemini CLI | `.gemini/skills/cad-drawing-segmenter/` | `~/.gemini/skills/cad-drawing-segmenter/` |
| GitHub Copilot | `.github/skills/cad-drawing-segmenter/` | `~/.copilot/skills/cad-drawing-segmenter/` |
| Windsurf | `.windsurf/skills/cad-drawing-segmenter/` | `~/.codeium/windsurf/skills/cad-drawing-segmenter/` |
| Roo Code | `.roo/skills/cad-drawing-segmenter/` | `~/.roo/skills/cad-drawing-segmenter/` |
| Trae / Trae CN | `.trae/skills/cad-drawing-segmenter/` | `~/.trae/skills/cad-drawing-segmenter/` |
| Qwen Code | `.qwen/skills/cad-drawing-segmenter/` | `~/.qwen/skills/cad-drawing-segmenter/` |
| 通用 (`agents`) | `.agents/skills/cad-drawing-segmenter/` | `~/.config/agents/skills/cad-drawing-segmenter/` |

示例（macOS / Linux）：

```bash
mkdir -p ~/.claude/skills
cp -R skills/cad-drawing-segmenter ~/.claude/skills/cad-drawing-segmenter
cp -R skills/cad-building-modeler ~/.claude/skills/cad-building-modeler
```

Windows PowerShell：

```powershell
New-Item -ItemType Directory -Force "$env:USERPROFILE\.claude\skills" | Out-Null
Copy-Item -Recurse -Force ".\skills\cad-drawing-segmenter" "$env:USERPROFILE\.claude\skills\cad-drawing-segmenter"
Copy-Item -Recurse -Force ".\skills\cad-building-modeler" "$env:USERPROFILE\.claude\skills\cad-building-modeler"
```

### 只想要规则文件（不支持 Skill 的客户端）

- Cursor：复制 `adapters/cursor/cad-drawing-segmenter.mdc` 到项目的 `.cursor/rules/`
- Codex / 通用：把 `adapters/codex/AGENTS.snippet.md` 内容追加到项目 `AGENTS.md`
- Gemini CLI：把 `adapters/gemini/GEMINI.snippet.md` 追加到项目 `GEMINI.md`
- Cline / Roo / Windsurf / Trae：把 `adapters/rules/cad-drawing-segmenter.rule.md` 放进对应规则目录（如 `.clinerules/`、`.windsurfrules`、`.roo/rules/`）

---

## 方式 D：Claude.ai / Claude Desktop 上传 Skill

1. 生成 zip：
   ```bash
   python3 scripts/build_skill_zip.py
   # → dist/cad-drawing-segmenter.zip（分图技能单包）
   # → dist/cad-building-modeler.zip（建模技能单包）
   # → dist/cad-drawing-segmenter-plugin-v2.8.0.zip（完整插件包：.claude-plugin + 两技能 + mcp + docs + tests）
   ```
2. Claude 网页版/桌面端：Settings → Capabilities（或 Features）→ Skills → Upload skill → 选择 zip。
3. 需要开启 Code execution（代码执行）与 Files 能力，Skill 里的 Python 脚本才能在沙箱里运行。
4. 新开会话，上传 DXF 文件并说“按图框分割并识别每张图的专业、楼层、图种”。

> 其他支持“上传技能文件夹 / zip”的客户端（如部分 Agent 工作台）同样上传该 zip 或 `skills/cad-drawing-segmenter/` 文件夹。

---

## 方式 E：MCP 服务（任意支持 MCP 的 AI 客户端）

`mcp/server.py` 支持：Claude Desktop、Claude Code、Cursor、Cline、Roo Code、Cherry Studio、Windsurf、豆包工作 等。

配置片段（参考 `mcp/mcp.example.json`）：

```json
{
  "mcpServers": {
    "cad-drawing-segmenter": {
      "command": "python3",
      "args": ["/绝对路径/cad-drawing-segmenter/mcp/server.py"],
      "env": {}
    }
  }
}
```

- **Windows**：`"command": "python"`，路径写成 `C:\\path\\to\\cad-drawing-segmenter\\mcp\\server.py`（JSON 里用双反斜杠）。
- **Claude Desktop**：配置文件在 `~/Library/Application Support/Claude/claude_desktop_config.json`（macOS）或 `%APPDATA%\Claude\claude_desktop_config.json`（Windows），合并上面的 JSON 后重启。
- **Cursor**：`~/.cursor/mcp.json`（全局）或项目 `.cursor/mcp.json`。
- **Cline / Roo**：MCP Servers 面板 → Configure MCP Servers → 粘贴 JSON。
- **Cherry Studio**：设置 → MCP 服务器 → 添加 → 类型 stdio → 命令 `python3`，参数为 `server.py` 绝对路径。
- 服务端依赖同仓库的 `skills/cad-drawing-segmenter/scripts/`（已内置路径解析，无需额外配置）。

MCP 工具：`segment_cad_drawing`、`list_cad_sheets`、`classify_drawing_text`、`list_cad_layers`。

手动验证 MCP：`echo '{"jsonrpc":"2.0","id":1,"method":"tools/list"}' | python3 mcp/server.py`

---

## 方式 F：网页版 AI（豆包 / Kimi / ChatGPT 等）

1. 打开 `adapters/prompt/standalone-prompt.md`，把分割线内的内容粘贴到 AI 的“系统提示词 / 自定义指令 / 助手设定”。
2. 在本地运行脚本得到 `result.json` / `report.md` / `catalog.csv`（见 README 第二节）。
3. 把文件上传给 AI，说：“按我给的分图结果整理成表格，列出需要人工复核的图纸。”

豆包工作/办公模式也支持导入自定义技能：把 `skills/cad-drawing-segmenter/` 作为技能文件夹导入，或配置方式 E 的 MCP 服务。

---

## 验证安装成功

以 Claude Code 全局安装为例：

```bash
python3 ~/.claude/skills/cad-drawing-segmenter/scripts/make_demo_dxf.py --out /tmp/demo.dxf
python3 ~/.claude/skills/cad-drawing-segmenter/scripts/cad_segmenter.py --input /tmp/demo.dxf --out /tmp/demo_out
# v2.5 识图知识库桥接演示（先由知识库技能产出 SQLite + Wiki，再转 model_spec 建模）
python3 ~/.claude/skills/cad-building-modeler/scripts/make_kb_bridge_demo.py --out /tmp/kb_demo
python3 ~/.claude/skills/cad-building-modeler/scripts/kb_bridge.py --kb /tmp/kb_demo/kb_source --out /tmp/kb_demo/kb_import
python3 ~/.claude/skills/cad-building-modeler/scripts/model_builder.py --spec /tmp/kb_demo/kb_import/knowledge_spec.json --out /tmp/kb_demo/building_out

# v2.3 建模演示（23 张图纸；生成 revit_handoff/、glodon_cad/、glodon/glodon_recognition_check.md）
python3 ~/.claude/skills/cad-building-modeler/scripts/make_demo_building_dxf.py --out /tmp/demo_building.dxf
python3 ~/.claude/skills/cad-drawing-segmenter/scripts/cad_segmenter.py --input /tmp/demo_building.dxf --out /tmp/building_seg_out --quiet
python3 ~/.claude/skills/cad-building-modeler/scripts/model_builder.py --segment-dir /tmp/building_seg_out --out /tmp/building_out
# v2.3 复杂验证（63 张四层综合楼；约 12 秒）
python3 ~/.claude/skills/cad-building-modeler/scripts/make_complex_building_dxf.py --out /tmp/complex_building.dxf
python3 ~/.claude/skills/cad-drawing-segmenter/scripts/cad_segmenter.py --input /tmp/complex_building.dxf --out /tmp/complex_seg_out --quiet
python3 ~/.claude/skills/cad-building-modeler/scripts/model_builder.py --segment-dir /tmp/complex_seg_out --out /tmp/complex_out
# v2.3 真实施工图风格（脏数据，11 张）验证
python3 ~/.claude/skills/cad-building-modeler/scripts/make_realworld_building_dxf.py --out /tmp/realworld_building.dxf
python3 ~/.claude/skills/cad-drawing-segmenter/scripts/cad_segmenter.py --input /tmp/realworld_building.dxf --out /tmp/realworld_seg --quiet
python3 ~/.claude/skills/cad-building-modeler/scripts/model_builder.py --segment-dir /tmp/realworld_seg --out /tmp/realworld_out
# 需要 IFC 完整 EXPRESS 规则校验时（较慢，结果按 IFC 哈希缓存）：
python3 ~/.claude/skills/cad-building-modeler/scripts/model_builder.py --segment-dir /tmp/realworld_seg --out /tmp/realworld_out --strict-ifc

# v2.7 安装专业检查（复杂 63 张：480 构件、7 根跨层立管合并、20 个 GQI 平面 DXF + 3 个系统示意图、审计 0 失败）
ls /tmp/complex_out/glodon/gqi_riser_table.csv /tmp/complex_out/glodon/gqi_pipe_schedule.csv /tmp/complex_out/glodon/gqi_design_notes.csv /tmp/complex_out/glodon/gqi_mep_workbook.xlsx
ls /tmp/complex_out/glodon_cad/gqi_system/
# 期望：GQI-系统图-给排水.dxf、GQI-系统图-消防.dxf、GQI-系统图-暖通.dxf；glodon_audit ok=True、gqi_risers_merged=7
```

应输出 7 张图纸：

```
01  建筑   | 1层       | 建筑平面图                  | 一层平面图
02  结构   | 1层       | 梁配筋图（梁平法施工图）           | 一层梁配筋图
03  结构   | 2层       | 板配筋图（板平法施工图）           | 二层板配筋图
04  结构   | 2层       | 柱平法施工图（柱配筋图）           | 二层柱平法施工图
05  结构   | 通用（不区分楼层） | 结构设计总说明                | 结构设计总说明
06  结构   | 屋面层      | 梁板配筋图（梁板平法施工图）         | 屋面梁板配筋图
07  结构   | 地下1层     | 墙柱平法施工图（墙柱配筋图）         | 地下一层墙柱平法施工图
```

再在 AI 会话里说：“用 cad-drawing-segmenter 把 `/tmp/demo.dxf` 分割并识别一下”，AI 应会调用脚本并给出汇总表。

---

## 常见问题

| 现象 | 原因与解决 |
|---|---|
| AI 没触发这个技能 | 确认目录名是 `cad-drawing-segmenter` 且里面有 `SKILL.md`；重开会话；在提示里直接点名“用 cad-drawing-segmenter 技能” |
| `ModuleNotFoundError: ezdxf` | `pip install -r requirements.txt`；或使用 `python3 -m pip install ezdxf` |
| `python3` 不存在（Windows） | 改用 `python`；安装 Python 时勾选 “Add to PATH” |
| 控制台中文乱码（Windows） | 先执行 `chcp 65001`，或设置环境变量 `PYTHONUTF8=1` |
| 提示找不到 DWG 转换器 | 安装 ODA File Converter（免费）或 LibreDWG；或在 CAD 中另存为 DXF 后用 `--input xxx.dxf` |
| 图纸是天正画的天正对象 | 在天正/CAD 中“图形导出 → T3”或“分解对象”后另存 DXF |
| `npx skills add` 卡住/网络失败 | 改用方式 C 手动复制（或配置代理重试） |
| Claude 插件市场安装失败 | 确认仓库是公开的、`.claude-plugin/marketplace.json` 存在；改用手动方式 C |
| 分类结果不准 | 看 `result.json` 的 `reasoning` 与 `conflicts`；人工确认后写 `overrides.json` 加 `--overrides` 重跑 |
| 图纸全部标 `needs_review` | 可能是扫描件/无文字层（PDF）、或图签是图片；需人工/视觉模型复核 |
| 模型报告写“基础 schema 预检（未跑 EXPRESS）” | v2.3 默认快速模式约省 5~6 秒；需要严格 EXPRESS 校验时给 `model_builder.py` / `export_revit_bridge.py` 加 `--strict-ifc`，结果按 IFC SHA-256 缓存 |
| 管道规格显示 DN25 但图纸是 `De32` | v2.7 起 `gqi_components.csv` 同时保留 `原图管径标注=De32`、`管径体系=De`、`公称直径DN=25`、`外径=32`；GQI 新建构件按数值 DN25/外径32 建，平面 DXF 标注仍是 `De32`，对量看 `glodon/gqi_pipe_schedule.csv` |
| 立管只有平面标记或只有系统图 | 看 `glodon/gqi_riser_table.csv` 的 `平面标记`/`系统图立管`/`对应状态` 与 `glodon_audit` warning；v2.7 不会把单侧来源伪造成双侧对应，缺侧请补画或按表手工录入 |
| GQI 水系统图识别不到立管 | 先加 `glodon_cad/gqi_system/GQI-系统图-<专业>.dxf`，图层与平面一致（`GQI-给水/排水/消防/空调水`），竖线高度=起终标高差 mm；仍识别不到时照 `gqi_riser_table.csv` 用「布置立管/变径立管」输入起终标高与管径 |
| 真实施工图提取有漏项/位置低置信度 | 看 `extracted_model_spec.json` 的 `meta.extraction.recognition.low_confidence_sample` 与 `unmatched`；当前规则基于标注文字+轴网坐标，不读梁墙边线，需人工复核或用 AI 提取提示词补全 |

---

## 升级与卸载

```bash
# 用 skills CLI 安装的
npx skills update
npx skills remove cad-drawing-segmenter

# 手动安装的：删掉对应 skills 目录下的 cad-drawing-segmenter 文件夹即可
rm -rf ~/.claude/skills/cad-drawing-segmenter
```

Claude Code 插件市场安装的：`/plugin uninstall cad-drawing-segmenter@cad-drawing-segmenter`。