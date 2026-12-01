"""Full `codetest`-Grade Narrated Lecture Generator & MVQS Verifier for C++ `CreateUDN`.

Combines:
  - Agent 1 (`ScriptPlannerAgent` + DeepSeek `deepseek-chat` + Route-3 `TrackedGraph`/`TrackedArray`)
    for deep pedagogical narration covering EVERY part of the user's C++ code:
      Phase A: Title + 4-City Highway Intuitive Analogy (undirected symmetry & ∞)
      Phase B: `AMGraph` struct & `#define MVNum / OK / MaxInt` memory layout walkthrough
      Phase C: Complete faithful 22-line `LocateVex` + `CreateUDN` line-by-line walkthrough
               with sliding yellow code pointer, live variable monitor, animated `LocateVex`
               scanning pointer on `G.vexs[]`, undirected graph `G`, 4×4 `G.arcs`, and `main()` output
      Phase D/E: Time `O(n² + e·n)` & Space `O(n²)` complexity derivation tied directly to the loops
  - Agent 2 (`LayoutPresetAgent`) solving mathematically disjoint Zones strictly above
    `y = -2.65` (2-line Chinese subtitle safe zone) and clear of the top-right brand logo
  - Agent 3 (`LayoutContractSceneMixin` + `AlgoPaceNarrationMixin` + `EdgeTTSService`)
  - Agent 4 (`OcclusionGuardAgent` + exact SGA `MVQSEvaluator`) verifying ZERO resting overlaps,
    ZERO in-motion collisions, ZERO out-of-bounds, ZERO logo collisions, and ZERO subtitle intrusions
    BEFORE rendering the final narrated MP4 + burning hard Chinese subtitles!
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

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
from layout.runtime import render_layout_contract_block, update_layout_contract_in_code
from layout.tracked_structures import run_tracked_script


EXAMPLE_VEXS = ["A", "B", "C", "D"]
EXAMPLE_EDGES: List[Tuple[str, str, int]] = [
    ("A", "B", 5),
    ("A", "C", 2),
    ("B", "C", 1),
    ("B", "D", 4),
    ("C", "D", 7),
]

STRUCT_CPP_LINES = [
    "#define MVNum 10",
    "#define OK 1",
    "#define MaxInt numeric_limits<int>::max()",
    "typedef struct {",
    "    char vexs[MVNum];",
    "    int arcs[MVNum][MVNum];",
    "    int vexnum, arcnum;",
    "} AMGraph;",
]

FULL_WALKTHROUGH_CPP_LINES = [
    "int LocateVex(AMGraph G, char v) {",
    "    for (int i = 0; i < G.vexnum; ++i)",
    "        if (G.vexs[i] == v) return i;",
    "    return -1;",
    "}",
    "int CreateUDN(AMGraph &G) {",
    "    cin >> G.vexnum >> G.arcnum;",
    "    for (int i = 0; i < G.vexnum; ++i)",
    "        cin >> G.vexs[i];",
    "    for (int i = 0; i < G.vexnum; ++i)",
    "        for (int j = 0; j < G.vexnum; ++j)",
    "            G.arcs[i][j] = MaxInt;",
    "    char v1, v2; int w;",
    "    for (int k = 0; k < G.arcnum; ++k) {",
    "        cin >> v1 >> v2 >> w;",
    "        int i = LocateVex(G, v1);",
    "        int j = LocateVex(G, v2);",
    "        G.arcs[i][j] = w;",
    "        G.arcs[j][i] = w;",
    "    }",
    "    return OK;",
    "}",
]

# Default high-craft pedagogical Chinese script (enriched via DeepSeek Agent 1 when API key is available)
DEFAULT_LECTURE_SCRIPT: Dict[str, str] = {
    "opening_analogy": (
        "大家好！今天我们逐行拆解 C++ 中采用邻接矩阵表示法创建无向网的算法 CreateUDN。"
        "先看一个直观的生活类比：假设有 A、B、C、D 四座城市，城市之间的双向公路带有里程权值。"
        "我们可以用一张 4×4 的距离对照表来记录它们，没有直达公路的两城之间记作无穷大 ∞。"
    ),
    "analogy_symmetry": (
        "由于无向网中的每条边都是双向互通的，比如城市 A 到 B 距离为 5，那么 B 到 A 同样为 5。"
        "因此这张邻接矩阵关于主对角线完全对称，这就是无向网存储的核心特征。"
    ),
    "struct_macros": (
        "下面进入代码实现。程序开头先定义了三个关键宏：MVNum 规定最大顶点数为 10，OK 表示操作成功返回 1，"
        "而 MaxInt 取整型最大值，用来在内存中代表无穷大 ∞，避免和真实边权 0 产生混淆。"
    ),
    "struct_fields": (
        "结构体 AMGraph 包含四个核心成员：一维字符数组 vexs 保存所有顶点名称；二维整型数组 arcs 作为邻接矩阵保存边的权值；"
        "vexnum 与 arcnum 分别记录当前图的实际顶点数和总边数。"
    ),
    "code_overview": (
        "接下来看左侧完整核心代码，它由两个函数协同完成：上方是辅助定位函数 LocateVex，负责根据顶点字符查找数组下标；"
        "下方是建网主函数 CreateUDN，注意参数 AMGraph &G 使用了引用传递，确保修改直接作用于外部图对象。"
    ),
    "read_counts": (
        "第 1 步执行 cin >> G.vexnum >> G.arcnum。我们输入样例数据：4 个顶点、5 条边，"
        "右侧变量栏立即记录 vexnum = 4，arcnum = 5，确定后续循环的边界。"
    ),
    "read_vexs": (
        "第 2 步进入第一个 for 循环，从 i = 0 到 3 依次执行 cin >> G.vexs[i]。"
        "顶点字符 A、B、C、D 被顺序存入底部的顶点表 vexs[]，右侧无向网中同时建立这 4 个孤立顶点。"
    ),
    "init_arcs": (
        "第 3 步是两层嵌套循环，遍历全部 4×4 共 16 个单元，统一执行 G.arcs[i][j] = MaxInt。"
        "此时所有顶点之间尚未连边，邻接矩阵全部初始化为无穷大 ∞，为后续填权做好准备。"
    ),
    "edge_loop_intro": (
        "第 4 步声明临时变量 v1、v2 和 w，开启循环次数为 arcnum = 5 的构边循环。"
        "每一轮读入一条边的两个端点字符和权值，再把字符转换成矩阵下标并写入权值。"
    ),
    "edge1_read": (
        "第 1 条边，k = 0，执行 cin >> v1 >> v2 >> w，读入端点 A、B 以及权值 5。"
    ),
    "edge1_locate_v1": (
        "接着调用 LocateVex(G, 'A')。代码指针跳转进 LocateVex 的 for 循环，扫描底部顶点表："
        "第 0 号单元 vexs[0] 恰好等于 A，匹配成功，立即返回下标 i = 0。"
    ),
    "edge1_locate_v2": (
        "继续调用 LocateVex(G, 'B')。扫描指针先检查 vexs[0] 是 A 不匹配，再后移到 vexs[1] 找到 B，返回下标 j = 1。"
    ),
    "edge1_fill_ij": (
        "拿到 i = 0、j = 1 后，执行 G.arcs[0][1] = 5，在无向网中连接边 A-B 并标出权值 5，同时更新矩阵第 0 行第 1 列。"
    ),
    "edge1_fill_ji": (
        "紧接着执行关键的对称语句 G.arcs[1][0] = 5，把权值同步写入第 1 行第 0 列，保证无向边在矩阵中双向一致。"
    ),
    "edge2_locate": (
        "第 2 条边，k = 1，读入 A、C 和权值 2。调用 LocateVex 查得 A 在下标 0，查 C 时指针顺序扫过 0、1、2 命中下标 2，得到 i = 0、j = 2。"
    ),
    "edge2_fill": (
        "随后执行两条赋值语句：G.arcs[0][2] = 2 与对称的 G.arcs[2][0] = 2，无向网连上边 A-C，矩阵对称位置同步更新。"
    ),
    "edge3_bc": (
        "第 3 条边，k = 2，读入 B、C、权值 1。LocateVex 定位下标 i = 1、j = 2，连接边 B-C，对称填入 G.arcs[1][2] 和 G.arcs[2][1] 为 1。"
    ),
    "edge4_bd": (
        "第 4 条边，k = 3，读入 B、D、权值 4。定位得到 i = 1、j = 3，连接边 B-D，并将 G.arcs[1][3] 与 G.arcs[3][1] 同时置为 4。"
    ),
    "edge5_cd": (
        "最后第 5 条边，k = 4，读入 C、D、权值 7。定位得到 i = 2、j = 3，连接边 C-D，对称写入 G.arcs[2][3] 与 G.arcs[3][2] 为 7。"
    ),
    "return_and_main": (
        "五条边全部录入完毕，循环结束，CreateUDN 执行 return OK 返回 1。"
        "回到 main 函数双层循环输出整个矩阵时，遇到 MaxInt 就打印 ∞，否则打印权值，可以看到结果关于主对角线严格对称。"
    ),
    "complexity_summary": (
        "最后总结算法复杂度。初始化邻接矩阵的双层循环耗时 O(n²)；录入 e 条边时，每条边调用两次顺序查找 LocateVex 耗时 O(n)，"
        "合计 O(e·n)，因此总时间复杂度为 O(n² + e·n)。空间复杂度由二维数组 arcs 决定，为 O(n²)，非常适合边数较多的稠密无向网。"
    ),
}


def enrich_lecture_script_with_deepseek(agent1: ScriptPlannerAgent) -> Dict[str, str]:
    """Use DeepSeek (Agent 1) to polish key pedagogical narrations while keeping factual exactness."""
    script = dict(DEFAULT_LECTURE_SCRIPT)
    if not agent1.use_llm:
        return script

    keys_to_polish = [
        "opening_analogy",
        "struct_fields",
        "init_arcs",
        "edge1_fill_ji",
        "return_and_main",
        "complexity_summary",
    ]
    subset = {k: script[k] for k in keys_to_polish}
    try:
        resp = agent1._call_llm_structured(
            system_prompt=(
                "You are Agent 1 (Chinese Algorithm Lecture Script Planner). Polish the provided "
                "Chinese teaching narration segments for C++ `CreateUDN` (AMGraph + LocateVex) so they "
                "sound vivid, authoritative, and easy to follow like a top university data-structures lecture. "
                "STRICT RULES:\n"
                "1. Keep EVERY exact C++ identifier, number, and index (`A,B,C,D`, `vexnum=4`, `arcnum=5`, "
                "`G.arcs[0][1]`, `G.arcs[1][0]`, `MaxInt`, `∞`, `O(n² + e·n)`, `O(n²)`) factually unchanged.\n"
                "2. Keep each segment concise (45-85 Chinese characters).\n"
                "3. Return valid JSON containing ONLY the same keys."
            ),
            user_message=json.dumps({"segments": subset}, ensure_ascii=False),
            temperature=0.35,
            max_retries=2,
        )
        polished = resp.get("segments", resp) if isinstance(resp, dict) else {}
        if isinstance(polished, dict):
            for k in keys_to_polish:
                val = polished.get(k)
                if isinstance(val, str) and 25 <= len(val.strip()) <= 140:
                    script[k] = val.strip()
    except Exception as exc:
        print(f"[Agent 1] DeepSeek lecture polish fallback: {exc}")
    return script


def build_full_lecture_plan(agent1: ScriptPlannerAgent) -> Tuple[AlgorithmScriptPlan, Dict[str, str]]:
    """Agent 1: Execute exact Route-3 Tracked trace + build full multi-phase spatiotemporal plan."""
    tracked_py = f"""
