"""Unit, integration, and REAL Manim dry-run probing & 4-tier repair tests
for Agent 4 (`OcclusionGuardAgent`) and `SpatiotemporalOcclusionPipeline`.
"""

from __future__ import annotations

import copy
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agents.layout_preset_agent import LayoutPresetAgent
from agents.occlusion_guard_agent import OcclusionGuardAgent
from agents.script_planner_agent import ScriptPlannerAgent
from layout.design_tokens import DesignTokens
from layout.models import (
    BBox,
    DetectionReport,
    LayoutContract,
    OcclusionViolation,
    RootCauseClass,
    SemanticRole,
    ViolationSeverity,
    ViolationType,
)
from layout.occlusion_detector import (
    DryRunSceneProber,
    SceneFrameSnapshot,
    SceneObjectSnapshot,
    SpatiotemporalOcclusionDetector,
)
from layout.pipeline_orchestrator import SpatiotemporalOcclusionPipeline
from layout.runtime import extract_layout_contract_from_code, update_layout_contract_in_code
from layout.scaffolding import build_scene_scaffold


def test_semantic_whitelist_and_narrow_phase_geometry():
    det = SpatiotemporalOcclusionDetector(tokens=DesignTokens())

    # 1. Parent-child containment (array box + digit) + intentional backdrop + topological edge endpoints
    # 2. 45-degree diagonal tree edge whose loose AABB covers a nearby label,
    #    WITHOUT its actual stroke touching the label -> narrow-phase MUST exempt it!
    frame_clean = SceneFrameSnapshot(
        beat_index=1,
        beat_id="beat_01",
        alpha=1.0,
        objects=[
            SceneObjectSnapshot(
                entity_id="arr_cell_0",
                bbox=BBox.from_center(-3.0, 0.0, 0.9, 0.9),
                role="primary_structure",
                zone_id="Z_PRIMARY",
            ),
            SceneObjectSnapshot(
                entity_id="arr_digit_0",
                bbox=BBox.from_center(-3.0, 0.0, 0.35, 0.35),
                role="label",
                parent_id="arr_cell_0",
                zone_id="Z_PRIMARY",
            ),
            SceneObjectSnapshot(
                entity_id="highlight_box",
                bbox=BBox.from_center(-3.0, 0.0, 1.05, 1.05),
                role="backdrop",
                attached_to=["arr_cell_0"],
                zone_id="Z_PRIMARY",
            ),
            # 45-degree diagonal edge from (0, 2) to (2, 0): AABB is [0,2]x[0,2]
            SceneObjectSnapshot(
                entity_id="tree_edge_0",
                bbox=BBox(x_min=0.0, y_min=0.0, x_max=2.0, y_max=2.0),
                role="edge_connector",
                attached_to=["node_root", "node_right"],
                polyline_points=[(0.0, 2.0), (2.0, 0.0)],
                is_line_or_curve=True,
                zone_id="Z_PRIMARY",
            ),
            # Label sits safely in the bottom-left corner [0.1, 0.5] x [0.1, 0.5] of the edge's AABB,
            # well away from the diagonal line x + y = 2!
            SceneObjectSnapshot(
                entity_id="unrelated_label",
                bbox=BBox(x_min=0.1, y_min=0.1, x_max=0.5, y_max=0.5),
                role="step_caption",
                zone_id="Z_PRIMARY",
            ),
        ],
    )
    rep_clean = det.analyze_frames([frame_clean])
    assert rep_clean.passed is True, f"False positive triggered: {[v.message for v in rep_clean.violations]}"

    # Now place the label directly ON the diagonal line (0.85..1.15, 0.85..1.15) -> MUST detect collision!
    frame_hit = copy.deepcopy(frame_clean)
    frame_hit.objects[-1].bbox = BBox(x_min=0.85, y_min=0.85, x_max=1.15, y_max=1.15)
    rep_hit = det.analyze_frames([frame_hit])
    assert rep_hit.passed is False
    assert any(v.entity_a == "tree_edge_0" or v.entity_b == "tree_edge_0" for v in rep_hit.violations)


