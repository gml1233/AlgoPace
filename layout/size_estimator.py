"""3-Tier Intrinsic Size Estimator for Agent 2 (Pre-Code Bounding-Box Sizing).

Tier 1: Zero-render Manim in-memory probe for Text/Code/MathTex when Manim is
        installed (with calibrated CJK/ASCII fallback metrics when unavailable).
Tier 2: 4 compositional layout primitives (Linear Row/Col, Grid, Reingold-Tilford
        Tree, NetworkX Graph) + recursive nesting and attached corridor stacking.
Tier 3: Open-domain conservative fallback with safety buffer.
"""

from __future__ import annotations

import math
from typing import Dict, List, Optional, Tuple

from layout.design_tokens import DesignTokens
from layout.models import DataStructureSpec, EntitySpec, StructureKind

try:
    import networkx as nx  # type: ignore
    _HAS_NETWORKX = True
except Exception:
    nx = None
    _HAS_NETWORKX = False


def _is_cjk(ch: str) -> bool:
    code = ord(ch)
    return (
        0x4E00 <= code <= 0x9FFF
        or 0x3400 <= code <= 0x4DBF
        or 0x3000 <= code <= 0x303F
        or 0xFF00 <= code <= 0xFFEF
    )


def _visual_char_units(text: str) -> float:
    """Estimate normalized glyph width units (CJK ≈ 1.0, ASCII ≈ 0.56)."""
    total = 0.0
    for ch in text:
        if ch in "\r\n":
            continue
        if _is_cjk(ch):
            total += 1.0
        elif ch == " ":
            total += 0.35
        else:
            total += 0.56
    return max(0.6, total)


def _reingold_tilford_layout(
    root: str,
    edges: List[Tuple[str, str]],
    node_diameter: float,
    h_gap: float,
    v_gap: float,
) -> Tuple[float, float, Dict[str, Tuple[float, float]]]:
    """Compact deterministic Reingold-Tilford style tree coordinate assignment.

    Returns `(bbox_width, bbox_height, {node_id: (x, y)})` in Manim scene units.
    """
    children_map: Dict[str, List[str]] = {}
    all_nodes = {root}
    for parent, child in edges:
        children_map.setdefault(parent, []).append(child)
        all_nodes.add(parent)
        all_nodes.add(child)

    unit_step_x = node_diameter + h_gap
    unit_step_y = node_diameter + v_gap

    coords: Dict[str, Tuple[float, float]] = {}
    next_leaf_x = [0.0]

    def dfs(node: str, depth: int, visited: set[str]) -> float:
        visited.add(node)
        kids = [c for c in children_map.get(node, []) if c not in visited]
        if not kids:
            x = next_leaf_x[0] * unit_step_x
            next_leaf_x[0] += 1.0
            coords[node] = (x, -depth * unit_step_y)
            return x
        child_xs = [dfs(c, depth + 1, visited) for c in kids]
        x = 0.5 * (min(child_xs) + max(child_xs))
        coords[node] = (x, -depth * unit_step_y)
        return x

    dfs(root, 0, set())
    xs = [p[0] for p in coords.values()]
    ys = [p[1] for p in coords.values()]
    width = (max(xs) - min(xs)) + node_diameter
    height = (max(ys) - min(ys)) + node_diameter
    return max(width, node_diameter), max(height, node_diameter), coords


