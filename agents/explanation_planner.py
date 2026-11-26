"""Agent 3: Algorithm Explanation Planning Agent (Table 3 -> Table 4 Beats).

Plans pedagogical narration using the 3-layer What -> Why -> Idea framework, applies
duration-aware pacing (First-Encounter / Branch-Contrast / Fast-Forward merge), and
splits steps into atomic audio-visual synchronization Beats (1 Beat = 1 voiceover block).
Also provides clean converters into ConceptAnalysis and Beat-anchored ScenePlan for ManimAgent.
"""

from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional, Set

from agents.algorithm_models import (
    AlgorithmAnalysisTable,
    AlgorithmExplanationTable,
    AlgorithmStep,
    AlgorithmStepTable,
    ExecutionEvent,
    ExplanationBeat,
    VisualOp,
)
from agents.base import BaseAgent
from agents.concept_interpreter import ConceptAnalysis, SubConcept
from agents.manim_models import SceneAction, ScenePlan


def estimate_narration_duration(narration: str, target_language: str = "Chinese") -> float:
    """Estimate spoken duration in seconds (Chinese ~4.0 chars/sec, English ~2.4 words/sec)."""
    text = (narration or "").strip()
    if not text:
        return 2.0
    is_zh = target_language.lower().startswith("zh") or target_language.lower() == "chinese"
    if is_zh:
        chars = len(re.sub(r"\s+", "", text))
        return round(max(2.0, chars / 4.0 + 0.8), 1)
    words = len(text.split())
    return round(max(2.0, words / 2.4 + 0.8), 1)


def _build_visual_ops_for_events(
    events: List[ExecutionEvent],
    highlight_lines: List[int],
) -> tuple[List[str], List[VisualOp]]:
    """Derive deterministic abstract visual_ops and focus_entities from Table 2 events."""
    focus_entities: List[str] = []
    visual_ops: List[VisualOp] = []

    if highlight_lines:
        visual_ops.append(VisualOp(op="highlight_code", lines=list(highlight_lines)))

    for ev in events:
        if ev.event_type == "condition":
            visual_ops.append(
                VisualOp(
                    op="compare_condition",
                    lines=[ev.line],
                    targets=list(ev.involved_vars),
                    params={
                        "code_id": ev.code_id,
                        "result": ev.condition_value,
                        "summary": ev.result_summary,
                    },
                )
            )
        for d in ev.diffs:
            if d.target and d.target not in focus_entities:
                focus_entities.append(d.target)
            if d.op == "relink":
                visual_ops.append(
                    VisualOp(
                        op="link_pointer",
                        lines=[ev.line],
                        targets=[d.target],
                        params={"before": d.before, "after": d.after},
                    )
                )
            elif d.op == "swap":
                visual_ops.append(
                    VisualOp(
                        op="swap_elements",
                        lines=[ev.line],
                        targets=[d.target],
                        params={"before": d.before, "after": d.after, "location": d.location},
                    )
                )
            elif d.op == "array_write":
                visual_ops.append(
                    VisualOp(
                        op="update_array_cell",
                        lines=[ev.line],
                        targets=[d.target],
                        params={"before": d.before, "after": d.after, "location": d.location},
                    )
                )
            elif d.op in ("assign", "node_create"):
                visual_ops.append(
                    VisualOp(
                        op="update_var",
                        lines=[ev.line],
                        targets=[d.target],
                        params={"before": d.before, "after": d.after},
                    )
                )
            elif d.op == "call":
                visual_ops.append(
                    VisualOp(
                        op="push_call_frame",
                        lines=[ev.line],
                        targets=[d.target],
                        params={"depth": ev.depth, "frame_id": ev.frame_id, "args": d.after},
                    )
                )
            elif d.op == "return":
                visual_ops.append(
                    VisualOp(
                        op="return_value",
                        lines=[ev.line],
                        targets=[d.target],
                        params={"depth": ev.depth, "value": d.after},
                    )
                )

    return focus_entities, visual_ops