def test_in_motion_semantic_discrimination_and_subtitle_safe_zone():
    det = SpatiotemporalOcclusionDetector(tokens=DesignTokens())

    # Mid-motion frame (alpha=0.5):
    #   - cell_a and cell_b are direct swap participants crossing each other -> ALLOWED!
    #   - cell_a simultaneously crashes into static top caption -> CAUGHT (surpassing SGA v2)!
    #   - ptr_bad dips into bottom subtitle safe zone -> CAUGHT as FATAL!
    frame = SceneFrameSnapshot(
        beat_index=3,
        beat_id="beat_03_swap",
        alpha=0.5,
        active_motion_participants={"cell_a", "cell_b"},
        objects=[
            SceneObjectSnapshot(entity_id="cell_a", bbox=BBox.from_center(0.0, 2.5, 0.9, 0.9), role="primary_structure"),
            SceneObjectSnapshot(entity_id="cell_b", bbox=BBox.from_center(0.1, 2.4, 0.9, 0.9), role="primary_structure"),
            SceneObjectSnapshot(entity_id="step_caption_03", bbox=BBox.from_center(0.0, 2.9, 4.0, 0.5), role="step_caption"),
            SceneObjectSnapshot(entity_id="ptr_bad", bbox=BBox.from_center(-1.0, -3.65, 0.5, 0.5), role="pointer"),
        ],
    )
    rep = det.analyze_frames([frame])
    assert rep.passed is False
    pairs = {(v.entity_a, v.entity_b, v.violation_type) for v in rep.violations}
    # Direct swap pair (cell_a, cell_b) MUST NOT be flagged
    assert not any({a, b} == {"cell_a", "cell_b"} for a, b, _ in pairs)
    # Moving cell_a hitting static step_caption_03 MUST be flagged as IN_MOTION_COLLISION
    assert any({a, b} == {"cell_a", "step_caption_03"} and vt == ViolationType.IN_MOTION_COLLISION for a, b, vt in pairs)
    # Subtitle safe-zone intrusion MUST be flagged
    assert any(a == "ptr_bad" and vt == ViolationType.SUBTITLE_ZONE_INTRUSION for a, _, vt in pairs)


def test_tier1_calibration_resolve_borrows_space_with_zero_code_edits():
    agent1 = ScriptPlannerAgent(use_llm=False)
    agent2 = LayoutPresetAgent(enable_manim_probe=False, use_llm=False)
    agent4 = OcclusionGuardAgent(preset_agent=agent2, max_repair_rounds=3)

    plan = agent1.execute("冒泡排序", target_language="Chinese")
    contract = agent2.execute(plan)
    code = build_scene_scaffold(plan, contract, class_name="Tier1CalibScene")

    # Simulate true rendered sizes where code_panel is wider (4.4) than initial estimate,
    # while main_array is slightly slimmer (5.0), causing code_panel to shrink below min_scale initially.
    def sim_detector(c_code: str, c_contract: LayoutContract) -> DetectionReport:
        z_code = c_contract.zones["Z_AUX_PANEL"]
        real_code_w = 4.4
        eff_scale = min(1.0, (z_code.max_w - 0.16) / real_code_w)
        if eff_scale < 0.82:
            return DetectionReport(
                passed=False,
                fatal_count=0,
                moderate_count=1,
                spatial_quality_score=84.0,
                measured_sizes={"code_panel": (real_code_w, 2.8), "main_array": (4.8, 2.5)},
                violations=[
                    OcclusionViolation(
                        beat_index=1,
                        beat_id="beat_01_init",
                        entity_a="code_panel",
                        entity_b="Z_AUX_PANEL",
                        violation_type=ViolationType.READABILITY_SHRINK,
                        severity=ViolationSeverity.MODERATE,
                        zone_a="Z_AUX_PANEL",
                        cause_class=RootCauseClass.SIZE_ESTIMATION_DRIFT,
                        message="code_panel clamped below comfortable readability",
                    )
                ],
                summary="FAIL (Tier-1 calibration needed)",
            )
        return DetectionReport(
            passed=True,
            spatial_quality_score=100.0,
            measured_sizes={"code_panel": (real_code_w, 2.8), "main_array": (4.8, 2.5)},
            summary="PASS",
        )

    # Start from a cramped Z_AUX_PANEL width so Tier 1 MUST fire
    cramped = copy.deepcopy(contract)
    cramped.zones["Z_AUX_PANEL"].max_w = 3.2
    cramped.zones["Z_PRIMARY"].max_w = 9.8
    code_cramped, _ = update_layout_contract_in_code(code, cramped)

    _, repair = agent4.verify_and_repair(plan, cramped, code_cramped, custom_detector=sim_detector)
    assert repair.converged is True
    assert 1 in repair.tiers_used
    assert repair.updated_contract.zones["Z_AUX_PANEL"].max_w > cramped.zones["Z_AUX_PANEL"].max_w
    # Verify animation logic lines outside LAYOUT_CONTRACT markers were NOT modified!
    assert "def construct(self):" in repair.updated_code


