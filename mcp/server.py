#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
server.py — cad-drawing-segmenter 的 MCP stdio 服务（纯标准库实现，无需安装 mcp SDK）

任何支持 MCP(Model Context Protocol) 的 AI 客户端（Claude Desktop / Cursor / Cline /
Cherry Studio / 豆包工作 等）都可以通过 stdio 方式接入本服务。

提供工具：
  1. segment_cad_drawing(input_path, output_dir?, export?)  分割 + 分类 + 输出报告与逐张 DXF
  2. list_cad_sheets(input_path)                            只分类不导出，返回每张图的判定与思考链
  3. classify_drawing_text(text)                            按同一套规则给一段图签文字分类
  4. list_cad_layers(input_path)                            列出 DXF 图层及实体数量
  5. link_cad_sheets(input_path)                            跨图关联（系统图/大样图/平面图/剖面图、安装三图对应链）与剖面↔配筋一致性核对
  6. build_building_model(spec_path|segment_dir)            生成完整参数化建筑模型（Revit 友好 IFC4 / revit_handoff / 三维DXF / 广联达分层DXF / 工程量 / 报告）
  7. export_glodon_bridge(spec_path|segment_dir)            仅生成 GTJ/GQI 桥接包（分层 DXF + CSV/Excel + 导入指南）

配置示例见同目录 mcp.example.json。
依赖：pip install -r <repo>/requirements.txt（ezdxf）
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import traceback
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "skills" / "cad-drawing-segmenter" / "scripts"
MODEL_SCRIPTS = ROOT / "skills" / "cad-building-modeler" / "scripts"
sys.path.insert(0, str(SCRIPTS))

import cad_rules  # noqa: E402

SERVER_NAME = "cad-drawing-segmenter"
SERVER_VERSION = cad_rules.VERSION
PROTOCOL_VERSION = "2024-11-05"

