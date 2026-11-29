"""Agent 1: Execution-Grounded Algorithm Script & Entity Lifecycle Planner.

Responsibilities (strictly content + pedagogy + factual trace — NO layout coordinates):
  1. Execute a canonical tracked Python algorithm via Route-3 `Tracked*` wrappers
     to obtain 100% deterministic `AlgorithmTrace` (exact steps, snapshots, peak
     sizes, and detected motion actions).
  2. Author pedagogical Beats (narrations, step captions, auxiliary panel choices)
     grounded in the real trace (via lightweight LLM call when API is available,
     or deterministic pedagogical builder in offline/fallback mode).
  3. Automatically run compiler-style `normalize_entity_ids` and
     `compute_entity_lifecycles` so the LLM never manually calculates `[enter, exit]`
     intervals or risks ID drift.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any, Dict, List, Optional

from agents.base import BaseAgent
from layout.lifecycle import (
    compute_entity_lifecycles,
    normalize_entity_ids,
    validate_entity_references,
)
from layout.models import (
    AlgorithmScriptPlan,
    AlgorithmTrace,
    DataStructureSpec,
    EntitySpec,
    MotionActionSpec,
    ScriptBeat,
    SemanticRole,
    StructureKind,
)
from layout.tracked_structures import run_tracked_script


_CANONICAL_TRACKED_SCRIPTS: Dict[str, Dict[str, Any]] = {
    "bubble_sort": {
        "keywords": ("冒泡", "bubble"),
        "input_summary": "arr = [5, 2, 8, 1, 4]",
        "pseudocode": [
            "def bubble_sort(arr):",
            "  n = len(arr)",
            "  for i in range(n - 1):",
            "    for j in range(n - 1 - i):",
            "      if arr[j] > arr[j + 1]:",
            "        swap(arr[j], arr[j + 1])",
        ],
        "complexity": "时间复杂度 O(n²)，空间复杂度 O(1)",
        "python_code": """
arr = TrackedArray([5, 2, 8, 1, 4], recorder, structure_id="main_array", code_line=1)
n = len(arr)
for i in range(n - 1):
    for j in range(n - 1 - i):
        arr.move_pointer("j", j, code_line=4)
        arr.move_pointer("j+1", j + 1, code_line=4)
        if arr.compare(j, j + 1, code_line=5) > 0:
            arr.swap(j, j + 1, code_line=6)
""",
    },
    "stack": {
        "keywords": ("栈", "stack"),
        "input_summary": "push(10), push(25), push(42), pop(), push(18)",
        "pseudocode": [
            "stack = []",
            "stack.push(10)",
            "stack.push(25)",
            "stack.push(42)",
            "top = stack.pop()",
            "stack.push(18)",
        ],
        "complexity": "入栈/出栈/取栈顶均为 O(1)，空间复杂度 O(n)",
        "python_code": """
st = TrackedStack(recorder, structure_id="main_stack")
st.push(10, code_line=2)
st.push(25, code_line=3)
st.push(42, code_line=4)
st.pop(code_line=5)
st.push(18, code_line=6)
""",
    },
    "linked_list": {
        "keywords": ("链表", "linked list", "linked_list"),
        "input_summary": "head -> 12 -> 24 -> 36; insert(1, 18); delete(2)",
        "pseudocode": [
            "head = [12, 24, 36]",
            "p = head",
            "insert(pos=1, val=18)",
            "delete(pos=2)",
        ],
        "complexity": "按位查找 O(n)，已知前驱插入/删除 O(1)",
        "python_code": """