vexs = TrackedArray({EXAMPLE_VEXS!r}, recorder, structure_id="vexs_array", code_line=8)
g = TrackedGraph(recorder, structure_id="udn_graph")
for v in {EXAMPLE_VEXS!r}:
    g.visit(v, note=f"读入顶点 {{v}}", code_line=8)
for u, v, w in {EXAMPLE_EDGES!r}:
    g.add_edge(u, v, weight=w, code_line=18)
"""
    trace = run_tracked_script(
        tracked_py,
        algorithm_name="邻接矩阵创建无向网 CreateUDN（完整精讲版）",
        input_summary="vexnum=4, arcnum=5, vexs=['A','B','C','D'], 5条带权无向边",
        code_lines=FULL_WALKTHROUGH_CPP_LINES,
    )
    narration_script = enrich_lecture_script_with_deepseek(agent1)

    # Canonical entities across all 5 phases (with clean non-overlapping life intervals for time multiplexing!)
    entities: List[EntitySpec] = [
        # Top banner entities (time-multiplexed in Z_TOP_BANNER, strictly clear of right logo)
        EntitySpec(
            entity_id="banner_opening",
            role=SemanticRole.TITLE,
            structure=DataStructureSpec(kind=StructureKind.TEXT, longest_text="邻接矩阵创建无向网 CreateUDN", font_size=30.0),
            priority=4,
        ),
        EntitySpec(
            entity_id="banner_struct",
            role=SemanticRole.STEP_CAPTION,
            structure=DataStructureSpec(kind=StructureKind.TEXT, longest_text="一、AMGraph 结构体与常量定义", font_size=26.0),
            priority=4,
        ),
        EntitySpec(
            entity_id="banner_code_init",
            role=SemanticRole.STEP_CAPTION,
            structure=DataStructureSpec(kind=StructureKind.TEXT, longest_text="二、读入顶点数与顶点表，初始化矩阵为 ∞", font_size=24.0),
            priority=4,
        ),
        EntitySpec(
            entity_id="banner_code_edges",
            role=SemanticRole.STEP_CAPTION,
            structure=DataStructureSpec(kind=StructureKind.TEXT, longest_text="三、LocateVex 定位下标并对称写入边权", font_size=24.0),
            priority=4,
        ),
        EntitySpec(
            entity_id="banner_done",
            role=SemanticRole.STEP_CAPTION,
            structure=DataStructureSpec(kind=StructureKind.TEXT, longest_text="四、return OK 与 main() 矩阵对称性验证", font_size=24.0),
            priority=4,
        ),
        EntitySpec(
            entity_id="banner_complexity",
            role=SemanticRole.STEP_CAPTION,
            structure=DataStructureSpec(kind=StructureKind.TEXT, longest_text="五、时空复杂度推导与核心特性总结", font_size=24.0),
            priority=4,
        ),
        # Phase A Analogy entities (time-multiplexed in Z_AUX_PANEL & Z_PRIMARY, evicted before Phase B)
        EntitySpec(
            entity_id="analogy_card",
            role=SemanticRole.AUX_PANEL,
            structure=DataStructureSpec(
                kind=StructureKind.CODE,
                code_lines=[
                    "生活类比：城市双向公路网",
                    "• 顶点 = 城市 (A, B, C, D)",
                    "• 边权 = 双向公路里程",
                    "• 无直达路 = 无穷大 ∞",
                    "• 无向对称: dist(A,B)=dist(B,A)",
                ],
                longest_text="• 无向对称: dist(A,B)=dist(B,A)",
                font_size=18.0,
            ),
            priority=4,
        ),
        EntitySpec(
            entity_id="analogy_visual",
            role=SemanticRole.PRIMARY_STRUCTURE,
            structure=DataStructureSpec(
                kind=StructureKind.COMPOSITE,
                stack_axis="horizontal",
                children=[
                    DataStructureSpec(kind=StructureKind.GRAPH, graph_nodes=EXAMPLE_VEXS, graph_edges=[("A", "B"), ("A", "C"), ("B", "D")]),
                    DataStructureSpec(kind=StructureKind.GRID, rows=5, cols=5),
                ],
            ),
            priority=5,
        ),
        # Phase B Struct entities (time-multiplexed in Z_AUX_PANEL & Z_PRIMARY, evicted before Phase C)
        EntitySpec(
            entity_id="struct_card",
            role=SemanticRole.CODE_PANEL,
            structure=DataStructureSpec(
                kind=StructureKind.CODE,
                code_lines=STRUCT_CPP_LINES,
                longest_text=max(STRUCT_CPP_LINES, key=len),
                font_size=14.0,
            ),
            priority=4,
        ),
        EntitySpec(
            entity_id="struct_diagram",
            role=SemanticRole.PRIMARY_STRUCTURE,
            structure=DataStructureSpec(
                kind=StructureKind.GRID,
                rows=4,
                cols=5,
            ),
            priority=5,
        ),
        # Phase C-E Main Walkthrough entities
        EntitySpec(
            entity_id="code_panel",
            role=SemanticRole.CODE_PANEL,
            structure=DataStructureSpec(
                kind=StructureKind.CODE,
                code_lines=FULL_WALKTHROUGH_CPP_LINES,
                longest_text="    for (int i = 0; i < G.vexnum; ++i)     ",
                font_size=12.0,
            ),
            priority=5,
        ),
        EntitySpec(
            entity_id="amgraph_visual",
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
                    DataStructureSpec(kind=StructureKind.GRID, rows=5, cols=5),
                ],
            ),
            priority=5,
        ),
        EntitySpec(
            entity_id="vexs_array",
            role=SemanticRole.OUTPUT_ROW,
            structure=DataStructureSpec(
                kind=StructureKind.ARRAY,
                count=len(EXAMPLE_VEXS),
                longest_text="[0] A",
                has_indices=True,
            ),
            priority=4,
        ),
        EntitySpec(
            entity_id="locate_scan_ptr",
            role=SemanticRole.POINTER,
            parent_id="vexs_array",
            structure=DataStructureSpec(
                kind=StructureKind.POINTER,
                longest_text="i",
            ),
            priority=3,
        ),
        EntitySpec(
            entity_id="complexity_card",
            role=SemanticRole.COMPLEXITY_CARD,
            structure=DataStructureSpec(
                kind=StructureKind.CODE,
                code_lines=[
                    "时间复杂度推导：",
                    "• 矩阵初始化双循环: O(n²)",
                    "• e 条边 × LocateVex: O(e·n)",
                    "• 总时间: O(n² + e·n)",
                    "空间复杂度：O(n²)",
                    "适用场景：稠密无向网",
                ],
                longest_text="• e 条边 × LocateVex: O(e·n)",
                font_size=16.0,
            ),
            priority=4,
        ),
    ]

    beats: List[ScriptBeat] = [
        # Phase A: Analogy
        ScriptBeat(
            beat_index=0,
            beat_id="beat_00_analogy",
            phase="A_ANALOGY",
            narration=narration_script["opening_analogy"] + " " + narration_script["analogy_symmetry"],
            caption_text="邻接矩阵创建无向网 CreateUDN",
            introduced_entity_ids=["banner_opening", "analogy_card", "analogy_visual"],
            active_entity_ids=["banner_opening", "analogy_card", "analogy_visual"],
        ),
        # Phase B: Struct Definition
        ScriptBeat(
            beat_index=1,
            beat_id="beat_01_struct",
            phase="B_STRUCT",
            narration=narration_script["struct_macros"] + " " + narration_script["struct_fields"],
            caption_text="一、AMGraph 结构体与常量定义",
            introduced_entity_ids=["banner_struct", "struct_card", "struct_diagram"],
            removed_entity_ids=["banner_opening", "analogy_card", "analogy_visual"],
            active_entity_ids=["banner_struct", "struct_card", "struct_diagram"],
        ),
        # Phase C1: Code overview + counts + vexs + init
        ScriptBeat(
            beat_index=2,
            beat_id="beat_02_code_init",
            phase="C_INIT",
            narration=narration_script["code_overview"] + " " + narration_script["read_counts"] + " " + narration_script["read_vexs"] + " " + narration_script["init_arcs"],
            caption_text="二、读入顶点数与顶点表，初始化矩阵为 ∞",
            introduced_entity_ids=["banner_code_init", "code_panel", "amgraph_visual", "vexs_array"],
            removed_entity_ids=["banner_struct", "struct_card", "struct_diagram"],
            active_entity_ids=["banner_code_init", "code_panel", "amgraph_visual", "vexs_array"],
            highlight_code_line=11,
        ),
        # Phase C2: Edges with LocateVex
        ScriptBeat(
            beat_index=3,
            beat_id="beat_03_edges_trace",
            phase="C_EDGES",
            narration=narration_script["edge_loop_intro"] + " " + narration_script["edge1_locate_v1"],
            caption_text="三、LocateVex 定位下标并对称写入边权",
            introduced_entity_ids=["banner_code_edges"],
            removed_entity_ids=["banner_code_init"],
            active_entity_ids=["banner_code_edges", "code_panel", "amgraph_visual", "vexs_array"],
            highlight_code_line=17,
        ),
        # Phase D: Return OK & main() verification
        ScriptBeat(
            beat_index=4,
            beat_id="beat_04_return_main",
            phase="D_COMPLETION",
            narration=narration_script["return_and_main"],
            caption_text="四、return OK 与 main() 矩阵对称性验证",
            introduced_entity_ids=["banner_done"],
            removed_entity_ids=["banner_code_edges"],
            active_entity_ids=["banner_done", "code_panel", "amgraph_visual", "vexs_array"],
            highlight_code_line=20,
        ),
        # Phase E: Complexity summary (code_panel exits -> complexity_card enters Z_AUX_PANEL)
        ScriptBeat(
            beat_index=5,
            beat_id="beat_05_complexity",
            phase="E_COMPLEXITY",
            narration=narration_script["complexity_summary"],
            caption_text="五、时空复杂度推导与核心特性总结",
            introduced_entity_ids=["banner_complexity", "complexity_card"],
            removed_entity_ids=["banner_done", "code_panel"],
            active_entity_ids=["banner_complexity", "complexity_card", "amgraph_visual", "vexs_array"],
        ),
    ]

    plan = AlgorithmScriptPlan(
        algorithm_name="邻接矩阵创建无向网 CreateUDN（完整精讲版）",
        target_language="Chinese",
        overview_sentences=[narration_script["opening_analogy"]],
        trace=trace,
        entities=entities,
        beats=beats,
        motions=[],
        pseudocode_lines=FULL_WALKTHROUGH_CPP_LINES,
        complexity_summary="时间复杂度 O(n² + e·n)，空间复杂度 O(n²)",
    )
    plan = normalize_entity_ids(plan)
    plan = compute_entity_lifecycles(plan)
    return plan, narration_script


def compile_full_lecture_scene(
    plan: AlgorithmScriptPlan,
    contract: LayoutContract,
    narration_script: Dict[str, str],
    class_name: str = "CreateUDNAlgoPaceLecture",
) -> str:
    """Agent 3: Compile a full `codetest`-grade narrated Manim VoiceoverScene governed by `LAYOUT_CONTRACT`."""
    contract_block = render_layout_contract_block(contract)
    entity_ids = [e.entity_id for e in plan.entities]
    beat_ids = [b.beat_id for b in plan.beats]

    return f'''# coding=utf-8
"""Full `codetest`-Grade Narrated Lecture for C++ `CreateUDN` (AlgoPace v0.3).