TOOLS: List[Dict[str, Any]] = [
    {
        "name": "segment_cad_drawing",
        "description": "将一个建筑 CAD 图纸文件（DXF/DWG/PDF）按图框/布局/空白间隙分割成单张图纸，"
                       "识别每张图的专业（建筑/结构/给排水/电气/暖通…）、楼层（一层/标准层/屋面层/地下1层…）、"
                       "图种（平面图/梁配筋图/板配筋图/柱平法施工图/系统图/大样图/剖面图…）和构件；"
                       "并自动识别系统图↔平面图、大样图↔平面图、剖切索引↔剖面图的关联，"
                       "按共同梁编号核对剖面图与配筋图的截面/箍筋/纵筋是否一致。输出逐张 DXF、"
                       "result.json（含思考链）、relations.json、catalog.csv、report.md。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "input_path": {"type": "string", "description": "图纸文件的绝对路径（.dxf/.dwg/.pdf）或目录"},
                "output_dir": {"type": "string", "description": "输出目录；省略时默认 <图纸所在目录>/cad_output"},
                "export": {"type": "boolean", "description": "是否导出逐张 DXF，默认 true"},
                "overrides": {"type": "string", "description": "可选：人工复核覆写 JSON 文件路径"},
            },
            "required": ["input_path"],
        },
    },
    {
        "name": "list_cad_sheets",
        "description": "只做识别不导出：返回 CAD 图纸中每张图的图框范围、专业、楼层、图种、构件、置信度与判定思考链。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "input_path": {"type": "string", "description": "图纸文件绝对路径（.dxf/.dwg/.pdf）"},
            },
            "required": ["input_path"],
        },
    },
    {
        "name": "classify_drawing_text",
        "description": "按同一套规则对一段图签/图名文字（如 PDF 页面文字）分类，返回专业、楼层、图种、构件、置信度与思考链。",
        "inputSchema": {
            "type": "object",
            "properties": {"text": {"type": "string", "description": "图签或图名文字"}},
            "required": ["text"],
        },
    },
    {
        "name": "list_cad_layers",
        "description": "列出 DXF 文件的图层名称、颜色以及各图层实体数量，便于判断图层命名习惯。",
        "inputSchema": {
            "type": "object",
            "properties": {"input_path": {"type": "string", "description": "DXF 文件绝对路径"}},
            "required": ["input_path"],
        },
    },
    {
        "name": "link_cad_sheets",
        "description": "跨图关联与一致性核对：识别系统图↔平面图（共同立管/回路编号）、大样图↔平面图（图号引用/大样索引/关键词、安装大样图↔平面图）、系统图↔安装大样图与安装专业三图对应链（install.chains）、"
                       "剖切索引↔剖面图（1-1、2-2…），并按共同梁编号核对土建剖面图与配筋图的截面尺寸、箍筋、上部/下部纵筋是否对应，"
                       "返回 links（关联）、missing（缺口提示）、consistency（逐项核对结果）与 summary。",
        "inputSchema": {
            "type": "object",
            "properties": {"input_path": {"type": "string", "description": "图纸文件绝对路径（.dxf/.dwg/.pdf）"}},
            "required": ["input_path"],
        },
    },
    {
        "name": "build_building_model",
        "description": "从结构化模型 spec（model.json）或 cad_segmenter 输出目录生成完整参数化建筑模型：区分框架柱/构造柱/暗柱、框架梁/屋面框架梁/连梁/基础梁、现浇板/楼梯、剪力墙/砌体墙、独立基础/承台/桩、门窗、给排水/消防/暖通/电气管道风管桥架配管设备；"
                       "计算混凝土/模板/钢筋/砌体/安装工程量（逐条公式），输出 Revit 友好 IFC4 模型（中文类型名/材料/门窗洞口/机电系统）、revit_handoff/ 桥接包（revit_import.ifc、逐构件映射表、Revit→GTJ/GQI 逐步指南、IFC 预检）、广联达 GTJ/GQI 分层 DXF、三维示意 DXF、preview.png/preview_gtj.png/preview_gqi.png（GTJ/GQI 风格三维预览）、report.md（含 CAD 读取画像）与 glodon/ 桥接包（CSV+Excel+导入指南+layer_mapping.csv）。读取 TEXT/MTEXT 与 INSERT 块属性文字。"
                       "注意：不直接写 .GTJ/.GQI/.gfc2 闭源二进制；广联达导入走分层 DXF，或 IFC→Revit→广联达BIM算量/Revit to GFC for GQI 导出 GFC→GTJ/GQI。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "spec_path": {"type": "string", "description": "模型参数 JSON（model.json/model_spec.json）绝对路径；与 segment_dir 二选一"},
                "segment_dir": {"type": "string", "description": "cad_segmenter 输出目录（含 result.json 与 segments/）；二选一"},
                "output_dir": {"type": "string", "description": "输出目录；默认 <输入目录>/building_model_out"},
                "preview": {"type": "boolean", "description": "是否生成 preview.png / preview_gtj.png / preview_gqi.png，默认 true"},
                "ifc": {"type": "boolean", "description": "是否生成 building_model.ifc，默认 true"},
                "dxf": {"type": "boolean", "description": "是否生成 glodon_cad_import.dxf 与 model_3d.dxf，默认 true"},
            },
        },
    },
    {
        "name": "export_glodon_bridge",
        "description": "生成广联达 GTJ/GQI 导入桥接包：glodon_cad_import.dxf（按 GTJ-*/GQI-* 图层分层的每层平面）、glodon/gtj_components.csv、gqi_components.csv、rebar_schedule.csv、glodon_workbook.xlsx、glodon_import_guide.md 与 glodon_bridge.json。"
                       "输入为模型 spec 或分割输出目录；返回 manifest 与关键文件路径。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "spec_path": {"type": "string", "description": "模型参数 JSON 绝对路径；与 segment_dir 二选一"},
                "segment_dir": {"type": "string", "description": "cad_segmenter 输出目录；二选一"},
                "output_dir": {"type": "string", "description": "输出目录；默认 <输入目录>/glodon_bridge_out"},
            },
        },
    },
]


