"""Core Pydantic IR models shared across the 4-Agent Spatiotemporal
Occlusion-Aware Animation Pipeline:

  Agent 1 (Script + Execution Trace + Lifecycle Registry)
    -> Agent 2 (Neuro-Symbolic Spatiotemporal Layout Presetter)
    -> Agent 3 (Contract-Enforced Scaffolded CodeGen & Runtime)
    -> Agent 4 (Semantic Spatiotemporal Dry-Run Detector & 4-Tier Repair)
"""

from __future__ import annotations

from enum import Enum
from typing import Any, Dict, List, Optional, Tuple
from pydantic import BaseModel, Field

from layout.design_tokens import DesignTokens


class SemanticRole(str, Enum):
    TITLE = "title"
    PRIMARY_STRUCTURE = "primary_structure"
    AUX_PANEL = "aux_panel"
    CODE_PANEL = "code_panel"
    STEP_CAPTION = "step_caption"
    OUTPUT_ROW = "output_row"
    COMPLEXITY_CARD = "complexity_card"
    POINTER = "pointer"
    LABEL = "label"
    BACKDROP = "backdrop"
    EDGE_CONNECTOR = "edge_connector"
    CORRIDOR_MOTION = "corridor_motion"


class StructureKind(str, Enum):
    ARRAY = "array"
    LINKED_LIST = "linked_list"
    STACK = "stack"
    QUEUE = "queue"
    TREE = "tree"
    GRAPH = "graph"
    GRID = "grid"
    TEXT = "text"
    MATH = "math"
    CODE = "code"
    POINTER = "pointer"
    COMPOSITE = "composite"
    CUSTOM = "custom"


class DataStructureSpec(BaseModel):
    """Compositional primitive descriptor used by Agent 2's 3-tier SizeEstimator."""

    kind: StructureKind = StructureKind.CUSTOM
    count: int = 1
    rows: int = 1
    cols: int = 1
    max_depth: int = 1
    max_level_width: int = 1
    # Explicit topology when available from execution trace:
    # tree_edges: list of (parent_id, child_id)
    tree_edges: List[Tuple[str, str]] = Field(default_factory=list)
    tree_root: Optional[str] = None
    # graph_edges: list of (u, v)
    graph_edges: List[Tuple[str, str]] = Field(default_factory=list)
    graph_nodes: List[str] = Field(default_factory=list)
    # Text / Math / Code metrics
    sample_texts: List[str] = Field(default_factory=list)
    longest_text: str = ""
    code_lines: List[str] = Field(default_factory=list)
    font_size: Optional[float] = None
    # Attached dynamic lanes
    has_indices: bool = False
    pointers: List[str] = Field(default_factory=list)
    has_swap_arc: bool = False
    # Open-domain fallback hints
    aspect_ratio: Optional[float] = None
    density_hint: float = 1.0
    # Recursive composition (e.g., hash table with bucket col + chained list rows)
    stack_axis: str = "vertical"  # "vertical" | "horizontal"
    children: List["DataStructureSpec"] = Field(default_factory=list)


DataStructureSpec.model_rebuild()


class EntitySpec(BaseModel):
    """Canonical entity shared across Agents 1-4 via `entity_id`."""

    entity_id: str
    display_name: str = ""
    role: SemanticRole
    structure: DataStructureSpec = Field(default_factory=DataStructureSpec)
    preferred_zone: Optional[str] = None
    parent_id: Optional[str] = None
    attached_to: List[str] = Field(default_factory=list)
    priority: int = 1  # Higher = harder to shrink/evict
    scale_min: Optional[float] = None
    scale_max: Optional[float] = None
    text_wrappable: bool = False
    # Logical beat lifecycle [enter_beat, exit_beat] (auto-computed by layout/lifecycle.py)
    enter_beat: int = 0
    exit_beat: int = 0


class MotionActionSpec(BaseModel):
    """Semantic motion action extracted from execution trace for corridor reservation."""

    beat_index: int
    beat_id: str
    action_type: str  # swap | move_pointer | push | pop | fly_to_zone | transform | relink | rotate
    participant_ids: List[str] = Field(default_factory=list)
    source_zone: Optional[str] = None
    target_zone: Optional[str] = None
    corridor_kind: Optional[str] = None  # swap_arc | pointer_track | cross_zone_flight
    arc_direction: str = "up"  # up | down
    span_ratio: float = 0.5  # Fraction of structure width spanned by a swap/flight


class TraceEvent(BaseModel):
    """Single deterministic execution fact recorded by Tracked Structures SDK."""

    step_index: int
    action: str
    structure_id: str
    args: Dict[str, Any] = Field(default_factory=dict)
    snapshot: Dict[str, Any] = Field(default_factory=dict)
    note: str = ""
    code_line: Optional[int] = None


