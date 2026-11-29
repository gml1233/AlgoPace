"""Controlled 3-Way MVQS Experiment on C++ `CreateUDN` (Adjacency-Matrix Undirected Network).

Compares under the EXACT SAME DeepSeek (`deepseek-chat`) backbone and the EXACT SAME
SGA MVQS evaluator (arXiv:2607.18116, Sec. 3.4, Eq. 3):
  1. RAW Baseline       : Direct DeepSeek Manim generation from C++ CreateUDN source
  2. SGA-Style (n=1)    : RAW + 1-round resting-frame AABB/MSV surgical code patching
  3. AlgoPace v0.3 Ours : 4-Agent Spatiotemporal Pipeline (Tracked Trace + Neuro-Symbolic
                          Zone/Interval/SLSQP Presetter + Contract Runtime + Dry-Run
                          Spatiotemporal Prober & 4-Tier Self-Calibrating Repair)

Artifacts saved to `output/experiments/create_udn_mvqs/`:
  - `raw_baseline.py`, `sga_patched.py`, `algopace_v03.py`
  - `mvqs_comparison.json`, `mvqs_report.md`
  - Rendered MP4 video & PNG keyframes of `CreateUDNAlgoPaceScene`
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from agents.base import BaseAgent
from agents.layout_preset_agent import LayoutPresetAgent
from agents.occlusion_guard_agent import OcclusionGuardAgent
from agents.script_planner_agent import ScriptPlannerAgent
from config import settings
from eval.mvqs_evaluator import MVQSBreakdown, MVQSEvaluator
from layout.compliance_linter import check_contract_compliance
from layout.design_tokens import DesignTokens
from layout.lifecycle import compute_entity_lifecycles, normalize_entity_ids
from layout.models import (
    AlgorithmScriptPlan,
    DataStructureSpec,
    EntitySpec,
    LayoutContract,
    MotionActionSpec,
    ScriptBeat,
    SemanticRole,
    StructureKind,
)
from layout.runtime import render_layout_contract_block
from layout.tracked_structures import run_tracked_script


CPP_CREATE_UDN_SOURCE = r"""#include <iostream>
#include <limits>
using namespace std;
#define MVNum 10
#define OK 1
#define MaxInt numeric_limits<int>::max()

typedef struct {
    char vexs[MVNum];
    int arcs[MVNum][MVNum];
    int vexnum, arcnum;
} AMGraph;

int LocateVex(AMGraph G, char v) {
    for (int i = 0; i < G.vexnum; ++i) {
        if (G.vexs[i] == v) return i;
    }
    return -1;
}

