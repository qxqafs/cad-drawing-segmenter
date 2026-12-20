#!/usr/bin/env bash
# 将 cad-drawing-segmenter Skill 安装到本机各个 AI 的 skills 目录（macOS / Linux / Git Bash）
#
# 用法：
#   ./scripts/install.sh                          # 自动探测已安装的 AI，全局安装（复制）
#   ./scripts/install.sh --agent claude-code --agent cursor
#   ./scripts/install.sh --all --project          # 安装到当前项目的 .xxx/skills 目录
#   ./scripts/install.sh --agent codex --global --link   # 符号链接方式（跟随本仓库更新）
#
# 支持的 --agent：
#   claude-code, cursor, codex, gemini, copilot, windsurf, roo, trae, qwen, agents(通用)
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SKILL_SRCS=("$REPO_ROOT/skills/cad-drawing-segmenter" "$REPO_ROOT/skills/cad-building-modeler")

SCOPE="global"
PROJECT_DIR="$(pwd)"
MODE="copy"
AGENTS=()

ALL_AGENTS=(claude-code cursor codex gemini copilot windsurf roo trae qwen agents)

usage() {
  cat <<EOF
用法: $(basename "$0") [选项]
  --agent, -a <name>   指定 AI（可多次；可选: ${ALL_AGENTS[*]}）
  --all                安装到上面列出的全部 AI
  --global, -g         安装到用户全局目录（默认）
  --project            安装到项目目录（当前目录，或 --project-dir 指定）
  --project-dir <dir>  指定项目目录
  --link               用符号链接代替复制（跟随本仓库更新）
  --copy               复制（默认）
  -h, --help           显示帮助
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --agent|-a) AGENTS+=("$2"); shift 2 ;;
    --all) AGENTS=("${ALL_AGENTS[@]}"); shift ;;
    --global|-g) SCOPE="global"; shift ;;
    --project) SCOPE="project"; shift ;;
    --project-dir) PROJECT_DIR="$2"; SCOPE="project"; shift 2 ;;
    --link) MODE="link"; shift ;;
    --copy) MODE="copy"; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "未知参数: $1" >&2; usage; exit 2 ;;
  esac
done

for src in "${SKILL_SRCS[@]}"; do
  if [[ ! -f "$src/SKILL.md" ]]; then
    echo "找不到 Skill 源目录: $src" >&2
    exit 1
  fi
done

# 未指定 agent 时自动探测；什么都没探测到则默认 claude-code
if [[ ${#AGENTS[@]} -eq 0 ]]; then
  [[ -d "$HOME/.claude" ]] && AGENTS+=(claude-code)
  [[ -d "$HOME/.cursor" ]] && AGENTS+=(cursor)
  [[ -d "$HOME/.codex" ]] && AGENTS+=(codex)
  [[ -d "$HOME/.gemini" ]] && AGENTS+=(gemini)
  [[ -d "$HOME/.copilot" ]] && AGENTS+=(copilot)
  [[ -d "$HOME/.codeium/windsurf" ]] && AGENTS+=(windsurf)
  [[ ${#AGENTS[@]} -eq 0 ]] && AGENTS=(claude-code)
fi

global_base() {
  case "$1" in
    claude-code) echo "$HOME/.claude/skills" ;;
    cursor)      echo "$HOME/.cursor/skills" ;;
    codex)       echo "$HOME/.codex/skills" ;;
    gemini)      echo "$HOME/.gemini/skills" ;;
    copilot)     echo "$HOME/.copilot/skills" ;;
    windsurf)    echo "$HOME/.codeium/windsurf/skills" ;;
    roo)         echo "$HOME/.roo/skills" ;;
    trae)        echo "$HOME/.trae/skills" ;;
    qwen)        echo "$HOME/.qwen/skills" ;;
    agents)      echo "$HOME/.config/agents/skills" ;;
    *) echo "" ;;
  esac
}

project_base() {
  case "$1" in
    claude-code) echo "$PROJECT_DIR/.claude/skills" ;;
    cursor)      echo "$PROJECT_DIR/.cursor/skills" ;;
    codex)       echo "$PROJECT_DIR/.agents/skills" ;;
    gemini)      echo "$PROJECT_DIR/.gemini/skills" ;;
    copilot)     echo "$PROJECT_DIR/.github/skills" ;;
    windsurf)    echo "$PROJECT_DIR/.windsurf/skills" ;;
    roo)         echo "$PROJECT_DIR/.roo/skills" ;;
    trae)        echo "$PROJECT_DIR/.trae/skills" ;;
    qwen)        echo "$PROJECT_DIR/.qwen/skills" ;;
    agents)      echo "$PROJECT_DIR/.agents/skills" ;;
    *) echo "" ;;
  esac
}

echo "Skill 源: ${SKILL_SRCS[*]}"
for a in "${AGENTS[@]}"; do
  if [[ "$SCOPE" == "global" ]]; then
    base="$(global_base "$a")"
  else
    base="$(project_base "$a")"
  fi
  if [[ -z "$base" ]]; then
    echo "[跳过] 未知 agent: $a"
    continue
  fi
  mkdir -p "$base"
  for src in "${SKILL_SRCS[@]}"; do
    name="$(basename "$src")"
    dst="$base/$name"
    if [[ "$MODE" == "link" ]]; then
      rm -rf "$dst"
      ln -s "$src" "$dst"
      echo "[链接] $a → $dst"
    else
      rm -rf "$dst"
      cp -R "$src" "$dst"
      echo "[复制] $a → $dst"
    fi
  done
done

echo ""
echo "完成。提示："
echo "  - 重新打开 AI 会话（或执行 /reload-plugins）后生效"
echo "  - 首次使用前安装依赖: pip install -r \"$REPO_ROOT/requirements.txt\""
echo "  - 验证: python3 \"${SKILL_SRCS[0]}/scripts/make_demo_dxf.py\" --out /tmp/demo.dxf && python3 \"${SKILL_SRCS[0]}/scripts/cad_segmenter.py\" --input /tmp/demo.dxf --out /tmp/demo_out"