class AlgorithmTrace(BaseModel):
    """Execution-grounded trace emitted by running tracked Python algorithm code."""

    algorithm_name: str
    input_summary: str = ""
    code_lines: List[str] = Field(default_factory=list)
    events: List[TraceEvent] = Field(default_factory=list)
    # Per structure_id peak stats: e.g. {"main_array": {"kind": "array", "max_len": 6, ...}}
    peak_stats: Dict[str, Dict[str, Any]] = Field(default_factory=dict)
    detected_motions: List[str] = Field(default_factory=list)
    final_state: Dict[str, Any] = Field(default_factory=dict)
    verified: bool = True
    verification_note: str = ""


class ScriptBeat(BaseModel):
    """One pedagogical beat in Agent 1's ordered timeline."""

    beat_index: int
    beat_id: str
    phase: str  # A_OPENING | A_ANALOGY | B_STRUCT | B_INIT | C_MAIN_TRACE | D_COMPLETION | E_COMPLEXITY
    narration: str
    caption_text: str = ""
    active_entity_ids: List[str] = Field(default_factory=list)
    introduced_entity_ids: List[str] = Field(default_factory=list)
    removed_entity_ids: List[str] = Field(default_factory=list)
    trace_step_indices: List[int] = Field(default_factory=list)
    highlight_code_line: Optional[int] = None
    highlight_secondary_lines: List[int] = Field(default_factory=list)
    variable_updates: Dict[str, str] = Field(default_factory=dict)
    spoken_segments: List[str] = Field(default_factory=list)
    visual_intent: str = ""
    duration_hint: float = 3.0


class AlgorithmScriptPlan(BaseModel):
    """Complete Agent 1 output consumed by Agent 2 and Agent 3."""

    algorithm_name: str
    target_language: str = "Chinese"
    overview_sentences: List[str] = Field(default_factory=list)
    trace: AlgorithmTrace
    entities: List[EntitySpec] = Field(default_factory=list)
    beats: List[ScriptBeat] = Field(default_factory=list)
    motions: List[MotionActionSpec] = Field(default_factory=list)
    pseudocode_lines: List[str] = Field(default_factory=list)
    complexity_summary: str = ""
    # Generic 5-phase codetest-grade lecture blueprint fields (populated when source_code or lecture_mode=True)
    lecture_mode: bool = False
    source_code: str = ""
    source_language: str = "cpp"
    analogy_title: str = ""
    analogy_bullets: List[str] = Field(default_factory=list)
    struct_code_lines: List[str] = Field(default_factory=list)
    struct_field_explanations: List[Dict[str, str]] = Field(default_factory=list)
    walkthrough_code_lines: List[str] = Field(default_factory=list)
    tracked_variables: List[str] = Field(default_factory=list)
    complexity_bullets: List[str] = Field(default_factory=list)


class BBox(BaseModel):
    """Axis-aligned bounding box in Manim scene coordinates."""

    x_min: float
    y_min: float
    x_max: float
    y_max: float

    @property
    def width(self) -> float:
        return max(0.0, self.x_max - self.x_min)

    @property
    def height(self) -> float:
        return max(0.0, self.y_max - self.y_min)

    @property
    def cx(self) -> float:
        return 0.5 * (self.x_min + self.x_max)

    @property
    def cy(self) -> float:
        return 0.5 * (self.y_min + self.y_max)

    @property
    def area(self) -> float:
        return self.width * self.height

    @classmethod
    def from_center(cls, cx: float, cy: float, w: float, h: float) -> "BBox":
        return cls(
            x_min=cx - 0.5 * w,
            y_min=cy - 0.5 * h,
            x_max=cx + 0.5 * w,
            y_max=cy + 0.5 * h,
        )


class ZoneBox(BaseModel):
    """Elastic semantic container solved by Agent 2 and enforced by Agent 3 runtime."""

    zone_id: str
    role: str
    cx: float
    cy: float
    max_w: float
    max_h: float
    align: str = "center"  # center | left | top
    padding: float = 0.08
    scale: float = 1.0
    allocated_entities: List[str] = Field(default_factory=list)

    @property
    def bbox(self) -> BBox:
        return BBox.from_center(self.cx, self.cy, self.max_w, self.max_h)


class TrackSpec(BaseModel):
    """Dedicated 1D rail inside a zone for pointers or indices."""

    track_id: str
    zone_id: str
    y: float
    x_min: float
    x_max: float
    height: float
    direction: str = "below"  # below | above


