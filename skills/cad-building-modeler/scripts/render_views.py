#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
render_views.py — 生成接近广联达 GTJ / GQI 成品模型观感的三维预览图（v2.8.0）

参考 B 站/抖音公开的 GTJ、GQI 建模成品画面：
  - GTJ 土建：深色绘图区、按构件类型分色（柱紫、梁黄、板粉、墙橙、门窗蓝、基础绿、桩蓝），轴网叠加、多层完整三维；
  - GQI 安装：深色绘图区、管线按专业/系统分色（给水青、排水绿、消防红、暖通橙、电气黄/紫），
    风管/桥架为实体截面，设备/阀门为盒体，建筑轮廓作为淡色参照；
  - 该脚本只做“参数模型 → 看图”，不参与工程量计算；图中数字仅作视图标注，不是工程量。

输出（make_preview=True 时由 model_builder.py 调用）：
  preview.png       左：GTJ 风格土建视图；右：GQI 风格安装视图（浅色报告版，2 联图）
  preview_gtj.png   深色 GTJ 风格土建成品视图（全楼 + 轴网 + 图例）
  preview_gqi.png   深色 GQI 风格安装成品视图（管线/风管/设备/阀门 + 建筑淡参照）
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Tuple

from model_schema import CATEGORY_MAP, KIND_CN

# 与 GTJ 常见成品配色接近（不是广联达官方色值，仅视觉区分）
GTJ_COLORS = {
    "column": "#a55eea", "beam": "#ffd32a", "slab": "#ff6b9d", "wall": "#d08a4a",
    "footing": "#2ecc71", "pile_cap": "#27ae60", "pile": "#4d7cff", "stair": "#ff9f1a",
    "door": "#c08457", "window": "#2f9bff",
}
# GQI 常见专业分色（按系统）
GQI_SYSTEM_COLORS = {
    "给水": "#22d3ee", "热水": "#06b6d4", "中水": "#14b8a6", "排水": "#34d399", "消防": "#ef4444",
    "空调水": "#38bdf8", "采暖": "#f97316",
    "空调风": "#f59e0b", "防排烟": "#fb923c", "通风": "#84cc16",
    "强电": "#facc15", "弱电": "#a78bfa", "火灾报警": "#fb7185", "其他": "#94a3b8",
}
CN_LEGEND_GTJ = {
    "column": "柱", "beam": "梁", "slab": "板", "wall": "墙", "footing": "基础",
    "pile_cap": "承台", "pile": "桩", "stair": "楼梯", "door": "门", "window": "窗",
}
CN_LEGEND_GQI = {
    "给水": "给水", "热水": "热水", "中水": "中水", "排水": "排水", "消防": "消防", "空调水": "空调水", "采暖": "采暖",
    "空调风": "空调风", "防排烟": "防排烟", "通风": "通风",
    "强电": "强电", "弱电": "弱电", "火灾报警": "火灾报警", "其他": "其他",
}


def _cjk_font() -> Optional[str]:
    try:
        import matplotlib.font_manager as fm
        names = {f.name for f in fm.fontManager.ttflist}
        for n in ("Noto Sans CJK SC", "Microsoft YaHei", "SimHei", "WenQuanYi Zen Hei", "PingFang SC"):
            if n in names:
                return n
    except Exception:
        pass
    return None


def _box(x0: float, y0: float, z0: float, x1: float, y1: float, z1: float) -> List[List[Tuple[float, float, float]]]:
    """轴对齐长方体 6 个面。"""
    p = [(x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0),
         (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)]
    return [[p[0], p[1], p[2], p[3]], [p[4], p[5], p[6], p[7]],
            [p[0], p[1], p[5], p[4]], [p[1], p[2], p[6], p[5]],
            [p[2], p[3], p[7], p[6]], [p[3], p[0], p[4], p[7]]]


