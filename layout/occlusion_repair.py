"""Agent 4 Part B: Root-Cause-Driven 4-Tier Self-Calibrating Repair Engine.

Eliminates the "whack-a-mole / cascading collision" flaw of local pairwise
code-patching (SGA / Code2Video) via strict escalation with monotonic acceptance:

  Tier 1 (0 LLM, 0 code logic edits):
    Feed TRUE measured rendered dimensions back into Agent 2's constraint solver
    (with Mental-Map anchoring) to globally rebalance Zone splits & scales and
    update ONLY the embedded `LAYOUT_CONTRACT` dict.
  Tier 2 (Trajectory & Corridor Reshaping — 0 static layout movement):
    Clamp or flip `max_arc_height` / `arc_direction`, or insert obstacle-free
    corridor waypoints to fix mid-motion collisions (0 < alpha < 1).
  Tier 3 (ID-Grounded Surgical Patching):
    Deterministically insert missing `self.evict_entity(...)` before colliding
    Beats (for lifecycle residue), or patch specific violating lines via AST-verified
    minimal edits.
  Tier 4 (Cross-Agent Pedagogical Content Fallback):
    When true measured sizes prove physically UNSAT, shorten/split long captions,
    fold verbose code windows, or time-multiplex concurrent panels, then re-solve.
"""

from __future__ import annotations

import ast
import copy
import logging
import re
from typing import Callable, Dict, List, Optional, Tuple

from agents.layout_preset_agent import LayoutPresetAgent
from layout.models import (
    AlgorithmScriptPlan,
    DetectionReport,
    LayoutContract,
    OcclusionViolation,
    RepairAction,
    RepairReport,
    RootCauseClass,
    SemanticRole,
    ViolationType,
)
from layout.runtime import update_layout_contract_in_code

logger = logging.getLogger(__name__)


def _rank_key(report: DetectionReport) -> Tuple[int, int, float]:
    """Lower is better: strictly prioritize eliminating fatal, then moderate, then maximizing score."""
    return (report.fatal_count, report.moderate_count, -report.spatial_quality_score)


def _is_strictly_better(before: DetectionReport, after: DetectionReport) -> bool:
    return _rank_key(after) < _rank_key(before)