def _run_builder(args: List[str], timeout: int = 600) -> Dict[str, Any]:
    cmd = [sys.executable, str(MODEL_SCRIPTS / "model_builder.py")] + args
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    return {"returncode": r.returncode, "stdout": r.stdout.strip(), "stderr": r.stderr.strip()}


def _builder_common(a: Dict[str, Any], default_subdir: str, glodon_only: bool = False) -> Dict[str, Any]:
    spec_path = a.get("spec_path")
    seg_dir = a.get("segment_dir")
    if not spec_path and not seg_dir:
        raise ValueError("需要 spec_path 或 segment_dir")
    if spec_path and not Path(str(spec_path)).expanduser().exists():
        raise FileNotFoundError(f"spec 不存在: {spec_path}")
    if seg_dir and not Path(str(seg_dir)).expanduser().exists():
        raise FileNotFoundError(f"segment_dir 不存在: {seg_dir}")
    if a.get("output_dir"):
        out = Path(str(a["output_dir"])).expanduser()
    elif spec_path:
        out = Path(str(spec_path)).expanduser().parent / default_subdir
    else:
        out = Path(str(seg_dir)).expanduser() / default_subdir
    out.mkdir(parents=True, exist_ok=True)
    args = ["--out", str(out), "--quiet"]
    if spec_path:
        args += ["--spec", str(Path(str(spec_path)).expanduser())]
    else:
        args += ["--segment-dir", str(Path(str(seg_dir)).expanduser())]
    if glodon_only:
        args += ["--no-ifc", "--no-preview"]
    else:
        if not a.get("preview", True):
            args.append("--no-preview")
        if not a.get("ifc", True):
            args.append("--no-ifc")
        if not a.get("dxf", True):
            args.append("--no-dxf")
    r = _run_builder(args)
    if r["returncode"] != 0:
        raise RuntimeError(f"模型生成失败: {r['stderr'][-1000:] or r['stdout'][-1000:]}")
    manifest = json.loads((out / "glodon" / "glodon_bridge.json").read_text(encoding="utf-8"))
    q = json.loads((out / "quantities.json").read_text(encoding="utf-8"))
    return {
        "output_dir": str(out),
        "totals": q["summary"]["totals"],
        "by_discipline": {k: {"count": v.get("count_elements"), "concrete_m3": v.get("concrete_m3"), "rebar_kg": v.get("rebar_kg"), "length_m": v.get("length_m")} for k, v in q["summary"]["by_discipline"].items()},
        "glodon_counts": manifest["counts"],
        "files": manifest["files"],
        "report": str(out / "report.md"),
        "ifc": str(out / "building_model.ifc") if Path(out / "building_model.ifc").exists() else None,
        "preview": str(out / "preview.png") if Path(out / "preview.png").exists() else None,
        "preview_gtj": str(out / "preview_gtj.png") if Path(out / "preview_gtj.png").exists() else None,
        "preview_gqi": str(out / "preview_gqi.png") if Path(out / "preview_gqi.png").exists() else None,
        "revit_handoff": manifest.get("revit_handoff", {}).get("files") if manifest.get("revit_handoff") else None,
        "revit_ready": manifest.get("revit_handoff", {}).get("ready_for_revit") if manifest.get("revit_handoff") else None,
        "native_binary_written": False,
    }


def tool_build_building_model(a: Dict[str, Any]) -> Dict[str, Any]:
    return _builder_common(a, "building_model_out", glodon_only=False)


def tool_export_glodon_bridge(a: Dict[str, Any]) -> Dict[str, Any]:
    return _builder_common(a, "glodon_bridge_out", glodon_only=True)


def _run_segmenter(args: List[str], timeout: int = 600) -> Dict[str, Any]:
    cmd = [sys.executable, str(SCRIPTS / "cad_segmenter.py")] + args
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    return {"returncode": r.returncode, "stdout": r.stdout.strip(), "stderr": r.stderr.strip()}