def _box_from_segment(p1: Tuple[float, float, float], p2: Tuple[float, float, float],
                      width: float, vertical_span: Tuple[float, float]) -> List[List[Tuple[float, float, float]]]:
    """沿平面线段生成长方体：宽度方向为水平垂直方向，竖向由 vertical_span=(z0,z1) 给出。"""
    dx, dy = p2[0] - p1[0], p2[1] - p1[1]
    L = math.hypot(dx, dy)
    if L < 1e-9:
        nx, ny = 1.0, 0.0
    else:
        nx, ny = -dy / L * width / 2.0, dx / L * width / 2.0
    z0, z1 = vertical_span
    a = (p1[0] - nx, p1[1] - ny); b = (p1[0] + nx, p1[1] + ny)
    c = (p2[0] + nx, p2[1] + ny); d = (p2[0] - nx, p2[1] - ny)
    pts = [(a[0], a[1], z0), (b[0], b[1], z0), (c[0], c[1], z0), (d[0], d[1], z0),
           (a[0], a[1], z1), (b[0], b[1], z1), (c[0], c[1], z1), (d[0], d[1], z1)]
    return [[pts[0], pts[1], pts[2], pts[3]], [pts[4], pts[5], pts[6], pts[7]],
            [pts[0], pts[1], pts[5], pts[4]], [pts[1], pts[2], pts[6], pts[5]],
            [pts[2], pts[3], pts[7], pts[6]], [pts[3], pts[0], pts[4], pts[7]]]


def _rot_box(cx: float, cy: float, z0: float, z1: float, width: float, depth: float, angle_deg: float) -> List[List[Tuple[float, float, float]]]:
    """绕 Z 轴旋转的盒体（x,y 为中心，width 沿局部 X，depth 沿局部 Y）。"""
    r = math.radians(angle_deg or 0.0)
    ca, sa = math.cos(r), math.sin(r)
    hw, hd = width / 2.0, depth / 2.0
    corners = []
    for sx, sy in ((-hw, -hd), (hw, -hd), (hw, hd), (-hw, hd)):
        corners.append((cx + sx * ca - sy * sa, cy + sx * sa + sy * ca))
    pts = [(x, y, z0) for x, y in corners] + [(x, y, z1) for x, y in corners]
    return [[pts[0], pts[1], pts[2], pts[3]], [pts[4], pts[5], pts[6], pts[7]],
            [pts[0], pts[1], pts[5], pts[4]], [pts[1], pts[2], pts[6], pts[5]],
            [pts[2], pts[3], pts[7], pts[6]], [pts[3], pts[0], pts[4], pts[7]]]


def _cyl_polys(p1: Tuple[float, float, float], p2: Tuple[float, float, float], radius: float, n: int = 8) -> List[List[Tuple[float, float, float]]]:
    """沿三维线段的近似圆柱侧面（用于大口径管道/桩的实体观感）。"""
    vx, vy, vz = p2[0] - p1[0], p2[1] - p1[1], p2[2] - p1[2]
    L = math.sqrt(vx * vx + vy * vy + vz * vz) or 1e-9
    ux, uy, uz = vx / L, vy / L, vz / L
    ax, ay, az = (0.0, 0.0, 1.0) if abs(uz) < 0.9 else (1.0, 0.0, 0.0)
    bx, by, bz = uy * az - uz * ay, uz * ax - ux * az, ux * ay - uy * ax
    bl = math.sqrt(bx * bx + by * by + bz * bz) or 1e-9
    bx, by, bz = bx / bl, by / bl, bz / bl
    cx, cy, cz = uy * bz - uz * by, uz * bx - ux * bz, ux * by - uy * bx
    ring1, ring2 = [], []
    for i in range(n):
        t = 2 * math.pi * i / n
        ox = (bx * math.cos(t) + cx * math.sin(t)) * radius
        oy = (by * math.cos(t) + cy * math.sin(t)) * radius
        oz = (bz * math.cos(t) + cz * math.sin(t)) * radius
        ring1.append((p1[0] + ox, p1[1] + oy, p1[2] + oz))
        ring2.append((p2[0] + ox, p2[1] + oy, p2[2] + oz))
    return [[ring1[i], ring1[(i + 1) % n], ring2[(i + 1) % n], ring2[i]] for i in range(n)]


