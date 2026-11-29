"""Agent 3 Defense 4: Zero-Render AST Contract-Compliance Linter.

Runs in milliseconds immediately after Agent 3 emits Python code (BEFORE any
Manim execution or rendering) to catch contract disobedience:
  1. Forbidden raw/magic coordinate bypasses (`.move_to([x, y, 0])`, large `.shift(...)`);
  2. Missing or misspelled entity IDs vs. Agent 1/2 `ENTITY_MANIFEST`;
  3. Dropped Beat blocks vs. `AlgorithmScriptPlan`;
  4. Corrupted/missing `LAYOUT_CONTRACT` parameter block.
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set

from layout.models import AlgorithmScriptPlan, LayoutContract
from layout.runtime import CONTRACT_END_MARKER, CONTRACT_START_MARKER


@dataclass
class ComplianceIssue:
    code: str
    severity: str  # "error" | "warning"
    message: str
    line: Optional[int] = None


@dataclass
class ComplianceReport:
    passed: bool
    issues: List[ComplianceIssue] = field(default_factory=list)
    registered_entity_ids: Set[str] = field(default_factory=set)
    present_beat_ids: Set[str] = field(default_factory=set)

    def error_messages(self) -> List[str]:
        return [f"[{i.code}] line {i.line or '?'}: {i.message}" for i in self.issues if i.severity == "error"]


def _is_numeric_vector_literal(node: ast.AST) -> bool:
    """Return True if AST node is a numeric list/tuple like `[1.5, -2.0, 0]`."""
    if isinstance(node, (ast.List, ast.Tuple)) and len(node.elts) >= 2:
        return all(
            isinstance(elt, ast.Constant) and isinstance(elt.value, (int, float))
            or (
                isinstance(elt, ast.UnaryOp)
                and isinstance(elt.op, (ast.UAdd, ast.USub))
                and isinstance(elt.operand, ast.Constant)
                and isinstance(elt.operand.value, (int, float))
            )
            for elt in node.elts
        )
    return False


def _extract_large_shift_magnitude(node: ast.AST) -> Optional[float]:
    """Detect expressions like `UP * 2.5` or `3.0 * RIGHT` where scale >= 1.5."""
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult):
        for side, other in ((node.left, node.right), (node.right, node.left)):
            if isinstance(side, ast.Name) and side.id in {"UP", "DOWN", "LEFT", "RIGHT"}:
                if isinstance(other, ast.Constant) and isinstance(other.value, (int, float)):
                    return abs(float(other.value))
    return None


def check_contract_compliance(
    code: str,
    plan: Optional[AlgorithmScriptPlan] = None,
    contract: Optional[LayoutContract] = None,
    require_contract_block: bool = True,
    max_raw_shift: float = 1.5,
) -> ComplianceReport:
    """Static AST audit enforcing Agent 3 adherence to Agent 1 & Agent 2 outputs."""
    issues: List[ComplianceIssue] = []
    registered_ids: Set[str] = set()
    present_beats: Set[str] = set()

    # 1. Syntax check
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        issues.append(
            ComplianceIssue(
                code="SYNTAX_ERROR",
                severity="error",
                message=f"Generated code has syntax error: {exc.msg}",
                line=exc.lineno,
            )
        )
        return ComplianceReport(passed=False, issues=issues)

    # 2. Check parameter contract block markers
    if require_contract_block:
        if CONTRACT_START_MARKER not in code or CONTRACT_END_MARKER not in code:
            issues.append(
                ComplianceIssue(
                    code="MISSING_LAYOUT_CONTRACT_BLOCK",
                    severity="error",
                    message="Embedded LAYOUT_CONTRACT marker block is missing; Tier-1 parameter calibration would break.",
                )
            )

    # 3. Check Beat comment markers & begin_beat calls
    for match in re.finditer(r"#\s*<<<\s*BEAT_START:\s*([a-zA-Z0-9_\-]+)", code):
        present_beats.add(match.group(1))

    # 4. Walk AST for API usage, entity registration, and forbidden raw positioning
    known_entities: Set[str] = set()
    if plan is not None:
        known_entities = {e.entity_id for e in plan.entities}
    elif contract is not None:
        known_entities = set(contract.entity_placements.keys())

    # Ignore code inside helper definitions of LayoutContractSceneMixin if inline
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            attr = node.func.attr

            # Track entity ID registrations via mount / place_on_track / tag_entity
            if attr in {"mount", "place_on_track", "tag_entity"} and node.args:
                first_arg = node.args[0]
                if isinstance(first_arg, ast.Constant) and isinstance(first_arg.value, str):
                    eid = first_arg.value
                    registered_ids.add(eid)
                    if known_entities and eid not in known_entities:
                        issues.append(
                            ComplianceIssue(
                                code="UNKNOWN_ENTITY_ID",
                                severity="error",
                                message=f"Unregistered entity_id '{eid}' in `{attr}()`; expected one of {sorted(known_entities)}",
                                line=node.lineno,
                            )
                        )

            if attr == "begin_beat" and len(node.args) >= 2:
                b_arg = node.args[1]
                if isinstance(b_arg, ast.Constant) and isinstance(b_arg.value, str):
                    present_beats.add(b_arg.value)

            # Intercept forbidden raw coordinate bypasses
            if attr == "move_to" and node.args and _is_numeric_vector_literal(node.args[0]):
                issues.append(
                    ComplianceIssue(
                        code="RAW_COORDINATE_BYPASS",
                        severity="error",
                        message="Direct `.move_to([x, y, z])` bypasses Zone container guardrails; use `self.mount(...)` or `self.place_on_track(...)`.",
                        line=node.lineno,
                    )
                )

            if attr == "shift" and node.args:
                mag = _extract_large_shift_magnitude(node.args[0])
                if mag is not None and mag >= max_raw_shift:
                    issues.append(
                        ComplianceIssue(
                            code="LARGE_RAW_SHIFT_BYPASS",
                            severity="error",
                            message=f"Large raw `.shift(... * {mag})` risks zone intrusion; position via Zone containers or tracks instead.",
                            line=node.lineno,
                        )
                    )

    # 5. Entity & Beat coverage checks against Agent 1 plan
    if plan is not None:
        required_core = {
            e.entity_id
            for e in plan.entities
            if e.role.value in {"title", "primary_structure", "code_panel", "complexity_card"}
        }
        for missing_eid in sorted(required_core - registered_ids):
            issues.append(
                ComplianceIssue(
                    code="MISSING_ENTITY_ID",
                    severity="error",
                    message=f"Required entity '{missing_eid}' from Agent 1 plan was never mounted/registered.",
                )
            )
        expected_beats = {b.beat_id for b in plan.beats}
        for missing_bid in sorted(expected_beats - present_beats):
            issues.append(
                ComplianceIssue(
                    code="MISSING_BEAT_BLOCK",
                    severity="error",
                    message=f"Planned beat '{missing_bid}' is missing from generated code.",
                )
            )

    passed = not any(i.severity == "error" for i in issues)
    return ComplianceReport(
        passed=passed,
        issues=issues,
        registered_entity_ids=registered_ids,
        present_beat_ids=present_beats,
    )