ll = TrackedLinkedList([12, 24, 36], recorder, structure_id="main_linked_list")
ll.move_pointer("p", 0, code_line=2)
ll.move_pointer("p", 1, code_line=2)
ll.insert(1, 18, code_line=3)
ll.move_pointer("p", 2, code_line=4)
ll.delete(2, code_line=4)
""",
    },
    "binary_tree": {
        "keywords": ("二叉树", "树", "tree", "bst", "遍历"),
        "input_summary": "root=8, left=4(2,6), right=12(10,14); preorder traversal",
        "pseudocode": [
            "def preorder(node):",
            "  if node is None: return",
            "  output.append(node.val)",
            "  preorder(node.left)",
            "  preorder(node.right)",
        ],
        "complexity": "时间复杂度 O(n)，递归栈空间复杂度 O(h)",
        "python_code": """
tree = TrackedTree(recorder, structure_id="main_tree", root_id="n8", root_val=8)
tree.insert("n8", "n4", 4, code_line=1)
tree.insert("n8", "n12", 12, code_line=1)
tree.insert("n4", "n2", 2, code_line=1)
tree.insert("n4", "n6", 6, code_line=1)
tree.insert("n12", "n10", 10, code_line=1)
tree.insert("n12", "n14", 14, code_line=1)
out = TrackedArray([], recorder, structure_id="output_row")
for nid in ["n8", "n4", "n2", "n6", "n12", "n10", "n14"]:
    tree.visit(nid, code_line=3)
    out.append(tree.nodes[nid], code_line=3)