def _prepare_geometry(model: Dict[str, Any]):
    """把各类构件转为面片/线段列表。polys 项: (faces, color, alpha, edge, linewidth)"""
    polys = []
    lines = []
    for e in model.get("elements", []):
        g, k = e["geometry"], e["kind"]
        cat = e.get("category", "")
        try:
            if k in {"column", "footing", "pile_cap", "pile", "equipment", "valve"}:
                x, y, z = g.get("x", 0.0), g.get("y", 0.0), g.get("z", 0.0)
                if k == "pile":
                    dia = float(g.get("diameter", g.get("width", 0.5)) or 0.5)
                    h = g.get("height", 3.0)
                    faces = _cyl_polys((x, y, z), (x, y, z + h), dia / 2.0, n=8)
                    polys.append((faces, GTJ_COLORS["pile"], 0.95, "#0b111b", 0.15))
                    continue
                w = g.get("width", 0.5)
                d = g.get("depth", g.get("width", 0.5))
                h = g.get("height", 3.6)
                faces = _box(x - w / 2, y - d / 2, z, x + w / 2, y + d / 2, z + h)
                if k in {"equipment", "valve"}:
                    col = "#f1f5f9" if k == "equipment" else "#f472b6"
                    polys.append((faces, col, 0.95, "#0b111b", 0.4))
                else:
                    alpha = 0.88 if k in {"footing", "pile_cap"} else 0.96
                    polys.append((faces, GTJ_COLORS.get(k, "#94a3b8"), alpha, "#0b111b", 0.25))
            elif k == "slab":
                x, y, z = g.get("x", 0.0), g.get("y", 0.0), g.get("z", 0.0)
                w, d, t = g.get("width", 1.0), g.get("depth", 1.0), g.get("thickness", 0.12)
                faces = _box(x, y, z - t, x + w, y + d, z)  # 板顶 z，向下占 thickness
                polys.append((faces, GTJ_COLORS["slab"], 0.30, "#ffffff", 0.15))
            elif k == "stair":
                x, y, z = g.get("x", 0.0), g.get("y", 0.0), g.get("z", 0.0)
                w, d, t = g.get("width", 1.0), g.get("depth", 1.0), g.get("thickness", 0.15)
                faces = _box(x, y, z, x + w, y + d, z + t)  # 楼梯 z 为底面
                polys.append((faces, GTJ_COLORS["stair"], 0.88, "#7c2d12", 0.2))
            elif k == "beam":
                p1 = (g["x1"], g["y1"], g.get("z1", 0.0)); p2 = (g["x2"], g["y2"], g.get("z2", g.get("z1", 0.0)))
                w, h = g.get("width", 0.3), g.get("height", 0.6)
                ztop = max(p1[2], p2[2])
                faces = _box_from_segment(p1, p2, w, (ztop - h, ztop))
                polys.append((faces, GTJ_COLORS["beam"], 0.95, "#0b111b", 0.2))
            elif k == "wall":
                p1 = (g["x1"], g["y1"], 0.0); p2 = (g["x2"], g["y2"], 0.0)
                bz = float(g.get("bottom_z", g.get("z1", 0.0)) or 0.0)
                h = g.get("height", 3.6)
                th = g.get("thickness", 0.2)
                faces = _box_from_segment(p1, p2, th, (bz, bz + h))
                col = "#c98a4b" if cat == "砌体墙" else GTJ_COLORS["wall"]
                polys.append((faces, col, 0.78, "#3b2a1a", 0.18))
            elif k in {"door", "window"}:
                x, y, z = g.get("x", 0.0), g.get("y", 0.0), g.get("z", 0.0)
                w, h = g.get("width", 1.0), g.get("height", 2.1)
                ang = g.get("angle_deg", 0.0)
                faces = _rot_box(x, y, z, z + h, w, 0.10, ang)
                polys.append((faces, GTJ_COLORS.get(k, "#94a3b8"), 0.82, "#0b111b", 0.2))
            elif k in {"pipe", "conduit"}:
                p1 = (g["x1"], g["y1"], g.get("z1", 0.0)); p2 = (g["x2"], g["y2"], g.get("z2", g.get("z1", 0.0)))
                dia = float(g.get("diameter_mm", 100.0) or 100.0)
                lines.append(("pipe", p1, p2, dia))
            elif k in {"duct", "cable_tray"}:
                p1 = (g["x1"], g["y1"], g.get("z1", 0.0)); p2 = (g["x2"], g["y2"], g.get("z2", g.get("z1", 0.0)))
                w = float(g.get("width_mm", 800 if k == "duct" else 300) or 300) / 1000.0
                h = float(g.get("height_mm", 400 if k == "duct" else 100) or 100) / 1000.0
                zc = (p1[2] + p2[2]) / 2.0
                faces = _box_from_segment((p1[0], p1[1], zc), (p2[0], p2[1], zc), w, (zc - h / 2, zc + h / 2))
                lines.append(("duct", p1, p2, w, h, zc, faces))
        except Exception:
            continue
    return polys, lines


