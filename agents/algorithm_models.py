"""Structured 4-table intermediate representation (IR) for execution-grounded algorithm teaching videos.

Table 1 (CodeElementTable): Static AST code elements + semantic roles + instrumentation manifest.
Table 2 (ExecutionTraceTable): Deterministic runtime execution facts with call-stack depth & structural diffs.
Table 3 (AlgorithmStepTable): Hierarchical pedagogical steps grouped from runtime events.
Table 4 (AlgorithmExplanationTable): Beat-level narration + visual sync anchors for Manim CodeAgent.
"""

from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field


CodeElementKind = Literal[
    "input_var",
    "key_var",
    "aux_var",
    "loop_condition",
    "branch_condition",
    "init_stmt",
    "update_stmt",
    "func_def",
    "func_call",
    "return_stmt",
]


class CodeElement(BaseModel):
    """Single static code element registered once in Table 1."""

    id: str = Field(..., description="Stable ID such as V1, C1, U1, F1")
    kind: CodeElementKind
    code: str = Field(..., description="Corresponding source code expression or statement")
    line: int = Field(..., ge=1, description="1-based start line number in source code")
    end_line: Optional[int] = Field(default=None, description="1-based end line number")
    name: Optional[str] = Field(default=None, description="Identifier name for variables or functions")
    role: str = Field(default="", description="Semantic role / pedagogical meaning from Agent 1")
    watch: bool = Field(
        default=True,
        description="Whether this element is included in the targeted instrumentation checklist",
    )
    reads: List[str] = Field(default_factory=list, description="Variable names read by this element")
    writes: List[str] = Field(default_factory=list, description="Variable names written by this element")


class InstrumentationManifest(BaseModel):
    """Explicit checklist produced by Table 1 telling the execution tracer what to instrument."""

    entry_function: str
    watch_vars: List[str] = Field(default_factory=list)
    watch_conditions: List[Dict[str, Any]] = Field(default_factory=list)
    watch_updates: List[Dict[str, Any]] = Field(default_factory=list)
    watch_functions: List[Dict[str, Any]] = Field(default_factory=list)
    watch_returns: List[Dict[str, Any]] = Field(default_factory=list)


class CodeElementTable(BaseModel):
    """Table 1: Static code elements, semantic explanations, and instrumentation checklist."""

    algorithm_name: str
    language: str = "python"
    source_code: str
    entry_function: str = ""
    core_idea: str = Field(default="", description="Core algorithmic idea / intuition")
    invariants: List[str] = Field(
        default_factory=list,
        description="Key loop / structural invariants maintained by the algorithm",
    )
    elements: List[CodeElement] = Field(default_factory=list)

    def get_by_id(self, element_id: str) -> Optional[CodeElement]:
        for el in self.elements:
            if el.id == element_id:
                return el
        return None

    def var_id_map(self) -> Dict[str, str]:
        mapping: Dict[str, str] = {}
        for el in self.elements:
            if el.kind in ("input_var", "key_var", "aux_var") and el.name:
                mapping[el.name] = el.id
        return mapping

    def instrumentation_manifest(self) -> InstrumentationManifest:
        """Build the targeted instrumentation checklist for the sandbox tracer."""
        watch_vars: List[str] = []
        watch_conditions: List[Dict[str, Any]] = []
        watch_updates: List[Dict[str, Any]] = []
        watch_functions: List[Dict[str, Any]] = []
        watch_returns: List[Dict[str, Any]] = []

        for el in self.elements:
            if not el.watch:
                continue
            if el.kind in ("input_var", "key_var"):
                if el.name and el.name not in watch_vars:
                    watch_vars.append(el.name)
            elif el.kind in ("loop_condition", "branch_condition"):
                watch_conditions.append(
                    {
                        "id": el.id,
                        "kind": el.kind,
                        "line": el.line,
                        "expr": el.code,
                        "reads": list(el.reads),
                    }
                )
            elif el.kind in ("init_stmt", "update_stmt"):
                watch_updates.append(
                    {
                        "id": el.id,
                        "kind": el.kind,
                        "line": el.line,
                        "code": el.code,
                        "reads": list(el.reads),
                        "writes": list(el.writes),
                    }
                )
            elif el.kind == "func_def":
                watch_functions.append(
                    {
                        "id": el.id,
                        "name": el.name or el.code,
                        "line": el.line,
                    }
                )
            elif el.kind == "return_stmt":
                watch_returns.append(
                    {
                        "id": el.id,
                        "line": el.line,
                        "code": el.code,
                        "reads": list(el.reads),
                    }
                )

        return InstrumentationManifest(
            entry_function=self.entry_function,
            watch_vars=watch_vars,
            watch_conditions=watch_conditions,
            watch_updates=watch_updates,
            watch_functions=watch_functions,
            watch_returns=watch_returns,
        )