""",
    },
}


class ScriptPlannerAgent(BaseAgent):
    """Agent 1: Combines deterministic execution tracing with lightweight LLM narration."""

    TRACE_GEN_SYSTEM_PROMPT = (
        "You are Agent 1 (Algorithm Trace Generator). Given an algorithm name, emit ONLY a "
        "short, self-contained pure-Python script using the preloaded wrappers: "
        "`TrackedArray(values, recorder, structure_id='main_array')`, "
        "`TrackedStack(recorder, structure_id='main_stack')`, "
        "`TrackedLinkedList(values, recorder, structure_id='main_linked_list')`, "
        "`TrackedTree(recorder, structure_id='main_tree', root_id=..., root_val=...)`, "
        "`TrackedGraph(recorder, structure_id='main_graph')`.\n"
        "Use a small pedagogical input (4-7 elements or 5-7 nodes) and pass `code_line` ints.\n"
        "Return JSON with keys: `input_summary`, `pseudocode` (list of <=8 short lines), "
        "`complexity` (one sentence), `python_code` (string)."
    )

    NARRATION_SYSTEM_PROMPT = (
        "You are Agent 1 (Pedagogical Script Planner). You receive a 100% factual execution "
        "trace of an algorithm. Write concise, clear narrations and short on-screen step "
        "captions in {target_language}. Do NOT specify screen coordinates, layout boxes, "
        "or lifecycle beat numbers.\n"
        "Return JSON with keys: `overview_sentences` (3 short sentences), "
        "`step_captions` (list of strings matching the number of trace groups), "
        "`step_narrations` (list of strings matching the number of trace groups)."
    )

    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        model: Optional[str] = None,
        reasoning_tokens: Optional[float] = None,
        reasoning_effort: Optional[str] = None,
        use_llm: bool = True,
    ) -> None:
        self.use_llm = bool(use_llm and api_key and base_url and model)
        self.logger = logging.getLogger(self.__class__.__name__)
        if self.use_llm:
            super().__init__(
                api_key=api_key or "",
                base_url=base_url or "",
                model=model or "",
                reasoning_tokens=reasoning_tokens,
                reasoning_effort=reasoning_effort,
            )
        else:
            self.total_tokens = 0
            self.prompt_tokens = 0
            self.completion_tokens = 0

    def _match_canonical(self, algorithm_name: str) -> Optional[Dict[str, Any]]:
        low = (algorithm_name or "").lower()
        for entry in _CANONICAL_TRACKED_SCRIPTS.values():
            if any(k in low for k in entry["keywords"]):
                return entry
        return None

    def generate_trace(
        self,
        algorithm_name: str,
        custom_tracked_code: Optional[str] = None,
        pseudocode_lines: Optional[List[str]] = None,
        complexity_summary: Optional[str] = None,
    ) -> tuple[AlgorithmTrace, List[str], str]:
        """Step 1a: Produce a 100% deterministic execution trace via tracked sandbox."""
        if custom_tracked_code:
            trace = run_tracked_script(
                custom_tracked_code,
                algorithm_name=algorithm_name,
                code_lines=pseudocode_lines,
            )
            return (
                trace,
                pseudocode_lines or trace.code_lines[:8],
                complexity_summary or "时间与空间复杂度见总结面板",
            )

        if self.use_llm:
            try:
                resp = self._call_llm_structured(
                    system_prompt=self.TRACE_GEN_SYSTEM_PROMPT,
                    user_message=f"Algorithm: {algorithm_name}",
                    temperature=0.2,
                    max_retries=2,
                )
                code = resp.get("python_code", "")
                pcode = resp.get("pseudocode") or []
                comp = resp.get("complexity") or ""
                if code:
                    trace = run_tracked_script(
                        code,
                        algorithm_name=algorithm_name,
                        input_summary=resp.get("input_summary", ""),
                        code_lines=pcode,
                    )
                    if trace.verified and trace.events:
                        return trace, pcode[:8], comp
            except Exception as exc:
                self.logger.warning("LLM trace generation fell back to canonical script: %s", exc)

        canonical = self._match_canonical(algorithm_name) or _CANONICAL_TRACKED_SCRIPTS["bubble_sort"]
        trace = run_tracked_script(
            canonical["python_code"],
            algorithm_name=algorithm_name,
            input_summary=canonical["input_summary"],
            code_lines=canonical["pseudocode"],
        )
        return trace, list(canonical["pseudocode"]), canonical["complexity"]

    def _structure_spec_from_peak(self, stats: Dict[str, Any]) -> DataStructureSpec:
        kind_str = stats.get("kind", "array")
        try:
            kind = StructureKind(kind_str)
        except ValueError:
            kind = StructureKind.CUSTOM
        return DataStructureSpec(
            kind=kind,
            count=max(1, int(stats.get("max_len", 1))),
            rows=max(1, int(stats.get("rows", 1))),
            cols=max(1, int(stats.get("cols", 1))),
            max_depth=max(1, int(stats.get("max_depth", 1))),
            max_level_width=max(1, int(stats.get("max_level_width", 1))),
            tree_edges=[tuple(e) for e in stats.get("tree_edges", [])],
            tree_root=stats.get("tree_root"),
            graph_nodes=list(stats.get("graph_nodes", [])),
            graph_edges=[tuple(e) for e in stats.get("graph_edges", [])],
            sample_texts=list(stats.get("sample_texts", [])),
            longest_text=max(stats.get("sample_texts", ["0"]), key=len, default="0"),
            has_indices=(kind == StructureKind.ARRAY),
            pointers=list(stats.get("pointers", [])),
            has_swap_arc=bool(stats.get("has_swap_arc", False)),
        )

    def _group_trace_events(self, trace: AlgorithmTrace, max_groups: int = 10) -> List[List[int]]:
        """Group fine-grained trace events into clean pedagogical beats."""
        meaningful = [e.step_index for e in trace.events if e.action != "init"]
        if not meaningful:
            return []
        if len(meaningful) <= max_groups:
            return [[idx] for idx in meaningful]
        chunk = max(1, (len(meaningful) + max_groups - 1) // max_groups)
        return [meaningful[i : i + chunk] for i in range(0, len(meaningful), chunk)]

    def execute(
        self,
        algorithm_name: str,
        target_language: str = "Chinese",
        custom_tracked_code: Optional[str] = None,
        pseudocode_lines: Optional[List[str]] = None,
        complexity_summary: Optional[str] = None,
        include_code_panel: bool = True,
    ) -> AlgorithmScriptPlan:
        """Build a complete, lifecycle-analyzed `AlgorithmScriptPlan`."""
        trace, pcode, comp = self.generate_trace(
            algorithm_name=algorithm_name,
            custom_tracked_code=custom_tracked_code,
            pseudocode_lines=pseudocode_lines,
            complexity_summary=complexity_summary,
        )

        entities: List[EntitySpec] = []
        primary_ids: List[str] = []
        output_ids: List[str] = []
        aux_ids: List[str] = []

        # 1. Opening title entity
        entities.append(
            EntitySpec(
                entity_id="intro_title",
                display_name=algorithm_name,
                role=SemanticRole.TITLE,
                structure=DataStructureSpec(
                    kind=StructureKind.TEXT,
                    longest_text=algorithm_name,
                    sample_texts=[algorithm_name],
                    font_size=36.0,
                ),
                priority=3,
            )
        )

        # 2. Data structures discovered automatically from Trace peak_stats
        for idx, (sid, stats) in enumerate(trace.peak_stats.items()):
            spec = self._structure_spec_from_peak(stats)
            if "output" in sid.lower():
                role = SemanticRole.OUTPUT_ROW
                output_ids.append(sid)
            elif idx == 0 or "main" in sid.lower():
                role = SemanticRole.PRIMARY_STRUCTURE
                primary_ids.append(sid)
            else:
                role = SemanticRole.AUX_PANEL
                aux_ids.append(sid)
            entities.append(
                EntitySpec(
                    entity_id=sid,
                    display_name=sid,
                    role=role,
                    structure=spec,
                    priority=5 if role == SemanticRole.PRIMARY_STRUCTURE else 3,
                )
            )
            # Register pointer sub-entities attached to the primary structure
            for ptr_name in spec.pointers:
                ptr_id = f"ptr_{re.sub(r'[^a-zA-Z0-9]+', '_', ptr_name).strip('_') or 'p'}"
                entities.append(
                    EntitySpec(
                        entity_id=ptr_id,
                        display_name=ptr_name,
                        role=SemanticRole.POINTER,
                        parent_id=sid,
                        attached_to=[sid],
                        structure=DataStructureSpec(
                            kind=StructureKind.POINTER,
                            longest_text=ptr_name,
                            sample_texts=[ptr_name],
                        ),
                        priority=4,
                    )
                )

        # 3. Optional pseudocode panel
        code_panel_id: Optional[str] = None
        if include_code_panel and pcode:
            code_panel_id = "code_panel"
            entities.append(
                EntitySpec(
                    entity_id=code_panel_id,
                    display_name="伪代码",
                    role=SemanticRole.CODE_PANEL,
                    structure=DataStructureSpec(
                        kind=StructureKind.CODE,
                        code_lines=list(pcode),
                        longest_text=max(pcode, key=len, default=""),
                        font_size=20.0,
                    ),
                    priority=2,
                )
            )

        # 4. Complexity card (Phase E — time-multiplexes aux zone if needed)
        complexity_id = "complexity_card"
        entities.append(
            EntitySpec(
                entity_id=complexity_id,
                display_name="复杂度总结",
                role=SemanticRole.COMPLEXITY_CARD,
                structure=DataStructureSpec(
                    kind=StructureKind.TEXT,
                    longest_text=comp,
                    sample_texts=[comp],
                    font_size=22.0,
                ),
                priority=2,
                text_wrappable=True,
            )
        )

        # 5. Build ordered pedagogical beats + captions + motions
        groups = self._group_trace_events(trace, max_groups=8)
        overview_sentences = [
            f"今天我们通过动画直观理解{algorithm_name}的执行过程。",
            f"示例输入为 {trace.input_summary or '典型教学小规模数据'}。",
            "接下来观察核心数据结构与辅助状态如何协同演化。",
        ]
        step_captions: List[str] = []
        step_narrations: List[str] = []
        for g_idx, step_indices in enumerate(groups, start=1):
            ev_notes = [trace.events[si].note for si in step_indices if trace.events[si].note]
            summary = "；".join(ev_notes[:2]) if ev_notes else f"执行第 {g_idx} 步操作"
            step_captions.append(f"步骤 {g_idx}：{summary}")
            step_narrations.append(f"第 {g_idx} 步，{summary}。")

        if self.use_llm and groups:
            try:
                llm_out = self._call_llm_structured(
                    system_prompt=self.NARRATION_SYSTEM_PROMPT.format(target_language=target_language),
                    user_message=json.dumps(
                        {
                            "algorithm_name": algorithm_name,
                            "input_summary": trace.input_summary,
                            "groups": [
                                [trace.events[i].model_dump() for i in grp] for grp in groups
                            ],
                        },
                        ensure_ascii=False,
                    ),
                    temperature=0.3,
                    max_retries=2,
                )
                if isinstance(llm_out.get("overview_sentences"), list) and llm_out["overview_sentences"]:
                    overview_sentences = [str(s) for s in llm_out["overview_sentences"][:4]]
                if isinstance(llm_out.get("step_captions"), list) and len(llm_out["step_captions"]) == len(groups):
                    step_captions = [str(s) for s in llm_out["step_captions"]]
                if isinstance(llm_out.get("step_narrations"), list) and len(llm_out["step_narrations"]) == len(groups):
                    step_narrations = [str(s) for s in llm_out["step_narrations"]]
            except Exception as exc:
                self.logger.warning("LLM narration enrichment skipped (using trace-grounded defaults): %s", exc)

        beats: List[ScriptBeat] = []
        motions: List[MotionActionSpec] = []

        # Phase A: Opening (Title + Primary Structure instant draw)
        beats.append(
            ScriptBeat(
                beat_index=0,
                beat_id="beat_00_opening",
                phase="A_OPENING",
                narration=" ".join(overview_sentences),
                caption_text=algorithm_name,
                introduced_entity_ids=["intro_title"] + primary_ids,
                active_entity_ids=["intro_title"] + primary_ids,
                visual_intent="Instant draw title and initial data structure",
                duration_hint=8.0,
            )
        )

        # Phase B: Initialization (remove opening title, mount code/aux/pointers)
        ptr_ids = [e.entity_id for e in entities if e.role == SemanticRole.POINTER]
        init_intro = ([code_panel_id] if code_panel_id else []) + aux_ids + output_ids + ptr_ids
        beats.append(
            ScriptBeat(
                beat_index=1,
                beat_id="beat_01_init",
                phase="B_INIT",
                narration="隐藏标题，载入伪代码与辅助指针状态，准备开始逐步推演。",
                caption_text="初始化辅助状态与指针",
                introduced_entity_ids=init_intro,
                removed_entity_ids=["intro_title"],
                active_entity_ids=primary_ids + init_intro,
                visual_intent="Fade out title only; bring in code panel and pointers",
                duration_hint=4.0,
            )
        )

        # Phase C: Main Trace beats (each gets its own step_caption entity -> time-multiplexed!)
        persistent_live = list(primary_ids) + ([code_panel_id] if code_panel_id else []) + aux_ids + output_ids + ptr_ids
        for g_idx, step_indices in enumerate(groups, start=1):
            b_idx = len(beats)
            beat_id = f"beat_{b_idx:02d}_step_{g_idx}"
            cap_id = f"step_caption_{g_idx:02d}"
            cap_text = step_captions[g_idx - 1]
            entities.append(
                EntitySpec(
                    entity_id=cap_id,
                    display_name=cap_id,
                    role=SemanticRole.STEP_CAPTION,
                    structure=DataStructureSpec(
                        kind=StructureKind.TEXT,
                        longest_text=cap_text,
                        sample_texts=[cap_text],
                        font_size=24.0,
                    ),
                    priority=3,
                    text_wrappable=True,
                )
            )
            highlight_line = next(
                (trace.events[si].code_line for si in step_indices if trace.events[si].code_line is not None),
                None,
            )
            beats.append(
                ScriptBeat(
                    beat_index=b_idx,
                    beat_id=beat_id,
                    phase="C_MAIN_TRACE",
                    narration=step_narrations[g_idx - 1],
                    caption_text=cap_text,
                    introduced_entity_ids=[cap_id],
                    active_entity_ids=persistent_live + [cap_id],
                    trace_step_indices=step_indices,
                    highlight_code_line=highlight_line,
                    visual_intent=cap_text,
                    duration_hint=3.5,
                )
            )
            # Extract motions from this beat's trace events
            for si in step_indices:
                ev = trace.events[si]
                if ev.action == "swap":
                    motions.append(
                        MotionActionSpec(
                            beat_index=b_idx,
                            beat_id=beat_id,
                            action_type="swap",
                            participant_ids=[ev.structure_id],
                            corridor_kind="swap_arc",
                            arc_direction="up",
                        )
                    )
                elif ev.action == "move_pointer":
                    ptr_name = str(ev.args.get("pointer", "p"))
                    pid = f"ptr_{re.sub(r'[^a-zA-Z0-9]+', '_', ptr_name).strip('_') or 'p'}"
                    motions.append(
                        MotionActionSpec(
                            beat_index=b_idx,
                            beat_id=beat_id,
                            action_type="move_pointer",
                            participant_ids=[pid, ev.structure_id],
                            corridor_kind="pointer_track",
                        )
                    )
                elif ev.action in {"push", "pop", "append"}:
                    motions.append(
                        MotionActionSpec(
                            beat_index=b_idx,
                            beat_id=beat_id,
                            action_type=ev.action,
                            participant_ids=[ev.structure_id],
                            corridor_kind="cross_zone_flight",
                        )
                    )

        # Phase D: Completion
        done_cap_id = "completion_caption"
        done_text = f"{algorithm_name}执行完成"
        entities.append(
            EntitySpec(
                entity_id=done_cap_id,
                display_name=done_cap_id,
                role=SemanticRole.STEP_CAPTION,
                structure=DataStructureSpec(
                    kind=StructureKind.TEXT,
                    longest_text=done_text,
                    sample_texts=[done_text],
                    font_size=26.0,
                ),
                priority=3,
                text_wrappable=True,
            )
        )
        beats.append(
            ScriptBeat(
                beat_index=len(beats),
                beat_id=f"beat_{len(beats):02d}_completion",
                phase="D_COMPLETION",
                narration=f"至此，{algorithm_name}全部步骤执行完毕，得到最终结果。",
                caption_text=done_text,
                introduced_entity_ids=[done_cap_id],
                active_entity_ids=persistent_live + [done_cap_id],
                visual_intent="Highlight final algorithm state",
                duration_hint=4.0,
            )
        )

        # Phase E: Complexity (code_panel / aux can exit so complexity_card reuses Aux Zone!)
        remove_for_complexity = ([code_panel_id] if code_panel_id else []) + aux_ids
        beats.append(
            ScriptBeat(
                beat_index=len(beats),
                beat_id=f"beat_{len(beats):02d}_complexity",
                phase="E_COMPLEXITY",
                narration=f"最后总结算法性能：{comp}。",
                caption_text=comp,
                introduced_entity_ids=[complexity_id],
                removed_entity_ids=remove_for_complexity,
                active_entity_ids=primary_ids + output_ids + [complexity_id],
                visual_intent="Show complexity card while keeping primary structure visible",
                duration_hint=5.0,
            )
        )

        plan = AlgorithmScriptPlan(
            algorithm_name=algorithm_name,
            target_language=target_language,
            overview_sentences=overview_sentences,
            trace=trace,
            entities=entities,
            beats=beats,
            motions=motions,
            pseudocode_lines=pcode,
            complexity_summary=comp,
        )

        # Deterministic compiler-style post-processing (0 LLM tokens)
        plan = normalize_entity_ids(plan)
        plan = compute_entity_lifecycles(plan)
        ref_issues = validate_entity_references(plan)
        if ref_issues:
            self.logger.warning("Entity reference warnings: %s", ref_issues)
        return plan
