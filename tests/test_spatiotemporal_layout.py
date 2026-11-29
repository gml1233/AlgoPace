"""Unit & integration tests for Agents 1, 2, and 3 of the Spatiotemporal
Occlusion-Aware Pipeline (AlgoPace v0.3).
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agents.layout_preset_agent import LayoutPresetAgent
from agents.script_planner_agent import ScriptPlannerAgent
from layout.compliance_linter import check_contract_compliance
from layout.constraint_solver import SpatiotemporalConstraintSolver
from layout.design_tokens import DesignTokens
from layout.interval_scheduler import IntervalScheduler
from layout.lifecycle import compute_entity_lifecycles, normalize_entity_ids, validate_entity_references
from layout.models import (
    DataStructureSpec,
    EntitySpec,
    ScriptBeat,
    SemanticRole,
    StructureKind,
)
from layout.runtime import extract_layout_contract_from_code, update_layout_contract_in_code
from layout.scaffolding import build_scene_scaffold
from layout.size_estimator import SizeEstimator
from layout.tracked_structures import run_tracked_script


def test_tracked_structures_all_families():
    code = """
arr = TrackedArray([5, 2, 8, 1], recorder, structure_id="main_array")
arr.move_pointer("i", 0)
if arr.compare(0, 1) > 0:
    arr.swap(0, 1)

st = TrackedStack(recorder, structure_id="aux_stack")
st.push(10)
st.push(20)
st.pop()

ll = TrackedLinkedList([1, 2, 3], recorder, structure_id="main_list")
ll.insert(1, 99)

tree = TrackedTree(recorder, structure_id="main_tree", root_id="r", root_val=8)
tree.insert("r", "l", 4)
tree.insert("r", "ri", 12)
tree.insert("l", "ll", 2)

