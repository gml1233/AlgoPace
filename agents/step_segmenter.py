"""Agent 2: Algorithm Step Segmentation Agent (Table 1 + Table 2 -> Table 3).

Groups fine-grained runtime events (S01..Sn) into meaningful, hierarchical pedagogical steps
(Phase -> Step), distinguishes reusable `step_type` from per-run `step_id`, preserves exact
True/False branch outcomes and skipped statements, and tags pacing hints for Agent 3.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional, Set, Tuple

from agents.algorithm_models import (
    AlgorithmAnalysisTable,
    AlgorithmStep,
    AlgorithmStepTable,
    ExecutionEvent,
)
from agents.base import BaseAgent


def _format_snapshot_brief(snap: Dict[str, Any]) -> str:
    if not snap:
        return "{}"
    parts: List[str] = []
    for k, v in snap.items():
        if k == "__pointers__" and isinstance(v, dict):
            ptr_str = ", ".join(f"{pk}->{pv}" for pk, pv in v.items())
            parts.append(f"pointers=({ptr_str})")
        else:
            parts.append(f"{k}={v}")
    return ", ".join(parts)


def segment_steps_deterministic(
    analysis: AlgorithmAnalysisTable,
    target_language: str = "Chinese",
) -> AlgorithmStepTable:
    """Deterministic fallback segmenter that cleanly groups S-events into hierarchical steps."""
    code_table = analysis.code_elements
    events = analysis.execution_trace.events
    is_zh = target_language.lower().startswith("zh") or target_language.lower() == "chinese"

    if not events:
        return AlgorithmStepTable(
            algorithm_name=code_table.algorithm_name,
            step_types=[],
            steps=[],
        )

    elem_by_id = {e.id: e for e in code_table.elements}
    groups: List[Tuple[str, str, List[ExecutionEvent]]] = []
    # Each group: (phase, step_type, [events])

    idx = 0
    n = len(events)

    # 1. Leading call + init events -> Initialization step
    init_events: List[ExecutionEvent] = []
    while idx < n and events[idx].event_type in ("call", "init") and events[idx].depth <= 1:
        init_events.append(events[idx])
        idx += 1
        # Stop init group if we already collected at least one init and hit another call
        if idx < n and events[idx].event_type == "call" and any(e.event_type == "init" for e in init_events):
            break
    if init_events:
        groups.append(
            (
                "初始化阶段" if is_zh else "Initialization",
                "初始化状态" if is_zh else "Initialize State",
                init_events,
            )
        )

    # 2. Group remaining events by loop condition boundaries, recursive calls, or pointer relinks
    current: List[ExecutionEvent] = []
    loop_iter_count = 0

    def flush_current(phase_name: str, type_name: str) -> None:
        nonlocal current
        if current:
            groups.append((phase_name, type_name, list(current)))
            current = []

    while idx < n:
        ev = events[idx]
        el = elem_by_id.get(ev.code_id)
        is_loop_cond = el is not None and el.kind == "loop_condition"

        if is_loop_cond and ev.condition_value is True:
            flush_current(
                "核心执行阶段" if is_zh else "Main Execution",
                "核心处理步骤" if is_zh else "Process Iteration",
            )
            loop_iter_count += 1
            current.append(ev)
        elif is_loop_cond and ev.condition_value is False:
            flush_current(
                "核心执行阶段" if is_zh else "Main Execution",
                "核心处理步骤" if is_zh else "Process Iteration",
            )
            # Attach trailing top-level return if immediately follows
            term_group = [ev]
            if idx + 1 < n and events[idx + 1].event_type == "return" and events[idx + 1].depth == ev.depth:
                idx += 1
                term_group.append(events[idx])
            groups.append(
                (
                    "终止与收尾" if is_zh else "Termination",
                    "结束条件与返回" if is_zh else "Terminate and Return",
                    term_group,
                )
            )
        elif ev.event_type == "call" and ev.depth > 1:
            flush_current(
                "核心执行阶段" if is_zh else "Main Execution",
                "核心处理步骤" if is_zh else "Core Step",
            )
            current.append(ev)
        elif ev.event_type == "return" and ev.depth <= 1:
            flush_current(
                "核心执行阶段" if is_zh else "Main Execution",
                "核心处理步骤" if is_zh else "Core Step",
            )
            groups.append(
                (
                    "终止与收尾" if is_zh else "Termination",
                    "返回结果" if is_zh else "Return Result",
                    [ev],
                )
            )
        else:
            current.append(ev)
            # If we just completed a sequence of pointer relinks outside a loop, keep them grouped
        idx += 1

    flush_current(
        "核心执行阶段" if is_zh else "Main Execution",
        "核心状态更新" if is_zh else "State Update",
    )

    # 3. Convert groups into AlgorithmStep objects with pacing hints & branch outcomes
    steps: List[AlgorithmStep] = []
    seen_signatures: Set[str] = set()
    seen_cond_polarities: Dict[str, Set[bool]] = {}
    all_update_ids = {e.id for e in code_table.elements if e.kind == "update_stmt"}
    loop_iter = 0

    for step_idx, (phase, step_type, ev_list) in enumerate(groups, start=1):
        trace_ids = [e.event_id for e in ev_list]
        code_ids: List[str] = []
        executed_updates: List[str] = []
        branch_outcomes: Dict[str, bool] = {}

        for e in ev_list:
            if e.code_id not in code_ids:
                code_ids.append(e.code_id)
            for vid in e.involved_vars:
                if vid not in code_ids:
                    code_ids.append(vid)
            if e.event_type in ("init", "update") and e.code_id not in executed_updates:
                executed_updates.append(e.code_id)
            if e.event_type == "condition" and e.condition_value is not None:
                branch_outcomes[e.code_id] = e.condition_value

        # Detect skipped updates if a branch_condition was False in this step
        skipped: List[str] = []
        for cid, outcome in branch_outcomes.items():
            cel = elem_by_id.get(cid)
            if cel and cel.kind == "branch_condition" and outcome is False:
                # Updates immediately after this branch line not executed in this step
                for uid in all_update_ids:
                    uel = elem_by_id[uid]
                    if uel.line > cel.line and uel.line <= cel.line + 3 and uid not in executed_updates:
                        if uid not in skipped:
                            skipped.append(uid)

        # Refine step_type for pointer relinks
        has_relink = any(d.op == "relink" for e in ev_list for d in e.diffs)
        if has_relink and step_idx > 1:
            step_type = "指针重连与结构更新" if is_zh else "Pointer Relink"

        if any(elem_by_id.get(e.code_id) and elem_by_id[e.code_id].kind == "loop_condition" and e.condition_value is True for e in ev_list):
            loop_iter += 1

        # Determine pacing_hint
        sig = f"{step_type}|{sorted(branch_outcomes.items())}|{sorted(executed_updates)}"
        is_termination = phase in ("终止与收尾", "Termination")
        flipped_branch = False
        for cid, val in branch_outcomes.items():
            prev_vals = seen_cond_polarities.setdefault(cid, set())
            if prev_vals and val not in prev_vals:
                flipped_branch = True
            prev_vals.add(val)

        if is_termination:
            pacing_hint = "TERMINATION"
        elif step_idx == 1:
            pacing_hint = "DETAILED"
        elif flipped_branch:
            pacing_hint = "CONTRAST"
        elif sig not in seen_signatures:
            pacing_hint = "DETAILED"
        else:
            pacing_hint = "REPETITIVE"
        seen_signatures.add(sig)

        prev_event_idx = events.index(ev_list[0]) - 1
        state_before = (
            _format_snapshot_brief(events[prev_event_idx].state_snapshot)
            if prev_event_idx >= 0
            else ("初始输入状态" if is_zh else "Initial input state")
        )
        state_after = _format_snapshot_brief(ev_list[-1].state_snapshot)
        summary = "；".join(e.result_summary for e in ev_list if e.result_summary)

        steps.append(
            AlgorithmStep(
                step_id=f"Step {step_idx}",
                step_index=step_idx,
                phase=phase,
                step_type=step_type,
                depth=min(e.depth for e in ev_list),
                loop_iteration=loop_iter if loop_iter > 0 and not is_termination else None,
                trace_ids=trace_ids,
                code_element_ids=code_ids,
                executed_update_ids=executed_updates,
                skipped_code_ids=skipped,
                branch_outcomes=branch_outcomes,
                state_before=state_before,
                state_after=state_after,
                operation_summary=summary,
                pacing_hint=pacing_hint,  # type: ignore[arg-type]
            )
        )

    unique_types: List[str] = []
    for st in steps:
        if st.step_type not in unique_types:
            unique_types.append(st.step_type)

    return AlgorithmStepTable(
        algorithm_name=code_table.algorithm_name,
        step_types=unique_types,
        steps=steps,
    )


class AlgorithmStepAgent(BaseAgent):
    """Agent 2: Segments runtime trace events into hierarchical, traceable algorithm steps."""

    SYSTEM_PROMPT = """You are the Algorithm Step Segmentation Agent (Agent 2) in an execution-grounded algorithm teaching video pipeline.