def _bounds(model: Dict[str, Any]) -> Tuple[float, float, float, float, float, float]:
    xs: List[float] = [0.0]; ys: List[float] = [0.0]; zs: List[float] = [0.0]
    for e in model.get("elements", []):
        g = e["geometry"]
        if "x" in g and "width" in g and "x1" not in g:
            x, y, z = g.get("x", 0.0), g.get("y", 0.0), g.get("z", 0.0)
            if e["kind"] in {"column", "footing", "pile_cap", "pile", "equipment", "valve"}:
                w = g.get("width", g.get("diameter", 0.5)); d = g.get("depth", g.get("diameter", w))
                xs += [x - w / 2, x + w / 2]; ys += [y - d / 2, y + d / 2]
                h = g.get("height", 3.6); zs += [z, z + h]
            elif e["kind"] in {"slab", "stair"}:
                xs += [x, x + g.get("width", 1.0)]; ys += [y, y + g.get("depth", 1.0)]
                t = g.get("thickness", 0.12); zs += [z - t, z] if e["kind"] == "slab" else [z, z + t]
            else:
                w, h = g.get("width", 1.0), g.get("height", 2.1)
                xs += [x - w / 2, x + w / 2]; ys += [y - w / 2, y + w / 2]
                zs += [z, z + h]
        elif "x1" in g:
            xs += [g["x1"], g["x2"]]; ys += [g["y1"], g["y2"]]
            zs += [g.get("z1", 0.0), g.get("z2", g.get("z1", 0.0))]
            if e["kind"] == "beam":
                h = g.get("height", 0.6); zs += [g.get("z1", 0.0) - h]
    for s in model.get("storeys", []):
        zs += [s.get("elevation", 0.0), s.get("elevation", 0.0) + s.get("height", 3.6)]
    return min(xs), max(xs), min(ys), max(ys), min(zs), max(zs)


def _setup_ax(ax, model, xlim, ylim, zlim, *, bg: str, dark: bool, title: Optional[str], font: Optional[str]):
    ax.set_facecolor(bg)
    ax.set_proj_type("ortho")
    ax.view_init(elev=24, azim=-54)
    dx, dy, dz = max(xlim[1] - xlim[0], 1.0), max(ylim[1] - ylim[0], 1.0), max(zlim[1] - zlim[0], 1.0)
    ax.set_box_aspect((dx, dy, max(dz, 0.18 * max(dx, dy))))
    pad = max(dx, dy) * 0.025
    ax.set_xlim(xlim[0] - pad, xlim[1] + pad); ax.set_ylim(ylim[0] - pad, ylim[1] + pad); ax.set_zlim(zlim[0] - pad * 0.3, zlim[1] + pad * 0.6)
    ax.set_xticks([]); ax.set_yticks([]); ax.set_zticks([])
    for axis in (ax.xaxis, ax.yaxis, ax.zaxis):
        axis.pane.fill = False
        axis.pane.set_edgecolor((0, 0, 0, 0))
        axis.line.set_color((0, 0, 0, 0))
        axis.line.set_linewidth(0)
    ax.grid(False)
    ax.set_axis_off()