class StateDiff(BaseModel):
    """Structured local change for scalars, array elements, swaps, and node pointers."""

    op: Literal[
        "assign",
        "array_write",
        "swap",
        "relink",
        "node_create",
        "call",
        "return",
    ]
    target: str = Field(..., description="Changed variable, array slot, or node pointer (e.g. N_new.next)")
    before: Any = None
    after: Any = None
    location: Optional[str] = Field(default=None, description="Optional index/parent/position descriptor")


class ExecutionEvent(BaseModel):
    """Single runtime execution fact in Table 2."""

    event_id: str = Field(..., description="Sequential runtime ID such as S01, S02")
    code_id: str = Field(..., description="Reference to Table 1 CodeElement.id")
    line: int = Field(..., ge=1)
    event_type: Literal["init", "condition", "update", "call", "return"]
    frame_id: str = Field(default="F1#1", description="Unique call frame identifier")
    depth: int = Field(default=1, ge=0, description="Call-stack recursion depth")
    function_name: str = Field(default="", description="Active function name")
    involved_vars: List[str] = Field(
        default_factory=list,
        description="Referenced Table 1 variable IDs (e.g. ['V1', 'V2'])",
    )
    condition_value: Optional[bool] = Field(
        default=None,
        description="Boolean outcome for condition events",
    )
    result_summary: str = Field(default="", description="Factual description of what occurred")
    diffs: List[StateDiff] = Field(
        default_factory=list,
        description="Structured local state changes produced by this event",
    )
    state_snapshot: Dict[str, Any] = Field(
        default_factory=dict,
        description="Compact snapshot of watched variables after this event",
    )


class BranchCoverage(BaseModel):
    """Observed True/False branch coverage for a condition element on the given input case."""

    code_id: str
    line: int
    expr: str
    true_count: int = 0
    false_count: int = 0
    fully_covered: bool = False
    note: str = ""


class ExecutionTraceTable(BaseModel):
    """Table 2: Deterministic runtime trace for a specific user input test case."""

    input_case: str
    events: List[ExecutionEvent] = Field(default_factory=list)
    final_return: Any = None
    object_registry: Dict[str, Dict[str, Any]] = Field(
        default_factory=dict,
        description="Stable IDs assigned to dynamic node objects (e.g. N1, N2, N_new)",
    )
    branch_coverage: List[BranchCoverage] = Field(default_factory=list)
    truncated: bool = False
    warnings: List[str] = Field(default_factory=list)

    def get_event(self, event_id: str) -> Optional[ExecutionEvent]:
        for ev in self.events:
            if ev.event_id == event_id:
                return ev
        return None


class AlgorithmAnalysisTable(BaseModel):
    """Combined Table 1 + Table 2 delivered from Agent 1 + Sandbox Tracer to Agent 2."""

    code_elements: CodeElementTable
    execution_trace: ExecutionTraceTable


PacingHint = Literal["DETAILED", "CONTRAST", "REPETITIVE", "FAST_FORWARD", "TERMINATION"]