int CreateUDN(AMGraph &G) {
    cin >> G.vexnum >> G.arcnum;
    for (int i = 0; i < G.vexnum; ++i) cin >> G.vexs[i];
    for (int i = 0; i < G.vexnum; ++i)
        for (int j = 0; j < G.vexnum; ++j)
            G.arcs[i][j] = MaxInt;

    char v1, v2; int w;
    for (int k = 0; k < G.arcnum; ++k) {
        cin >> v1 >> v2 >> w;
        int i = LocateVex(G, v1);
        int j = LocateVex(G, v2);
        G.arcs[i][j] = w;
        G.arcs[j][i] = w;
    }
    return OK;
}"""

EXAMPLE_VEXS = ["A", "B", "C", "D"]
EXAMPLE_EDGES: List[Tuple[str, str, int]] = [
    ("A", "B", 5),
    ("A", "C", 2),
    ("B", "C", 1),
    ("B", "D", 4),
    ("C", "D", 7),
]

COMPACT_CPP_LINES = [
    "int LocateVex(AMGraph G, char v)",
    "cin >> G.vexnum >> G.arcnum;",
    "for(i=0..n-1) cin >> G.vexs[i];",
    "arcs[i][j] = MaxInt;  // 置为∞",
    "for(k=0..arcnum-1):",
    "  i=LocateVex(v1); j=LocateVex(v2);",
    "  G.arcs[i][j] = G.arcs[j][i] = w;",
]


class _DeepSeekHelperAgent(BaseAgent):
    """Thin concrete BaseAgent wrapper for fair RAW & SGA baseline calls."""

    def execute(self, *args: Any, **kwargs: Any) -> Any:
        raise NotImplementedError


def _extract_python(text: str) -> str:
    m = re.search(r"```(?:python)?\s*([\s\S]*?)```", text, flags=re.IGNORECASE)
    if m:
        return m.group(1).strip() + "\n"
    return text.strip() + "\n"


def _ensure_runnable_scene_code(
    agent: _DeepSeekHelperAgent,
    code: str,
    evaluator: MVQSEvaluator,
    scene_name: str,
) -> Tuple[str, MVQSBreakdown]:
    """Run dry-run MVQS evaluation; if code crashes with a Python/Manim API error,
    grant 1 syntax/runtime fix pass (matching standard SGA Sec. 11 fair evaluation).
    """
    res = evaluator.evaluate_scene_code(code, scene_class_name=scene_name)
    if res.execution_ok:
        return code, res

    fix_prompt = (
        "Fix ONLY the Python/Manim runtime error in the scene below without changing the visual "
        "layout structure. Use standard Manim Community v0.19 APIs (avoid deprecated calls like "
        "`ShowCreation`, avoid `Code(...)` if it errors — use `Text(...)` instead). "
        "Keep the exact class name `" + scene_name + "`. Return ONLY Python code inside ```python ... ```."
    )
    fixed_raw = agent._call_llm(
        system_prompt=fix_prompt,
        user_message=f"Runtime error:\n{res.error_message}\n\nCode:\n```python\n{code}\n```",
        temperature=0.1,
        max_retries=2,
    )
    fixed_code = _extract_python(fixed_raw)
    res2 = evaluator.evaluate_scene_code(fixed_code, scene_class_name=scene_name)
    return fixed_code, res2


# ---------------------------------------------------------------------------
# Condition 1: RAW Baseline (Direct DeepSeek Manim CodeGen)
# ---------------------------------------------------------------------------
def run_condition_raw(
    llm: _DeepSeekHelperAgent,
    evaluator: MVQSEvaluator,
    out_dir: Path,
) -> Tuple[str, MVQSBreakdown, int, float]:
    t0 = time.time()
    tokens_before = llm.total_tokens
    system_prompt = (
        "You are an expert Manim Community v0.19 programmer creating an algorithm teaching animation. "
        "Write a single self-contained Python Manim Scene class named `CreateUDNRawScene(Scene)` "
        "explaining the C++ CreateUDN algorithm (creating an undirected weighted network with an "
        "adjacency matrix AMGraph).\n"
        "Requirements:\n"
        "- Show in Chinese: title, vertex array vexs=['A','B','C','D'], 4x4 adjacency matrix arcs "
        "initialized to '∞', undirected weighted graph G with edges (A,B,5),(A,C,2),(B,C,1),(B,D,4),(C,D,7), "
        "C++ core code panel, step captions showing LocateVex(v1)/LocateVex(v2) and symmetric assignment "
        "arcs[i][j]=arcs[j][i]=w, and final complexity O(n^2).\n"
        "- Use pure Manim primitives (`Text`, `Square`, `Circle`, `Line`, `VGroup`, `SurroundingRectangle`, `FadeIn`, `FadeOut`, `Transform`, `MoveAlongPath`, `Create`, `Write`). Do NOT use `MathTex` or `Tex` or `Code` (to guarantee zero LaTeX/Pango failures).\n"
        "- Keep `run_time` short (0.3-0.5s) and `wait(0.2)`.\n"
        "- Return ONLY runnable Python code inside ```python ... ```."
    )
    user_msg = (
        f"C++ Algorithm Source:\n```cpp\n{CPP_CREATE_UDN_SOURCE}\n```\n"
        f"Example Input: vexnum=4, arcnum=5, vexs={EXAMPLE_VEXS}, edges={EXAMPLE_EDGES}."
    )
    raw_resp = llm._call_llm(system_prompt=system_prompt, user_message=user_msg, temperature=0.3, max_retries=2)
    raw_code = _extract_python(raw_resp)
    raw_code, mvqs_raw = _ensure_runnable_scene_code(llm, raw_code, evaluator, "CreateUDNRawScene")
    (out_dir / "raw_baseline.py").write_text(raw_code, encoding="utf-8")
    return raw_code, mvqs_raw, llm.total_tokens - tokens_before, time.time() - t0


# ---------------------------------------------------------------------------
# Condition 2: SGA-Style Baseline (RAW + 1-round Resting-Frame MSV Surgical Patch)
# ---------------------------------------------------------------------------
def run_condition_sga(
    llm: _DeepSeekHelperAgent,
    raw_code: str,
    raw_mvqs: MVQSBreakdown,
    evaluator: MVQSEvaluator,
    out_dir: Path,
) -> Tuple[str, MVQSBreakdown, int, float]:
    t0 = time.time()
    tokens_before = llm.total_tokens

    # Format SGA-style Sec. 3.5 structured feedback (resting-frame conflicts + MSV + bounds)
    conflict_lines = []
    for c in raw_mvqs.persistent_conflicts[:12]:
        conflict_lines.append(
            f"- [{c.severity}] Beat {c.beat_id}: '{c.entity_a}' overlaps '{c.entity_b}' "
            f"(area={c.overlap_area}, cov={c.max_coverage:.1%}, MSV=({c.msv_dx:+.2f}, {c.msv_dy:+.2f}))"
        )
    if not conflict_lines and raw_mvqs.out_of_bounds_count == 0:
        # SGA Algorithm 1: skip refinement if V(0) = empty
        sga_code = raw_code.replace("CreateUDNRawScene", "CreateUDNSGAScene")
        (out_dir / "sga_patched.py").write_text(sga_code, encoding="utf-8")
        return sga_code, raw_mvqs, 0, time.time() - t0

    feedback = (
        f"SGA Geometric Verification Report (initial MVQS={raw_mvqs.mvqs:.2f}, "
        f"S_sp={raw_mvqs.s_sp:.2f}, out_of_bounds={raw_mvqs.out_of_bounds_count}):\n"
        + ("\n".join(conflict_lines) if conflict_lines else "- Viewport boundary violations detected.")
    )
    sys_prompt = (
        "You are SGA (Symbolic Geometric Agent) applying ONE targeted spatial refinement pass "
        "(Algorithm 1, n=1) to fix resting-frame AABB overlaps and canvas boundary violations using "
        "the precomputed Minimum Separation Vectors (MSV) and `.shift()`/`.scale()`/`.move_to()`/"
        "`.next_to()` adjustments. Rename the class to `CreateUDNSGAScene`. "
        "Keep pure Manim primitives (no MathTex/Tex/Code). Return ONLY Python code inside ```python ... ```."
    )
    resp = llm._call_llm(
        system_prompt=sys_prompt,
        user_message=f"{feedback}\n\nOriginal Manim Code:\n```python\n{raw_code}\n```",
        temperature=0.2,
        max_retries=2,
    )
    sga_code = _extract_python(resp)
    sga_code, mvqs_sga = _ensure_runnable_scene_code(llm, sga_code, evaluator, "CreateUDNSGAScene")
    (out_dir / "sga_patched.py").write_text(sga_code, encoding="utf-8")
    return sga_code, mvqs_sga, llm.total_tokens - tokens_before, time.time() - t0


# ---------------------------------------------------------------------------
# Condition 3: AlgoPace v0.3 (Ours — 4-Agent Spatiotemporal Pipeline + DeepSeek)
# ---------------------------------------------------------------------------
def build_create_udn_script_plan(llm_agent: ScriptPlannerAgent) -> AlgorithmScriptPlan:
    """Agent 1: Execute exact CreateUDN tracked trace + DeepSeek pedagogical narrations."""
    tracked_py = f"""