class CorridorSpec(BaseModel):
    """Spatiotemporal motion corridor reserving clear space for animations."""

    corridor_id: str
    zone_id: str
    kind: str  # swap_arc | pointer_track | cross_zone_flight
    x_min: float
    x_max: float
    y_min: float
    y_max: float
    max_arc_height: float = 0.9
    arc_direction: str = "up"  # up | down
    persistent: bool = True
    active_beats: List[int] = Field(default_factory=list)
    waypoints: List[Tuple[float, float]] = Field(default_factory=list)

    @property
    def bbox(self) -> BBox:
        return BBox(x_min=self.x_min, y_min=self.y_min, x_max=self.x_max, y_max=self.y_max)


class EvictionContract(BaseModel):
    """Explicit temporal slot-multiplexing rule automatically computed by IntervalScheduler."""

    before_beat: int
    before_beat_id: str = ""
    zone_id: str
    slot_index: int = 0
    entering_entity_id: str
    evict_entity_ids: List[str] = Field(default_factory=list)


class RelationalConstraint(BaseModel):
    """Declarative spatial relation predicate (Penrose/Bluefish/LayoutVLM style)."""

    kind: str  # left_of | above | attach_below | attach_above | inside_zone | reserve_corridor | preserve_mental_map
    source_id: str
    target_id: str
    params: Dict[str, Any] = Field(default_factory=dict)


class EntityPlacement(BaseModel):
    """Solved layout parameters for a single entity."""

    entity_id: str
    zone_id: str
    slot_index: int = 0
    cx: float
    cy: float
    width: float
    height: float
    intrinsic_width: float
    intrinsic_height: float
    scale: float = 1.0
    role: SemanticRole = SemanticRole.PRIMARY_STRUCTURE
    enter_beat: int = 0
    exit_beat: int = 0
    track_id: Optional[str] = None
    corridor_id: Optional[str] = None


class LayoutContract(BaseModel):
    """Parameterized spatiotemporal layout contract produced by Agent 2."""

    topology: str = "left_main_right_aux"
    design_tokens: DesignTokens = Field(default_factory=DesignTokens)
    zones: Dict[str, ZoneBox] = Field(default_factory=dict)
    tracks: Dict[str, TrackSpec] = Field(default_factory=dict)
    corridors: Dict[str, CorridorSpec] = Field(default_factory=dict)
    entity_placements: Dict[str, EntityPlacement] = Field(default_factory=dict)
    evictions: List[EvictionContract] = Field(default_factory=list)
    constraints: List[RelationalConstraint] = Field(default_factory=list)
    satisfiable: bool = True
    unsat_reasons: List[str] = Field(default_factory=list)
    solver_objective: float = 0.0
    negotiation_rounds: int = 0
    mental_map_anchors: Dict[str, Tuple[float, float]] = Field(default_factory=dict)

    def to_runtime_dict(self) -> Dict[str, Any]:
        """Compact JSON-serializable dict embedded directly in generated Manim code."""
        return {
            "topology": self.topology,
            "design_tokens": self.design_tokens.to_python_dict(),
            "zones": {
                zid: {
                    "zone_id": z.zone_id,
                    "role": z.role,
                    "cx": round(z.cx, 4),
                    "cy": round(z.cy, 4),
                    "max_w": round(z.max_w, 4),
                    "max_h": round(z.max_h, 4),
                    "align": z.align,
                    "padding": round(z.padding, 4),
                    "scale": round(z.scale, 4),
                }
                for zid, z in self.zones.items()
            },
            "tracks": {
                tid: {
                    "track_id": t.track_id,
                    "zone_id": t.zone_id,
                    "y": round(t.y, 4),
                    "x_min": round(t.x_min, 4),
                    "x_max": round(t.x_max, 4),
                    "height": round(t.height, 4),
                    "direction": t.direction,
                }
                for tid, t in self.tracks.items()
            },
            "corridors": {
                cid: {
                    "corridor_id": c.corridor_id,
                    "zone_id": c.zone_id,
                    "kind": c.kind,
                    "x_min": round(c.x_min, 4),
                    "x_max": round(c.x_max, 4),
                    "y_min": round(c.y_min, 4),
                    "y_max": round(c.y_max, 4),
                    "max_arc_height": round(c.max_arc_height, 4),
                    "arc_direction": c.arc_direction,
                    "persistent": c.persistent,
                    "active_beats": list(c.active_beats),
                    "waypoints": [[round(x, 4), round(y, 4)] for x, y in c.waypoints],
                }
                for cid, c in self.corridors.items()
            },
            "entity_placements": {
                eid: {
                    "entity_id": p.entity_id,
                    "zone_id": p.zone_id,
                    "slot_index": p.slot_index,
                    "cx": round(p.cx, 4),
                    "cy": round(p.cy, 4),
                    "width": round(p.width, 4),
                    "height": round(p.height, 4),
                    "scale": round(p.scale, 4),
                    "role": p.role.value,
                    "enter_beat": p.enter_beat,
                    "exit_beat": p.exit_beat,
                    "track_id": p.track_id,
                    "corridor_id": p.corridor_id,
                }
                for eid, p in self.entity_placements.items()
            },
            "evictions": [
                {
                    "before_beat": ev.before_beat,
                    "before_beat_id": ev.before_beat_id,
                    "zone_id": ev.zone_id,
                    "slot_index": ev.slot_index,
                    "entering_entity_id": ev.entering_entity_id,
                    "evict_entity_ids": list(ev.evict_entity_ids),
                }
                for ev in self.evictions
            ],
        }