g = TrackedGraph(recorder, structure_id="main_graph")
g.add_edge("A", "B", weight=3)
g.add_edge("B", "C", weight=5)
"""
    trace = run_tracked_script(code, algorithm_name="multi_structure_test")
    assert trace.verified is True
    assert trace.final_state["main_array"]["values"] == [2, 5, 8, 1]
    assert trace.peak_stats["main_array"]["has_swap_arc"] is True
    assert "i" in trace.peak_stats["main_array"]["pointers"]
    assert trace.peak_stats["aux_stack"]["max_depth"] == 2
    assert trace.peak_stats["main_list"]["max_len"] == 4
    assert trace.peak_stats["main_tree"]["max_depth"] == 3
    assert trace.peak_stats["main_tree"]["max_level_width"] == 2
    assert len(trace.peak_stats["main_graph"]["graph_nodes"]) == 3
    assert "swap_arc" in trace.detected_motions
    assert "pointer_track" in trace.detected_motions


def test_agent1_script_planner_and_deterministic_lifecycles():
    agent1 = ScriptPlannerAgent(use_llm=False)
    for algo in ("冒泡排序", "二叉树遍历", "顺序栈", "单链表插入"):
        plan = agent1.execute(algo, target_language="Chinese")
        assert plan.trace.verified is True
        assert len(plan.beats) >= 4
        assert validate_entity_references(plan) == []

        # Opening title must exit before main trace captions reuse Z_TOP_BANNER
        title = next(e for e in plan.entities if e.entity_id == "intro_title")
        assert title.enter_beat == 0 and title.exit_beat == 0

        # Primary structure persists throughout the entire single-scene animation
        primaries = [e for e in plan.entities if e.role == SemanticRole.PRIMARY_STRUCTURE]
        assert primaries and primaries[0].exit_beat == len(plan.beats) - 1

        # Step captions have single-beat disjoint lifetimes
        captions = [e for e in plan.entities if e.role == SemanticRole.STEP_CAPTION]
        for cap in captions:
            assert cap.enter_beat == cap.exit_beat


def test_size_estimator_compositional_primitives():
    tokens = DesignTokens()
    est = SizeEstimator(tokens=tokens, enable_manim_probe=False)

    w_arr, h_arr = est.estimate_structure(
        DataStructureSpec(kind=StructureKind.ARRAY, count=6, has_indices=True, pointers=["j"], has_swap_arc=True)
    )
    w_arr_plain, h_arr_plain = est.estimate_structure(
        DataStructureSpec(kind=StructureKind.ARRAY, count=6)
    )
    assert w_arr > 4.5
    assert h_arr > h_arr_plain + 1.0  # Swap corridor + indices + pointer lane reserved

    # Reingold-Tilford tree layout
    w_tree, h_tree = est.estimate_structure(
        DataStructureSpec(
            kind=StructureKind.TREE,
            tree_root="n1",
            tree_edges=[("n1", "n2"), ("n1", "n3"), ("n2", "n4"), ("n2", "n5"), ("n3", "n6"), ("n3", "n7")],
        )
    )
    assert w_tree > 3.5 and h_tree > 3.0

    # NetworkX graph layout
    w_graph, h_graph = est.estimate_structure(
        DataStructureSpec(
            kind=StructureKind.GRAPH,
            graph_nodes=["A", "B", "C", "D", "E"],
            graph_edges=[("A", "B"), ("B", "C"), ("C", "D"), ("D", "E"), ("A", "E")],
        )
    )
    assert w_graph >= 2.4 and h_graph >= 2.0

    # Recursive composite (hash table: bucket column + chained list row)
    w_comp, h_comp = est.estimate_structure(
        DataStructureSpec(
            kind=StructureKind.COMPOSITE,
            stack_axis="horizontal",
            children=[
                DataStructureSpec(kind=StructureKind.STACK, count=4),
                DataStructureSpec(kind=StructureKind.LINKED_LIST, count=3),
            ],
        )
    )
    assert w_comp > 5.0 and h_comp > 2.5


def test_interval_scheduler_multiplexing_and_evictions():
    sched = IntervalScheduler()
    beats = [ScriptBeat(beat_index=i, beat_id=f"beat_{i:02d}", phase="C", narration="") for i in range(6)]
    entities = [
        EntitySpec(entity_id="cap_1", role=SemanticRole.STEP_CAPTION, enter_beat=1, exit_beat=1),
        EntitySpec(entity_id="cap_2", role=SemanticRole.STEP_CAPTION, enter_beat=2, exit_beat=2),
        EntitySpec(entity_id="cap_3", role=SemanticRole.STEP_CAPTION, enter_beat=3, exit_beat=4),
        # Concurrent with cap_3 -> must get a second spatial sub-slot!
        EntitySpec(entity_id="cap_concurrent", role=SemanticRole.STEP_CAPTION, enter_beat=3, exit_beat=4),
    ]
    res = sched.schedule_zone("Z_TOP_BANNER", entities, {b.beat_index: b.beat_id for b in beats})
    assert res.slot_count == 2
    assert res.entity_to_slot["cap_1"] == res.entity_to_slot["cap_2"] == res.entity_to_slot["cap_3"] == 0
    assert res.entity_to_slot["cap_concurrent"] == 1
    assert ("cap_3", "cap_concurrent") in res.concurrent_pairs or ("cap_concurrent", "cap_3") in res.concurrent_pairs

    evict_targets = {(ev.before_beat, ev.entering_entity_id, tuple(ev.evict_entity_ids)) for ev in res.evictions}
    assert (2, "cap_2", ("cap_1",)) in evict_targets
    assert (3, "cap_3", ("cap_2",)) in evict_targets


def test_agent2_constraint_solver_non_overlap_subtitle_zone_and_corridors():
    agent1 = ScriptPlannerAgent(use_llm=False)
    agent2 = LayoutPresetAgent(enable_manim_probe=False, use_llm=False)

    for algo in ("冒泡排序", "二叉树遍历"):
        plan = agent1.execute(algo, target_language="Chinese")
        contract = agent2.execute(plan)
        assert contract.satisfiable is True, f"Expected SAT for {algo}, got {contract.unsat_reasons}"

        t = contract.design_tokens
        zones = list(contract.zones.values())
        # Hard check 1: Every zone strictly inside canvas & strictly above subtitle safe zone
        for z in zones:
            b = z.bbox
            assert b.x_min >= -t.canvas_width / 2.0 - 1e-4
            assert b.x_max <= t.canvas_width / 2.0 + 1e-4
            assert b.y_max <= t.canvas_height / 2.0 + 1e-4
            assert b.y_min >= -t.canvas_height / 2.0 + t.subtitle_safe_zone_height - 1e-4

        # Hard check 2: Pairwise zone disjointness
        for i in range(len(zones)):
            for j in range(i + 1, len(zones)):
                ba, bb = zones[i].bbox, zones[j].bbox
                dx = min(ba.x_max, bb.x_max) - max(ba.x_min, bb.x_min)
                dy = min(ba.y_max, bb.y_max) - max(ba.y_min, bb.y_min)
                assert dx <= 1e-4 or dy <= 1e-4, f"Zones {zones[i].zone_id} and {zones[j].zone_id} overlap!"

        # Bubble sort must have reserved Swap Corridor & Pointer Track
        if algo == "冒泡排序":
            assert any(c.kind == "swap_arc" for c in contract.corridors.values())
            assert len(contract.tracks) >= 1
            assert len(contract.evictions) >= 2


def test_agent2_unsat_negotiation_recovers_feasibility():
    agent1 = ScriptPlannerAgent(use_llm=False)
    plan = agent1.execute("冒泡排序", target_language="Chinese")

    # Artificially overload the code panel with 24 very long lines to force initial UNSAT
    for ent in plan.entities:
        if ent.role == SemanticRole.CODE_PANEL:
            ent.structure.code_lines = [f"very_long_algorithm_statement_line_{i:02d}(alpha, beta, gamma)" for i in range(24)]
            ent.structure.longest_text = ent.structure.code_lines[0]

    # Single-shot solver without negotiation should detect UNSAT
    agent2_raw = LayoutPresetAgent(enable_manim_probe=False, use_llm=False, max_negotiation_rounds=0)
    raw_contract = agent2_raw.execute(plan.model_copy(deep=True))
    assert raw_contract.satisfiable is False
    assert len(raw_contract.unsat_reasons) >= 1

    # With UNSAT pedagogical negotiation enabled, Agent 2 folds code & recovers SAT!
    agent2_neg = LayoutPresetAgent(enable_manim_probe=False, use_llm=False, max_negotiation_rounds=3)
    neg_contract = agent2_neg.execute(plan.model_copy(deep=True))
    assert neg_contract.satisfiable is True
    assert neg_contract.negotiation_rounds >= 1


def test_agent3_scaffold_parameter_swap_and_ast_compliance_linter():
    agent1 = ScriptPlannerAgent(use_llm=False)
    agent2 = LayoutPresetAgent(enable_manim_probe=False, use_llm=False)
    plan = agent1.execute("冒泡排序", target_language="Chinese")
    contract = agent2.execute(plan)

    scaffold = build_scene_scaffold(plan, contract, class_name="BubbleSortTestScene")
    # Clean scaffold must pass AST compliance 100%
    rep = check_contract_compliance(scaffold, plan=plan, contract=contract)
    assert rep.passed is True, f"Unexpected compliance errors: {rep.error_messages()}"

    # Round-trip parameter-only swap works without touching animation logic
    extracted = extract_layout_contract_from_code(scaffold)
    assert extracted is not None and extracted["topology"] == contract.topology
    contract.zones["Z_PRIMARY"].scale = 0.88
    swapped, ok = update_layout_contract_in_code(scaffold, contract)
    assert ok is True
    assert extract_layout_contract_from_code(swapped)["zones"]["Z_PRIMARY"]["scale"] == 0.88

    # Inject forbidden raw coordinate bypass & misspelled entity ID -> AST linter MUST intercept!
    disobedient = scaffold + "\n        dummy.move_to([3.5, -2.5, 0])\n        dummy.shift(UP * 3.0)\n        self.mount('wrong_id_xyz', dummy)\n"
    bad_rep = check_contract_compliance(disobedient, plan=plan, contract=contract)
    assert bad_rep.passed is False
    codes = {i.code for i in bad_rep.issues}
    assert "RAW_COORDINATE_BYPASS" in codes
    assert "LARGE_RAW_SHIFT_BYPASS" in codes
    assert "UNKNOWN_ENTITY_ID" in codes


if __name__ == "__main__":
    test_tracked_structures_all_families()
    test_agent1_script_planner_and_deterministic_lifecycles()
    test_size_estimator_compositional_primitives()
    test_interval_scheduler_multiplexing_and_evictions()
    test_agent2_constraint_solver_non_overlap_subtitle_zone_and_corridors()
    test_agent2_unsat_negotiation_recovers_feasibility()
    test_agent3_scaffold_parameter_swap_and_ast_compliance_linter()
    print("ALL test_spatiotemporal_layout PASSED!")