class OcclusionRepairEngine:
    """4-Tier hierarchical repair loop with monotonic acceptance & rollback."""

    def __init__(
        self,
        preset_agent: LayoutPresetAgent,
        max_rounds: int = 3,
        llm_surgical_patcher: Optional[Callable[[str, List[OcclusionViolation]], str]] = None,
        auto_calibrate_proportions: bool = False,
    ) -> None:
        self.preset_agent = preset_agent
        self.max_rounds = max_rounds
        self.llm_surgical_patcher = llm_surgical_patcher
        self.auto_calibrate_proportions = auto_calibrate_proportions

    # ------------------------------------------------------------------
    # Tier 1: Real-size feedback -> global incremental constraint re-solve
    # ------------------------------------------------------------------
    def apply_tier1_calibration(
        self,
        plan: AlgorithmScriptPlan,
        contract: LayoutContract,
        code: str,
        report: DetectionReport,
    ) -> Tuple[LayoutContract, str, bool, str]:
        if not report.measured_sizes:
            return contract, code, False, "No measured_sizes available for Tier-1 calibration"

        # Slightly inflate measured dimensions of currently colliding/clamped entities by a 6% safety buffer
        calibrated_sizes: Dict[str, Tuple[float, float]] = dict(report.measured_sizes)
        target_ids: set[str] = set()
        for v in report.violations:
            if v.cause_class == RootCauseClass.SIZE_ESTIMATION_DRIFT:
                for eid in (v.entity_a, v.entity_b):
                    if eid in calibrated_sizes:
                        w, h = calibrated_sizes[eid]
                        calibrated_sizes[eid] = (w * 1.06, h * 1.06)
                        target_ids.add(eid)

        new_contract = self.preset_agent.execute(
            plan=plan,
            measured_sizes=calibrated_sizes,
            previous_contract=contract,
        )
        if not new_contract.satisfiable:
            return (
                new_contract,
                code,
                False,
                f"Tier-1 calibration proved UNSAT ({'; '.join(new_contract.unsat_reasons)}); escalate to Tier 4",
            )

        updated_code, replaced = update_layout_contract_in_code(code, new_contract)
        if not replaced:
            return contract, code, False, "Code is missing LAYOUT_CONTRACT markers; cannot apply parameter-only swap"

        return (
            new_contract,
            updated_code,
            True,
            f"Globally re-solved layout using true measured sizes for {sorted(target_ids) or 'all entities'} (0 code logic edits)",
        )

    # ------------------------------------------------------------------
    # Tier 2: Trajectory & corridor parameter reshaping (0 static moves)
    # ------------------------------------------------------------------
    def apply_tier2_trajectory_reshape(
        self,
        contract: LayoutContract,
        code: str,
        report: DetectionReport,
    ) -> Tuple[LayoutContract, str, bool, str]:
        motion_violations = [
            v
            for v in report.violations
            if v.is_in_motion or v.violation_type in {ViolationType.IN_MOTION_COLLISION, ViolationType.CORRIDOR_BREACH}
        ]
        if not motion_violations:
            return contract, code, False, "No mid-motion collisions present"

        new_contract = copy.deepcopy(contract)
        modified: List[str] = []

        for cid, corridor in new_contract.corridors.items():
            if corridor.kind == "swap_arc":
                # Check if motion collided above (e.g., caption/title) -> reduce arch height or flip down
                hit_above = any(
                    v.measured_bbox_b is not None
                    and v.measured_bbox_a is not None
                    and v.measured_bbox_b.cy >= v.measured_bbox_a.cy
                    for v in motion_violations
                )
                old_h = corridor.max_arc_height
                corridor_ceiling = max(0.35, (corridor.y_max - corridor.y_min) * 0.85)
                if old_h > corridor_ceiling + 0.05:
                    corridor.max_arc_height = round(corridor_ceiling, 3)
                    modified.append(f"{cid}: clamped max_arc_height {old_h:.2f} -> {corridor.max_arc_height:.2f} (corridor ceiling)")
                elif old_h > 0.42:
                    corridor.max_arc_height = max(0.32, round(old_h * 0.62, 3))
                    modified.append(f"{cid}: max_arc_height {old_h:.2f} -> {corridor.max_arc_height:.2f}")
                elif hit_above and corridor.arc_direction == "up":
                    corridor.arc_direction = "down"
                    modified.append(f"{cid}: flipped arc_direction up -> down")
                else:
                    corridor.max_arc_height = max(0.25, round(old_h * 0.75, 3))
                    modified.append(f"{cid}: clamped max_arc_height -> {corridor.max_arc_height:.2f}")
            elif corridor.kind == "cross_zone_flight":
                # Push waypoints cleanly into inter-zone gap
                mid_y = 0.5 * (corridor.y_min + corridor.y_max)
                corridor.waypoints = [(corridor.x_min + 0.3, mid_y), (corridor.x_max - 0.3, mid_y)]
                modified.append(f"{cid}: re-routed cross-zone waypoints along y={mid_y:.2f}")

        if not modified:
            return contract, code, False, "No adjustable corridor parameters found"

        updated_code, replaced = update_layout_contract_in_code(code, new_contract)
        if not replaced:
            return contract, code, False, "Missing LAYOUT_CONTRACT markers for Tier-2 update"

        return new_contract, updated_code, True, "; ".join(modified)

    # ------------------------------------------------------------------
    # Tier 3: ID-grounded surgical code patching (with AST validation)
    # ------------------------------------------------------------------
    def apply_tier3_surgical_patch(
        self,
        contract: LayoutContract,
        code: str,
        report: DetectionReport,
    ) -> Tuple[LayoutContract, str, bool, str]:
        code_violations = [
            v
            for v in report.violations
            if v.violation_type
            in {
                ViolationType.LIFECYCLE_RESIDUE,
                ViolationType.FONT_GLYPH_INCOMPATIBLE,
                ViolationType.INTRA_ENTITY_TEXT_OVERLAP,
            }
            or v.cause_class
            in {
                RootCauseClass.CODE_CONTRACT_VIOLATION,
                RootCauseClass.FONT_OR_TEXT_DEFECT,
                RootCauseClass.INTRA_PANEL_LAYOUT_BUG,
            }
        ]
        if not code_violations:
            return contract, code, False, "No code-level/lifecycle/font/intra-panel violations present"

        patched_code = code
        applied_notes: List[str] = []

        # Deterministic Rule 3a: Inject missing `self.evict_entity(stale_id)` before colliding Beat
        for v in code_violations:
            if v.violation_type == ViolationType.LIFECYCLE_RESIDUE:
                pa = contract.entity_placements.get(v.entity_a)
                pb = contract.entity_placements.get(v.entity_b)
                stale_id = v.entity_a
                if pa and pb and pb.enter_beat < pa.enter_beat:
                    stale_id = v.entity_b

                beat_marker = re.compile(
                    rf"(^[ \t]*#\s*<<<\s*BEAT_START:\s*{re.escape(v.beat_id)}.*?>>>\s*$)",
                    re.MULTILINE,
                )
                match = beat_marker.search(patched_code)
                if match:
                    indent_match = re.match(r"^[ \t]*", match.group(1))
                    indent = indent_match.group(0) if indent_match else "        "
                    evict_line = f"{indent}self.evict_entity({stale_id!r})  # Tier-3 surgical eviction"
                    if evict_line not in patched_code:
                        patched_code = beat_marker.sub(
                            lambda m: f"{m.group(1)}\n{evict_line}",
                            patched_code,
                            count=1,
                        )
                        applied_notes.append(f"Inserted eviction of '{stale_id}' at {v.beat_id}")

        # Deterministic Rule 3c: Auto-repair ASCII-only monospace font used on CJK text (eliminates tofu boxes!)
        font_violations = [v for v in code_violations if v.violation_type == ViolationType.FONT_GLYPH_INCOMPATIBLE]
        if font_violations:
            bad_fonts = sorted(
                {
                    v.entity_b.split(":", 1)[1].strip()
                    for v in font_violations
                    if isinstance(v.entity_b, str) and v.entity_b.startswith("FONT:")
                }
            ) or ["Consolas", "Courier New", "Courier"]
            font_changed = False
            for bf in bad_fonts:
                pat = re.compile(rf"""(font\s*=\s*)(["']){re.escape(bf)}\2""", flags=re.IGNORECASE)
                new_code, n_sub = pat.subn(r'\1"Microsoft YaHei"', patched_code)
                if n_sub > 0:
                    patched_code = new_code
                    font_changed = True
                    applied_notes.append(
                        f"Replaced ASCII-only font '{bf}' with CJK-safe 'Microsoft YaHei' ({n_sub} call(s))"
                    )
            if not font_changed:
                # Fallback: replace any bare ASCII monospace string literal assigned to font variable
                pat_any = re.compile(r"""(["'])(Consolas|Courier New|Courier|Monaco|Menlo)\1""", flags=re.IGNORECASE)
                new_code, n_sub = pat_any.subn('"Microsoft YaHei"', patched_code)
                if n_sub > 0:
                    patched_code = new_code
                    applied_notes.append(f"Replaced ASCII-only monospace font literal(s) with 'Microsoft YaHei' ({n_sub})")

        # Deterministic Rule 3d: Auto-repair intra-entity text-line overlap (e.g. blank-line Text(" ") collapse
        # or overly tight VGroup.arrange(DOWN, buff=...))
        intra_violations = [v for v in code_violations if v.violation_type == ViolationType.INTRA_ENTITY_TEXT_OVERLAP]
        if intra_violations:
            # 1. Replace zero-height blank Text("") / Text(" ") calls with fixed-height invisible Rectangle spacer
            blank_text_pat = re.compile(r"""Text\(\s*(["'])\s*\1[^)]*\)""")
            new_code, n_blank = blank_text_pat.subn(
                "Rectangle(width=0.1, height=0.18, stroke_opacity=0.0, fill_opacity=0.0)",
                patched_code,
            )
            if n_blank > 0:
                patched_code = new_code
                applied_notes.append(f"Replaced {n_blank} zero-height blank Text() call(s) with fixed-height spacer Rectangle")

            # 2. Replace dynamic blank-line fallback `else " "` in Text(...) loops with non-empty spacer fallback
            blank_ternary_pat = re.compile(r"""(if\s+\w+\s+else\s+)(["'])\s*\2""")
            new_code, n_tern = blank_ternary_pat.subn(r'\1"."', patched_code)
            if n_tern > 0:
                patched_code = new_code
                applied_notes.append(f"Patched {n_tern} zero-height blank-string fallback(s) in text layout")

            # 3. Strip pure empty-string elements `""` inside multi-line code list literals that collapse VGroup.arrange
            empty_list_item_pat = re.compile(r"""^\s*(["'])\s*\1\s*,\s*$""", flags=re.MULTILINE)
            new_code, n_empty_item = empty_list_item_pat.subn("", patched_code)
            if n_empty_item > 0:
                patched_code = new_code
                applied_notes.append(f"Removed {n_empty_item} zero-height empty string entry(s) from code list")

            # 4. Gently increase tight vertical arrange(DOWN, ..., buff=...) when buff < 0.10
            def _bump_buff(m: re.Match) -> str:
                val = float(m.group(2))
                if val < 0.12:
                    bumped = round(min(0.18, val + 0.08), 3)
                    return f"{m.group(1)}{bumped}"
                return m.group(0)

            arrange_buff_pat = re.compile(r"""(\.arrange\(\s*DOWN[^)]*buff\s*=\s*)(-?\d*\.?\d+)""")
            new_code = arrange_buff_pat.sub(_bump_buff, patched_code)
            if new_code != patched_code:
                patched_code = new_code
                applied_notes.append("Increased vertical VGroup.arrange(DOWN, buff=...) spacing to eliminate intra-panel line overlap")

        # Optional Rule 3b: Delegate remaining complex non-eviction code violations to localized LLM patcher
        if not applied_notes and self.llm_surgical_patcher is not None:
            candidate = self.llm_surgical_patcher(patched_code, code_violations)
            if candidate and candidate != patched_code:
                patched_code = candidate
                applied_notes.append(f"Applied LLM surgical patch for {len(code_violations)} code violation(s)")

        if not applied_notes:
            return contract, code, False, "No Tier-3 surgical patch could be synthesized"

        # Mandatory AST parse validation (rollback if invalid)
        try:
            ast.parse(patched_code)
        except SyntaxError as exc:
            return contract, code, False, f"Tier-3 patch failed AST validation ({exc}); rolled back"

        return contract, patched_code, True, "; ".join(applied_notes)

    # ------------------------------------------------------------------
    # Tier 4: Cross-agent pedagogical content reduction on UNSAT
    # ------------------------------------------------------------------
    def apply_tier4_content_fallback(
        self,
        plan: AlgorithmScriptPlan,
        contract: LayoutContract,
        code: str,
        report: DetectionReport,
    ) -> Tuple[LayoutContract, str, bool, List[str]]:
        suggestions: List[str] = []
        plan_copy = copy.deepcopy(plan)
        reduced = False

        # 1. Fold code panels to focused 4-line window
        for ent in plan_copy.entities:
            if ent.role == SemanticRole.CODE_PANEL and len(ent.structure.code_lines) > 4:
                ent.structure.code_lines = ent.structure.code_lines[:4]
                ent.structure.longest_text = max(ent.structure.code_lines, key=len, default="")
                suggestions.append(f"Folded '{ent.entity_id}' to compact 4-line focal window")
                reduced = True

        # 2. Shorten verbose captions / complexity cards
        for ent in plan_copy.entities:
            if ent.role in {SemanticRole.STEP_CAPTION, SemanticRole.COMPLEXITY_CARD}:
                if len(ent.structure.longest_text) > 18:
                    ent.structure.longest_text = ent.structure.longest_text[:18]
                    ent.structure.sample_texts = [ent.structure.longest_text]
                    suggestions.append(f"Condensed '{ent.entity_id}' caption text to <=18 chars")
                    reduced = True

        # 3. Scale down non-primary panel floors gently to guarantee SAT
        for ent in plan_copy.entities:
            if ent.role != SemanticRole.PRIMARY_STRUCTURE:
                ent.scale_min = 0.36
                reduced = True

        if not reduced:
            return contract, code, False, suggestions

        # Re-solve without stale inflated sizes for newly condensed entities
        filtered_measured = {
            eid: sz
            for eid, sz in report.measured_sizes.items()
            if not any(
                e.entity_id == eid and e.role in {SemanticRole.CODE_PANEL, SemanticRole.STEP_CAPTION, SemanticRole.COMPLEXITY_CARD}
                for e in plan_copy.entities
            )
        }
        new_contract = self.preset_agent.execute(
            plan=plan_copy,
            measured_sizes=filtered_measured,
            previous_contract=contract,
        )
        updated_code, replaced = update_layout_contract_in_code(code, new_contract)
        if not replaced:
            return new_contract, code, False, suggestions
        return new_contract, updated_code, True, suggestions

    def _try_proportions_calibration(
        self,
        plan: AlgorithmScriptPlan,
        contract: LayoutContract,
        code: str,
        report: DetectionReport,
        detect_fn: Callable[[str, LayoutContract], DetectionReport],
    ) -> Tuple[LayoutContract, str, DetectionReport, Optional[RepairAction]]:
        """Optional 0-LLM Tier-1 proportions calibration when measured Manim sizes
        differ substantially (>20%) from pre-code estimates despite 0 collisions."""
        canonical_ids = {e.entity_id for e in plan.entities}
        canonical_measured = {
            eid: sz for eid, sz in (report.measured_sizes or {}).items() if eid in canonical_ids
        }
        if not canonical_measured:
            return contract, code, report, None

        drift_detected = False
        for eid, (mw, mh) in canonical_measured.items():
            pl = contract.entity_placements.get(eid)
            if pl and pl.intrinsic_width > 0.1 and pl.intrinsic_height > 0.1:
                wr = mw / pl.intrinsic_width
                hr = mh / pl.intrinsic_height
                if wr > 1.20 or wr < 0.80 or hr > 1.20 or hr < 0.80:
                    drift_detected = True
                    break
        if not drift_detected:
            return contract, code, report, None

        cal_contract = self.preset_agent.execute(
            plan=plan,
            measured_sizes=canonical_measured,
            previous_contract=None,
        )
        if not cal_contract.satisfiable:
            return contract, code, report, None
        cal_code, replaced = update_layout_contract_in_code(code, cal_contract)
        if not replaced:
            return contract, code, report, None
        cal_report = detect_fn(cal_code, cal_contract)
        if cal_report.passed and cal_report.spatial_quality_score >= report.spatial_quality_score:
            action = RepairAction(
                round_index=0,
                tier=1,
                strategy="tier1_proportions_calibration",
                target_ids=sorted(canonical_measured.keys()),
                accepted=True,
                details="Auto-calibrated zone proportions using true measured Manim Mobject sizes (0 LLM calls)",
                score_before=report.spatial_quality_score,
                score_after=cal_report.spatial_quality_score,
            )
            return cal_contract, cal_code, cal_report, action
        return contract, code, report, None

    # ------------------------------------------------------------------
    # Full Closed-Loop Monotonic Self-Calibrating Repair Driver
    # ------------------------------------------------------------------
    def repair(
        self,
        plan: AlgorithmScriptPlan,
        contract: LayoutContract,
        code: str,
        detect_fn: Callable[[str, LayoutContract], DetectionReport],
    ) -> RepairReport:
        initial_report = detect_fn(code, contract)
        if initial_report.passed:
            final_contract, final_code, final_report = contract, code, initial_report
            actions: List[RepairAction] = []
            tiers_used: List[int] = []
            if self.auto_calibrate_proportions:
                final_contract, final_code, final_report, cal_act = self._try_proportions_calibration(
                    plan, contract, code, initial_report, detect_fn
                )
                if cal_act is not None:
                    actions.append(cal_act)
                    tiers_used.append(1)
            return RepairReport(
                converged=True,
                rounds_executed=0,
                tiers_used=tiers_used,
                actions=actions,
                initial_report=initial_report,
                final_report=final_report,
                updated_contract=final_contract,
                updated_code=final_code,
            )

        cur_contract = contract
        cur_code = code
        cur_report = initial_report
        actions = []
        tiers_used = []
        fallback_suggestions: List[str] = []

        for round_idx in range(1, self.max_rounds + 1):
            if cur_report.passed:
                break

            # Determine ordered escalation tiers for current remaining violations
            has_motion = any(v.is_in_motion or v.violation_type == ViolationType.IN_MOTION_COLLISION for v in cur_report.violations)
            has_code = any(
                v.violation_type
                in {
                    ViolationType.LIFECYCLE_RESIDUE,
                    ViolationType.FONT_GLYPH_INCOMPATIBLE,
                    ViolationType.INTRA_ENTITY_TEXT_OVERLAP,
                }
                or v.cause_class
                in {
                    RootCauseClass.CODE_CONTRACT_VIOLATION,
                    RootCauseClass.FONT_OR_TEXT_DEFECT,
                    RootCauseClass.INTRA_PANEL_LAYOUT_BUG,
                }
                for v in cur_report.violations
            )
            has_drift = any(v.cause_class == RootCauseClass.SIZE_ESTIMATION_DRIFT for v in cur_report.violations)

            candidate_tiers: List[int] = []
            if has_code:
                candidate_tiers.append(3)
            if has_drift:
                candidate_tiers.append(1)
            if has_motion:
                candidate_tiers.append(2)
            for fallback_t in (1, 2, 3, 4):
                if fallback_t not in candidate_tiers:
                    candidate_tiers.append(fallback_t)

            improved_this_round = False
            for tier in candidate_tiers:
                score_before = cur_report.spatial_quality_score
                if tier == 1:
                    cand_contract, cand_code, ok, note = self.apply_tier1_calibration(
                        plan, cur_contract, cur_code, cur_report
                    )
                    strategy = "tier1_calibration_resolve"
                elif tier == 2:
                    cand_contract, cand_code, ok, note = self.apply_tier2_trajectory_reshape(
                        cur_contract, cur_code, cur_report
                    )
                    strategy = "tier2_trajectory_reshape"
                elif tier == 3:
                    cand_contract, cand_code, ok, note = self.apply_tier3_surgical_patch(
                        cur_contract, cur_code, cur_report
                    )
                    strategy = "tier3_surgical_patch"
                else:
                    cand_contract, cand_code, ok, suggs = self.apply_tier4_content_fallback(
                        plan, cur_contract, cur_code, cur_report
                    )
                    fallback_suggestions.extend(suggs)
                    note = "; ".join(suggs) if suggs else "No content reduction applicable"
                    strategy = "tier4_content_fallback"

                if not ok:
                    actions.append(
                        RepairAction(
                            round_index=round_idx,
                            tier=tier,
                            strategy=strategy,
                            accepted=False,
                            details=note,
                            score_before=score_before,
                            score_after=score_before,
                        )
                    )
                    continue

                cand_report = detect_fn(cand_code, cand_contract)
                accepted = _is_strictly_better(cur_report, cand_report) or cand_report.passed
                actions.append(
                    RepairAction(
                        round_index=round_idx,
                        tier=tier,
                        strategy=strategy,
                        target_ids=sorted({v.entity_a for v in cur_report.violations}),
                        accepted=accepted,
                        details=note,
                        score_before=score_before,
                        score_after=cand_report.spatial_quality_score,
                    )
                )
                if accepted:
                    cur_contract = cand_contract
                    cur_code = cand_code
                    cur_report = cand_report
                    if tier not in tiers_used:
                        tiers_used.append(tier)
                    improved_this_round = True
                    break

            if not improved_this_round:
                break

        return RepairReport(
            converged=cur_report.passed,
            rounds_executed=max((a.round_index for a in actions), default=0),
            tiers_used=tiers_used,
            actions=actions,
            initial_report=initial_report,
            final_report=cur_report,
            updated_contract=cur_contract,
            updated_code=cur_code,
            content_fallback_suggestions=fallback_suggestions,
        )