def test_tier2_trajectory_reshape_and_tier3_surgical_eviction():
    agent1 = ScriptPlannerAgent(use_llm=False)
    agent2 = LayoutPresetAgent(enable_manim_probe=False, use_llm=False)
    agent4 = OcclusionGuardAgent(preset_agent=agent2, max_repair_rounds=3)

    plan = agent1.execute("冒泡排序", target_language="Chinese")
    contract = agent2.execute(plan)
    code = build_scene_scaffold(plan, contract, class_name="Tier2And3Scene")

    # ---- Tier 2: Mid-motion swap arc collision -> corridor max_arc_height gets clamped ----
    corridor_id = next(cid for cid, c in contract.corridors.items() if c.kind == "swap_arc")
    bad_contract = copy.deepcopy(contract)
    bad_contract.corridors[corridor_id].max_arc_height = 1.6
    code_t2, _ = update_layout_contract_in_code(code, bad_contract)

    def sim_motion_detector(c_code: str, c_contract: LayoutContract) -> DetectionReport:
        arch = c_contract.corridors[corridor_id].max_arc_height
        if arch > 1.1:
            return DetectionReport(
                passed=False,
                fatal_count=1,
                spatial_quality_score=76.0,
                violations=[
                    OcclusionViolation(
                        beat_index=2,
                        beat_id="beat_02_step_1",
                        alpha=0.5,
                        is_in_motion=True,
                        entity_a="main_array",
                        entity_b="step_caption_01",
                        violation_type=ViolationType.IN_MOTION_COLLISION,
                        severity=ViolationSeverity.FATAL,
                        measured_bbox_a=BBox.from_center(-2.0, 0.0, 4.0, 2.0),
                        measured_bbox_b=BBox.from_center(0.0, 3.0, 5.0, 0.6),
                        cause_class=RootCauseClass.TRAJECTORY_COLLISION,
                        message="Swap arc hits top caption at alpha=0.5",
                    )
                ],
                summary="FAIL (mid-motion collision)",
            )
        return DetectionReport(passed=True, spatial_quality_score=100.0, summary="PASS")

    _, rep_t2 = agent4.verify_and_repair(plan, bad_contract, code_t2, custom_detector=sim_motion_detector)
    assert rep_t2.converged is True
    assert 2 in rep_t2.tiers_used
    assert rep_t2.updated_contract.corridors[corridor_id].max_arc_height < 1.1
    # Static zone anchors untouched!
    assert rep_t2.updated_contract.zones["Z_PRIMARY"].cx == bad_contract.zones["Z_PRIMARY"].cx

    # ---- Tier 3: Lifecycle residue -> surgical eviction injected before colliding Beat ----
    target_beat = plan.beats[3].beat_id

    def sim_residue_detector(c_code: str, c_contract: LayoutContract) -> DetectionReport:
        if "self.evict_entity('step_caption_01')  # Tier-3 surgical eviction" not in c_code:
            return DetectionReport(
                passed=False,
                fatal_count=1,
                spatial_quality_score=78.0,
                violations=[
                    OcclusionViolation(
                        beat_index=3,
                        beat_id=target_beat,
                        entity_a="step_caption_01",
                        entity_b="step_caption_02",
                        violation_type=ViolationType.LIFECYCLE_RESIDUE,
                        severity=ViolationSeverity.FATAL,
                        zone_a="Z_TOP_BANNER",
                        zone_b="Z_TOP_BANNER",
                        cause_class=RootCauseClass.CODE_CONTRACT_VIOLATION,
                        message="Forgot to evict step_caption_01 before step_caption_02",
                    )
                ],
                summary="FAIL (lifecycle residue)",
            )
        return DetectionReport(passed=True, spatial_quality_score=100.0, summary="PASS")

    _, rep_t3 = agent4.verify_and_repair(plan, contract, code, custom_detector=sim_residue_detector)
    assert rep_t3.converged is True
    assert 3 in rep_t3.tiers_used
    assert "self.evict_entity('step_caption_01')  # Tier-3 surgical eviction" in rep_t3.updated_code