def tool_segment_cad_drawing(a: Dict[str, Any]) -> Dict[str, Any]:
    inp = Path(str(a.get("input_path", ""))).expanduser()
    if not inp.exists():
        raise FileNotFoundError(f"输入不存在: {inp}")
    out = Path(str(a.get("output_dir") or (inp.parent / "cad_output"))).expanduser()
    out.mkdir(parents=True, exist_ok=True)
    args = ["--input", str(inp), "--out", str(out), "--quiet"]
    if not a.get("export", True):
        args.append("--no-export")
    if a.get("overrides"):
        args += ["--overrides", str(a["overrides"])]
    r = _run_segmenter(args)
    if r["returncode"] != 0:
        raise RuntimeError(f"分割失败: {r['stderr'][-800:] or r['stdout'][-800:]}")
    result_path = out / "result.json"
    result = json.loads(result_path.read_text(encoding="utf-8")) if result_path.exists() else {}
    sheets = []
    for s in result.get("sheets", []):
        c = s["classification"]
        sheets.append({
            "sheet_id": s["sheet_id"], "title": c["title"], "discipline": c["discipline"],
            "floor": c["floor"], "drawing_type": c["drawing_type"], "element": c["element"],
            "confidence": c["confidence"], "needs_review": c["needs_review"],
            "conflicts": c["conflicts"], "export_file": s.get("export_file", ""),
        })
    rel_path = out / "relations.json"
    rel_summary = None
    if rel_path.exists():
        try:
            rel_summary = json.loads(rel_path.read_text(encoding="utf-8")).get("summary")
        except Exception:
            rel_summary = None
    out_files = {
        "result_json": str(out / "result.json"),
        "relations_json": str(rel_path) if rel_path.exists() else None,
        "catalog_csv": str(out / "catalog.csv"),
        "report_md": str(out / "report.md"),
        "segments_dir": str(out / "segments") if a.get("export", True) else None,
    }
    return {"output_dir": str(out), "files": out_files, "sheet_count": len(sheets),
            "sheets": sheets, "relations": rel_summary}


def tool_list_cad_sheets(a: Dict[str, Any]) -> Dict[str, Any]:
    inp = Path(str(a.get("input_path", ""))).expanduser()
    if not inp.exists():
        raise FileNotFoundError(f"输入不存在: {inp}")
    out = inp.parent / ".cad_segmenter_tmp"
    out.mkdir(parents=True, exist_ok=True)
    r = _run_segmenter(["--input", str(inp), "--out", str(out), "--quiet", "--no-export"])
    if r["returncode"] != 0:
        raise RuntimeError(f"识别失败: {r['stderr'][-800:] or r['stdout'][-800:]}")
    result = json.loads((out / "result.json").read_text(encoding="utf-8"))
    return {
        "meta": result.get("meta", {}),
        "sheets": [
            {
                "sheet_id": s["sheet_id"], "bbox": s["bbox"], "method": s["method"],
                "title": s["classification"]["title"],
                "discipline": s["classification"]["discipline"],
                "floor": s["classification"]["floor"],
                "drawing_type": s["classification"]["drawing_type"],
                "element": s["classification"]["element"],
                "drawing_no": s["classification"]["drawing_no"],
                "confidence": s["classification"]["confidence"],
                "needs_review": s["classification"]["needs_review"],
                "conflicts": s["classification"]["conflicts"],
                "reasoning": s["classification"]["reasoning"],
            }
            for s in result.get("sheets", [])
        ],
    }


def tool_classify_drawing_text(a: Dict[str, Any]) -> Dict[str, Any]:
    text = str(a.get("text", ""))
    r = cad_rules.classify_text(text)
    keys = ["discipline", "floor", "floor_key", "drawing_type", "drawing_type_code", "element",
            "title", "drawing_no", "scale", "confidence", "needs_review", "conflicts", "reasoning"]
    return {k: r.get(k) for k in keys}