def plan_explanation_deterministic(
    analysis: AlgorithmAnalysisTable,
    step_table: AlgorithmStepTable,
    *,
    duration_limit_sec: float = 90.0,
    target_language: str = "Chinese",
) -> AlgorithmExplanationTable:
    """Deterministic Beat-driven explanation planner following the 3 Beat-splitting rules."""
    code_table = analysis.code_elements
    elem_by_id = {e.id: e for e in code_table.elements}
    events_by_id = {e.event_id: e for e in analysis.execution_trace.events}
    is_zh = target_language.lower().startswith("zh") or target_language.lower() == "chinese"

    opening_sentences = (
        [
            f"本视频演示算法：{code_table.algorithm_name}。",
            f"核心思想：{code_table.core_idea}。",
            f"我们用具体输入 {analysis.execution_trace.input_case} 逐步追踪代码与状态变化。",
        ]
        if is_zh
        else [
            f"This lesson demonstrates {code_table.algorithm_name}.",
            f"Core idea: {code_table.core_idea}.",
            f"We trace input {analysis.execution_trace.input_case} step by step alongside the code.",
        ]
    )

    beats: List[ExplanationBeat] = []
    explained_code_ids: Set[str] = set()

    # Merge consecutive REPETITIVE steps if duration budget is tight
    steps = step_table.steps
    compact_step_groups: List[List[AlgorithmStep]] = []
    est_if_unmerged = len(steps) * 10.0
    should_merge_repetitive = est_if_unmerged > duration_limit_sec * 0.85

    i = 0
    while i < len(steps):
        st = steps[i]
        if should_merge_repetitive and st.pacing_hint in ("REPETITIVE", "FAST_FORWARD"):
            merged = [st]
            while i + 1 < len(steps) and steps[i + 1].pacing_hint in ("REPETITIVE", "FAST_FORWARD"):
                i += 1
                merged.append(steps[i])
            compact_step_groups.append(merged)
        else:
            compact_step_groups.append([st])
        i += 1

    for group in compact_step_groups:
        # Case A: Merged fast-forward group -> 1 Beat
        if len(group) > 1:
            primary = group[0]
            all_step_ids = [s.step_id for s in group]
            all_trace_ids = [tid for s in group for tid in s.trace_ids]
            all_events = [events_by_id[tid] for tid in all_trace_ids if tid in events_by_id]
            lines = sorted({e.line for e in all_events})
            focus, vops = _build_visual_ops_for_events(all_events, lines)
            narration = (
                f"接下来第 {group[0].step_index} 到第 {group[-1].step_index} 步沿用相同规则快速推进，"
                f"最终状态更新为：{group[-1].state_after}。"
                if is_zh
                else f"Steps {group[0].step_index} through {group[-1].step_index} follow the same rule quickly, reaching state {group[-1].state_after}."
            )
            dur = estimate_narration_duration(narration, target_language)
            beats.append(
                ExplanationBeat(
                    beat_id=f"B{primary.step_index}.1",
                    step_id=primary.step_id,
                    step_ids=all_step_ids,
                    trace_ids=all_trace_ids,
                    code_element_ids=list(primary.code_element_ids),
                    highlight_lines=lines,
                    teaching_intent="FAST_FORWARD",
                    teaching_point=(
                        f"合并快进 {all_step_ids[0]}~{all_step_ids[-1]}"
                        if is_zh
                        else f"Fast-forward {all_step_ids[0]} to {all_step_ids[-1]}"
                    ),
                    narration=narration,
                    focus_entities=focus,
                    visual_ops=vops,
                    expected_end_state=group[-1].state_after,
                    pacing_mode="FAST_FORWARD",
                    estimated_duration_sec=dur,
                    word_budget=max(10, int(dur * 4)),
                )
            )
            continue

        # Case B: Single step -> split into Beats on key state/code transitions (Rule 1 & Rule 2)
        st = group[0]
        step_events = [events_by_id[tid] for tid in st.trace_ids if tid in events_by_id]
        if not step_events:
            continue

        # Identify transition buckets inside this step:
        #   - Filter trivial loop_condition==True checks into the next substantive event
        #   - Keep branch_condition, pointer relinks, swaps, key updates, calls, returns as distinct Beats
        buckets: List[List[ExecutionEvent]] = []
        pending_aux: List[ExecutionEvent] = []

        for ev in step_events:
            el = elem_by_id.get(ev.code_id)
            is_trivial_loop_enter = (
                el is not None and el.kind == "loop_condition" and ev.condition_value is True
            )
            if is_trivial_loop_enter:
                pending_aux.append(ev)
                continue

            # Group consecutive init events into one Beat
            if ev.event_type in ("init", "call") and st.step_index == 1:
                if buckets and all(x.event_type in ("init", "call") for x in buckets[-1]):
                    buckets[-1].append(ev)
                else:
                    buckets.append(pending_aux + [ev])
                    pending_aux = []
                continue

            # Start a new Beat whenever code_id / visual focus changes to a key condition or update
            buckets.append(pending_aux + [ev])
            pending_aux = []

        if pending_aux:
            if buckets:
                buckets[-1].extend(pending_aux)
            else:
                buckets.append(pending_aux)

        # Merge trivial trailing index increment (e.g., i += 1) into previous beat when not first encounter
        merged_buckets: List[List[ExecutionEvent]] = []
        for b in buckets:
            last_ev = b[-1]
            last_el = elem_by_id.get(last_ev.code_id)
            is_simple_inc = (
                last_el is not None
                and last_el.kind == "update_stmt"
                and "+= 1" in last_el.code
                and last_ev.code_id in explained_code_ids
                and len(merged_buckets) > 0
            )
            if is_simple_inc:
                merged_buckets[-1].extend(b)
            else:
                merged_buckets.append(b)
            for ev in b:
                explained_code_ids.add(ev.code_id)

        for sub_idx, b_events in enumerate(merged_buckets, start=1):
            primary_ev = b_events[-1]
            primary_el = elem_by_id.get(primary_ev.code_id)
            highlight_lines = sorted({e.line for e in b_events})
            code_ids = []
            for e in b_events:
                if e.code_id not in code_ids:
                    code_ids.append(e.code_id)
                for vid in e.involved_vars:
                    if vid not in code_ids:
                        code_ids.append(vid)

            role_hint = primary_el.role if primary_el else ""
            has_relink = any(d.op == "relink" for e in b_events for d in e.diffs)

            if st.pacing_hint == "TERMINATION":
                intent = "INVARIANT_SUMMARY"
            elif st.pacing_hint == "CONTRAST" and any(e.event_type == "condition" for e in b_events):
                intent = "BRANCH_CONTRAST"
            elif has_relink:
                intent = "CODE_LOGIC_WHY"
            elif st.step_index == 1:
                intent = "FIRST_ENCOUNTER"
            else:
                intent = "STATE_COMPLETION"

            facts = "；".join(e.result_summary for e in b_events if e.result_summary)
            if is_zh:
                parts = [f"看到第 {primary_ev.line} 行：{facts}。"]
                if role_hint:
                    parts.append(f"这行代码的作用是{role_hint}。")
                if intent == "BRANCH_CONTRAST" and st.skipped_code_ids:
                    parts.append(f"由于条件不成立，本次跳过了 {', '.join(st.skipped_code_ids)}，保持原状态不变。")
                elif intent == "INVARIANT_SUMMARY" and code_table.invariants:
                    parts.append(f"结合核心不变量“{code_table.invariants[0]}”，此时即可确认最终结果。")
                narration = "".join(parts)
            else:
                parts = [f"At line {primary_ev.line}: {facts}."]
                if role_hint:
                    parts.append(f" This statement serves to {role_hint}.")
                narration = "".join(parts)

            focus, vops = _build_visual_ops_for_events(b_events, highlight_lines)
            dur = estimate_narration_duration(narration, target_language)
            pacing_mode = "DETAILED" if st.pacing_hint in ("DETAILED", "CONTRAST") else "NORMAL"

            beats.append(
                ExplanationBeat(
                    beat_id=f"B{st.step_index}.{sub_idx}",
                    step_id=st.step_id,
                    step_ids=[st.step_id],
                    trace_ids=[e.event_id for e in b_events],
                    code_element_ids=code_ids,
                    highlight_lines=highlight_lines,
                    teaching_intent=intent,  # type: ignore[arg-type]
                    teaching_point=role_hint or st.operation_summary[:40],
                    code_meaning_explained=role_hint,
                    algorithm_idea_link=code_table.invariants[0] if code_table.invariants else code_table.core_idea,
                    narration=narration,
                    focus_entities=focus,
                    visual_ops=vops,
                    expected_end_state=json.dumps(primary_ev.state_snapshot, ensure_ascii=False),
                    pacing_mode=pacing_mode,  # type: ignore[arg-type]
                    estimated_duration_sec=dur,
                    word_budget=max(12, int(dur * 4)),
                )
            )

    total_est = round(
        sum(estimate_narration_duration(s, target_language) for s in opening_sentences)
        + sum(b.estimated_duration_sec for b in beats),
        1,
    )
    closing = (
        f"至此，{code_table.algorithm_name} 执行完成，返回结果为 {analysis.execution_trace.final_return}。"
        if is_zh
        else f"{code_table.algorithm_name} completes with return value {analysis.execution_trace.final_return}."
    )

    return AlgorithmExplanationTable(
        algorithm_name=code_table.algorithm_name,
        target_language=target_language,
        duration_limit_sec=duration_limit_sec,
        total_estimated_duration_sec=total_est,
        opening_sentences=opening_sentences,
        beats=beats,
        closing_summary=closing,
    )