Features:
  - VoiceoverScene + EdgeTTSService (`zh-CN-YunxiNeural`) + 2-line wrapped Chinese subtitles
    strictly reserved below y = -2.65
  - Top-right brand logo (`resource/Pitcure/front.png`) clear of Z_TOP_BANNER
  - Mathematically verified Agent 2 `LAYOUT_CONTRACT` & runtime `LayoutContractSceneMixin`
  - Complete faithful C++ `AMGraph` + `LocateVex` + `CreateUDN` line-by-line walkthrough
"""

import json
import warnings
import numpy as np
from manim import *

warnings.filterwarnings("ignore", message="pkg_resources is deprecated.*", category=UserWarning)

try:
    from manim_voiceover import VoiceoverScene
    from generation.tts.edge_service import EdgeTTSService
except Exception:
    class _SilentTracker:
        duration = 0.4

    class _SilentVO:
        def __enter__(self):
            return _SilentTracker()

        def __exit__(self, exc_type, exc, tb):
            return False

    class VoiceoverScene(Scene):
        def set_speech_service(self, *args, **kwargs):
            pass

        def voiceover(self, text="", subcaption=None, **kwargs):
            return _SilentVO()

        def add_subcaption(self, *args, **kwargs):
            pass

    class EdgeTTSService:
        def __init__(self, *args, **kwargs):
            pass

from layout.runtime import LayoutContractSceneMixin
from layout.narration_support import (
    AlgoPaceNarrationMixin,
    CodePointerController,
    build_code_walkthrough_panel,
)

{contract_block}

ENTITY_MANIFEST = {json.dumps(entity_ids, ensure_ascii=False)}
BEAT_MANIFEST = {json.dumps(beat_ids, ensure_ascii=False)}
VEXS = {json.dumps(EXAMPLE_VEXS, ensure_ascii=False)}
EDGES = {json.dumps(EXAMPLE_EDGES, ensure_ascii=False)}
STRUCT_LINES = {json.dumps(STRUCT_CPP_LINES, ensure_ascii=False)}
FULL_CPP_LINES = {json.dumps(FULL_WALKTHROUGH_CPP_LINES, ensure_ascii=False)}
SCRIPT = {json.dumps(narration_script, ensure_ascii=False, indent=2)}


class {class_name}(AlgoPaceNarrationMixin, LayoutContractSceneMixin, VoiceoverScene):
    """AlgoPace v0.3 Full `codetest`-Grade Teaching Video for C++ CreateUDN."""

    LAYOUT_CONTRACT = LAYOUT_CONTRACT

    # ------------------------------------------------------------------
    # Phase A helpers: Intuitive 4-City Highway Analogy
    # ------------------------------------------------------------------
    def _build_analogy_card(self):
        title = Text("生活类比：城市双向公路网", font="Microsoft YaHei", font_size=22, color="#8be9fd", weight=BOLD)
        bullets = VGroup(
            Text("• 顶点 (Vertex)：代表 A、B、C、D 四座城市", font="Microsoft YaHei", font_size=17, color=WHITE),
            Text("• 边权 (Weight)：代表双向公路里程数", font="Microsoft YaHei", font_size=17, color=WHITE),
            Text("• 无直达公路：记为无穷大 ∞ (MaxInt)", font="Microsoft YaHei", font_size=17, color="#ffd166"),
            Text("• 无向网对称性：dist(A, B) == dist(B, A)", font="Microsoft YaHei", font_size=17, color="#80ed99"),
            Text("• 目标：把图结构转化为二维数组存储", font="Microsoft YaHei", font_size=17, color="#cbd5e1"),
        ).arrange(DOWN, aligned_edge=LEFT, buff=0.22)
        inner = VGroup(title, bullets).arrange(DOWN, aligned_edge=LEFT, buff=0.28)
        bg = RoundedRectangle(
            width=inner.width + 0.48,
            height=inner.height + 0.44,
            corner_radius=0.14,
            color="#3b82f6",
            fill_color="#111b2b",
            fill_opacity=0.94,
            stroke_width=2.0,
        ).move_to(inner.get_center())
        return VGroup(bg, inner)

    def _build_analogy_visual(self):
        # Left: 4 cities with sample symmetric highways
        coords = {{
            "A": np.array([-1.25,  0.90, 0.0]),
            "B": np.array([ 1.25,  0.90, 0.0]),
            "C": np.array([-1.25, -0.90, 0.0]),
            "D": np.array([ 1.25, -0.90, 0.0]),
        }}
        city_nodes = {{}}
        nodes_grp = VGroup()
        for name, pt in coords.items():
            circ = Circle(radius=0.36, color="#60a5fa", fill_color="#172554", fill_opacity=1.0, stroke_width=3)
            lbl = Text(name, font="Microsoft YaHei", font_size=24, color=WHITE, weight=BOLD).move_to(circ.get_center())
            ng = VGroup(circ, lbl).move_to(pt)
            city_nodes[name] = ng
            nodes_grp.add(ng)

        edges_grp = VGroup()
        sample_roads = [("A", "B", 5, UP * 0.24), ("A", "C", 2, LEFT * 0.26), ("B", "D", 4, RIGHT * 0.26)]
        for u, v, w, off in sample_roads:
            pu, pv = coords[u], coords[v]
            vec = pv - pu
            unit = vec / float(np.linalg.norm(vec))
            ln = Line(pu + unit * 0.36, pv - unit * 0.36, color="#34d399", stroke_width=3.5)
            wt = Text(f"{{w}} km", font="Microsoft YaHei", font_size=15, color="#ffd166").move_to(0.5 * (pu + pv) + off)
            edges_grp.add(ln, wt)

        # Invisible safety pad frame keeps outer labels inside composite bbox
        g_content = VGroup(edges_grp, nodes_grp)
        g_title = Text("城市双向公路图", font="Microsoft YaHei", font_size=20, color="#93c5fd")
        g_title.next_to(g_content, UP, buff=0.22)
        g_panel = VGroup(g_title, g_content)

        # Right: symmetric distance table highlighting (A,B)=5 and (B,A)=5
        cell_sz = 0.56
        tbl_grp = VGroup()
        sym_boxes = []
        vals = [
            ["∞", "5", "2", "∞"],
            ["5", "∞", "∞", "4"],
            ["2", "∞", "∞", "∞"],
            ["∞", "4", "∞", "∞"],
        ]
        for j, vn in enumerate(VEXS):
            tbl_grp.add(Text(vn, font="Consolas", font_size=17, color="#fde68a").move_to([(j + 1) * cell_sz, 0, 0]))
        for i, vn in enumerate(VEXS):
            tbl_grp.add(Text(vn, font="Consolas", font_size=17, color="#fde68a").move_to([0, -(i + 1) * cell_sz, 0]))
            for j in range(4):
                is_ab = (i, j) in {{(0, 1), (1, 0)}}
                sq = Square(
                    side_length=cell_sz * 0.93,
                    color="#fbbf24" if is_ab else "#475569",
                    fill_color="#3b2f0b" if is_ab else "#1b2230",
                    fill_opacity=1.0,
                    stroke_width=2.4 if is_ab else 1.5,
                ).move_to([(j + 1) * cell_sz, -(i + 1) * cell_sz, 0])
                tx = Text(
                    vals[i][j],
                    font="Consolas",
                    font_size=18,
                    color="#fde047" if is_ab else ("#80ed99" if vals[i][j] != "∞" else "#94a3b8"),
                ).move_to(sq.get_center())
                if is_ab:
                    sym_boxes.append(sq)
                tbl_grp.add(sq, tx)

        t_title = Text("对称距离对照表", font="Microsoft YaHei", font_size=20, color="#5eead4")
        t_title.next_to(tbl_grp, UP, buff=0.22)
        t_panel = VGroup(t_title, tbl_grp)

        arrow = Arrow(LEFT * 0.45, RIGHT * 0.45, color="#fbbf24", stroke_width=4, max_tip_length_to_length_ratio=0.35)
        composite = VGroup(g_panel, arrow, t_panel).arrange(RIGHT, buff=0.45)
        return composite, sym_boxes

    # ------------------------------------------------------------------
    # Phase B helpers: AMGraph Struct & Memory Diagram
    # ------------------------------------------------------------------
    def _build_struct_diagram(self):
        hdr = Text("AMGraph 结构体内存组成", font="Microsoft YaHei", font_size=21, color="#5eead4", weight=BOLD)
        rows = [
            ("vexs[MVNum]", "一维字符数组", "顺序存放顶点名称 'A','B','C','D'", "#f59e0b"),
            ("arcs[MVNum][MVNum]", "二维整型矩阵", "存放边权值 w，无边处填 MaxInt (∞)", "#10b981"),
            ("vexnum", "整型 int", "当前图中的实际顶点数 (如 4)", "#60a5fa"),
            ("arcnum", "整型 int", "当前图中的实际边数 (如 5)", "#a78bfa"),
        ]
        cards = VGroup()
        card_bgs = []
        for field_name, ftype, desc, accent in rows:
            t1 = Text(field_name, font="Consolas", font_size=16, color=accent, weight=BOLD)
            t2 = Text(f"[{{ftype}}]  {{desc}}", font="Microsoft YaHei", font_size=15, color=WHITE)
            line = VGroup(t1, t2).arrange(DOWN, aligned_edge=LEFT, buff=0.07)
            box = RoundedRectangle(
                width=6.6,
                height=0.84,
                corner_radius=0.10,
                color=accent,
                fill_color="#141c28",
                fill_opacity=0.95,
                stroke_width=1.8,
            )
            line.next_to(box.get_left(), RIGHT, buff=0.22)
            card = VGroup(box, line)
            card_bgs.append(box)
            cards.add(card)
        cards.arrange(DOWN, buff=0.18)
        hdr.next_to(cards, UP, buff=0.22)
        return VGroup(hdr, cards), card_bgs

    # ------------------------------------------------------------------
    # Phase C-E helpers: Live Variable Bar + Graph G + 4x4 Matrix + vexs[]
    # ------------------------------------------------------------------
    def _build_main_walkthrough_visual(self):
        # 1. Fixed-width Live Variable Monitor Bar (top strip of Z_PRIMARY)
        var_specs = [
            ("vexnum", "?"),
            ("arcnum", "?"),
            ("k", "-"),
            ("v1", "-"),
            ("v2", "-"),
            ("w", "-"),
            ("i", "-"),
            ("j", "-"),
        ]
        var_slots = {{}}
        var_val_mobs = {{}}
        pills = VGroup()
        for vname, init_val in var_specs:
            pill_bg = RoundedRectangle(
                width=0.92,
                height=0.58,
                corner_radius=0.08,
                color="#334155",
                fill_color="#111827",
                fill_opacity=0.95,
                stroke_width=1.4,
            )
            k_txt = Text(vname, font="Consolas", font_size=12, color="#94a3b8")
            v_txt = Text(init_val, font="Consolas", font_size=16, color="#fde68a", weight=BOLD)
            k_txt.move_to(pill_bg.get_top() + DOWN * 0.14)
            v_txt.move_to(pill_bg.get_bottom() + UP * 0.17)
            pg = VGroup(pill_bg, k_txt, v_txt)
            var_slots[vname] = (pill_bg, v_txt.get_center().copy())
            var_val_mobs[vname] = v_txt
            pills.add(pg)
        pills.arrange(RIGHT, buff=0.10)
        var_bar_title = Text("实时变量监视", font="Microsoft YaHei", font_size=14, color="#38bdf8")
        var_bar = VGroup(var_bar_title, pills).arrange(DOWN, aligned_edge=LEFT, buff=0.08)

        # 2. Undirected Weighted Graph G (left half of right zone)
        node_coords = {{
            "A": np.array([-1.28,  0.96, 0.0]),
            "B": np.array([ 1.28,  0.96, 0.0]),
            "C": np.array([-1.28, -0.96, 0.0]),
            "D": np.array([ 1.28, -0.96, 0.0]),
        }}
        graph_nodes = {{}}
        nodes_grp = VGroup()
        for name, pt in node_coords.items():
            circ = Circle(radius=0.36, color="#475569", fill_color="#162133", fill_opacity=1.0, stroke_width=2.6)
            lbl = Text(name, font="Consolas", font_size=22, color="#64748b", weight=BOLD).move_to(circ.get_center())
            ng = VGroup(circ, lbl).move_to(pt)
            graph_nodes[name] = ng
            nodes_grp.add(ng)
        edges_grp = VGroup()
        # Invisible safety frame reserving margin for outer edge weight labels (5, 2, 4, 7)
        graph_pad = Rectangle(width=3.85, height=3.15, stroke_opacity=0.0, fill_opacity=0.0)
        graph_canvas = VGroup(graph_pad, edges_grp, nodes_grp)
        graph_title = Text("无向网 G", font="Microsoft YaHei", font_size=19, color="#93c5fd")
        graph_title.next_to(graph_canvas, UP, buff=0.10)
        graph_panel = VGroup(graph_title, graph_canvas)

        # 3. 4x4 Adjacency Matrix G.arcs[4][4] (right half of right zone)
        n = len(VEXS)
        cell_size = 0.60
        grid_group = VGroup()
        cell_boxes = {{}}
        cell_texts = {{}}
        for j, vname in enumerate(VEXS):
            hdr = Text(f"{{j}}:{{vname}}", font="Consolas", font_size=14, color="#fde68a")
            hdr.move_to(np.array([(j + 1) * cell_size, 0.0, 0.0]))
            grid_group.add(hdr)
        for i, vname in enumerate(VEXS):
            rhdr = Text(f"{{i}}:{{vname}}", font="Consolas", font_size=14, color="#fde68a")
            rhdr.move_to(np.array([0.0, -(i + 1) * cell_size, 0.0]))
            grid_group.add(rhdr)
            for j in range(n):
                is_diag = (i == j)
                sq = Square(
                    side_length=cell_size * 0.93,
                    color="#475569",
                    fill_color="#1c2230" if not is_diag else "#18202c",
                    fill_opacity=1.0,
                    stroke_width=1.6,
                ).move_to(np.array([(j + 1) * cell_size, -(i + 1) * cell_size, 0.0]))
                txt = Text("·", font="Consolas", font_size=18, color="#475569").move_to(sq.get_center())
                cell_boxes[(i, j)] = sq
                cell_texts[(i, j)] = txt
                grid_group.add(sq, txt)

        mat_title = Text("邻接矩阵 G.arcs[4][4]", font="Microsoft YaHei", font_size=19, color="#5eead4")
        mat_title.next_to(grid_group, UP, buff=0.14)
        mat_panel = VGroup(mat_title, grid_group)

        lower_pair = VGroup(graph_panel, mat_panel).arrange(RIGHT, buff=0.45, aligned_edge=UP)
        composite = VGroup(var_bar, lower_pair).arrange(DOWN, buff=0.22)
        return composite, var_slots, var_val_mobs, graph_nodes, edges_grp, cell_boxes, cell_texts

    def _build_vexs_array(self):
        label = Text("顶点表 G.vexs[]:", font="Microsoft YaHei", font_size=19, color="#fbbf24", weight=BOLD)
        cells = VGroup()
        cell_boxes = {{}}
        cell_texts = {{}}
        for idx in range(len(VEXS)):
            box = RoundedRectangle(
                width=1.32,
                height=0.56,
                corner_radius=0.08,
                color="#d97706",
                fill_color="#241e12",
                fill_opacity=1.0,
                stroke_width=2.0,
            )
            idx_lbl = Text(f"[{{idx}}]", font="Consolas", font_size=14, color="#fbbf24")
            val_lbl = Text("?", font="Consolas", font_size=19, color="#64748b", weight=BOLD)
            idx_lbl.next_to(box.get_left(), RIGHT, buff=0.12)
            val_lbl.move_to(box.get_center() + RIGHT * 0.16)
            cg = VGroup(box, idx_lbl, val_lbl)
            cell_boxes[idx] = box
            cell_texts[idx] = val_lbl
            cells.add(cg)
        cells.arrange(RIGHT, buff=0.22)
        row_main = VGroup(label, cells).arrange(RIGHT, buff=0.28)

        # Reserve dedicated overhead lane INSIDE vexs_array for LocateVex scanning pointer
        ptr_lane = Rectangle(width=row_main.width, height=0.34, stroke_opacity=0.0, fill_opacity=0.0)
        full_row = VGroup(ptr_lane, row_main).arrange(DOWN, buff=0.06)
        return full_row, cell_boxes, cell_texts, ptr_lane

    def _build_complexity_card(self):
        title = Text("时空复杂度与核心总结", font="Microsoft YaHei", font_size=21, color="#80ed99", weight=BOLD)
        items = VGroup(
            Text("1. 初始化矩阵双层循环：O(n²)", font="Microsoft YaHei", font_size=16, color=WHITE),
            Text("2. 录入 e 条边 × LocateVex 顺序查：O(e·n)", font="Microsoft YaHei", font_size=16, color=WHITE),
            Text("3. 总时间复杂度：O(n² + e·n)", font="Microsoft YaHei", font_size=17, color="#ffd166", weight=BOLD),
            Text("   (若顶点直接映射下标，可降至 O(n² + e))", font="Microsoft YaHei", font_size=14, color="#94a3b8"),
            Text("4. 空间复杂度：O(n²)  (二维数组 arcs)", font="Microsoft YaHei", font_size=16, color="#8be9fd", weight=BOLD),
            Text("5. 对称性：G.arcs[i][j] == G.arcs[j][i]", font="Microsoft YaHei", font_size=15, color="#5eead4"),
            Text("6. 适用场景：稠密无向网，O(1) 判边查权", font="Microsoft YaHei", font_size=15, color="#cbd5e1"),
        ).arrange(DOWN, aligned_edge=LEFT, buff=0.17)
        inner = VGroup(title, items).arrange(DOWN, aligned_edge=LEFT, buff=0.24)
        bg = RoundedRectangle(
            width=inner.width + 0.44,
            height=inner.height + 0.40,
            corner_radius=0.14,
            color="#34d399",
            fill_color="#10211a",
            fill_opacity=0.95,
            stroke_width=2.0,
        ).move_to(inner.get_center())
        return VGroup(bg, inner)

    def _update_var_anims(self, var_slots, var_val_mobs, updates, highlight_keys=()):
        anims = []
        for k, (pill_bg, _) in var_slots.items():
            is_hi = k in highlight_keys
            anims.append(
                pill_bg.animate.set_stroke(
                    color="#fbbf24" if is_hi else "#334155",
                    width=2.6 if is_hi else 1.4,
                )
            )
        for k, new_val in updates.items():
            old_mob = var_val_mobs[k]
            target_center = old_mob.get_center()
            new_mob = Text(
                str(new_val),
                font="Consolas",
                font_size=15,
                color="#80ed99" if k in highlight_keys else "#fde68a",
                weight=BOLD,
            ).move_to(target_center)
            # Match mounted scale cleanly inside pill
            pill_bg = var_slots[k][0]
            if new_mob.width > pill_bg.width * 0.78:
                new_mob.scale_to_fit_width(pill_bg.width * 0.78)
            if new_mob.height > pill_bg.height * 0.42:
                new_mob.scale_to_fit_height(pill_bg.height * 0.42)
            new_mob.move_to(target_center)
            var_val_mobs[k] = new_mob
            anims.append(ReplacementTransform(old_mob, new_mob))
        return anims

    def _replace_banner(self, entity_id, text_str, color=WHITE, font_size=26):
        new_banner = Text(text_str, font="Microsoft YaHei", font_size=font_size, color=color, weight=BOLD)
        self.mount(entity_id, new_banner, zone_id="Z_TOP_BANNER", role="step_caption", add_to_scene=False)
        return new_banner

    def construct(self):
        self.camera.background_color = "#0d1117"
        self.init_layout_contract(LAYOUT_CONTRACT)
        self.set_speech_service(
            EdgeTTSService(voice="zh-CN-YunxiNeural", rate="+15%", volume="+0%", pitch="+0Hz")
        )
        # Top-right brand logo (mathematically clear of Z_TOP_BANNER via top_banner_right_reserve)
        self.add_brand_logo("resource/Pitcure/front.png", height=0.78, buff=0.06)

        # ==================================================================
        # PHASE A: Opening Title & 4-City Highway Intuitive Analogy
        # ==================================================================
        # <<< BEAT_START: beat_00_analogy >>>
        self.begin_beat(0, "beat_00_analogy", auto_evict=True)
        banner_open = Text("邻接矩阵创建无向网 CreateUDN", font="Microsoft YaHei", font_size=30, color=WHITE, weight=BOLD)
        self.mount("banner_opening", banner_open, zone_id="Z_TOP_BANNER", role="title", add_to_scene=False)
        analogy_card = self._build_analogy_card()
        self.mount("analogy_card", analogy_card, zone_id="Z_AUX_PANEL", role="aux_panel", add_to_scene=False)
        analogy_vis, sym_boxes = self._build_analogy_visual()
        self.mount("analogy_visual", analogy_vis, zone_id="Z_PRIMARY", role="primary_structure", add_to_scene=False)

        self.speak(
            SCRIPT["opening_analogy"],
            FadeIn(banner_open, shift=DOWN * 0.15),
            FadeIn(analogy_card, shift=RIGHT * 0.15),
            FadeIn(analogy_vis, shift=LEFT * 0.15),
            run_time=1.0,
        )
        self.speak(
            SCRIPT["analogy_symmetry"],
            *[Indicate(sb, color=YELLOW, scale_factor=1.06) for sb in sym_boxes],
            run_time=0.9,
        )
        self.play(FadeOut(banner_open), FadeOut(analogy_card), FadeOut(analogy_vis), run_time=0.55)
        self.evict_entity("banner_opening")
        self.evict_entity("analogy_card")
        self.evict_entity("analogy_visual")

        # ==================================================================
        # PHASE B: AMGraph Struct & Macro Definitions
        # ==================================================================
        # <<< BEAT_START: beat_01_struct >>>
        self.begin_beat(1, "beat_01_struct", auto_evict=True)
        banner_struct = self._replace_banner("banner_struct", "一、AMGraph 结构体与常量定义", color="#8be9fd", font_size=26)
        struct_panel, struct_lines, struct_bg, struct_gutter = build_code_walkthrough_panel(
            STRUCT_LINES,
            title_text="结构体与常量定义",
            font_size=14.0,
            line_buff=0.11,
            space_width=0.095,
            border_color="#3b82f6",
            bg_color="#0f172a",
        )
        self.mount("struct_card", struct_panel, zone_id="Z_AUX_PANEL", role="code_panel", add_to_scene=False)
        struct_diag, diag_bgs = self._build_struct_diagram()
        self.mount("struct_diagram", struct_diag, zone_id="Z_PRIMARY", role="primary_structure", add_to_scene=False)
        struct_ptr = CodePointerController(self, struct_lines, struct_bg, struct_gutter, parent_entity_id="struct_card")

        self.speak(
            SCRIPT["struct_macros"],
            FadeIn(banner_struct),
            FadeIn(struct_panel),
            FadeIn(struct_diag),
            *struct_ptr.focus_lines(2, secondary_indices=(0, 1)),
            run_time=0.95,
        )
        self.speak(
            SCRIPT["struct_fields"],
            *struct_ptr.focus_lines(4, secondary_indices=(5, 6)),
            *[Indicate(b, color="#ffd166", scale_factor=1.02) for b in diag_bgs],
            run_time=0.95,
        )
        self.play(*struct_ptr.clear(), FadeOut(banner_struct), FadeOut(struct_panel), FadeOut(struct_diag), run_time=0.55)
        self.evict_entity("banner_struct")
        self.evict_entity("struct_card")
        self.evict_entity("struct_diagram")

        # ==================================================================
        # PHASE C1: Code Overview + Read Counts + Read vexs[] + Init arcs[][]
        # ==================================================================
        # <<< BEAT_START: beat_02_code_init >>>
        self.begin_beat(2, "beat_02_code_init", auto_evict=True)
        banner_c1 = self._replace_banner("banner_code_init", "二、读入顶点数与顶点表，初始化矩阵为 ∞", color="#fde68a", font_size=24)

        code_panel, code_lines, code_bg, code_gutter = build_code_walkthrough_panel(
            FULL_CPP_LINES,
            title_text="LocateVex 与 CreateUDN 完整代码",
            font_size=12.0,
            line_buff=0.060,
            space_width=0.084,
        )
        self.mount("code_panel", code_panel, zone_id="Z_AUX_PANEL", role="code_panel", add_to_scene=False)
        code_ptr = CodePointerController(self, code_lines, code_bg, code_gutter, parent_entity_id="code_panel")

        amgraph_vis, var_slots, var_val_mobs, graph_nodes, edges_grp, cell_boxes, cell_texts = self._build_main_walkthrough_visual()
        self.mount("amgraph_visual", amgraph_vis, zone_id="Z_PRIMARY", role="primary_structure", add_to_scene=False)

        vexs_row, vexs_boxes, vexs_texts, ptr_lane = self._build_vexs_array()
        self.mount("vexs_array", vexs_row, zone_id="Z_OUTPUT", role="output_row", add_to_scene=False)

        self.speak(
            SCRIPT["code_overview"],
            FadeIn(banner_c1),
            FadeIn(code_panel),
            FadeIn(amgraph_vis),
            FadeIn(vexs_row),
            *code_ptr.focus_lines(5, secondary_indices=(0,)),
            run_time=1.0,
        )

        # Line 6: cin >> G.vexnum >> G.arcnum;
        self.speak(
            SCRIPT["read_counts"],
            *code_ptr.focus_lines(6),
            *self._update_var_anims(var_slots, var_val_mobs, {{"vexnum": "4", "arcnum": "5"}}, highlight_keys=("vexnum", "arcnum")),
            run_time=0.85,
        )

        # Lines 7-8: for (int i = 0; i < G.vexnum; ++i) cin >> G.vexs[i];
        vex_anims = []
        for idx, vchar in enumerate(VEXS):
            old_t = vexs_texts[idx]
            new_t = Text(vchar, font="Consolas", font_size=18, color=WHITE, weight=BOLD).move_to(old_t.get_center())
            if new_t.height > vexs_boxes[idx].height * 0.65:
                new_t.scale_to_fit_height(vexs_boxes[idx].height * 0.65)
            new_t.move_to(old_t.get_center())
            vexs_texts[idx] = new_t
            vex_anims.append(ReplacementTransform(old_t, new_t))
            vex_anims.append(vexs_boxes[idx].animate.set_stroke(color="#fbbf24", width=2.4))
            vex_anims.append(graph_nodes[vchar][0].animate.set_stroke(color="#60a5fa", width=3.0).set_fill("#172554", opacity=1.0))
            vex_anims.append(graph_nodes[vchar][1].animate.set_color(WHITE))

        self.speak(
            SCRIPT["read_vexs"],
            *code_ptr.focus_lines(8, secondary_indices=(7,)),
            *self._update_var_anims(var_slots, var_val_mobs, {{"i": "0..3"}}, highlight_keys=("i",)),
            *vex_anims,
            run_time=1.1,
        )

        # Lines 9-11: nested loop G.arcs[i][j] = MaxInt;
        init_anims = []
        for i in range(4):
            for j in range(4):
                old_c = cell_texts[(i, j)]
                inf_t = Text("∞", font="Consolas", font_size=17, color="#cbd5e1").move_to(old_c.get_center())
                if inf_t.height > cell_boxes[(i, j)].height * 0.62:
                    inf_t.scale_to_fit_height(cell_boxes[(i, j)].height * 0.62)
                inf_t.move_to(old_c.get_center())
                cell_texts[(i, j)] = inf_t
                init_anims.append(ReplacementTransform(old_c, inf_t))
                init_anims.append(cell_boxes[(i, j)].animate.set_stroke(color="#64748b", width=1.8))

        self.speak(
            SCRIPT["init_arcs"],
            *code_ptr.focus_lines(11, secondary_indices=(9, 10)),
            *self._update_var_anims(var_slots, var_val_mobs, {{"i": "0..3", "j": "0..3"}}, highlight_keys=("i", "j")),
            *init_anims,
            run_time=1.1,
        )

        # ==================================================================
        # PHASE C2: Edge Loop + Step-Into LocateVex + Symmetric Writes
        # ==================================================================
        # <<< BEAT_START: beat_03_edges_trace >>>
        self.begin_beat(3, "beat_03_edges_trace", auto_evict=True)
        self.play(FadeOut(banner_c1), run_time=0.25)
        self.evict_entity("banner_code_init")
        banner_c2 = self._replace_banner("banner_code_edges", "三、LocateVex 定位下标并对称写入边权", color="#80ed99", font_size=24)

        self.speak(
            SCRIPT["edge_loop_intro"],
            FadeIn(banner_c2),
            *code_ptr.focus_lines(13, secondary_indices=(12,)),
            run_time=0.8,
        )

        # LocateVex scanning pointer operating strictly inside vexs_array's reserved ptr_lane
        loc_ptr_y = float(ptr_lane.get_center()[1])
        loc_ptr = Triangle(fill_opacity=1.0, color="#fb923c", stroke_width=0).scale(0.085).rotate(PI)
        loc_ptr.move_to([float(vexs_boxes[0].get_center()[0]), loc_ptr_y, 0.0])
        self.tag_entity("locate_scan_ptr", loc_ptr, zone_id="Z_OUTPUT", role="pointer", parent_id="vexs_array")
        loc_ptr_visible = False

        def add_graph_edge_and_matrix(u, v, w, write_ij=True, write_ji=True, draw_edge=True):
            anims = []
            i_idx = VEXS.index(u)
            j_idx = VEXS.index(v)
            if draw_edge:
                p_u = graph_nodes[u].get_center()
                p_v = graph_nodes[v].get_center()
                vec = p_v - p_u
                dist = max(float(np.linalg.norm(vec)), 1e-3)
                unit = vec / dist
                rad = float(graph_nodes[u][0].width) * 0.5
                edge_line = Line(p_u + unit * rad, p_v - unit * rad, color="#2dd4bf", stroke_width=3.2)
                # Explicit non-overlapping outer/open offset for each of the 5 edges
                if (u, v) == ("A", "B"):
                    off = UP * 0.22
                elif (u, v) == ("A", "C"):
                    off = LEFT * 0.24
                elif (u, v) == ("B", "C"):
                    off = np.array([-0.20, 0.20, 0.0])
                elif (u, v) == ("B", "D"):
                    off = RIGHT * 0.24
                else:
                    off = DOWN * 0.22
                w_badge = Text(str(w), font="Consolas", font_size=16, color="#fde047", weight=BOLD).move_to(0.5 * (p_u + p_v) + off)
                edges_grp.add(edge_line, w_badge)
                anims.extend([Create(edge_line), FadeIn(w_badge)])
            for do_write, (r, c), fill_hex, stroke_hex in (
                (write_ij, (i_idx, j_idx), "#14352a", "#34d399"),
                (write_ji, (j_idx, i_idx), "#12343b", "#2dd4bf"),
            ):
                if not do_write:
                    continue
                old_txt = cell_texts[(r, c)]
                new_txt = Text(str(w), font="Consolas", font_size=18, color="#86efac", weight=BOLD).move_to(cell_boxes[(r, c)].get_center())
                if new_txt.height > cell_boxes[(r, c)].height * 0.62:
                    new_txt.scale_to_fit_height(cell_boxes[(r, c)].height * 0.62)
                new_txt.move_to(cell_boxes[(r, c)].get_center())
                cell_texts[(r, c)] = new_txt
                anims.append(cell_boxes[(r, c)].animate.set_fill(fill_hex, opacity=1.0).set_stroke(stroke_hex, width=2.4))
                anims.append(ReplacementTransform(old_txt, new_txt))
            return anims

        def highlight_vexs_cells(active_indices):
            return [
                vexs_boxes[idx].animate.set_stroke(
                    color="#fb923c" if idx in active_indices else "#d97706",
                    width=3.2 if idx in active_indices else 2.0,
                )
                for idx in range(len(VEXS))
            ]

        # ---- Edge 1 (A, B, 5): Full line-by-line & step-into LocateVex walkthrough! ----
        self.speak(
            SCRIPT["edge1_read"],
            *code_ptr.focus_lines(14),
            *self._update_var_anims(
                var_slots, var_val_mobs,
                {{"k": "0", "v1": "A", "v2": "B", "w": "5", "i": "-", "j": "-"}},
                highlight_keys=("k", "v1", "v2", "w"),
            ),
            run_time=0.8,
        )

        # LocateVex(G, 'A') -> index 0
        loc_ptr.move_to([float(vexs_boxes[0].get_center()[0]), loc_ptr_y, 0.0])
        loc_ptr_visible = True
        self.speak(
            SCRIPT["edge1_locate_v1"],
            *code_ptr.focus_lines(2, secondary_indices=(0, 1, 15)),
            FadeIn(loc_ptr),
            *highlight_vexs_cells({{0}}),
            *self._update_var_anims(var_slots, var_val_mobs, {{"i": "0"}}, highlight_keys=("i",)),
            run_time=0.9,
        )

        # LocateVex(G, 'B') -> scan 0 -> 1
        loc_ptr.generate_target()
        loc_ptr.target.move_to([float(vexs_boxes[1].get_center()[0]), loc_ptr_y, 0.0])
        self.speak(
            SCRIPT["edge1_locate_v2"],
            *code_ptr.focus_lines(2, secondary_indices=(0, 1, 16)),
            MoveToTarget(loc_ptr),
            *highlight_vexs_cells({{1}}),
            *self._update_var_anims(var_slots, var_val_mobs, {{"j": "1"}}, highlight_keys=("j",)),
            run_time=0.9,
        )

        # G.arcs[0][1] = 5
        self.speak(
            SCRIPT["edge1_fill_ij"],
            *code_ptr.focus_lines(17),
            *highlight_vexs_cells({{0, 1}}),
            *add_graph_edge_and_matrix("A", "B", 5, write_ij=True, write_ji=False, draw_edge=True),
            run_time=0.9,
        )

        # G.arcs[1][0] = 5 (symmetry emphasis!)
        self.speak(
            SCRIPT["edge1_fill_ji"],
            *code_ptr.focus_lines(18, secondary_indices=(17,)),
            *add_graph_edge_and_matrix("A", "B", 5, write_ij=False, write_ji=True, draw_edge=False),
            run_time=0.85,
        )

        # ---- Edge 2 (A, C, 2): Second LocateVex scan demonstration ----
        loc_ptr.generate_target()
        loc_ptr.target.move_to([float(vexs_boxes[2].get_center()[0]), loc_ptr_y, 0.0])
        self.speak(
            SCRIPT["edge2_locate"],
            *code_ptr.focus_lines(16, secondary_indices=(1, 2, 14, 15)),
            MoveToTarget(loc_ptr),
            *highlight_vexs_cells({{0, 2}}),
            *self._update_var_anims(
                var_slots, var_val_mobs,
                {{"k": "1", "v1": "A", "v2": "C", "w": "2", "i": "0", "j": "2"}},
                highlight_keys=("k", "v1", "v2", "w", "i", "j"),
            ),
            run_time=0.9,
        )
        self.speak(
            SCRIPT["edge2_fill"],
            *code_ptr.focus_lines(17, secondary_indices=(18,)),
            *add_graph_edge_and_matrix("A", "C", 2, write_ij=True, write_ji=True, draw_edge=True),
            run_time=0.85,
        )

        # ---- Edges 3, 4, 5: (B,C,1), (B,D,4), (C,D,7) ----
        remaining_edges = [
            (2, "B", "C", 1, "edge3_bc"),
            (3, "B", "D", 4, "edge4_bd"),
            (4, "C", "D", 7, "edge5_cd"),
        ]
        for k_val, u, v, w, skey in remaining_edges:
            i_idx = VEXS.index(u)
            j_idx = VEXS.index(v)
            loc_ptr.generate_target()
            loc_ptr.target.move_to([float(vexs_boxes[j_idx].get_center()[0]), loc_ptr_y, 0.0])
            self.speak(
                SCRIPT[skey],
                *code_ptr.focus_lines(17, secondary_indices=(14, 15, 16, 18)),
                MoveToTarget(loc_ptr),
                *highlight_vexs_cells({{i_idx, j_idx}}),
                *self._update_var_anims(
                    var_slots, var_val_mobs,
                    {{"k": str(k_val), "v1": u, "v2": v, "w": str(w), "i": str(i_idx), "j": str(j_idx)}},
                    highlight_keys=("k", "v1", "v2", "w", "i", "j"),
                ),
                *add_graph_edge_and_matrix(u, v, w, write_ij=True, write_ji=True, draw_edge=True),
                run_time=0.95,
            )

        # ==================================================================
        # PHASE D: return OK & main() Symmetry Verification
        # ==================================================================
        # <<< BEAT_START: beat_04_return_main >>>
        self.begin_beat(4, "beat_04_return_main", auto_evict=True)
        fade_loc = [FadeOut(loc_ptr)] if loc_ptr_visible else []
        self.play(FadeOut(banner_c2), *fade_loc, *highlight_vexs_cells(set()), run_time=0.35)
        self.evict_entity("banner_code_edges")
        banner_done = self._replace_banner("banner_done", "四、return OK 与 main() 矩阵对称性验证", color="#5eead4", font_size=24)

        diag_anims = [
            cell_boxes[(d, d)].animate.set_stroke(color="#fbbf24", width=2.4).set_fill("#2b2412", opacity=1.0)
            for d in range(4)
        ]
        self.speak(
            SCRIPT["return_and_main"],
            FadeIn(banner_done),
            *code_ptr.focus_lines(20),
            *diag_anims,
            run_time=0.95,
        )

        # ==================================================================
        # PHASE E: Complexity Derivation (Time-Multiplex Z_AUX_PANEL cleanly!)
        # ==================================================================
        # <<< BEAT_START: beat_05_complexity >>>
        self.begin_beat(5, "beat_05_complexity", auto_evict=True)
        self.play(*code_ptr.clear(), FadeOut(code_panel), FadeOut(banner_done), run_time=0.45)
        self.evict_entity("code_panel")
        self.evict_entity("banner_done")

        banner_comp = self._replace_banner("banner_complexity", "五、时空复杂度推导与核心特性总结", color="#80ed99", font_size=24)
        comp_card = self._build_complexity_card()
        self.mount("complexity_card", comp_card, zone_id="Z_AUX_PANEL", role="complexity_card", add_to_scene=False)

        self.speak(
            SCRIPT["complexity_summary"],
            FadeIn(banner_comp),
            FadeIn(comp_card, shift=RIGHT * 0.15),
            run_time=0.95,
        )
        self.wait(0.8)
'''


def main() -> None:
    out_dir = PROJECT_ROOT / "output" / "experiments" / "create_udn_mvqs"
    out_dir.mkdir(parents=True, exist_ok=True)

    # codetest-grade DesignTokens: y < -2.65 strictly reserved for 2-line Chinese subtitles,
    # top-right corner reserved for brand logo, code panel on the LEFT, visuals on the RIGHT!
    tokens = DesignTokens(
        subtitle_safe_zone_height=1.35,
        top_banner_right_reserve=1.60,
        aux_panel_side="left",
        margin_x=0.26,
        margin_y=0.18,
        zone_gap=0.22,
        element_gap=0.16,
        min_readable_font_size=9.0,
        min_scale=0.42,
    )

    api_key = settings.deepseek_api_key or settings.openrouter_api_key
    agent1 = ScriptPlannerAgent(
        api_key=api_key,
        base_url=settings.openrouter_base_url,
        model=settings.reasoning_model,
        use_llm=True,
    )
    agent2 = LayoutPresetAgent(
        api_key=api_key,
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
        api_key=api_key,
        base_url=settings.openrouter_base_url,
        model=settings.reasoning_model,
        use_llm_patcher=True,
    )

    print("=" * 72)
    print("  AlgoPace v0.3 Full `codetest`-Grade Lecture Generation & MVQS Audit")
    print("=" * 72)

    t0 = time.time()
    print("\n[1/4] Agent 1 (DeepSeek): Tracked trace + full pedagogical Chinese script...")
    plan, narration_script = build_full_lecture_plan(agent1)
    print(f"      Entities: {len(plan.entities)}, Beats: {len(plan.beats)}, Script segments: {len(narration_script)}")

    print("\n[2/4] Agent 2 (Neuro-Symbolic SLSQP): Solving disjoint zones (y >= -2.65, clear of logo)...")
    contract = agent2.execute(plan)
    print(f"      Topology: {contract.topology}, Satisfiable: {contract.satisfiable}")
    for zid, zb in contract.zones.items():
        b = zb.bbox
        print(f"      - {zid:13s}: x=[{b.x_min:+.2f}, {b.x_max:+.2f}] (w={zb.max_w:.2f}), y=[{b.y_min:+.2f}, {b.y_max:+.2f}] (h={zb.max_h:.2f})")

    print("\n[3/4] Agent 3: Compiling VoiceoverScene + EdgeTTS + LayoutContract...")
    init_code = compile_full_lecture_scene(plan, contract, narration_script, class_name="CreateUDNAlgoPaceLecture")
    scene_path = out_dir / "create_udn_full_lecture.py"
    scene_path.write_text(init_code, encoding="utf-8")

    lint = check_contract_compliance(init_code, plan)
    print(f"      AST Compliance Linter: passed={lint.passed}, issues={len(lint.issues)}")
    for iss in lint.issues:
        print(f"        [LINT {iss.severity}] {iss.code}: {iss.message}")

    print("\n[4/4] Agent 4 (Zero-Render VoiceoverScene Dry-Run Prober) + Exact SGA MVQS...")
    evaluator = MVQSEvaluator(tokens=tokens, in_motion_alphas=(0.25, 0.5, 0.75))
    mvqs_init = evaluator.evaluate_scene_code(init_code, scene_class_name="CreateUDNAlgoPaceLecture", contract=contract)
    print(
        f"      Initial MVQS={mvqs_init.mvqs:.2f} (S_sp={mvqs_init.s_sp:.2f}, S_ly={mvqs_init.s_ly:.2f}, S_ed={mvqs_init.s_ed:.2f}) | "
        f"ST={mvqs_init.spatiotemporal_score:.2f} | conflicts={len(mvqs_init.persistent_conflicts)} | "
        f"oob={mvqs_init.out_of_bounds_count} | sub_intr={mvqs_init.subtitle_intrusions} | motion_col={mvqs_init.in_motion_collisions}"
    )

    compliance, repair_res = agent4.verify_and_repair(
        plan=plan,
        contract=contract,
        code=init_code,
        scene_class_name="CreateUDNAlgoPaceLecture",
    )
    final_code = repair_res.updated_code
    final_contract = repair_res.updated_contract
    final_rep = repair_res.final_report

    # Tier-1 Measured-Size Proportions Calibration (0 LLM calls!):
    # Feed Agent 4's exact Cairo/Manim bounding boxes back into Agent 2's SLSQP solver
    # so Z_AUX_PANEL (C++ code / struct / complexity) & Z_PRIMARY get optimal readable widths.
    canonical_ids = {e.entity_id for e in plan.entities}
    canonical_measured = {
        eid: sz for eid, sz in (final_rep.measured_sizes or {}).items() if eid in canonical_ids
    }
    if canonical_measured:
        cal_contract = agent2.execute(plan, measured_sizes=canonical_measured, previous_contract=None)
        cal_code, replaced = update_layout_contract_in_code(final_code, cal_contract)
        if replaced:
            cal_det = agent4.detect(cal_code, contract=cal_contract, scene_class_name="CreateUDNAlgoPaceLecture")
            if cal_det.passed:
                final_code = cal_code
                final_contract = cal_contract
                final_rep = cal_det
                print("\n[Tier-1 Calibration] Re-solved disjoint Zones using true measured Manim Mobject sizes:")
                for zid, zb in final_contract.zones.items():
                    b = zb.bbox
                    print(f"      - {zid:13s}: x=[{b.x_min:+.2f}, {b.x_max:+.2f}] (w={zb.max_w:.2f}), y=[{b.y_min:+.2f}, {b.y_max:+.2f}] (h={zb.max_h:.2f})")

    scene_path.write_text(final_code, encoding="utf-8")

    mvqs_final = evaluator.evaluate_scene_code(final_code, scene_class_name="CreateUDNAlgoPaceLecture", contract=final_contract)
    print(
        f"      Final   MVQS={mvqs_final.mvqs:.2f} (S_sp={mvqs_final.s_sp:.2f}, S_ly={mvqs_final.s_ly:.2f}, S_ed={mvqs_final.s_ed:.2f}) | "
        f"ST={mvqs_final.spatiotemporal_score:.2f} | conflicts={len(mvqs_final.persistent_conflicts)} | "
        f"oob={mvqs_final.out_of_bounds_count} | sub_intr={mvqs_final.subtitle_intrusions} | motion_col={mvqs_final.in_motion_collisions}"
    )
    print(
        f"      Agent 4 Converged: {repair_res.converged and final_rep.passed}, Repair Rounds: {repair_res.rounds_executed}, "
        f"Tiers: {repair_res.tiers_used}, Summary: {final_rep.summary}"
    )
    if final_rep.measured_sizes:
        print("      Measured true Manim Mobject sizes:")
        for eid, (mw, mh) in sorted(final_rep.measured_sizes.items()):
            print(f"        - {eid:18s}: {mw:.2f} x {mh:.2f}")
    if not repair_res.converged:
        for v in final_rep.violations[:12]:
            print(f"        [VIOLATION] {v.violation_type.value} ({v.severity.value}): {v.message}")

    audit = {
        "scene_file": str(scene_path),
        "elapsed_sec": round(time.time() - t0, 2),
        "tokens": tokens.to_python_dict(),
        "compliance_passed": compliance.passed,
        "agent4_passed": repair_res.converged,
        "repair_rounds": repair_res.rounds_executed,
        "tiers_used": repair_res.tiers_used,
        "agent4_summary": final_rep.summary,
        "violations": [v.model_dump() for v in final_rep.violations],
        "mvqs_init": mvqs_init.to_dict(),
        "mvqs_final": mvqs_final.to_dict(),
    }
    (out_dir / "full_lecture_mvqs.json").write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nSaved scene to: {scene_path}")
    print(f"Saved MVQS audit to: {out_dir / 'full_lecture_mvqs.json'}")


if __name__ == "__main__":
    main()
