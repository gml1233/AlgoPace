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
from typing import Any, Dict, List, Optional, Tuple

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


_CJK_RE = re.compile(r"[\u4e00-\u9fff]")


def _strip_cjk_inline_comment(line: str) -> Tuple[str, str]:
    """Split a C++/Python line into `(clean_code, extracted_comment)` so monospace
    code panels never render CJK missing-glyph tofu boxes while preserving comment semantics."""
    # C++ // comment
    m_cpp = re.search(r"//(.*)$", line)
    if m_cpp and _CJK_RE.search(m_cpp.group(1)):
        return line[: m_cpp.start()].rstrip(), m_cpp.group(1).strip()
    # Python # comment (ignore C++ preprocessor #define / #include)
    stripped = line.lstrip()
    if not stripped.startswith("#include") and not stripped.startswith("#define"):
        m_py = re.search(r"#(.*)$", line)
        if m_py and _CJK_RE.search(m_py.group(1)):
            return line[: m_py.start()].rstrip(), m_py.group(1).strip()
    return line.rstrip(), ""


def parse_source_code_structure(source_code: str, max_walkthrough_lines: int = 24) -> Dict[str, Any]:
    """Deterministically decompose arbitrary C++/Python algorithm source into:
      - `source_language`: "cpp" | "python"
      - `struct_code_lines`: `#define` / `typedef struct` / `struct` / `class` definitions
      - `struct_field_explanations`: extracted field descriptors (name, type, desc)
      - `walkthrough_code_lines`: faithful core algorithm functions (excluding `main()` boilerplate)
      - `tracked_variables`: key loop/state variables for the live variable monitor
      - `line_comments`: preserved inline comments for pedagogical narration
    """
    raw_lines = [ln.rstrip() for ln in (source_code or "").splitlines()]
    is_cpp = any(
        tok in source_code
        for tok in ("#include", "typedef struct", "int main(", "void ", "cin >>", "cout <<", "->")
    )
    lang = "cpp" if is_cpp else "python"

    struct_lines: List[str] = []
    struct_fields: List[Dict[str, str]] = []
    func_lines: List[str] = []
    line_comments: Dict[int, str] = {}

    if lang == "cpp":
        in_struct = False
        in_main = False
        main_brace_depth = 0
        struct_brace_depth = 0

        for raw in raw_lines:
            code_part, comment = _strip_cjk_inline_comment(raw)
            s = code_part.strip()
            if not s or s.startswith("#include") or s.startswith("using namespace"):
                continue

            if not in_main and re.match(r"^(?:int|void)\s+main\s*\(", s):
                in_main = True
                main_brace_depth = s.count("{") - s.count("}")
                continue
            if in_main:
                main_brace_depth += s.count("{") - s.count("}")
                if main_brace_depth <= 0:
                    in_main = False
                continue

            if s.startswith("#define "):
                struct_lines.append(code_part)
                parts = s.split(None, 2)
                if len(parts) >= 3:
                    struct_fields.append(
                        {"field": parts[1], "type": "宏常量", "desc": comment or f"常量定义 = {parts[2]}"}
                    )
                continue

            if not in_struct and (s.startswith("typedef struct") or re.match(r"^struct\s+\w+", s)):
                in_struct = True
                struct_brace_depth = s.count("{") - s.count("}")
                struct_lines.append(code_part)
                continue
            if in_struct:
                struct_brace_depth += s.count("{") - s.count("}")
                struct_lines.append(code_part)
                # Extract member field declarations inside struct body (handles pointers like `BSTNode *lchild, *rchild;`)
                if struct_brace_depth >= 1 and ";" in s and not s.startswith("}"):
                    decl = s.rstrip(";").strip()
                    m_field = re.match(
                        r"^([\w:<>&\s]+?)\s+([*&]*\s*[A-Za-z_]\w*(?:\[[^\]]*\])*(?:\s*,\s*[*&]*\s*[A-Za-z_]\w*(?:\[[^\]]*\])*)*)$",
                        decl,
                    )
                    if m_field:
                        ftype = m_field.group(1).strip()
                        for raw_fname in m_field.group(2).split(","):
                            fname = raw_fname.strip()
                            ptr_prefix = ""
                            while fname.startswith(("*", "&")):
                                ptr_prefix += fname[0]
                                fname = fname[1:].strip()
                            eff_type = f"{ftype}{ptr_prefix}".strip()
                            if fname:
                                struct_fields.append(
                                    {"field": fname, "type": eff_type, "desc": comment or f"{eff_type} 成员字段"}
                                )
                if struct_brace_depth <= 0 and "}" in s:
                    in_struct = False
                continue

            # Regular function / algorithm body line
            if comment:
                line_comments[len(func_lines)] = comment
            func_lines.append(code_part)
    else:
        in_class = False
        class_indent = 0
        for raw in raw_lines:
            code_part, comment = _strip_cjk_inline_comment(raw)
            s = code_part.strip()
            if not s or s.startswith("import ") or s.startswith("from "):
                continue
            if re.match(r'^if\s+__name__\s*==\s*["\']__main__["\']', s):
                break
            indent = len(code_part) - len(code_part.lstrip(" "))
            if s.startswith("class "):
                in_class = True
                class_indent = indent
                struct_lines.append(code_part)
                continue
            if in_class:
                if indent > class_indent:
                    struct_lines.append(code_part)
                    m_attr = re.search(r"self\.([A-Za-z_]\w*)\s*=", s)
                    if m_attr:
                        struct_fields.append(
                            {"field": m_attr.group(1), "type": "实例属性", "desc": comment or "对象状态成员"}
                        )
                    continue
                in_class = False
            if comment:
                line_comments[len(func_lines)] = comment
            func_lines.append(code_part)

    # Normalize indentation on func_lines (dedent common leading spaces)
    if func_lines:
        min_ind = min((len(ln) - len(ln.lstrip(" ")) for ln in func_lines if ln.strip()), default=0)
        func_lines = [ln[min_ind:] if len(ln) >= min_ind else ln for ln in func_lines]

    # Fallback: if no separate function lines (e.g. snippet-only), use cleaned non-empty lines
    if not func_lines:
        func_lines = [
            _strip_cjk_inline_comment(ln)[0]
            for ln in raw_lines
            if _strip_cjk_inline_comment(ln)[0].strip()
        ]

    # Cap walkthrough lines cleanly for crisp single-panel readability
    walkthrough_lines = func_lines[:max_walkthrough_lines]

    # Extract concise candidate tracked variables (loop counters & local scalars)
    var_candidates: List[str] = []
    seen_vars = set()
    keywords = {
        "int", "char", "float", "double", "bool", "void", "for", "while", "if", "else",
        "return", "def", "in", "range", "len", "True", "False", "None", "struct",
        "typedef", "const", "using", "namespace", "std", "cin", "cout", "endl", "OK",
        "MaxInt", "MVNum", "self", "not", "and", "or",
    }
    joined_fn = "\n".join(walkthrough_lines)
    for pat in (
        r"\bfor\s*\(\s*(?:int|size_t)\s+([a-zA-Z_]\w*)",
        r"\b(?:int|char|double|float|bool)\s+([a-zA-Z_]\w*(?:\s*,\s*[a-zA-Z_]\w*)*)\s*[;=]",
        r"\bfor\s+([a-zA-Z_]\w*)\s+in\b",
        r"^\s*([a-zA-Z_]\w*)\s*=\s*[^=]",
    ):
        for m in re.finditer(pat, joined_fn, flags=re.MULTILINE):
            for tok in [t.strip() for t in m.group(1).split(",")]:
                if tok and tok not in keywords and tok not in seen_vars and len(tok) <= 10:
                    seen_vars.add(tok)
                    var_candidates.append(tok)
                    if len(var_candidates) >= 8:
                        break
            if len(var_candidates) >= 8:
                break

    return {
        "source_language": lang,
        "struct_code_lines": struct_lines[:12],
        "struct_field_explanations": struct_fields[:6],
        "walkthrough_code_lines": walkthrough_lines,
        "tracked_variables": var_candidates or ["i", "j", "val"],
        "line_comments": line_comments,
    }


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
        "You are Agent 1 (Algorithm Trace Generator). Given an algorithm name (and optional "
        "source code), emit ONLY a short, self-contained pure-Python script using the preloaded wrappers: "
        "`TrackedArray(values, recorder, structure_id='main_array')`, "
        "`TrackedStack(recorder, structure_id='main_stack')`, "
        "`TrackedLinkedList(values, recorder, structure_id='main_linked_list')`, "
        "`TrackedTree(recorder, structure_id='main_tree', root_id=..., root_val=...)`, "
        "`TrackedGraph(recorder, structure_id='main_graph')`.\n"
        "Use a small pedagogical input (4-6 elements or 4-6 nodes) and pass 0-based `code_line` ints "
        "referencing the walkthrough code lines. If the algorithm uses an auxiliary array/matrix/output, "
        "record it with a second Tracked wrapper (e.g. `structure_id='output_row'`).\n"
        "Return JSON with keys: `input_summary`, `pseudocode` (list of <=22 short ASCII code lines), "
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

    LECTURE_BLUEPRINT_SYSTEM_PROMPT = (
        "You are Agent 1 (University Data-Structures Lecture Planner). Given an algorithm's "
        "faithful source code, parsed struct/macro definitions, and 100% factual execution trace, "
        "author a complete 5-phase `codetest`-grade teaching script in {target_language}.\n"
        "Phases:\n"
        "  A_ANALOGY    : Intuitive real-life analogy introducing the data model & core idea.\n"
        "  B_STRUCT     : Explain constants/macros/struct/class members and why each field exists.\n"
        "  C_MAIN_TRACE : Step-by-step code walkthrough referencing exact 0-based line indices of "
        "`walkthrough_code_lines` AND exact factual values from `trace_groups` (ZERO hallucinated values!).\n"
        "  D_COMPLETION : Summarize final output/return state and key invariants.\n"
        "  E_COMPLEXITY : Derive Time & Space complexity directly from the loops/recursion in the code.\n"
        "Rules:\n"
        "- Do NOT invent screen coordinates or layout boxes.\n"
        "- Keep each narration segment vivid, concise (35-75 Chinese chars), avoiding repeated prefixes.\n"
        "- Keep each `step_caption` <= 24 Chinese chars.\n"
        "- Return STRICT JSON with keys:\n"
        "  `analogy_title` (str), `analogy_bullets` (list of 4-5 short strings), "
        "  `analogy_narration` (str), `struct_field_explanations` (list of {{field, type, desc}}), "
        "  `struct_narration` (str), `code_overview_narration` (str), "
        "  `step_captions` (list of str matching len(trace_groups)), "
        "  `step_narrations` (list of str matching len(trace_groups)), "
        "  `step_variable_updates` (list of dict[str, str] matching len(trace_groups)), "
        "  `completion_narration` (str), `complexity_summary` (str), "
        "  `complexity_bullets` (list of 4-6 short strings), `complexity_narration` (str)."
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
        source_code: Optional[str] = None,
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
                pseudocode_lines or trace.code_lines[:24],
                complexity_summary or "时间与空间复杂度见总结面板",
            )

        if self.use_llm:
            try:
                user_msg = f"Algorithm: {algorithm_name}"
                if source_code:
                    user_msg += f"\n\nFaithful Source Code:\n```\n{source_code}\n```"
                resp = self._call_llm_structured(
                    system_prompt=self.TRACE_GEN_SYSTEM_PROMPT,
                    user_message=user_msg,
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
                        code_lines=pseudocode_lines or pcode,
                    )
                    if trace.verified and trace.events:
                        return trace, (pseudocode_lines or pcode[:24]), comp
            except Exception as exc:
                self.logger.warning("LLM trace generation fell back to canonical script: %s", exc)

        canonical = self._match_canonical(algorithm_name) or _CANONICAL_TRACKED_SCRIPTS["bubble_sort"]
        trace = run_tracked_script(
            canonical["python_code"],
            algorithm_name=algorithm_name,
            input_summary=canonical["input_summary"],
            code_lines=pseudocode_lines or canonical["pseudocode"],
        )
        return trace, list(pseudocode_lines or canonical["pseudocode"]), (complexity_summary or canonical["complexity"])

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
        source_code: Optional[str] = None,
        lecture_mode: bool = False,
    ) -> AlgorithmScriptPlan:
        """Build a complete, lifecycle-analyzed `AlgorithmScriptPlan`.

        When `source_code` is provided or `lecture_mode=True`, produces a full 5-phase
        `codetest`-grade lecture blueprint (Analogy -> Struct/Definitions -> Faithful
        Code Walkthrough + Variable Monitor -> Result Verification -> Complexity Derivation)
        grounded in the real Route-3 `AlgorithmTrace`.
        """
        effective_lecture_mode = bool(lecture_mode or (source_code and source_code.strip()))
        parsed = parse_source_code_structure(source_code) if (source_code and source_code.strip()) else None
        effective_pcode = (
            pseudocode_lines
            or (parsed["walkthrough_code_lines"] if parsed and parsed["walkthrough_code_lines"] else None)
        )

        trace, pcode, comp = self.generate_trace(
            algorithm_name=algorithm_name,
            custom_tracked_code=custom_tracked_code,
            pseudocode_lines=effective_pcode,
            complexity_summary=complexity_summary,
            source_code=source_code,
        )

        if effective_lecture_mode:
            return self._build_lecture_plan(
                algorithm_name=algorithm_name,
                target_language=target_language,
                trace=trace,
                pcode=pcode,
                comp=comp,
                source_code=source_code or "\n".join(pcode),
                parsed=parsed or parse_source_code_structure("\n".join(pcode)),
                include_code_panel=include_code_panel,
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

    def _build_lecture_plan(
        self,
        algorithm_name: str,
        target_language: str,
        trace: AlgorithmTrace,
        pcode: List[str],
        comp: str,
        source_code: str,
        parsed: Dict[str, Any],
        include_code_panel: bool = True,
    ) -> AlgorithmScriptPlan:
        """Build a general, source-grounded 5-phase `codetest`-grade lecture plan for ANY algorithm."""
        walkthrough_lines = parsed["walkthrough_code_lines"] or list(pcode)
        struct_lines = parsed["struct_code_lines"] or []
        struct_fields = parsed["struct_field_explanations"] or []
        tracked_vars = parsed["tracked_variables"] or ["i", "j"]

        groups = self._group_trace_events(trace, max_groups=8)
        default_captions: List[str] = []
        default_narrations: List[str] = []
        default_var_updates: List[Dict[str, str]] = []
        for g_idx, step_indices in enumerate(groups, start=1):
            ev_notes = [trace.events[si].note for si in step_indices if trace.events[si].note]
            summary = "；".join(ev_notes[:2]) if ev_notes else f"执行第 {g_idx} 步核心操作"
            default_captions.append(f"步骤 {g_idx}：{summary[:20]}")
            default_narrations.append(f"第 {g_idx} 步，{summary}，观察代码指针与数据结构同步变化。")
            vmap: Dict[str, str] = {}
            for si in step_indices:
                for k, v in (trace.events[si].args or {}).items():
                    if len(str(v)) <= 8:
                        vmap[str(k)] = str(v)
            default_var_updates.append(vmap)

        analogy_title = f"生活类比：{algorithm_name}的核心思想"
        analogy_bullets = [
            f"• 算法目标：理解 {algorithm_name} 的数据结构与状态演化",
            f"• 教学样例：{trace.input_summary or '小规模典型输入数据'}",
            "• 关键策略：将抽象逻辑映射为可视化数据结构操作",
            "• 学习路线：先看结构定义，再逐行追踪代码与变量变化",
        ]
        analogy_narration = (
            f"大家好！本节我们逐行精讲{algorithm_name}的算法思想与代码实现。"
            f"先通过直观视角理解它的核心模型，再结合示例输入 {trace.input_summary or '典型小规模数据'} 逐步推演。"
        )
        struct_narration = (
            f"在进入核心函数前，先看{algorithm_name}的数据结构与常量定义，"
            "明确各个成员字段在内存中承担的职责。"
        )
        code_overview_narration = (
            f"接下来看左侧完整核心代码与右侧数据结构视图。我们将移动黄色代码指针，"
            f"配合实时变量监视栏逐行追踪{algorithm_name}的完整执行过程。"
        )
        completion_narration = (
            f"至此，{algorithm_name}所有核心语句执行完毕，数据结构达到最终稳定状态。"
        )
        complexity_bullets = [
            f"• 复杂度结论：{comp}",
            "• 时间开销来源：结合代码中主循环与子函数调用次数分析",
            "• 空间开销来源：核心数据结构与辅助变量占用内存",
            "• 工程要点：关注边界条件与数据规模特征",
        ]
        complexity_narration = f"最后总结算法复杂度：{comp}。"

        # Let LLM (e.g. DeepSeek) synthesize rich, domain-specific 5-phase teaching content
        # grounded strictly in the real source code + real execution trace!
        if self.use_llm:
            try:
                llm_payload = {
                    "algorithm_name": algorithm_name,
                    "source_language": parsed["source_language"],
                    "input_summary": trace.input_summary,
                    "struct_code_lines": struct_lines,
                    "walkthrough_code_lines": [f"{i}: {ln}" for i, ln in enumerate(walkthrough_lines)],
                    "tracked_variables": tracked_vars,
                    "trace_groups": [
                        [trace.events[si].model_dump() for si in grp] for grp in groups
                    ],
                }
                resp = self._call_llm_structured(
                    system_prompt=self.LECTURE_BLUEPRINT_SYSTEM_PROMPT.format(
                        target_language=target_language
                    ),
                    user_message=json.dumps(llm_payload, ensure_ascii=False),
                    temperature=0.3,
                    max_retries=2,
                )
                if isinstance(resp.get("analogy_title"), str) and resp["analogy_title"].strip():
                    analogy_title = resp["analogy_title"].strip()[:28]
                if isinstance(resp.get("analogy_bullets"), list) and len(resp["analogy_bullets"]) >= 2:
                    analogy_bullets = [str(b).strip()[:40] for b in resp["analogy_bullets"][:5]]
                if isinstance(resp.get("analogy_narration"), str) and len(resp["analogy_narration"].strip()) >= 15:
                    analogy_narration = resp["analogy_narration"].strip()
                if isinstance(resp.get("struct_field_explanations"), list) and resp["struct_field_explanations"]:
                    cleaned_fields = []
                    for item in resp["struct_field_explanations"][:6]:
                        if isinstance(item, dict) and item.get("field"):
                            cleaned_fields.append(
                                {
                                    "field": str(item.get("field", ""))[:28],
                                    "type": str(item.get("type", ""))[:18],
                                    "desc": str(item.get("desc", ""))[:36],
                                }
                            )
                    if cleaned_fields:
                        struct_fields = cleaned_fields
                if isinstance(resp.get("struct_narration"), str) and len(resp["struct_narration"].strip()) >= 15:
                    struct_narration = resp["struct_narration"].strip()
                if isinstance(resp.get("code_overview_narration"), str) and len(resp["code_overview_narration"].strip()) >= 15:
                    code_overview_narration = resp["code_overview_narration"].strip()
                if isinstance(resp.get("step_captions"), list) and len(resp["step_captions"]) == len(groups):
                    default_captions = [str(s).strip()[:28] for s in resp["step_captions"]]
                if isinstance(resp.get("step_narrations"), list) and len(resp["step_narrations"]) == len(groups):
                    default_narrations = [str(s).strip() for s in resp["step_narrations"]]
                if isinstance(resp.get("step_variable_updates"), list) and len(resp["step_variable_updates"]) == len(groups):
                    default_var_updates = [
                        {str(k): str(v)[:10] for k, v in item.items()} if isinstance(item, dict) else {}
                        for item in resp["step_variable_updates"]
                    ]
                if isinstance(resp.get("completion_narration"), str) and len(resp["completion_narration"].strip()) >= 12:
                    completion_narration = resp["completion_narration"].strip()
                if isinstance(resp.get("complexity_summary"), str) and resp["complexity_summary"].strip():
                    comp = resp["complexity_summary"].strip()
                if isinstance(resp.get("complexity_bullets"), list) and len(resp["complexity_bullets"]) >= 2:
                    complexity_bullets = [str(b).strip()[:42] for b in resp["complexity_bullets"][:6]]
                if isinstance(resp.get("complexity_narration"), str) and len(resp["complexity_narration"].strip()) >= 15:
                    complexity_narration = resp["complexity_narration"].strip()
            except Exception as exc:
                self.logger.warning("LLM 5-phase lecture blueprint fell back to deterministic plan: %s", exc)

        entities: List[EntitySpec] = []
        primary_ids: List[str] = []
        output_ids: List[str] = []
        aux_ids: List[str] = []

        # Data structures discovered automatically from Trace peak_stats
        for idx, (sid, stats) in enumerate(trace.peak_stats.items()):
            spec = self._structure_spec_from_peak(stats)
            if "output" in sid.lower() or "vexs" in sid.lower():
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

        # Phase A entities: Opening banner + Analogy card
        entities.extend(
            [
                EntitySpec(
                    entity_id="intro_title",
                    display_name=algorithm_name,
                    role=SemanticRole.TITLE,
                    structure=DataStructureSpec(
                        kind=StructureKind.TEXT,
                        longest_text=algorithm_name,
                        sample_texts=[algorithm_name],
                        font_size=30.0,
                    ),
                    priority=4,
                ),
                EntitySpec(
                    entity_id="analogy_card",
                    display_name=analogy_title,
                    role=SemanticRole.AUX_PANEL,
                    structure=DataStructureSpec(
                        kind=StructureKind.CODE,
                        code_lines=[analogy_title] + analogy_bullets,
                        longest_text=max([analogy_title] + analogy_bullets, key=len, default=analogy_title),
                        font_size=16.0,
                    ),
                    priority=4,
                ),
            ]
        )

        # Optional Phase B entities: Struct/Constant definitions card & field diagram
        has_struct_phase = bool(struct_lines)
        if has_struct_phase:
            entities.extend(
                [
                    EntitySpec(
                        entity_id="banner_struct",
                        display_name="数据结构与常量定义",
                        role=SemanticRole.STEP_CAPTION,
                        structure=DataStructureSpec(
                            kind=StructureKind.TEXT,
                            longest_text="一、数据结构与常量定义",
                            font_size=26.0,
                        ),
                        priority=4,
                    ),
                    EntitySpec(
                        entity_id="struct_card",
                        display_name="结构体定义",
                        role=SemanticRole.CODE_PANEL,
                        structure=DataStructureSpec(
                            kind=StructureKind.CODE,
                            code_lines=list(struct_lines),
                            longest_text=max(struct_lines, key=len, default="struct"),
                            font_size=13.5,
                        ),
                        priority=4,
                    ),
                    EntitySpec(
                        entity_id="struct_diagram",
                        display_name="内存组成说明",
                        role=SemanticRole.PRIMARY_STRUCTURE,
                        structure=DataStructureSpec(
                            kind=StructureKind.GRID,
                            rows=max(2, len(struct_fields)),
                            cols=4,
                        ),
                        priority=4,
                    ),
                ]
            )

        # Phase C walkthrough code panel (complete faithful code)
        code_panel_id: Optional[str] = None
        if include_code_panel and walkthrough_lines:
            code_panel_id = "code_panel"
            entities.append(
                EntitySpec(
                    entity_id=code_panel_id,
                    display_name="核心算法代码",
                    role=SemanticRole.CODE_PANEL,
                    structure=DataStructureSpec(
                        kind=StructureKind.CODE,
                        code_lines=list(walkthrough_lines),
                        longest_text=max(walkthrough_lines, key=len, default="pass"),
                        font_size=11.5 if len(walkthrough_lines) > 12 else 14.0,
                    ),
                    priority=5,
                )
            )

        # Phase E complexity derivation card
        complexity_id = "complexity_card"
        entities.append(
            EntitySpec(
                entity_id=complexity_id,
                display_name="时空复杂度推导",
                role=SemanticRole.COMPLEXITY_CARD,
                structure=DataStructureSpec(
                    kind=StructureKind.CODE,
                    code_lines=["时空复杂度与核心总结"] + complexity_bullets,
                    longest_text=max(["时空复杂度与核心总结"] + complexity_bullets, key=len),
                    font_size=15.0,
                ),
                priority=4,
                text_wrappable=True,
            )
        )

        beats: List[ScriptBeat] = []
        motions: List[MotionActionSpec] = []
        ptr_ids = [e.entity_id for e in entities if e.role == SemanticRole.POINTER]

        # Beat 0: Phase A Analogy + Initial Visual Structure
        beats.append(
            ScriptBeat(
                beat_index=0,
                beat_id="beat_00_analogy",
                phase="A_ANALOGY",
                narration=analogy_narration,
                caption_text=algorithm_name,
                introduced_entity_ids=["intro_title", "analogy_card"] + primary_ids,
                active_entity_ids=["intro_title", "analogy_card"] + primary_ids,
                spoken_segments=[analogy_narration],
                visual_intent="Show opening title, intuitive analogy card, and overview data structure",
                duration_hint=12.0,
            )
        )

        prev_evict_from_a = ["intro_title", "analogy_card"]
        # Optional Beat 1: Phase B Struct & Macros
        if has_struct_phase:
            beats.append(
                ScriptBeat(
                    beat_index=len(beats),
                    beat_id="beat_01_struct",
                    phase="B_STRUCT",
                    narration=struct_narration,
                    caption_text="一、数据结构与常量定义",
                    introduced_entity_ids=["banner_struct", "struct_card", "struct_diagram"],
                    removed_entity_ids=prev_evict_from_a + primary_ids,
                    active_entity_ids=["banner_struct", "struct_card", "struct_diagram"],
                    spoken_segments=[struct_narration],
                    visual_intent="Walk through struct/macro definitions and memory layout cards",
                    duration_hint=12.0,
                )
            )
            prev_evict_before_init = ["banner_struct", "struct_card", "struct_diagram"]
            reintroduce_primary = list(primary_ids)
        else:
            prev_evict_before_init = prev_evict_from_a
            reintroduce_primary = []

        # Phase B/C Init: Mount full code panel + live visual workspace + output row + pointers
        init_cap_id = "step_caption_init"
        entities.append(
            EntitySpec(
                entity_id=init_cap_id,
                display_name=init_cap_id,
                role=SemanticRole.STEP_CAPTION,
                structure=DataStructureSpec(kind=StructureKind.TEXT, longest_text="核心代码结构与初始状态", font_size=24.0),
                priority=4,
                text_wrappable=True,
            )
        )
        init_intro = [init_cap_id] + ([code_panel_id] if code_panel_id else []) + reintroduce_primary + aux_ids + output_ids + ptr_ids
        persistent_live = list(primary_ids) + ([code_panel_id] if code_panel_id else []) + aux_ids + output_ids + ptr_ids
        beats.append(
            ScriptBeat(
                beat_index=len(beats),
                beat_id=f"beat_{len(beats):02d}_code_init",
                phase="B_INIT",
                narration=code_overview_narration,
                caption_text="核心代码结构与初始状态",
                introduced_entity_ids=init_intro,
                removed_entity_ids=prev_evict_before_init,
                active_entity_ids=persistent_live + [init_cap_id],
                highlight_code_line=0 if walkthrough_lines else None,
                spoken_segments=[code_overview_narration],
                visual_intent="Mount complete code panel with sliding pointer, variable bar, and data structures",
                duration_hint=9.0,
            )
        )

        # Phase C: Trace-Grounded Line-by-Line Walkthrough Beats
        for g_idx, step_indices in enumerate(groups, start=1):
            b_idx = len(beats)
            beat_id = f"beat_{b_idx:02d}_step_{g_idx}"
            cap_id = f"step_caption_{g_idx:02d}"
            cap_text = default_captions[g_idx - 1]
            entities.append(
                EntitySpec(
                    entity_id=cap_id,
                    display_name=cap_id,
                    role=SemanticRole.STEP_CAPTION,
                    structure=DataStructureSpec(kind=StructureKind.TEXT, longest_text=cap_text, font_size=24.0),
                    priority=3,
                    text_wrappable=True,
                )
            )
            hl_line = next(
                (trace.events[si].code_line for si in step_indices if trace.events[si].code_line is not None),
                None,
            )
            if hl_line is not None and walkthrough_lines:
                hl_line = max(0, min(len(walkthrough_lines) - 1, int(hl_line)))
            beats.append(
                ScriptBeat(
                    beat_index=b_idx,
                    beat_id=beat_id,
                    phase="C_MAIN_TRACE",
                    narration=default_narrations[g_idx - 1],
                    caption_text=cap_text,
                    introduced_entity_ids=[cap_id],
                    active_entity_ids=persistent_live + [cap_id],
                    trace_step_indices=step_indices,
                    highlight_code_line=hl_line,
                    variable_updates=default_var_updates[g_idx - 1],
                    spoken_segments=[default_narrations[g_idx - 1]],
                    visual_intent=cap_text,
                    duration_hint=7.0,
                )
            )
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

        # Phase D: Completion & Verification
        done_cap_id = "completion_caption"
        done_text = f"{algorithm_name}执行完成与结果验证"
        entities.append(
            EntitySpec(
                entity_id=done_cap_id,
                display_name=done_cap_id,
                role=SemanticRole.STEP_CAPTION,
                structure=DataStructureSpec(kind=StructureKind.TEXT, longest_text=done_text, font_size=24.0),
                priority=3,
                text_wrappable=True,
            )
        )
        beats.append(
            ScriptBeat(
                beat_index=len(beats),
                beat_id=f"beat_{len(beats):02d}_completion",
                phase="D_COMPLETION",
                narration=completion_narration,
                caption_text=done_text,
                introduced_entity_ids=[done_cap_id],
                active_entity_ids=persistent_live + [done_cap_id],
                highlight_code_line=len(walkthrough_lines) - 1 if walkthrough_lines else None,
                spoken_segments=[completion_narration],
                visual_intent="Highlight final output state and verify algorithm invariant",
                duration_hint=7.0,
            )
        )

        # Phase E: Complexity Derivation (time-multiplexes Z_AUX_PANEL cleanly)
        comp_cap_id = "complexity_caption"
        comp_cap_text = "时空复杂度推导与核心特性总结"
        entities.append(
            EntitySpec(
                entity_id=comp_cap_id,
                display_name=comp_cap_id,
                role=SemanticRole.STEP_CAPTION,
                structure=DataStructureSpec(kind=StructureKind.TEXT, longest_text=comp_cap_text, font_size=24.0),
                priority=3,
                text_wrappable=True,
            )
        )
        remove_for_complexity = ([code_panel_id] if code_panel_id else []) + aux_ids
        beats.append(
            ScriptBeat(
                beat_index=len(beats),
                beat_id=f"beat_{len(beats):02d}_complexity",
                phase="E_COMPLEXITY",
                narration=complexity_narration,
                caption_text=comp_cap_text,
                introduced_entity_ids=[comp_cap_id, complexity_id],
                removed_entity_ids=remove_for_complexity,
                active_entity_ids=primary_ids + output_ids + [comp_cap_id, complexity_id],
                spoken_segments=[complexity_narration],
                visual_intent="Replace code panel with complexity card while keeping primary structure stationary",
                duration_hint=10.0,
            )
        )

        plan = AlgorithmScriptPlan(
            algorithm_name=algorithm_name,
            target_language=target_language,
            overview_sentences=[analogy_narration],
            trace=trace,
            entities=entities,
            beats=beats,
            motions=motions,
            pseudocode_lines=walkthrough_lines,
            complexity_summary=comp,
            lecture_mode=True,
            source_code=source_code,
            source_language=parsed["source_language"],
            analogy_title=analogy_title,
            analogy_bullets=analogy_bullets,
            struct_code_lines=struct_lines,
            struct_field_explanations=struct_fields,
            walkthrough_code_lines=walkthrough_lines,
            tracked_variables=tracked_vars,
            complexity_bullets=complexity_bullets,
        )
        plan = normalize_entity_ids(plan)
        plan = compute_entity_lifecycles(plan)
        ref_issues = validate_entity_references(plan)
        if ref_issues:
            self.logger.warning("Lecture plan entity reference warnings: %s", ref_issues)
        return plan