vexs = TrackedArray({EXAMPLE_VEXS!r}, recorder, structure_id="vexs_array", code_line=3)
g = TrackedGraph(recorder, structure_id="udn_graph")
for v in {EXAMPLE_VEXS!r}:
    g.visit(v, note=f"读入顶点 {{v}}", code_line=3)
for u, v, w in {EXAMPLE_EDGES!r}:
    g.add_edge(u, v, weight=w, code_line=7)
"""
    trace = run_tracked_script(
        tracked_py,
        algorithm_name="邻接矩阵创建无向网 CreateUDN",
        input_summary="vexnum=4, arcnum=5, vexs=['A','B','C','D'], 5条带权无向边",
        code_lines=COMPACT_CPP_LINES,
    )

    # Ask DeepSeek (Agent 1 semantic brain) to write crisp pedagogical Chinese captions & narrations
    edge_steps = [
        f"边({u},{v})权值{w}：LocateVex得下标({EXAMPLE_VEXS.index(u)},{EXAMPLE_VEXS.index(v)})，对称写入arcs"
        for u, v, w in EXAMPLE_EDGES
    ]
    overview = [
        "本节演示 CreateUDN 如何用邻接矩阵创建带权无向网 AMGraph。",
        "算法先读入 4 个顶点并把 4×4 邻接矩阵全部初始化为无穷大 ∞。",
        "随后通过 LocateVex 定位每条边两端下标，对称填入权值 w。",
    ]
    captions = [
        "步骤 1：读入 4 个顶点存入 vexs[]，初始化 4×4 矩阵 arcs 全为 ∞",
        *[f"步骤 {k+2}：{desc}" for k, desc in enumerate(edge_steps)],
    ]
    narrations = list(captions)

    if llm_agent.use_llm:
        try:
            resp = llm_agent._call_llm_structured(
                system_prompt=(
                    "You are Agent 1 (Pedagogical Script Planner). Given the factual CreateUDN execution steps, "
                    "produce concise Chinese educational captions (<=26 Chinese chars each!) and clear voiceover "
                    "narrations. Return valid JSON with keys: `overview_sentences` (list of 3 short sentences), "
                    "`step_captions` (list of 6 short strings <=26 chars each), `step_narrations` (list of 6 strings)."
                ),
                user_message=json.dumps(
                    {
                        "algorithm": "邻接矩阵创建无向网 CreateUDN",
                        "vertices": EXAMPLE_VEXS,
                        "edges": EXAMPLE_EDGES,
                        "steps": captions,
                    },
                    ensure_ascii=False,
                ),
                temperature=0.3,
                max_retries=2,
            )
            if isinstance(resp.get("overview_sentences"), list) and len(resp["overview_sentences"]) >= 2:
                overview = [str(s) for s in resp["overview_sentences"][:3]]
            if isinstance(resp.get("step_captions"), list) and len(resp["step_captions"]) == len(captions):
                captions = [str(s)[:30] for s in resp["step_captions"]]
            if isinstance(resp.get("step_narrations"), list) and len(resp["step_narrations"]) == len(narrations):
                narrations = [str(s) for s in resp["step_narrations"]]
        except Exception as exc:
            print(f"[Agent 1] DeepSeek narration enrichment fallback: {exc}")

    # Define canonical entities (with accurate compositional DataStructureSpecs for Agent 2!)
    entities: List[EntitySpec] = [
        EntitySpec(
            entity_id="intro_title",
            display_name="邻接矩阵创建无向网 CreateUDN",
            role=SemanticRole.TITLE,
            structure=DataStructureSpec(
                kind=StructureKind.TEXT,
                longest_text="邻接矩阵创建无向网 CreateUDN",
                font_size=34.0,
            ),
            priority=4,
        ),
        # Primary structure = Composite horizontal view of [Undirected Graph G | 4x4 Adjacency Matrix arcs]
        EntitySpec(
            entity_id="amgraph_visual",
            display_name="无向网 G 与 4×4 邻接矩阵 arcs",
            role=SemanticRole.PRIMARY_STRUCTURE,
            structure=DataStructureSpec(
                kind=StructureKind.COMPOSITE,
                stack_axis="horizontal",
                children=[
                    DataStructureSpec(
                        kind=StructureKind.GRAPH,
                        graph_nodes=list(EXAMPLE_VEXS),
                        graph_edges=[(u, v) for u, v, _ in EXAMPLE_EDGES],
                    ),
                    DataStructureSpec(
                        kind=StructureKind.GRID,
                        rows=5,  # 4x4 + header row/col
                        cols=5,
                    ),
                ],
            ),
            priority=5,
        ),
        EntitySpec(
            entity_id="vexs_array",
            display_name="顶点表 vexs[]",
            role=SemanticRole.OUTPUT_ROW,
            structure=DataStructureSpec(
                kind=StructureKind.ARRAY,
                count=len(EXAMPLE_VEXS),
                longest_text="0:A",
                has_indices=True,
            ),
            priority=4,
        ),
        EntitySpec(
            entity_id="code_panel",
            display_name="CreateUDN 核心代码",
            role=SemanticRole.CODE_PANEL,
            structure=DataStructureSpec(
                kind=StructureKind.CODE,
                code_lines=list(COMPACT_CPP_LINES),
                longest_text=max(COMPACT_CPP_LINES, key=len),
                font_size=18.0,
            ),
            priority=3,
        ),
        EntitySpec(
            entity_id="complexity_card",
            display_name="时空复杂度总结",
            role=SemanticRole.COMPLEXITY_CARD,
            structure=DataStructureSpec(
                kind=StructureKind.TEXT,
                longest_text="时间 O(n² + e·n)  空间 O(n²)",
                font_size=22.0,
            ),
            priority=3,
            text_wrappable=True,
        ),
    ]

    beats: List[ScriptBeat] = [
        ScriptBeat(
            beat_index=0,
            beat_id="beat_00_opening",
            phase="A_OPENING",
            narration=" ".join(overview),
            caption_text="邻接矩阵创建无向网 CreateUDN",
            introduced_entity_ids=["intro_title", "amgraph_visual", "vexs_array"],
            active_entity_ids=["intro_title", "amgraph_visual", "vexs_array"],
        ),
        ScriptBeat(
            beat_index=1,
            beat_id="beat_01_init_matrix",
            phase="B_INIT",
            narration=narrations[0],
            caption_text=captions[0],
            introduced_entity_ids=["code_panel", "step_caption_01"],
            removed_entity_ids=["intro_title"],
            active_entity_ids=["amgraph_visual", "vexs_array", "code_panel", "step_caption_01"],
            highlight_code_line=4,
        ),
    ]
    entities.append(
        EntitySpec(
            entity_id="step_caption_01",
            role=SemanticRole.STEP_CAPTION,
            structure=DataStructureSpec(kind=StructureKind.TEXT, longest_text=captions[0], font_size=22.0),
            priority=3,
            text_wrappable=True,
        )
    )

    motions: List[MotionActionSpec] = []
    for k, (u, v, w) in enumerate(EXAMPLE_EDGES, start=1):
        cap_id = f"step_caption_{k+1:02d}"
        cap_text = captions[k]
        b_idx = len(beats)
        b_id = f"beat_{b_idx:02d}_edge_{u}_{v}"
        entities.append(
            EntitySpec(
                entity_id=cap_id,
                role=SemanticRole.STEP_CAPTION,
                structure=DataStructureSpec(kind=StructureKind.TEXT, longest_text=cap_text, font_size=22.0),
                priority=3,
                text_wrappable=True,
            )
        )
        beats.append(
            ScriptBeat(
                beat_index=b_idx,
                beat_id=b_id,
                phase="C_MAIN_TRACE",
                narration=narrations[k],
                caption_text=cap_text,
                introduced_entity_ids=[cap_id],
                active_entity_ids=["amgraph_visual", "vexs_array", "code_panel", cap_id],
                highlight_code_line=7,
            )
        )
        motions.append(
            MotionActionSpec(
                beat_index=b_idx,
                beat_id=b_id,
                action_type="fly_to_zone",
                participant_ids=["amgraph_visual"],
                corridor_kind="cross_zone_flight",
            )
        )

    # Completion beat
    done_cap_id = "completion_caption"
    done_text = "无向网 AMGraph 构建完成，矩阵关于主对角线对称"
    entities.append(
        EntitySpec(
            entity_id=done_cap_id,
            role=SemanticRole.STEP_CAPTION,
            structure=DataStructureSpec(kind=StructureKind.TEXT, longest_text=done_text, font_size=22.0),
            priority=3,
            text_wrappable=True,
        )
    )
    beats.append(
        ScriptBeat(
            beat_index=len(beats),
            beat_id=f"beat_{len(beats):02d}_completion",
            phase="D_COMPLETION",
            narration="五条无向边全部对称写入邻接矩阵，CreateUDN 执行完成。",
            caption_text=done_text,
            introduced_entity_ids=[done_cap_id],
            active_entity_ids=["amgraph_visual", "vexs_array", "code_panel", done_cap_id],
        )
    )

    # Complexity beat (code_panel exits -> complexity_card time-multiplexes Z_AUX_PANEL!)
    beats.append(
        ScriptBeat(
            beat_index=len(beats),
            beat_id=f"beat_{len(beats):02d}_complexity",
            phase="E_COMPLEXITY",
            narration="邻接矩阵初始化耗时 O(n²)，查找顶点与填边耗时 O(e·n)，空间复杂度 O(n²)。",
            caption_text="复杂度总结：时间 O(n² + e·n)，空间 O(n²)",
            introduced_entity_ids=["complexity_card"],
            removed_entity_ids=["code_panel"],
            active_entity_ids=["amgraph_visual", "vexs_array", "complexity_card"],
        )
    )

    plan = AlgorithmScriptPlan(
        algorithm_name="邻接矩阵创建无向网 CreateUDN",
        target_language="Chinese",
        overview_sentences=overview,
        trace=trace,
        entities=entities,
        beats=beats,
        motions=motions,
        pseudocode_lines=COMPACT_CPP_LINES,
        complexity_summary="时间复杂度 O(n² + e·n)\n空间复杂度 O(n²)\n对称矩阵: arcs[i][j] = arcs[j][i]",
    )
    plan = normalize_entity_ids(plan)
    plan = compute_entity_lifecycles(plan)
    return plan


def compile_create_udn_contract_scene(
    plan: AlgorithmScriptPlan,
    contract: LayoutContract,
    class_name: str = "CreateUDNAlgoPaceScene",
) -> str:
    """Agent 3: Build a rich, publication-quality, contract-enforced Manim scene
    for `CreateUDN` strictly inheriting `LayoutContractSceneMixin` so EVERY element
    obeys Agent 2's solved Zones, auto-evictions, and safe corridors.
    """
    contract_block = render_layout_contract_block(contract)
    entity_ids = [e.entity_id for e in plan.entities]
    beat_ids = [b.beat_id for b in plan.beats]
    captions_by_beat = {b.beat_id: b.caption_text for b in plan.beats}
    code_lines_literal = json.dumps(COMPACT_CPP_LINES, ensure_ascii=False)
    edges_literal = json.dumps(EXAMPLE_EDGES, ensure_ascii=False)
    vexs_literal = json.dumps(EXAMPLE_VEXS, ensure_ascii=False)
    captions_literal = json.dumps(captions_by_beat, ensure_ascii=False)

    return f'''import json
import numpy as np
from manim import *
from layout.runtime import LayoutContractSceneMixin

{contract_block}

ENTITY_MANIFEST = {json.dumps(entity_ids, ensure_ascii=False)}
BEAT_MANIFEST = {json.dumps(beat_ids, ensure_ascii=False)}
VEXS = {vexs_literal}
EDGES = {edges_literal}
CPP_LINES = {code_lines_literal}
BEAT_CAPTIONS = {captions_literal}


class {class_name}(LayoutContractSceneMixin, Scene):
    """AlgoPace v0.3 Spatiotemporal Occlusion-Aware Scene for C++ CreateUDN."""

    LAYOUT_CONTRACT = LAYOUT_CONTRACT

    def _build_amgraph_composite(self):
        # Left half: Undirected weighted network G (clean diamond/square vertex layout)
        node_coords = {{
            "A": np.array([-1.45,  1.05, 0.0]),
            "B": np.array([ 1.45,  1.05, 0.0]),
            "C": np.array([-1.45, -1.05, 0.0]),
            "D": np.array([ 1.45, -1.05, 0.0]),
        }}
        graph_title = Text("无向网 G", font_size=22, color=BLUE_B)
        graph_nodes = {{}}
        nodes_group = VGroup()
        for name, pt in node_coords.items():
            circ = Circle(radius=0.38, color=BLUE_C, fill_color="#16243d", fill_opacity=1.0, stroke_width=3)
            lbl = Text(name, font_size=24, color=WHITE).move_to(circ.get_center())
            ng = VGroup(circ, lbl).move_to(pt)
            graph_nodes[name] = ng
            nodes_group.add(ng)
        edges_placeholder = VGroup()
        graph_box = VGroup(edges_placeholder, nodes_group)
        graph_title.next_to(graph_box, UP, buff=0.22)
        graph_panel = VGroup(graph_title, graph_box)

        # Right half: 4x4 Adjacency Matrix arcs[4][4] with row/col headers
        n = len(VEXS)
        cell_size = 0.62
        mat_title = Text("邻接矩阵 G.arcs[4][4]", font_size=22, color=TEAL_B)
        grid_group = VGroup()
        cell_boxes = {{}}
        cell_texts = {{}}

        # Column headers
        for j, vname in enumerate(VEXS):
            hdr = Text(f"{{j}}:{{vname}}", font_size=16, color=YELLOW_B)
            hdr.move_to(np.array([(j + 1) * cell_size, 0.0, 0.0]))
            grid_group.add(hdr)
        # Row headers + cells initialized to ∞
        for i, vname in enumerate(VEXS):
            rhdr = Text(f"{{i}}:{{vname}}", font_size=16, color=YELLOW_B)
            rhdr.move_to(np.array([0.0, -(i + 1) * cell_size, 0.0]))
            grid_group.add(rhdr)
            for j in range(n):
                sq = Square(
                    side_length=cell_size * 0.94,
                    color=GREY_B,
                    fill_color="#1b1f2a",
                    fill_opacity=1.0,
                    stroke_width=1.8,
                )
                sq.move_to(np.array([(j + 1) * cell_size, -(i + 1) * cell_size, 0.0]))
                txt = Text("∞", font_size=20, color=GREY_A).move_to(sq.get_center())
                cell_boxes[(i, j)] = sq
                cell_texts[(i, j)] = txt
                grid_group.add(sq, txt)

        mat_title.next_to(grid_group, UP, buff=0.22)
        mat_panel = VGroup(mat_title, grid_group)

        composite = VGroup(graph_panel, mat_panel).arrange(RIGHT, buff=0.65, aligned_edge=UP)
        return composite, graph_nodes, edges_placeholder, cell_boxes, cell_texts

    def _build_vexs_array(self):
        label = Text("顶点表 G.vexs[]:", font_size=20, color=GOLD_B)
        cells = VGroup()
        cell_map = {{}}
        for idx, v in enumerate(VEXS):
            box = RoundedRectangle(
                width=0.95, height=0.56, corner_radius=0.08,
                color=GOLD_C, fill_color="#2a2414", fill_opacity=1.0, stroke_width=2.0
            )
            val_txt = Text(f"[{{idx}}] {{v}}", font_size=18, color=WHITE).move_to(box.get_center())
            cg = VGroup(box, val_txt)
            cell_map[v] = cg
            cells.add(cg)
        cells.arrange(RIGHT, buff=0.16)
        row = VGroup(label, cells).arrange(RIGHT, buff=0.25)
        return row, cell_map

    def _build_code_panel(self):
        header = Text("C++ CreateUDN 核心逻辑", font_size=20, color=GREEN_B)
        line_mobs = VGroup(*[
            Text(f"{{idx+1:2d}} | {{ln}}", font_size=15, color=GREY_A)
            for idx, ln in enumerate(CPP_LINES)
        ]).arrange(DOWN, aligned_edge=LEFT, buff=0.14)
        content = VGroup(header, line_mobs).arrange(DOWN, aligned_edge=LEFT, buff=0.20)
        bg = RoundedRectangle(
            width=content.width + 0.42,
            height=content.height + 0.36,
            corner_radius=0.12,
            color=GREEN_E,
            fill_color="#121c18",
            fill_opacity=0.95,
            stroke_width=2.0,
        ).move_to(content.get_center())
        panel = VGroup(bg, content)
        return panel, line_mobs

    def construct(self):
        self.camera.background_color = "#0f1117"
        self.init_layout_contract(LAYOUT_CONTRACT)

        # <<< BEAT_START: beat_00_opening (phase=A_OPENING) >>>
        self.begin_beat(0, "beat_00_opening", auto_evict=True)
        title_mobj = Text("邻接矩阵创建无向网 CreateUDN", font_size=34, color=WHITE)
        self.mount("intro_title", title_mobj, zone_id="Z_TOP_BANNER", role="title", add_to_scene=True)

        amgraph, graph_nodes, edges_grp, cell_boxes, cell_texts = self._build_amgraph_composite()
        self.mount("amgraph_visual", amgraph, zone_id="Z_PRIMARY", role="primary_structure", add_to_scene=True)

        vexs_row, vexs_map = self._build_vexs_array()
        self.mount("vexs_array", vexs_row, zone_id="Z_OUTPUT", role="output_row", add_to_scene=True)
        self.wait(0.35)
        # <<< BEAT_END: beat_00_opening >>>

        # <<< BEAT_START: beat_01_init_matrix (phase=B_INIT) >>>
        self.begin_beat(1, "beat_01_init_matrix", auto_evict=True)
        self.evict_entity("intro_title")
        cap_01 = Text(BEAT_CAPTIONS["beat_01_init_matrix"], font_size=22, color=YELLOW_A)
        self.mount("step_caption_01", cap_01, zone_id="Z_TOP_BANNER", role="step_caption", add_to_scene=True)

        code_panel, code_line_mobs = self._build_code_panel()
        self.mount("code_panel", code_panel, zone_id="Z_AUX_PANEL", role="code_panel", add_to_scene=True)
        code_line_mobs[3].set_color(YELLOW)
        self.wait(0.35)
        # <<< BEAT_END: beat_01_init_matrix >>>

        # <<< BEAT_START: beat_02_edge_A_B (phase=C_MAIN_TRACE) >>>
        # <<< BEAT_START: beat_03_edge_A_C (phase=C_MAIN_TRACE) >>>
        # <<< BEAT_START: beat_04_edge_B_C (phase=C_MAIN_TRACE) >>>
        # <<< BEAT_START: beat_05_edge_B_D (phase=C_MAIN_TRACE) >>>
        # <<< BEAT_START: beat_06_edge_C_D (phase=C_MAIN_TRACE) >>>
        for step_k, (u, v, w) in enumerate(EDGES, start=1):
            b_idx = step_k + 1
            b_id = f"beat_{{b_idx:02d}}_edge_{{u}}_{{v}}"
            cap_id = f"step_caption_{{step_k + 1:02d}}"
            self.begin_beat(b_idx, b_id, auto_evict=True)

            cap_mobj = Text(BEAT_CAPTIONS[b_id], font_size=22, color=YELLOW_A)
            self.mount(cap_id, cap_mobj, zone_id="Z_TOP_BANNER", role="step_caption", add_to_scene=True)

            # Highlight active C++ lines (LocateVex & symmetric assignment)
            for lm in code_line_mobs:
                lm.set_color(GREY_A)
            code_line_mobs[5].set_color(YELLOW)
            code_line_mobs[6].set_color(GREEN_A)

            # Highlight matched vertices in vexs[]
            for vn, cg in vexs_map.items():
                cg[0].set_stroke(color=ORANGE if vn in (u, v) else GOLD_C, width=3.5 if vn in (u, v) else 2.0)

            # Draw undirected weighted edge on graph G (strictly between circle perimeters)
            p_u = graph_nodes[u].get_center()
            p_v = graph_nodes[v].get_center()
            vec = p_v - p_u
            dist = max(float(np.linalg.norm(vec)), 1e-3)
            unit = vec / dist
            rad = float(graph_nodes[u][0].width) * 0.5
            edge_line = Line(p_u + unit * rad, p_v - unit * rad, color=TEAL_A, stroke_width=3.2)
            # Offset weight label slightly perpendicular to the edge to avoid diagonal clash
            perp = np.array([-unit[1], unit[0], 0.0]) * 0.24
            if u == "B" and v == "C":
                perp = np.array([0.0, 0.26, 0.0])
            w_badge = Text(str(w), font_size=18, color=YELLOW).move_to(0.5 * (p_u + p_v) + perp)
            edges_grp.add(edge_line, w_badge)

            i_idx = VEXS.index(u)
            j_idx = VEXS.index(v)

            # Update symmetric cells arcs[i][j] and arcs[j][i] cleanly in place
            new_ij = Text(str(w), font_size=20, color=GREEN_A).move_to(cell_boxes[(i_idx, j_idx)].get_center())
            new_ji = Text(str(w), font_size=20, color=GREEN_A).move_to(cell_boxes[(j_idx, i_idx)].get_center())

            cell_boxes[(i_idx, j_idx)].set_fill(color="#18382c", opacity=1.0).set_stroke(color=GREEN_B, width=2.5)
            cell_boxes[(j_idx, i_idx)].set_fill(color="#18382c", opacity=1.0).set_stroke(color=GREEN_B, width=2.5)

            self.play(
                Create(edge_line),
                FadeIn(w_badge),
                ReplacementTransform(cell_texts[(i_idx, j_idx)], new_ij),
                ReplacementTransform(cell_texts[(j_idx, i_idx)], new_ji),
                run_time=0.45,
            )
            cell_texts[(i_idx, j_idx)] = new_ij
            cell_texts[(j_idx, i_idx)] = new_ji
            self.wait(0.25)

        # <<< BEAT_START: beat_07_completion (phase=D_COMPLETION) >>>
        self.begin_beat(7, "beat_07_completion", auto_evict=True)
        done_cap = Text(BEAT_CAPTIONS["beat_07_completion"], font_size=22, color=GREEN_B)
        self.mount("completion_caption", done_cap, zone_id="Z_TOP_BANNER", role="step_caption", add_to_scene=True)
        for vn, cg in vexs_map.items():
            cg[0].set_stroke(color=GOLD_C, width=2.0)
        self.wait(0.35)
        # <<< BEAT_END: beat_07_completion >>>

        # <<< BEAT_START: beat_08_complexity (phase=E_COMPLEXITY) >>>
        self.begin_beat(8, "beat_08_complexity", auto_evict=True)
        self.evict_entity("code_panel")
        comp_title = Text("算法复杂度总结", font_size=22, color=GREEN_B)
        comp_body = VGroup(
            Text("时间复杂度: O(n² + e·n)", font_size=18, color=WHITE),
            Text("空间复杂度: O(n²)", font_size=18, color=WHITE),
            Text("特点: 无向网矩阵对称", font_size=17, color=TEAL_A),
        ).arrange(DOWN, aligned_edge=LEFT, buff=0.18)
        comp_inner = VGroup(comp_title, comp_body).arrange(DOWN, aligned_edge=LEFT, buff=0.22)
        comp_bg = RoundedRectangle(
            width=comp_inner.width + 0.45,
            height=comp_inner.height + 0.38,
            corner_radius=0.12,
            color=GREEN_C,
            fill_color="#12211b",
            fill_opacity=0.95,
            stroke_width=2.2,
        ).move_to(comp_inner.get_center())
        comp_card = VGroup(comp_bg, comp_inner)
        self.mount("complexity_card", comp_card, zone_id="Z_AUX_PANEL", role="complexity_card", add_to_scene=True)
        self.wait(0.45)
        # <<< BEAT_END: beat_08_complexity >>>
'''


def run_condition_ours(
    evaluator: MVQSEvaluator,
    out_dir: Path,
) -> Tuple[str, LayoutContract, MVQSBreakdown, MVQSBreakdown, Dict[str, Any], int, float]:
    t0 = time.time()
    tokens = DesignTokens(subtitle_safe_zone_height=0.72, min_readable_font_size=16.0)

    agent1 = ScriptPlannerAgent(
        api_key=settings.deepseek_api_key or settings.openrouter_api_key,
        base_url=settings.openrouter_base_url,
        model=settings.reasoning_model,
        use_llm=True,
    )
    agent2 = LayoutPresetAgent(
        api_key=settings.deepseek_api_key or settings.openrouter_api_key,
        base_url=settings.openrouter_base_url,
        model=settings.reasoning_model,
        tokens=tokens,
        enable_manim_probe=True,
        use_llm=True,
    )
    agent4 = OcclusionGuardAgent(
        preset_agent=agent2,
        tokens=tokens,
        in_motion_alphas=(0.25, 0.5, 0.75),
        max_repair_rounds=3,
        api_key=settings.deepseek_api_key or settings.openrouter_api_key,
        base_url=settings.openrouter_base_url,
        model=settings.reasoning_model,
        use_llm_patcher=True,
    )

    plan = build_create_udn_script_plan(agent1)
    contract = agent2.execute(plan)
    init_code = compile_create_udn_contract_scene(plan, contract, class_name="CreateUDNAlgoPaceScene")

    mvqs_init = evaluator.evaluate_scene_code(init_code, scene_class_name="CreateUDNAlgoPaceScene", contract=contract)

    compliance, repair_report = agent4.verify_and_repair(
        plan=plan,
        contract=contract,
        code=init_code,
        scene_class_name="CreateUDNAlgoPaceScene",
    )
    final_code = repair_report.updated_code
    final_contract = repair_report.updated_contract
    mvqs_final = evaluator.evaluate_scene_code(
        final_code, scene_class_name="CreateUDNAlgoPaceScene", contract=final_contract
    )

    (out_dir / "algopace_v03.py").write_text(final_code, encoding="utf-8")
    (out_dir / "algopace_layout_contract.json").write_text(
        json.dumps(final_contract.to_runtime_dict(), indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    meta = {
        "topology": final_contract.topology,
        "layout_satisfiable": final_contract.satisfiable,
        "negotiation_rounds": final_contract.negotiation_rounds,
        "evictions_scheduled": len(final_contract.evictions),
        "compliance_passed": compliance.passed,
        "compliance_errors": compliance.error_messages(),
        "repair_converged": repair_report.converged,
        "repair_rounds": repair_report.rounds_executed,
        "repair_tiers_used": repair_report.tiers_used,
        "repair_actions": [a.model_dump() for a in repair_report.actions],
    }
    total_tokens = agent1.total_tokens + agent2.total_tokens + agent4.total_tokens
    return final_code, final_contract, mvqs_init, mvqs_final, meta, total_tokens, time.time() - t0


def render_video_and_keyframes(scene_file: Path, class_name: str, out_dir: Path) -> Dict[str, Any]:
    """Render the final Manim scene to MP4 and extract 4 representative PNG keyframes."""
    media_dir = out_dir / "manim_media"
    media_dir.mkdir(parents=True, exist_ok=True)
    cmd = [
        sys.executable,
        "-m",
        "manim",
        "-qm",
        "--media_dir",
        str(media_dir),
        str(scene_file),
        class_name,
    ]
    env = dict(os.environ)
    env["PYTHONPATH"] = str(PROJECT_ROOT) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    t0 = time.time()
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, timeout=300)
    render_sec = time.time() - t0
    if proc.returncode != 0:
        return {"rendered": False, "error": proc.stderr[-800:], "render_sec": round(render_sec, 2)}

    mp4s = list(media_dir.rglob(f"{class_name}.mp4"))
    if not mp4s:
        return {"rendered": False, "error": "MP4 not found after render", "render_sec": round(render_sec, 2)}
    video_path = mp4s[0]

    # Extract 4 evenly spaced keyframes using ffmpeg for direct visual inspection
    kf_dir = out_dir / "keyframes"
    kf_dir.mkdir(parents=True, exist_ok=True)
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(video_path)],
        capture_output=True, text=True, timeout=20,
    )
    dur = float(probe.stdout.strip()) if probe.returncode == 0 and probe.stdout.strip() else 4.0
    stamps = [max(0.1, dur * r) for r in (0.05, 0.28, 0.68, 0.94)]
    keyframe_paths: List[str] = []
    for idx, ts in enumerate(stamps, start=1):
        img_path = kf_dir / f"keyframe_{idx:02d}_t{ts:.1f}s.png"
        subprocess.run(
            ["ffmpeg", "-y", "-ss", f"{ts:.2f}", "-i", str(video_path), "-frames:v", "1", str(img_path)],
            capture_output=True, timeout=20,
        )
        if img_path.exists():
            keyframe_paths.append(str(img_path))

    return {
        "rendered": True,
        "video_path": str(video_path),
        "duration_sec": round(dur, 2),
        "render_sec": round(render_sec, 2),
        "keyframes": keyframe_paths,
    }


def main() -> None:
    out_dir = PROJECT_ROOT / "output" / "experiments" / "create_udn_mvqs"
    out_dir.mkdir(parents=True, exist_ok=True)

    tokens = DesignTokens(subtitle_safe_zone_height=0.72)
    evaluator = MVQSEvaluator(tokens=tokens)
    llm = _DeepSeekHelperAgent(
        api_key=settings.deepseek_api_key or settings.openrouter_api_key or "",
        base_url=settings.openrouter_base_url,
        model=settings.reasoning_model,
    )

    print("=== [1/4] Running Condition 1: RAW Baseline (DeepSeek direct Manim) ===")
    raw_code, mvqs_raw, tok_raw, sec_raw = run_condition_raw(llm, evaluator, out_dir)
    print(f"RAW Baseline -> MVQS={mvqs_raw.mvqs:.2f} (S_sp={mvqs_raw.s_sp:.2f}, S_ly={mvqs_raw.s_ly:.2f}, S_ed={mvqs_raw.s_ed:.2f}, ST={mvqs_raw.spatiotemporal_score:.2f}, ok={mvqs_raw.execution_ok})")

    print("=== [2/4] Running Condition 2: SGA-Style (RAW + 1-round MSV Patch) ===")
    sga_code, mvqs_sga, tok_sga, sec_sga = run_condition_sga(llm, raw_code, mvqs_raw, evaluator, out_dir)
    print(f"SGA-Style    -> MVQS={mvqs_sga.mvqs:.2f} (S_sp={mvqs_sga.s_sp:.2f}, S_ly={mvqs_sga.s_ly:.2f}, S_ed={mvqs_sga.s_ed:.2f}, ST={mvqs_sga.spatiotemporal_score:.2f}, ok={mvqs_sga.execution_ok})")

    print("=== [3/4] Running Condition 3: AlgoPace v0.3 (Ours, 4-Agent Spatiotemporal) ===")
    ours_code, ours_contract, mvqs_ours_init, mvqs_ours_final, ours_meta, tok_ours, sec_ours = run_condition_ours(evaluator, out_dir)
    print(f"Ours (Init)  -> MVQS={mvqs_ours_init.mvqs:.2f} (S_sp={mvqs_ours_init.s_sp:.2f}, S_ly={mvqs_ours_init.s_ly:.2f}, S_ed={mvqs_ours_init.s_ed:.2f}, ST={mvqs_ours_init.spatiotemporal_score:.2f})")
    print(f"Ours (Final) -> MVQS={mvqs_ours_final.mvqs:.2f} (S_sp={mvqs_ours_final.s_sp:.2f}, S_ly={mvqs_ours_final.s_ly:.2f}, S_ed={mvqs_ours_final.s_ed:.2f}, ST={mvqs_ours_final.spatiotemporal_score:.2f})")

    print("=== [4/4] Rendering Final CreateUDN Animation Video & Extracting Keyframes ===")
    render_info = render_video_and_keyframes(out_dir / "algopace_v03.py", "CreateUDNAlgoPaceScene", out_dir)
    print("Render result:", json.dumps(render_info, ensure_ascii=False))

    results = {
        "algorithm": "CreateUDN (邻接矩阵创建无向网 AMGraph)",
        "backbone": settings.reasoning_model,
        "endpoint": settings.openrouter_base_url,
        "conditions": {
            "RAW_Baseline": {**mvqs_raw.to_dict(), "tokens": tok_raw, "elapsed_sec": round(sec_raw, 2)},
            "SGA_Style_1Round": {**mvqs_sga.to_dict(), "tokens": tok_sga, "elapsed_sec": round(sec_sga, 2)},
            "AlgoPace_v03_PreRepair": {**mvqs_ours_init.to_dict()},
            "AlgoPace_v03_Final": {
                **mvqs_ours_final.to_dict(),
                "tokens": tok_ours,
                "elapsed_sec": round(sec_ours, 2),
                "pipeline_meta": ours_meta,
            },
        },
        "render": render_info,
    }
    (out_dir / "mvqs_comparison.json").write_text(
        json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print(f"\nSaved full JSON report to: {out_dir / 'mvqs_comparison.json'}")


if __name__ == "__main__":
    main()