class ViolationSeverity(str, Enum):
    FATAL = "fatal"
    MODERATE = "moderate"
    WARNING = "warning"


class ViolationType(str, Enum):
    STATIC_OVERLAP = "static_overlap"
    IN_MOTION_COLLISION = "in_motion_collision"
    OUT_OF_BOUNDS = "out_of_bounds"
    SUBTITLE_ZONE_INTRUSION = "subtitle_zone_intrusion"
    LIFECYCLE_RESIDUE = "lifecycle_residue"
    CORRIDOR_BREACH = "corridor_breach"
    READABILITY_SHRINK = "readability_shrink"
    CROWDING_MARGIN = "crowding_margin"
    INTRA_ENTITY_TEXT_OVERLAP = "intra_entity_text_overlap"
    FONT_GLYPH_INCOMPATIBLE = "font_glyph_incompatible"
    TTS_PACING_REDUNDANCY = "tts_pacing_redundancy"


class RootCauseClass(str, Enum):
    SIZE_ESTIMATION_DRIFT = "size_estimation_drift"     # -> Tier 1: Calibrate solver
    TRAJECTORY_COLLISION = "trajectory_collision"       # -> Tier 2: Reshape corridor/trajectory
    CODE_CONTRACT_VIOLATION = "code_contract_violation" # -> Tier 3: ID-grounded surgical patch
    CAPACITY_OVERFLOW_UNSAT = "capacity_overflow_unsat" # -> Tier 4: Cross-agent content fallback
    INTRA_PANEL_LAYOUT_BUG = "intra_panel_layout_bug"   # -> Tier 3: Intra-group spacing/blank-line repair
    FONT_OR_TEXT_DEFECT = "font_or_text_defect"         # -> Tier 3: Font fallback / text sanitization repair


class OcclusionViolation(BaseModel):
    """Structured occlusion diagnostic emitted by Agent 4's deterministic detector."""

    beat_index: int
    beat_id: str = ""
    alpha: float = 1.0
    is_in_motion: bool = False
    entity_a: str
    entity_b: str  # or "CANVAS_VIEWPORT" / "SUBTITLE_SAFE_ZONE"
    violation_type: ViolationType
    severity: ViolationSeverity
    overlap_area: float = 0.0
    coverage_a: float = 0.0
    coverage_b: float = 0.0
    msv_dx: float = 0.0
    msv_dy: float = 0.0
    zone_a: Optional[str] = None
    zone_b: Optional[str] = None
    measured_bbox_a: Optional[BBox] = None
    measured_bbox_b: Optional[BBox] = None
    cause_class: RootCauseClass = RootCauseClass.SIZE_ESTIMATION_DRIFT
    message: str = ""


class DetectionReport(BaseModel):
    """Complete Agent 4 spatiotemporal geometric detection result."""

    passed: bool
    violations: List[OcclusionViolation] = Field(default_factory=list)
    # Measured intrinsic/rendered (width, height) per entity_id for Tier-1 calibration
    measured_sizes: Dict[str, Tuple[float, float]] = Field(default_factory=dict)
    measured_bboxes: Dict[str, BBox] = Field(default_factory=dict)
    checked_beats: int = 0
    checked_in_motion_samples: int = 0
    spatial_quality_score: float = 100.0  # 0-100 spatiotemporal MVQS extension
    mental_map_drift: float = 0.0
    fatal_count: int = 0
    moderate_count: int = 0
    warning_count: int = 0
    prober_backend: str = "manim_dry_run"
    summary: str = ""


class RepairAction(BaseModel):
    """Single logged action taken during the 4-tier repair loop."""

    round_index: int
    tier: int  # 1 | 2 | 3 | 4
    strategy: str
    target_ids: List[str] = Field(default_factory=list)
    accepted: bool = True
    details: str = ""
    score_before: float = 0.0
    score_after: float = 0.0


class RepairReport(BaseModel):
    """Complete Agent 4 self-calibrating repair output."""

    converged: bool
    rounds_executed: int = 0
    tiers_used: List[int] = Field(default_factory=list)
    actions: List[RepairAction] = Field(default_factory=list)
    initial_report: DetectionReport
    final_report: DetectionReport
    updated_contract: LayoutContract
    updated_code: str
    content_fallback_suggestions: List[str] = Field(default_factory=list)