def _draw_grid(ax, model, zbase: float, dark: bool, max_lines: int = 18):
    """在底层画轴网（若有 grids）；lines 为淡色。"""
    grids = model.get("grids") or {}
    xs, ys = [], []
    if grids and isinstance(grids, dict):
        if "x" in grids and isinstance(grids["x"], dict):
            xs = sorted({float(v) for v in grids["x"].values()})
        if "y" in grids and isinstance(grids["y"], dict):
            ys = sorted({float(v) for v in grids["y"].values()})
        if not xs and not ys:
            for v in grids.values():
                if isinstance(v, (list, tuple)) and len(v) >= 2:
                    xs.append(float(v[0])); ys.append(float(v[1]))
    if not xs and not ys:
        return
    xmin, xmax, ymin, ymax, _, _ = _bounds(model)
    col = (1, 1, 1, 0.20) if dark else (0.2, 0.25, 0.35, 0.30)
    if xs and ys:
        for x in xs[:max_lines]:
            ax.plot([x, x], [min(ys) - 1.0, max(ys) + 1.0], [zbase, zbase], color=col, lw=0.8)
        for y in ys[:max_lines]:
            ax.plot([min(xs) - 1.0, max(xs) + 1.0], [y, y], [zbase, zbase], color=col, lw=0.8)


def _legend(fig, entries: List[Tuple[str, str]], dark: bool, font: Optional[str], ncol: int, y: float = 0.035):
    from matplotlib.patches import Patch
    handles = [Patch(facecolor=c, edgecolor="#ffffff" if dark else "#334155", label=lbl) for lbl, c in entries]
    if not handles:
        return
    leg = fig.legend(handles=handles, loc="lower center", bbox_to_anchor=(0.5, y), ncol=min(ncol, len(handles)),
                     frameon=False, fontsize=8.5, handlelength=1.1, columnspacing=1.1)
    for t in leg.get_texts():
        t.set_color("#e6edf7" if dark else "#1f2937")
        if font:
            t.set_fontfamily(font)


def _render_gtj(ax, model, *, dark: bool, font: Optional[str], title: Optional[str]):
    polys, _ = _prepare_geometry(model)
    from mpl_toolkits.mplot3d.art3d import Poly3DCollection
    # 只画土建/建筑
    civil_cats = {k for k, v in CATEGORY_MAP.items() if v["discipline"] in {"structure", "architecture"}}
    civil_ids = {e["id"] for e in model["elements"] if e["category"] in civil_cats}
    polys_civil, _ = _prepare_geometry({**model, "elements": [e for e in model["elements"] if e["id"] in civil_ids]})
    for faces, color, alpha, edge, lw in polys_civil:
        ax.add_collection3d(Poly3DCollection(faces, facecolors=color, edgecolors=edge, linewidths=lw, alpha=alpha))
    xmin, xmax, ymin, ymax, zmin, zmax = _bounds({"elements": [e for e in model["elements"] if e["id"] in civil_ids], "storeys": model["storeys"], "grids": model["grids"]})
    _draw_grid(ax, model, zmin - 0.15, dark)
    _setup_ax(ax, model, (xmin, xmax), (ymin, ymax), (zmin - 0.2, zmax + 0.5), bg="#0b111b" if dark else "#f7f9fc", dark=dark, title=title, font=font)
    cats = {CATEGORY_MAP[e["category"]]["kind"] for e in model["elements"] if e["id"] in civil_ids}
    entries = []
    for k in ("column", "beam", "slab", "wall", "door", "window", "stair", "footing", "pile_cap", "pile"):
        if k in cats:
            entries.append((CN_LEGEND_GTJ.get(k, k) if font else k.title(), GTJ_COLORS.get(k, "#999999")))
    return entries