class AlgorithmExplanationAgent(BaseAgent):
    """Agent 3: Transforms Table 3 into a duration-bounded, Beat-driven explanation plan (Table 4)."""

    SYSTEM_PROMPT = """You are the Algorithm Explanation Planning Agent (Agent 3) in an execution-grounded algorithm teaching video pipeline.

YOUR MISSION
Convert the Algorithm Step Table (Table 3) into a **Beat-driven Explanation Table (Table 4)** that genuinely teaches the algorithm's **core idea** and **why essential lines of code exist**—NEVER just reading numbers out loud like a dry log!

3-LAYER PEDAGOGY FRAMEWORK (What -> Why -> Idea)
For key beats, weave together:
1. **What**: The factual state change from Table 2/3 (exact values, branch True/False, pointer targets).
2. **Why**: Why this line of code is necessary (e.g., why `s.next = p.next` MUST precede `p.next = s` to prevent losing the tail; why `i` starts at `1` instead of `0`).
3. **Idea**: How this action maintains the algorithm's core idea or invariant.

PACING & DURATION BUDGET ({duration_limit_sec}s total target)
- `FIRST_ENCOUNTER` / `CODE_LOGIC_WHY`: Explain thoroughly (2-3 sentences) when a critical line/rule first appears.
- `BRANCH_CONTRAST`: Highlight the contrast when a condition evaluates to the opposite boolean compared to earlier.
- `FAST_FORWARD`: When steps repeat an already-explained branch and budget is tight, merge consecutive repetitive steps into ONE fast-forward Beat (`step_ids: ["Step 5", "Step 6"]`).
- `INVARIANT_SUMMARY`: At termination, link the loop-exit/base-case condition to correctness.

BEAT SPLITTING RULES (1 Beat = 1 Manim `with self.voiceover(...)` block)
- A Beat is NOT "one sentence"; it is **one screen-state hold period** (1-3 sentences) while the code highlight and visual focus stay on the same key operation.
- Split a Step into a new Beat whenever the code highlight jumps to a new key statement and the screen performs a new visual action.
- Merge trivial auxiliary events (like routine loop-entry checks or repeated `i += 1`) into adjacent Beats.
- Never invent values or branches that did not occur in Table 2.

LANGUAGE DIRECTIVE
Write `opening_sentences`, `teaching_point`, `code_meaning_explained`, `algorithm_idea_link`, `narration`, `expected_end_state`, and `closing_summary` in {target_language}.
Keep `opening_sentences` to 3-4 short standalone sentences (each ending with terminal punctuation).

STRICT JSON OUTPUT FORMAT
Return ONLY valid JSON:
{{
  "opening_sentences": ["sentence 1.", "sentence 2.", "sentence 3."],
  "beats": [
    {{
      "beat_id": "B1.1",
      "step_id": "Step 1",
      "step_ids": ["Step 1"],
      "trace_ids": ["S01", "S02"],
      "code_element_ids": ["U1", "U2"],
      "highlight_lines": [2, 3],
      "teaching_intent": "FIRST_ENCOUNTER",
      "teaching_point": "string",
      "code_meaning_explained": "string",
      "algorithm_idea_link": "string",
      "narration": "1-3 natural sentences read verbatim by TTS",
      "focus_entities": ["best", "a[0]"],
      "visual_ops": [
        {{"op": "highlight_code", "lines": [2, 3], "targets": [], "params": {{}}}},
        {{"op": "update_var", "lines": [2], "targets": ["best"], "params": {{"after": 3}}}}
      ],
      "expected_end_state": "string",
      "pacing_mode": "DETAILED"
    }}
  ],
  "closing_summary": "string"
}}
"""

    def __init__(
        self,
        api_key: str = "",
        base_url: str = "",
        model: str = "",
        reasoning_tokens: Optional[float] = None,
        reasoning_effort: Optional[str] = None,
        temperature: float = 0.35,
    ):
        super().__init__(
            api_key=api_key,
            base_url=base_url,
            model=model,
            reasoning_tokens=reasoning_tokens,
            reasoning_effort=reasoning_effort,
        )
        self.temperature = temperature

    def _ground_beats(
        self,
        raw_resp: Dict[str, Any],
        analysis: AlgorithmAnalysisTable,
        step_table: AlgorithmStepTable,
        duration_limit_sec: float,
        target_language: str,
    ) -> AlgorithmExplanationTable:
        events_by_id = {e.event_id: e for e in analysis.execution_trace.events}
        elem_by_id = {e.id: e for e in analysis.code_elements.elements}
        max_line = max(1, len(analysis.code_elements.source_code.splitlines()))
        valid_intents = {
            "OPENING",
            "FIRST_ENCOUNTER",
            "CODE_LOGIC_WHY",
            "BRANCH_CONTRAST",
            "STATE_COMPLETION",
            "FAST_FORWARD",
            "INVARIANT_SUMMARY",
        }
        valid_pacing = {"DETAILED", "NORMAL", "FAST_FORWARD"}

        beats: List[ExplanationBeat] = []
        for idx, item in enumerate(raw_resp.get("beats") or [], start=1):
            if not isinstance(item, dict):
                continue
            narration = str(item.get("narration") or "").strip()
            if not narration:
                continue

            trace_ids = [t for t in (item.get("trace_ids") or []) if t in events_by_id]
            code_ids = [c for c in (item.get("code_element_ids") or []) if c in elem_by_id]

            # Ground highlight_lines to valid source lines from trace/elements
            raw_lines = [
                int(x)
                for x in (item.get("highlight_lines") or [])
                if isinstance(x, (int, float)) and 1 <= int(x) <= max_line
            ]
            if not raw_lines:
                raw_lines = sorted(
                    {events_by_id[t].line for t in trace_ids}
                    | {elem_by_id[c].line for c in code_ids}
                )

            vops: List[VisualOp] = []
            for raw_op in item.get("visual_ops") or []:
                if isinstance(raw_op, dict) and raw_op.get("op"):
                    vops.append(
                        VisualOp(
                            op=str(raw_op["op"]),
                            lines=[int(x) for x in (raw_op.get("lines") or []) if isinstance(x, (int, float))],
                            targets=[str(x) for x in (raw_op.get("targets") or [])],
                            params=dict(raw_op.get("params") or {}),
                        )
                    )
            if not vops and trace_ids:
                _, vops = _build_visual_ops_for_events(
                    [events_by_id[t] for t in trace_ids],
                    raw_lines,
                )

            intent = str(item.get("teaching_intent") or "FIRST_ENCOUNTER")
            if intent not in valid_intents:
                intent = "FIRST_ENCOUNTER"
            pacing = str(item.get("pacing_mode") or "NORMAL")
            if pacing not in valid_pacing:
                pacing = "NORMAL"

            step_id = str(item.get("step_id") or f"Step {idx}")
            step_ids = [str(s) for s in (item.get("step_ids") or [step_id])]
            dur = estimate_narration_duration(narration, target_language)

            beats.append(
                ExplanationBeat(
                    beat_id=str(item.get("beat_id") or f"B{idx}.1"),
                    step_id=step_id,
                    step_ids=step_ids,
                    trace_ids=trace_ids,
                    code_element_ids=code_ids,
                    highlight_lines=raw_lines,
                    teaching_intent=intent,  # type: ignore[arg-type]
                    teaching_point=str(item.get("teaching_point") or narration[:40]),
                    code_meaning_explained=str(item.get("code_meaning_explained") or ""),
                    algorithm_idea_link=str(item.get("algorithm_idea_link") or ""),
                    narration=narration,
                    focus_entities=[str(x) for x in (item.get("focus_entities") or [])],
                    visual_ops=vops,
                    expected_end_state=str(item.get("expected_end_state") or ""),
                    pacing_mode=pacing,  # type: ignore[arg-type]
                    estimated_duration_sec=dur,
                    word_budget=max(10, int(dur * 4)),
                )
            )

        if not beats:
            raise ValueError("LLM produced no valid beats")

        opening = [str(s).strip() for s in (raw_resp.get("opening_sentences") or []) if str(s).strip()]
        if not opening:
            fallback = plan_explanation_deterministic(
                analysis, step_table, duration_limit_sec=duration_limit_sec, target_language=target_language
            )
            opening = fallback.opening_sentences

        total_est = round(
            sum(estimate_narration_duration(s, target_language) for s in opening)
            + sum(b.estimated_duration_sec for b in beats),
            1,
        )

        return AlgorithmExplanationTable(
            algorithm_name=analysis.code_elements.algorithm_name,
            target_language=target_language,
            duration_limit_sec=duration_limit_sec,
            total_estimated_duration_sec=total_est,
            opening_sentences=opening,
            beats=beats,
            closing_summary=str(raw_resp.get("closing_summary") or ""),
        )

    def execute(
        self,
        analysis: AlgorithmAnalysisTable,
        step_table: AlgorithmStepTable,
        *,
        duration_limit_sec: float = 90.0,
        target_language: str = "Chinese",
        offline: bool = False,
    ) -> AlgorithmExplanationTable:
        """Generate Table 4 (AlgorithmExplanationTable) from Table 1-3."""
        if offline or not self.api_key or not self.model:
            return plan_explanation_deterministic(
                analysis,
                step_table,
                duration_limit_sec=duration_limit_sec,
                target_language=target_language,
            )

        user_msg = (
            f"Algorithm: {analysis.code_elements.algorithm_name}\n"
            f"Core Idea: {analysis.code_elements.core_idea}\n"
            f"Invariants: {json.dumps(analysis.code_elements.invariants, ensure_ascii=False)}\n"
            f"Input Case: {analysis.execution_trace.input_case}\n"
            f"Branch Coverage Warnings: {json.dumps(analysis.execution_trace.warnings, ensure_ascii=False)}\n"
            f"Duration Limit: {duration_limit_sec} seconds\n\n"
            f"Table 1 (Code Elements):\n"
            f"{json.dumps([e.model_dump() for e in analysis.code_elements.elements if e.watch], ensure_ascii=False, indent=2)}\n\n"
            f"Table 3 (Algorithm Steps):\n"
            f"{json.dumps(step_table.model_dump(), ensure_ascii=False, indent=2)}"
        )

        try:
            resp = self._call_llm_structured(
                system_prompt=self.SYSTEM_PROMPT.format(
                    duration_limit_sec=duration_limit_sec,
                    target_language=target_language,
                ),
                user_message=user_msg,
                temperature=self.temperature,
                max_retries=2,
            )
            return self._ground_beats(
                resp, analysis, step_table, duration_limit_sec, target_language
            )
        except Exception as exc:
            self.logger.warning(
                "Agent 3 LLM explanation planning failed; falling back to deterministic planner: %s",
                exc,
            )
            return plan_explanation_deterministic(
                analysis,
                step_table,
                duration_limit_sec=duration_limit_sec,
                target_language=target_language,
            )