YOUR ROLE
Given Table 1 (Code Elements + semantic roles) and Table 2 (Runtime Execution Events S01..Sn), group consecutive execution events into meaningful pedagogical algorithm steps (Table 3).

SEGMENTATION RULES
1. Group consecutive S-events that together accomplish ONE coherent algorithmic operation (e.g., initializing variables; processing one element in a loop; performing pointer relinks to insert a node; completing a recursive base case or partition).
2. Distinguish **step_type** (reusable operation category, e.g. "处理一个元素") from **step_id** (instance number: "Step 1", "Step 2", ...).
3. Provide a 2-level hierarchy via `phase` (macroscopic stage, e.g. "初始化", "主循环扫描", "指针重连", "终止收尾") and `step_id`.
4. Every S-event in Table 2 MUST be covered in order without dropping or reordering events.
5. Truthfully record `branch_outcomes`, `executed_update_ids`, and `skipped_code_ids` (if a branch condition was False, do NOT list skipped updates in `executed_update_ids`).
6. Assign `pacing_hint` per step:
   - `DETAILED`: first occurrence of an operation/rule, initialization, or key pointer manipulation.
   - `CONTRAST`: a condition evaluates to the opposite boolean outcome compared to an earlier step.
   - `REPETITIVE`: subsequent step following an already-demonstrated branch path.
   - `TERMINATION`: loop exit / final return step.