def _render_gqi(ax, model, *, dark: bool, font: Optional[str], title: Optional[str]):
    from mpl_toolkits.mplot3d.art3d import Poly3DCollection
    mep = [e for e in model["elements"] if e.get("discipline") == "mep"]
    # 建筑淡参照（仅板/墙）
    ghost = [e for e in model["elements"] if e["kind"] in {"slab", "wall"}]
    ghost_polys, _ = _prepare_geometry({**model, "elements": ghost})
    for faces, color, alpha, edge, lw in ghost_polys:
        ax.add_collection3d(Poly3DCollection(faces, facecolors="#94a3b8", edgecolors="#94a3b8", linewidths=0.1, alpha=0.055 if dark else 0.07))
    systems_present = set()
    for e in mep:
        g, k = e["geometry"], e["kind"]
        sysname = e.get("system") or ("设备" if k == "equipment" else "给水")
        color = GQI_SYSTEM_COLORS.get(sysname, "#e5e7eb" if k == "equipment" else "#94a3b8")
        try:
            if k in {"pipe", "conduit"}:
                dia = float(g.get("diameter_mm", 100.0) or 100.0)
                lw = max(2.0, min(10.0, 1.5 + dia / 22.0)) if k == "pipe" else max(1.0, min(2.6, 0.8 + dia / 25.0))
                p1 = (g["x1"], g["y1"], g.get("z1", 0.0)); p2 = (g["x2"], g["y2"], g.get("z2", g.get("z1", 0.0)))
                if k == "pipe" and dia >= 80 and math.dist(p1, p2) > 0.2:
                    surfaces = _cyl_polys(p1, p2, min(dia / 2000.0, 0.25), n=8)
                    ax.add_collection3d(Poly3DCollection(surfaces, facecolors=color, edgecolors=color, linewidths=0.05, alpha=0.95))
                    # 端部节点球感：用小方盒近似
                else:
                    ax.plot([p1[0], p2[0]], [p1[1], p2[1]], [p1[2], p2[2]], color=color, lw=lw, solid_capstyle="round")
                if k == "pipe" and (e.get("is_riser") or (abs(p2[0] - p1[0]) < 0.05 and abs(p2[1] - p1[1]) < 0.05 and abs(p2[2] - p1[2]) > 0.5)):
                    # v2.7：立管端部加圆点，突出跨层立管位置（GQI 平面圆圈对应）
                    ax.scatter([p1[0]], [p1[1]], [p1[2]], color=color, s=22, depthshade=False)
                    ax.scatter([p2[0]], [p2[1]], [p2[2]], color=color, s=22, depthshade=False)
            elif k in {"duct", "cable_tray"}:
                w = float(g.get("width_mm", 800 if k == "duct" else 300) or 300) / 1000.0
                h = float(g.get("height_mm", 400 if k == "duct" else 100) or 100) / 1000.0
                zc = (float(g.get("z1", 0.0) or 0.0) + float(g.get("z2", g.get("z1", 0.0)) or 0.0)) / 2.0
                faces = _box_from_segment((g["x1"], g["y1"], zc), (g["x2"], g["y2"], zc), w, (zc - h / 2, zc + h / 2))
                ax.add_collection3d(Poly3DCollection(faces, facecolors=color, edgecolors="#0b111b" if dark else "#334155", linewidths=0.15, alpha=0.88))
            elif k == "equipment":
                x, y, z = g.get("x", 0.0), g.get("y", 0.0), g.get("z", 0.0)
                w, d, h = g.get("width", 0.5), g.get("depth", 0.5), g.get("height", 0.5)
                faces = _box(x - w / 2, y - d / 2, z, x + w / 2, y + d / 2, z + h)
                ax.add_collection3d(Poly3DCollection(faces, facecolors="#f1f5f9", edgecolors=color, linewidths=0.8, alpha=0.95))
            elif k == "valve":
                x, y, z = g.get("x", 0.0), g.get("y", 0.0), g.get("z", 0.0)
                w, d, h = g.get("width", 0.25), g.get("depth", 0.25), g.get("height", 0.25)
                faces = _box(x - w / 2, y - d / 2, z, x + w / 2, y + d / 2, z + h)
                ax.add_collection3d(Poly3DCollection(faces, facecolors="#f472b6", edgecolors="#fbcfe8", linewidths=0.4, alpha=0.95))
            systems_present.add(sysname if k != "equipment" else "设备")
        except Exception:
            continue
    # 范围：MEP + 建筑参照
    all_for_bounds = {"elements": (mep + ghost) or model["elements"], "storeys": model["storeys"], "grids": model["grids"]}
    xmin, xmax, ymin, ymax, zmin, zmax = _bounds(all_for_bounds)
    _setup_ax(ax, model, (xmin, xmax), (ymin, ymax), (zmin - 0.2, zmax + 0.5), bg="#0b111b" if dark else "#f7f9fc", dark=dark, title=title, font=font)
    entries = []
    for s in ("给水", "热水", "中水", "排水", "消防", "空调水", "采暖", "空调风", "防排烟", "通风", "强电", "弱电", "火灾报警", "其他"):
        if s in systems_present:
            entries.append((CN_LEGEND_GQI.get(s, s) if font else s, GQI_SYSTEM_COLORS.get(s, "#e5e7eb")))
    if "设备" in systems_present:
        entries.append(("设备/阀门" if font else "Equipment/Valve", "#f1f5f9"))
    return entries