def tool_link_cad_sheets(a: Dict[str, Any]) -> Dict[str, Any]:
    inp = Path(str(a.get("input_path", ""))).expanduser()
    if not inp.exists():
        raise FileNotFoundError(f"输入不存在: {inp}")
    out = inp.parent / ".cad_segmenter_tmp"
    out.mkdir(parents=True, exist_ok=True)
    r = _run_segmenter(["--input", str(inp), "--out", str(out), "--quiet", "--no-export"])
    if r["returncode"] != 0:
        raise RuntimeError(f"关联分析失败: {r['stderr'][-800:] or r['stdout'][-800:]}")
    rel = json.loads((out / "relations.json").read_text(encoding="utf-8"))
    return {
        "meta": rel.get("meta", {}),
        "summary": rel.get("summary", {}),
        "links": rel.get("links", []),
        "missing": rel.get("missing", []),
        "consistency": rel.get("consistency", []),
    }


def tool_list_cad_layers(a: Dict[str, Any]) -> Dict[str, Any]:
    import ezdxf
    p = Path(str(a.get("input_path", ""))).expanduser()
    if not p.exists():
        raise FileNotFoundError(f"输入不存在: {p}")
    doc = ezdxf.readfile(str(p))
    counts: Dict[str, int] = {}
    for e in doc.modelspace():
        try:
            name = e.dxf.get("layer", "0") or "0"
            counts[name] = counts.get(name, 0) + 1
        except Exception:
            continue
    layers = []
    for layer in doc.layers:
        n = layer.dxf.name
        layers.append({"name": n, "color": int(layer.dxf.get("color", 7) or 7),
                       "entity_count": counts.get(n, 0)})
    layers.sort(key=lambda x: x["entity_count"], reverse=True)
    return {"file": str(p), "layer_count": len(layers), "layers": layers[:200]}


_TOOL_IMPL = {
    "segment_cad_drawing": tool_segment_cad_drawing,
    "list_cad_sheets": tool_list_cad_sheets,
    "classify_drawing_text": tool_classify_drawing_text,
    "list_cad_layers": tool_list_cad_layers,
    "link_cad_sheets": tool_link_cad_sheets,
    "build_building_model": tool_build_building_model,
    "export_glodon_bridge": tool_export_glodon_bridge,
}


def handle_request(req: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    rid = req.get("id")
    method = req.get("method", "")
    params = req.get("params") or {}

    def ok(result: Any) -> Dict[str, Any]:
        return {"jsonrpc": "2.0", "id": rid, "result": result}

    def err(code: int, message: str) -> Dict[str, Any]:
        return {"jsonrpc": "2.0", "id": rid, "error": {"code": code, "message": message}}

    if method == "initialize":
        return ok({
            "protocolVersion": params.get("protocolVersion") or PROTOCOL_VERSION,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
        })
    if method in ("notifications/initialized", "initialized"):
        return None
    if method == "ping":
        return ok({})
    if method == "tools/list":
        return ok({"tools": TOOLS})
    if method == "tools/call":
        name = params.get("name")
        args = params.get("arguments") or {}
        if name not in _TOOL_IMPL:
            return ok({"content": [{"type": "text", "text": f"未知工具: {name}"}], "isError": True})
        try:
            res = _TOOL_IMPL[name](args)
            return ok({"content": [{"type": "text", "text": json.dumps(res, ensure_ascii=False)}], "isError": False})
        except Exception as ex:
            return ok({"content": [{"type": "text", "text": f"错误: {ex}"}], "isError": True})
    if method == "resources/list":
        return ok({"resources": []})
    if method == "prompts/list":
        return ok({"prompts": []})
    if rid is None:
        return None
    return err(-32601, f"Method not found: {method}")


def main() -> int:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except Exception:
            continue
        try:
            resp = handle_request(req)
        except Exception:
            resp = {"jsonrpc": "2.0", "id": req.get("id"),
                    "error": {"code": -32603, "message": traceback.format_exc(limit=3)}}
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())