LANGUAGE DIRECTIVE
Write `phase`, `step_type`, `state_before`, `state_after`, and `operation_summary` in {target_language}.

STRICT JSON OUTPUT FORMAT
Return ONLY valid JSON:
{{
  "step_types": ["string"],
  "steps": [
    {{
      "step_id": "Step 1",
      "step_index": 1,
      "phase": "string",
      "step_type": "string",
      "parent_step_id": null,
      "depth": 1,
      "loop_iteration": null,
      "trace_ids": ["S01", "S02"],
      "code_element_ids": ["V1", "V2", "U1"],
      "executed_update_ids": ["U1"],
      "skipped_code_ids": [],
      "branch_outcomes": {{}},
      "state_before": "string",
      "state_after": "string",
      "operation_summary": "string",
      "pacing_hint": "DETAILED"
    }}
  ]
}}
"""

    def __init__(
        self,
        api_key: str = "",
        base_url: str = "",
        model: str = "",
        reasoning_tokens: Optional[float] = None,
        reasoning_effort: Optional[str] = None,
        temperature: float = 0.2,
    ):
        super().__init__(
            api_key=api_key,
            base_url=base_url,
            model=model,
            reasoning_tokens=reasoning_tokens,
            reasoning_effort=reasoning_effort,
        )
        self.temperature = temperature

    def _ground_and_validate_steps(
        self,
        raw_resp: Dict[str, Any],
        analysis: AlgorithmAnalysisTable,
    ) -> AlgorithmStepTable:
        """Deterministically verify trace_ids, executed_update_ids, and branch_outcomes against Table 2."""
        events_by_id = {e.event_id: e for e in analysis.execution_trace.events}
        raw_steps = raw_resp.get("steps") or []
        grounded_steps: List[AlgorithmStep] = []

        for idx, item in enumerate(raw_steps, start=1):
            if not isinstance(item, dict):
                continue
            valid_trace_ids = [tid for tid in (item.get("trace_ids") or []) if tid in events_by_id]
            if not valid_trace_ids:
                continue

            matched_events = [events_by_id[tid] for tid in valid_trace_ids]
            # Ground executed_update_ids and branch_outcomes directly from factual Table 2 events
            factual_updates: List[str] = []
            factual_branches: Dict[str, bool] = {}
            factual_code_ids: List[str] = []
            for ev in matched_events:
                if ev.code_id not in factual_code_ids:
                    factual_code_ids.append(ev.code_id)
                for vid in ev.involved_vars:
                    if vid not in factual_code_ids:
                        factual_code_ids.append(vid)
                if ev.event_type in ("init", "update") and ev.code_id not in factual_updates:
                    factual_updates.append(ev.code_id)
                if ev.event_type == "condition" and ev.condition_value is not None:
                    factual_branches[ev.code_id] = ev.condition_value

            for cid in item.get("code_element_ids") or []:
                if cid not in factual_code_ids:
                    factual_code_ids.append(str(cid))

            skipped = [
                str(cid)
                for cid in (item.get("skipped_code_ids") or [])
                if str(cid) not in factual_updates
            ]

            hint = item.get("pacing_hint", "DETAILED")
            if hint not in ("DETAILED", "CONTRAST", "REPETITIVE", "FAST_FORWARD", "TERMINATION"):
                hint = "DETAILED"

            grounded_steps.append(
                AlgorithmStep(
                    step_id=f"Step {len(grounded_steps) + 1}",
                    step_index=len(grounded_steps) + 1,
                    phase=str(item.get("phase") or "核心执行"),
                    step_type=str(item.get("step_type") or "算法步骤"),
                    parent_step_id=item.get("parent_step_id"),
                    depth=min(e.depth for e in matched_events),
                    loop_iteration=item.get("loop_iteration"),
                    trace_ids=valid_trace_ids,
                    code_element_ids=factual_code_ids,
                    executed_update_ids=factual_updates,
                    skipped_code_ids=skipped,
                    branch_outcomes=factual_branches,
                    state_before=str(item.get("state_before") or ""),
                    state_after=str(
                        item.get("state_after")
                        or _format_snapshot_brief(matched_events[-1].state_snapshot)
                    ),
                    operation_summary=str(
                        item.get("operation_summary")
                        or "；".join(e.result_summary for e in matched_events)
                    ),
                    pacing_hint=hint,  # type: ignore[arg-type]
                )
            )

        if not grounded_steps:
            raise ValueError("LLM produced no valid grounded steps")

        step_types: List[str] = []
        for st in grounded_steps:
            if st.step_type not in step_types:
                step_types.append(st.step_type)

        return AlgorithmStepTable(
            algorithm_name=analysis.code_elements.algorithm_name,
            step_types=step_types,
            steps=grounded_steps,
        )

    def execute(
        self,
        analysis: AlgorithmAnalysisTable,
        *,
        target_language: str = "Chinese",
        offline: bool = False,
    ) -> AlgorithmStepTable:
        """Produce Table 3 (AlgorithmStepTable) from Table 1 + Table 2."""
        if offline or not self.api_key or not self.model:
            return segment_steps_deterministic(analysis, target_language=target_language)

        compact_elements = [
            {"id": e.id, "kind": e.kind, "line": e.line, "code": e.code, "role": e.role}
            for e in analysis.code_elements.elements
            if e.watch
        ]
        compact_events = [
            {
                "event_id": e.event_id,
                "code_id": e.code_id,
                "line": e.line,
                "event_type": e.event_type,
                "frame_id": e.frame_id,
                "depth": e.depth,
                "condition_value": e.condition_value,
                "result_summary": e.result_summary,
                "diffs": [d.model_dump() for d in e.diffs],
                "state_snapshot": e.state_snapshot,
            }
            for e in analysis.execution_trace.events
        ]

        user_msg = (
            f"Algorithm: {analysis.code_elements.algorithm_name}\n"
            f"Core Idea: {analysis.code_elements.core_idea}\n"
            f"Input Case: {analysis.execution_trace.input_case}\n\n"
            f"Table 1 (Code Elements):\n{json.dumps(compact_elements, ensure_ascii=False, indent=2)}\n\n"
            f"Table 2 (Execution Events):\n{json.dumps(compact_events, ensure_ascii=False, indent=2)}"
        )

        try:
            resp = self._call_llm_structured(
                system_prompt=self.SYSTEM_PROMPT.format(target_language=target_language),
                user_message=user_msg,
                temperature=self.temperature,
                max_retries=2,
            )
            return self._ground_and_validate_steps(resp, analysis)
        except Exception as exc:
            self.logger.warning(
                "Agent 2 LLM step segmentation failed; falling back to deterministic segmenter: %s",
                exc,
            )
            return segment_steps_deterministic(analysis, target_language=target_language)