def test_real_manim_end_to_end_and_in_motion_repair():
    """Executes REAL Manim scenes via zero-render DryRunSceneProber when Manim is installed."""
    try:
        import manim  # noqa: F401
    except ImportError:
        print("Skipping real-Manim test (manim not installed in this interpreter).")
        return

    # 1. End-to-end 4-Agent pipeline on Bubble Sort with REAL Manim dry-run probing!
    pipe = SpatiotemporalOcclusionPipeline(use_llm=False, enable_manim_probe=True)
    out = pipe.run("冒泡排序", target_language="Chinese", class_name="RealManimBubbleSort")
    assert out.compliance_report.passed is True, out.compliance_report.error_messages()
    assert out.repair_report.final_report.prober_backend == "manim_dry_run"
    assert out.repair_report.final_report.checked_beats >= 5
    assert out.repair_report.final_report.checked_in_motion_samples >= 3
    assert out.repair_report.converged is True, f"Violations: {[v.message for v in out.repair_report.final_report.violations]}"

    # 2. Intentionally inject an oversized swap arc in a REAL Manim scene that physically
    #    crashes into the top caption at alpha=0.5 -> verify DryRunSceneProber CATCHES it
    #    and Tier-2 Trajectory Reshape REPAIRS it to zero violations!
    plan = out.script_plan
    corridor_id = next(cid for cid, c in out.layout_contract.corridors.items() if c.kind == "swap_arc")
    broken_contract = copy.deepcopy(out.layout_contract)
    broken_contract.corridors[corridor_id].max_arc_height = 4.2  # Deliberately huge arc hitting top caption!
    broken_code, ok = update_layout_contract_in_code(out.initial_code, broken_contract)
    assert ok is True

    prober = DryRunSceneProber(tokens=pipe.tokens, in_motion_alphas=(0.25, 0.5, 0.75))
    bad_probe = prober.probe_scene_code(broken_code, scene_class_name="RealManimBubbleSort", contract=broken_contract)
    assert bad_probe.passed is False, "Real Manim dry-run prober should catch the oversized mid-motion swap arc!"
    assert any(v.violation_type == ViolationType.IN_MOTION_COLLISION for v in bad_probe.violations)

    # Now let Agent 4 automatically repair the REAL Manim scene via Tier-2 corridor clamping!
    _, repaired = pipe.agent4_occlusion_guard.verify_and_repair(
        plan=plan,
        contract=broken_contract,
        code=broken_code,
        scene_class_name="RealManimBubbleSort",
    )
    assert repaired.converged is True, f"Remaining: {[v.message for v in repaired.final_report.violations]}"
    assert 2 in repaired.tiers_used
    assert repaired.updated_contract.corridors[corridor_id].max_arc_height < 4.2
    print(
        f"REAL Manim Prober & Tier-2 Repair verified: initial={repaired.initial_report.summary} -> "
        f"final={repaired.final_report.summary}, tiers={repaired.tiers_used}"
    )


if __name__ == "__main__":
    test_semantic_whitelist_and_narrow_phase_geometry()
    test_in_motion_semantic_discrimination_and_subtitle_safe_zone()
    test_tier1_calibration_resolve_borrows_space_with_zero_code_edits()
    test_tier2_trajectory_reshape_and_tier3_surgical_eviction()
    test_real_manim_end_to_end_and_in_motion_repair()
    print("ALL test_occlusion_detection_and_repair PASSED!")