def render_model_views(model: Dict[str, Any], out_dir: str) -> Dict[str, Any]:
    """生成 preview.png + preview_gtj.png + preview_gqi.png；返回 {'ok': bool, 'files': [...]}"""
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except Exception:
        return {"ok": False, "files": [], "reason": "matplotlib_unavailable"}
    from pathlib import Path
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    font = _cjk_font()
    n_all = len(model.get("elements", []))
    n_mep = sum(1 for e in model.get("elements", []) if e.get("discipline") == "mep")
    n_civil = n_all - n_mep
    project = (model.get("meta") or {}).get("project", "未命名项目")
    files: List[str] = []
    light = "#f7f9fc"

    # 1) GTJ 风格深色单图
    fig = plt.figure(figsize=(12.5, 9.2), dpi=170)
    fig.patch.set_facecolor("#0b111b")
    ax = fig.add_subplot(111, projection="3d")
    entries = _render_gtj(ax, model, dark=True, font=font, title=None)
    t_font = font or "sans-serif"
    fig.text(0.035, 0.955, "GTJ STYLE  |  土建与建筑三维模型", color="#f8fafc", fontsize=16, fontweight="bold", fontfamily=t_font)
    fig.text(0.035, 0.922, f"{project}  ·  {n_civil} 个土建/建筑构件  ·  参数模型同源视图（非广联达客户端截图）",
             color="#94a3b8", fontsize=9.5, fontfamily=t_font)
    _legend(fig, entries, True, font, ncol=10, y=0.035)
    fig.subplots_adjust(left=0.01, right=0.99, top=0.94, bottom=0.095)
    p = out / "preview_gtj.png"; fig.savefig(p, facecolor=fig.get_facecolor()); plt.close(fig); files.append(p.name)

    # 2) GQI 风格深色单图
    fig = plt.figure(figsize=(12.5, 9.2), dpi=170)
    fig.patch.set_facecolor("#0b111b")
    ax = fig.add_subplot(111, projection="3d")
    entries = _render_gqi(ax, model, dark=True, font=font, title=None)
    fig.text(0.035, 0.955, "GQI STYLE  |  安装专业三维模型（给排水 / 暖通 / 电气 / 消防）", color="#f8fafc", fontsize=16, fontweight="bold", fontfamily=t_font)
    fig.text(0.035, 0.922, f"{project}  ·  {n_mep} 个安装构件  ·  建筑为淡色参照  ·  参数模型同源视图（非广联达客户端截图）",
             color="#94a3b8", fontsize=9.5, fontfamily=t_font)
    _legend(fig, entries, True, font, ncol=6, y=0.035)
    fig.subplots_adjust(left=0.01, right=0.99, top=0.94, bottom=0.095)
    p = out / "preview_gqi.png"; fig.savefig(p, facecolor=fig.get_facecolor()); plt.close(fig); files.append(p.name)

    # 3) 浅色 2 联报告图 preview.png
    fig = plt.figure(figsize=(16.5, 8.8), dpi=150)
    fig.patch.set_facecolor(light)
    ax1 = fig.add_subplot(121, projection="3d")
    e1 = _render_gtj(ax1, model, dark=False, font=font, title=None)
    ax2 = fig.add_subplot(122, projection="3d")
    e2 = _render_gqi(ax2, model, dark=False, font=font, title=None)
    fig.text(0.305, 0.905, "土建 / 建筑（GTJ 风格）" if font else "Civil / Architecture (GTJ style)",
             ha="center", color="#0f172a", fontsize=12.5, fontweight="bold", fontfamily=t_font)
    fig.text(0.725, 0.905, "安装（GQI 风格）" if font else "MEP (GQI style)",
             ha="center", color="#0f172a", fontsize=12.5, fontweight="bold", fontfamily=t_font)
    fig.text(0.02, 0.965, "建筑参数化三维模型", color="#0f172a", fontsize=17, fontweight="bold", fontfamily=t_font)
    fig.text(0.02, 0.935, f"{project}  ·  总构件 {n_all}（土建/建筑 {n_civil}，安装 {n_mep}）  ·  由 model.json 同源生成，非广联达客户端截图",
             color="#64748b", fontsize=10, fontfamily=t_font)
    # 图例分两侧
    from matplotlib.patches import Patch
    h1 = [Patch(facecolor=c, edgecolor="#334155", label=l) for l, c in e1]
    h2 = [Patch(facecolor=c, edgecolor="#334155", label=l) for l, c in e2]
    if h1:
        l1 = fig.legend(handles=h1, loc="lower left", bbox_to_anchor=(0.035, 0.025), ncol=5, frameon=False, fontsize=8.5, handlelength=1.1, columnspacing=0.9)
        for t in l1.get_texts():
            t.set_color("#1f2937")
            if font: t.set_fontfamily(font)
    if h2:
        l2 = fig.legend(handles=h2, loc="lower right", bbox_to_anchor=(0.975, 0.025), ncol=4, frameon=False, fontsize=8.5, handlelength=1.1, columnspacing=0.9)
        for t in l2.get_texts():
            t.set_color("#1f2937")
            if font: t.set_fontfamily(font)
    fig.subplots_adjust(left=0.01, right=0.99, top=0.90, bottom=0.115, wspace=0.02)
    p = out / "preview.png"; fig.savefig(p, facecolor=fig.get_facecolor()); plt.close(fig); files.append(p.name)
    return {"ok": True, "files": files}


if __name__ == "__main__":
    import argparse, json
    ap = argparse.ArgumentParser(description="生成 GTJ/GQI 风格三维预览图")
    ap.add_argument("--model", required=True)
    ap.add_argument("--out", default="./preview_out")
    args = ap.parse_args()
    m = json.loads(Path(args.model).read_text(encoding="utf-8")) if False else json.loads(open(args.model, encoding="utf-8").read())
    print(render_model_views(m, args.out))