class AlgorithmStep(BaseModel):
    """Single pedagogical algorithm step instance in Table 3."""

    step_id: str = Field(..., description="Instance ID such as 'Step 1', 'Step 2'")
    step_index: int = Field(..., ge=1)
    phase: str = Field(..., description="Macroscopic stage name (e.g. 初始化 / 主循环 / 指针重连 / 收尾)")
    step_type: str = Field(..., description="Reusable step category (e.g. 处理一个元素)")
    parent_step_id: Optional[str] = Field(default=None, description="Optional parent step for nested/recursive structure")
    depth: int = Field(default=1, ge=0)
    loop_iteration: Optional[int] = Field(default=None)
    trace_ids: List[str] = Field(default_factory=list, description="Covered Table 2 S-IDs")
    code_element_ids: List[str] = Field(default_factory=list, description="Referenced Table 1 V/C/U/F IDs")
    executed_update_ids: List[str] = Field(
        default_factory=list,
        description="Update IDs that actually executed in this step",
    )
    skipped_code_ids: List[str] = Field(
        default_factory=list,
        description="Branch/update IDs explicitly skipped due to False condition",
    )
    branch_outcomes: Dict[str, bool] = Field(
        default_factory=dict,
        description="Observed condition outcomes inside this step, e.g. {'C2': False}",
    )
    state_before: str = Field(default="", description="Concise runtime state before this step")
    state_after: str = Field(default="", description="Concise runtime state after this step")
    operation_summary: str = Field(default="", description="What this step achieved and why")
    pacing_hint: PacingHint = Field(default="DETAILED")


class AlgorithmStepTable(BaseModel):
    """Table 3: Hierarchical algorithm steps segmented from execution events."""

    algorithm_name: str
    step_types: List[str] = Field(default_factory=list)
    steps: List[AlgorithmStep] = Field(default_factory=list)


TeachingIntent = Literal[
    "OPENING",
    "FIRST_ENCOUNTER",
    "CODE_LOGIC_WHY",
    "BRANCH_CONTRAST",
    "STATE_COMPLETION",
    "FAST_FORWARD",
    "INVARIANT_SUMMARY",
]

PacingMode = Literal["DETAILED", "NORMAL", "FAST_FORWARD"]


class VisualOp(BaseModel):
    """Abstract visual action mapped downstream to skill base-class Manim helpers."""

    op: str = Field(..., description="Abstract operation name, e.g. highlight_code, compare, update_var, link_pointer")
    lines: List[int] = Field(default_factory=list)
    targets: List[str] = Field(default_factory=list)
    params: Dict[str, Any] = Field(default_factory=dict)


class ExplanationBeat(BaseModel):
    """Atomic audio-visual synchronization unit in Table 4 (maps 1-to-1 to a voiceover block)."""

    beat_id: str = Field(..., description="Unique beat ID such as B1.1, B3.1")
    step_id: str = Field(..., description="Primary parent Step ID (e.g. 'Step 3')")
    step_ids: List[str] = Field(
        default_factory=list,
        description="All covered Step IDs (contains multiple entries when steps are merged for fast-forward)",
    )
    trace_ids: List[str] = Field(default_factory=list, description="Table 2 S-IDs covered by this beat")
    code_element_ids: List[str] = Field(default_factory=list, description="Table 1 V/C/U/F IDs")
    highlight_lines: List[int] = Field(default_factory=list, description="Source lines highlighted during this beat")

    # Pedagogy
    teaching_intent: TeachingIntent = Field(default="FIRST_ENCOUNTER")
    teaching_point: str = Field(..., description="One-sentence pedagogical objective")
    code_meaning_explained: str = Field(
        default="",
        description="Why the highlighted code exists / what breaks without it",
    )
    algorithm_idea_link: str = Field(
        default="",
        description="How this beat upholds the core algorithm idea or invariant",
    )
    narration: str = Field(..., description="Natural-language narration (1-3 sentences) read verbatim by TTS")

    # Visual instructions
    focus_entities: List[str] = Field(default_factory=list)
    visual_ops: List[VisualOp] = Field(default_factory=list)
    expected_end_state: str = Field(default="", description="Exact on-screen state held at the end of this beat")

    # Pacing
    pacing_mode: PacingMode = Field(default="NORMAL")
    estimated_duration_sec: float = Field(default=5.0, gt=0.0)
    word_budget: int = Field(default=25, ge=5)


class AlgorithmExplanationTable(BaseModel):
    """Table 4: Beat-driven pedagogical explanation plan with visual sync anchors."""

    algorithm_name: str
    target_language: str = "Chinese"
    duration_limit_sec: float = 90.0
    total_estimated_duration_sec: float = 0.0
    opening_sentences: List[str] = Field(default_factory=list)
    beats: List[ExplanationBeat] = Field(default_factory=list)
    closing_summary: str = ""