def build_concept_analysis_from_tables(
    analysis: AlgorithmAnalysisTable,
    step_table: AlgorithmStepTable,
    explanation: AlgorithmExplanationTable,
) -> ConceptAnalysis:
    """Bridge the 4-table IR into ConceptAnalysis so downstream components stay 100% compatible."""
    sub_concepts: List[SubConcept] = []
    prev_id: Optional[str] = None
    for st in step_table.steps:
        sc_id = f"step_{st.step_index}"
        related_beats = [b for b in explanation.beats if st.step_id in b.step_ids or b.step_id == st.step_id]
        key_points = [b.teaching_point for b in related_beats if b.teaching_point] or [st.operation_summary]
        sub_concepts.append(
            SubConcept(
                id=sc_id,
                title=f"{st.phase}：{st.step_type}",
                description=st.operation_summary or f"{st.state_before} -> {st.state_after}",
                dependencies=[prev_id] if prev_id else [],
                key_points=key_points[:6],
            )
        )
        prev_id = sc_id

    return ConceptAnalysis(
        main_concept=analysis.code_elements.algorithm_name,
        algorithm_description="".join(explanation.opening_sentences),
        sub_concepts=sub_concepts,
    )


def build_scene_plan_from_beats(
    analysis: AlgorithmAnalysisTable,
    explanation: AlgorithmExplanationTable,
) -> ScenePlan:
    """Deterministically compile Table 4 Beats into a single continuous Beat-anchored ScenePlan."""
    actions: List[SceneAction] = [
        SceneAction(
            action_type="show_overview_instant",
            element_type="diagram",
            description=(
                "PHASE A. Draw title + COMPLETE initial data structure + algorithm source code panel "
                "in frame 0 (no animation). Voice opening sentences one by one."
            ),
            target="algorithm_overview",
            duration=round(
                sum(
                    estimate_narration_duration(s, explanation.target_language)
                    for s in explanation.opening_sentences
                ),
                1,
            ),
            parameters={
                "title": analysis.code_elements.algorithm_name,
                "sentences": list(explanation.opening_sentences),
                "source_code": analysis.code_elements.source_code,
                "input_case": analysis.execution_trace.input_case,
            },
        ),
        SceneAction(
            action_type="fade_out_title",
            element_type="none",
            description="PHASE A end. Fade out ONLY the title text; keep data structure and code panel.",
            target="intro_title_cleanup",
            duration=0.6,
            parameters={},
        ),
    ]

    for beat in explanation.beats:
        actions.append(
            SceneAction(
                action_type="beat_step",
                element_type="diagram",
                description=(
                    f"[{beat.beat_id} | {beat.step_id} | {beat.teaching_intent}] "
                    f"{beat.teaching_point} -> End state: {beat.expected_end_state}"
                ),
                target=f"beat_{beat.beat_id.replace('.', '_')}",
                duration=beat.estimated_duration_sec,
                parameters={
                    "beat_id": beat.beat_id,
                    "step_id": beat.step_id,
                    "step_ids": list(beat.step_ids),
                    "trace_ids": list(beat.trace_ids),
                    "code_element_ids": list(beat.code_element_ids),
                    "highlight_lines": list(beat.highlight_lines),
                    "teaching_intent": beat.teaching_intent,
                    "narration": beat.narration,
                    "focus_entities": list(beat.focus_entities),
                    "visual_ops": [op.model_dump() for op in beat.visual_ops],
                    "expected_end_state": beat.expected_end_state,
                    "pacing_mode": beat.pacing_mode,
                },
            )
        )

    if explanation.closing_summary:
        actions.append(
            SceneAction(
                action_type="beat_closing",
                element_type="text",
                description="PHASE D/E: Final result & algorithm invariant summary.",
                target="closing_summary",
                duration=estimate_narration_duration(
                    explanation.closing_summary, explanation.target_language
                ),
                parameters={
                    "narration": explanation.closing_summary,
                    "final_return": analysis.execution_trace.final_return,
                    "invariants": list(analysis.code_elements.invariants),
                },
            )
        )

    return ScenePlan(
        id="algorithm_full",
        title=analysis.code_elements.algorithm_name,
        description=(
            f"Execution-grounded Beat-driven scene for {analysis.code_elements.algorithm_name} "
            f"(input={analysis.execution_trace.input_case}, beats={len(explanation.beats)})."
        ),
        sub_concept_id="beat_driven",
        actions=actions,
        scene_dependencies=[],
    )