class SizeEstimator:
    """Computes intrinsic (width, height) in Manim units prior to code generation."""

    def __init__(
        self,
        tokens: Optional[DesignTokens] = None,
        enable_manim_probe: bool = True,
    ) -> None:
        self.tokens = tokens or DesignTokens()
        self.enable_manim_probe = enable_manim_probe
        self._text_cache: Dict[Tuple[str, float, str], Tuple[float, float]] = {}
        self._manim_checked = False
        self._manim_text_cls = None

    def _get_manim_text_cls(self):
        if not self.enable_manim_probe:
            return None
        if not self._manim_checked:
            self._manim_checked = True
            try:
                from manim import Text  # type: ignore
                self._manim_text_cls = Text
            except Exception:
                self._manim_text_cls = None
        return self._manim_text_cls

    def measure_text_line(self, text: str, font_size: Optional[float] = None) -> Tuple[float, float]:
        """Tier 1: Zero-render in-memory Manim Text probe with calibrated fallback."""
        fs = float(font_size or self.tokens.body_font_size)
        clean = (text or "A").strip() or "A"
        cache_key = (clean, round(fs, 1), "text")
        if cache_key in self._text_cache:
            return self._text_cache[cache_key]

        text_cls = self._get_manim_text_cls()
        if text_cls is not None:
            try:
                mobj = text_cls(clean, font_size=fs)
                w, h = float(mobj.width), float(mobj.height)
                if w > 0.01 and h > 0.01:
                    self._text_cache[cache_key] = (w, h)
                    return w, h
            except Exception:
                pass

        # Calibrated Manim font_size -> scene unit conversion (empirically matched to Cairo/Pango)
        unit_per_em = fs * 0.0128
        w = _visual_char_units(clean) * unit_per_em + 0.14
        h = max(0.28, unit_per_em * 1.38)
        self._text_cache[cache_key] = (w, h)
        return w, h

    def measure_multiline_text(
        self,
        text: str,
        font_size: Optional[float] = None,
        max_wrap_width: Optional[float] = None,
    ) -> Tuple[float, float]:
        """Measure single or wrapped text block."""
        fs = float(font_size or self.tokens.body_font_size)
        raw_lines = (text or " ").splitlines() or [" "]
        line_sizes = [self.measure_text_line(line, fs) for line in raw_lines]
        max_w = max(w for w, _ in line_sizes)
        line_h = max(h for _, h in line_sizes)
        total_lines = len(raw_lines)

        if max_wrap_width and max_w > max_wrap_width and max_wrap_width > 0.8:
            wrapped_lines = 0
            for w, _ in line_sizes:
                wrapped_lines += max(1, math.ceil(w / max_wrap_width))
            max_w = min(max_w, max_wrap_width)
            total_lines = wrapped_lines

        total_h = total_lines * line_h + max(0, total_lines - 1) * (line_h * 0.30)
        return max_w, total_h

    def estimate_structure(
        self,
        spec: DataStructureSpec,
        max_wrap_width: Optional[float] = None,
    ) -> Tuple[float, float]:
        """Estimate intrinsic `(width, height)` for any `DataStructureSpec`."""
        t = self.tokens
        kind = spec.kind

        if kind == StructureKind.TEXT:
            text = spec.longest_text or (max(spec.sample_texts, key=len) if spec.sample_texts else "示例说明")
            w, h = self.measure_multiline_text(text, spec.font_size or t.body_font_size, max_wrap_width)
            return w + 0.20, h + 0.16

        if kind == StructureKind.MATH:
            text = spec.longest_text or "O(n log n)"
            w, h = self.measure_text_line(text, spec.font_size or t.body_font_size)
            return w * 1.12 + 0.22, h * 1.35 + 0.18

        if kind == StructureKind.CODE:
            lines = spec.code_lines or (spec.longest_text.splitlines() if spec.longest_text else ["pass"])
            fs = spec.font_size or t.code_font_size
            widths = [self.measure_text_line(ln or " ", fs)[0] for ln in lines]
            _, line_h = self.measure_text_line("def f(x):", fs)
            # Include line-number gutter + rounded panel padding
            w = max(widths, default=2.4) + 0.85
            h = len(lines) * (line_h * 1.28) + 0.50
            return max(2.2, w), max(1.0, h)

        if kind == StructureKind.POINTER:
            label_w, _ = self.measure_text_line(spec.longest_text or "p", t.body_font_size * 0.8)
            return max(0.48, label_w + 0.12), t.pointer_lane_height

        if kind == StructureKind.ARRAY:
            n = max(1, spec.count)
            text_w = 0.0
            if spec.longest_text:
                text_w, _ = self.measure_text_line(spec.longest_text, t.body_font_size * 0.85)
            cell_w = max(t.cell_width, text_w + 0.28)
            cell_h = t.cell_height
            w = n * cell_w + max(0, n - 1) * t.cell_gap + 0.24
            h = cell_h
            # Stack attached corridors & tracks vertically so the solver reserves them!
            if spec.has_swap_arc:
                h += t.swap_corridor_min_height
            if spec.has_indices:
                h += t.index_lane_height
            if spec.pointers:
                h += t.pointer_lane_height
            return w, h + 0.18

        if kind == StructureKind.LINKED_LIST:
            n = max(1, spec.count)
            w = n * t.linked_list_node_width + max(0, n - 1) * t.arrow_length + 0.55
            h = t.linked_list_node_height + (t.pointer_lane_height if spec.pointers else 0.0) + 0.35
            return w, h

        if kind == StructureKind.STACK:
            n = max(1, spec.count)
            w = t.stack_cell_width + 0.55
            h = n * (t.stack_cell_height + 0.06) + 0.65
            return w, h

        if kind == StructureKind.QUEUE:
            n = max(1, spec.count)
            w = n * (t.cell_width + 0.06) + 0.65
            h = t.cell_height + t.pointer_lane_height + 0.35
            return w, h

        if kind == StructureKind.GRID:
            r = max(1, spec.rows)
            c = max(1, spec.cols)
            w = c * (t.cell_width * 0.88 + t.cell_gap) + 0.60
            h = r * (t.cell_height * 0.78 + t.cell_gap) + 0.60
            return w, h

        if kind == StructureKind.TREE:
            node_d = 2.0 * t.node_radius
            if spec.tree_edges and spec.tree_root:
                w, h, _ = _reingold_tilford_layout(
                    root=spec.tree_root,
                    edges=spec.tree_edges,
                    node_diameter=node_d,
                    h_gap=t.tree_h_gap,
                    v_gap=t.tree_v_gap,
                )
                return w + 0.45, h + 0.45
            depth = max(1, spec.max_depth)
            width_nodes = max(1, spec.max_level_width, int(math.ceil(spec.count / max(1, depth))))
            w = width_nodes * (node_d + t.tree_h_gap) + 0.45
            h = depth * node_d + max(0, depth - 1) * t.tree_v_gap + 0.45
            return w, h

        if kind == StructureKind.GRAPH:
            node_d = 2.0 * t.node_radius
            nodes = spec.graph_nodes or [f"v{i}" for i in range(max(2, spec.count))]
            if _HAS_NETWORKX and len(nodes) >= 2:
                g = nx.Graph()
                g.add_nodes_from(nodes)
                g.add_edges_from(spec.graph_edges)
                try:
                    pos = nx.kamada_kawai_layout(g) if g.number_of_edges() > 0 else nx.circular_layout(g)
                except Exception:
                    pos = nx.spring_layout(g, seed=42)
                pts = list(pos.values())
                # Scale normalized graph coordinates so nearest pair >= 2.2 * node_d
                min_dist = float("inf")
                for i in range(len(pts)):
                    for j in range(i + 1, len(pts)):
                        d = math.hypot(pts[i][0] - pts[j][0], pts[i][1] - pts[j][1])
                        if d > 1e-6:
                            min_dist = min(min_dist, d)
                target_sep = node_d * 2.35
                scale = target_sep / min_dist if math.isfinite(min_dist) else 2.0
                scale = min(scale, 3.2)
                xs = [p[0] * scale for p in pts]
                ys = [p[1] * scale for p in pts]
                w = (max(xs) - min(xs)) + node_d + 0.65
                h = (max(ys) - min(ys)) + node_d + 0.65
                return max(2.4, w), max(2.0, h)
            side = math.ceil(math.sqrt(len(nodes))) * (node_d * 2.2) + 0.6
            return max(2.4, side), max(2.0, side * 0.85)

        if kind == StructureKind.COMPOSITE and spec.children:
            child_sizes = [self.estimate_structure(c, max_wrap_width) for c in spec.children]
            gap = t.element_gap
            if spec.stack_axis == "horizontal":
                w = sum(cw for cw, _ in child_sizes) + gap * max(0, len(child_sizes) - 1)
                h = max(ch for _, ch in child_sizes)
            else:
                w = max(cw for cw, _ in child_sizes)
                h = sum(ch for _, ch in child_sizes) + gap * max(0, len(child_sizes) - 1)
            return w + 0.2, h + 0.2

        # Tier 3: Open-domain conservative fallback with generous buffer
        ar = spec.aspect_ratio or 1.6
        base_h = max(1.2, 1.5 * spec.density_hint)
        base_w = max(1.8, base_h * ar)
        return base_w + 0.5, base_h + 0.4

    def estimate_entity(
        self,
        entity: EntitySpec,
        max_wrap_width: Optional[float] = None,
    ) -> Tuple[float, float]:
        return self.estimate_structure(
            entity.structure,
            max_wrap_width=max_wrap_width if entity.text_wrappable else None,
        )
