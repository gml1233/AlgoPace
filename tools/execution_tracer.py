"""Targeted sandbox execution tracer driven by Table 1's instrumentation manifest.

Rewrites only the watched AST nodes from CodeElementTable into lightweight in-memory
recording hooks, executes the user test case in a restricted sandbox with step and
timeout guards, tracks call-stack depth + stable node/object IDs + local StateDiffs,
and deterministically emits Table 2 (ExecutionTraceTable).
"""

from __future__ import annotations

import ast
import copy
import json
import time
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from agents.algorithm_models import (
    BranchCoverage,
    CodeElement,
    CodeElementTable,
    ExecutionEvent,
    ExecutionTraceTable,
    StateDiff,
)


ALLOWED_MODULES = {"math", "collections", "heapq", "bisect", "dataclasses", "typing"}

POINTER_ATTRS = ("next", "prev", "left", "right", "parent", "head", "tail")
VALUE_ATTRS = ("val", "value", "data", "key", "keys", "name")


class SandboxSecurityError(RuntimeError):
    """Raised when user algorithm code attempts forbidden operations."""


class _TraceLimitReached(Exception):
    """Internal control-flow signal when max_steps or timeout is hit."""


def _validate_ast_safety(tree: ast.AST) -> None:
    """Reject dangerous imports, attribute access to dunders, or unsafe calls."""
    forbidden_calls = {"exec", "eval", "compile", "open", "__import__", "input", "breakpoint"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root_mod = alias.name.split(".")[0]
                if root_mod not in ALLOWED_MODULES:
                    raise SandboxSecurityError(f"Forbidden import in sandbox: '{alias.name}'")
        elif isinstance(node, ast.ImportFrom):
            root_mod = (node.module or "").split(".")[0]
            if root_mod not in ALLOWED_MODULES:
                raise SandboxSecurityError(f"Forbidden import in sandbox: '{node.module}'")
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id in forbidden_calls:
                raise SandboxSecurityError(f"Forbidden builtin call in sandbox: '{node.func.id}'")
        elif isinstance(node, ast.Attribute):
            if node.attr.startswith("__") and node.attr.endswith("__") and node.attr != "__init__":
                raise SandboxSecurityError(f"Forbidden dunder attribute access: '{node.attr}'")


def _safe_import(name: str, globals_=None, locals_=None, fromlist=(), level=0):
    root_mod = name.split(".")[0]
    if root_mod not in ALLOWED_MODULES:
        raise SandboxSecurityError(f"Forbidden import in sandbox: '{name}'")
    return __import__(name, globals_, locals_, fromlist, level)


def _make_safe_builtins() -> Dict[str, Any]:
    return {
        "__build_class__": __build_class__,
        "__import__": _safe_import,
        "abs": abs,
        "all": all,
        "any": any,
        "bool": bool,
        "dict": dict,
        "divmod": divmod,
        "enumerate": enumerate,
        "float": float,
        "getattr": getattr,
        "hasattr": hasattr,
        "int": int,
        "isinstance": isinstance,
        "len": len,
        "list": list,
        "max": max,
        "min": min,
        "object": object,
        "pow": pow,
        "print": lambda *args, **kwargs: None,
        "range": range,
        "repr": repr,
        "reversed": reversed,
        "round": round,
        "set": set,
        "setattr": setattr,
        "slice": slice,
        "sorted": sorted,
        "str": str,
        "sum": sum,
        "tuple": tuple,
        "type": type,
        "zip": zip,
        "Exception": Exception,
        "ValueError": ValueError,
        "IndexError": IndexError,
        "KeyError": KeyError,
        "TypeError": TypeError,
        "RuntimeError": RuntimeError,
        "StopIteration": StopIteration,
        "None": None,
        "True": True,
        "False": False,
    }


def _is_custom_node_object(obj: Any) -> bool:
    if obj is None or isinstance(obj, (int, float, str, bool, bytes, list, tuple, dict, set)):
        return False
    if callable(obj):
        return False
    return hasattr(obj, "__dict__")


class _RuntimeRecorder:
    """In-memory runtime event collector called by instrumented AST hooks."""

    def __init__(
        self,
        code_table: CodeElementTable,
        max_steps: int = 300,
        timeout_sec: float = 3.0,
    ) -> None:
        self.code_table = code_table
        self.manifest = code_table.instrumentation_manifest()
        self.var_ids = code_table.var_id_map()
        self.watch_vars: Set[str] = set(self.manifest.watch_vars)
        self.max_steps = max_steps
        self.timeout_sec = timeout_sec
        self.start_time = time.monotonic()

        self.events: List[ExecutionEvent] = []
        self.truncated = False
        self.warnings: List[str] = []

        # Call stack tracking: list of (frame_id, func_name)
        self.call_stack: List[Tuple[str, str]] = []
        self._frame_counter = 0

        # Stable identity registry for dynamic node objects (LinkedList, Tree, etc.)
        self._obj_id_map: Dict[int, str] = {}
        self._obj_counter = 0
        self.object_registry: Dict[str, Dict[str, Any]] = {}

        # Branch coverage counters
        self._cond_counts: Dict[str, Dict[str, int]] = {
            c["id"]: {"true": 0, "false": 0} for c in self.manifest.watch_conditions
        }

    def _check_limits(self) -> None:
        if len(self.events) >= self.max_steps:
            self.truncated = True
            self.warnings.append(f"执行记录已达到步数上限 ({self.max_steps})，已安全截断。")
            raise _TraceLimitReached()
        if (time.monotonic() - self.start_time) > self.timeout_sec:
            self.truncated = True
            self.warnings.append(f"沙箱执行超过时间上限 ({self.timeout_sec}s)，已安全中断。")
            raise _TraceLimitReached()

    def _next_event_id(self) -> str:
        return f"S{len(self.events) + 1:02d}"

    def _current_frame(self) -> Tuple[str, int, str]:
        if not self.call_stack:
            return "F0#1", 1, self.code_table.entry_function or "<module>"
        fid, fname = self.call_stack[-1]
        return fid, len(self.call_stack), fname

    def _register_node(self, obj: Any) -> str:
        oid = id(obj)
        if oid not in self._obj_id_map:
            self._obj_counter += 1
            node_id = f"N{self._obj_counter}"
            self._obj_id_map[oid] = node_id
        else:
            node_id = self._obj_id_map[oid]

        val_repr = None
        for attr in VALUE_ATTRS:
            if hasattr(obj, attr):
                val_repr = self._serialize_scalar(getattr(obj, attr))
                break
        self.object_registry[node_id] = {
            "type": type(obj).__name__,
            "value": val_repr,
        }
        return node_id

    def _serialize_scalar(self, val: Any, depth: int = 0) -> Any:
        if val is None or isinstance(val, (int, float, bool, str)):
            return val
        if depth >= 3:
            return repr(val)[:60]
        if isinstance(val, list):
            if len(val) > 30:
                return [self._serialize_scalar(x, depth + 1) for x in val[:30]] + ["..."]
            return [self._serialize_scalar(x, depth + 1) for x in val]
        if isinstance(val, tuple):
            return [self._serialize_scalar(x, depth + 1) for x in val[:20]]
        if isinstance(val, dict):
            return {
                str(k): self._serialize_scalar(v, depth + 1)
                for k, v in list(val.items())[:20]
            }
        if isinstance(val, set):
            return sorted([self._serialize_scalar(x, depth + 1) for x in list(val)[:20]], key=str)
        if _is_custom_node_object(val):
            nid = self._register_node(val)
            info = self.object_registry[nid]
            if info.get("value") is not None:
                return f"{nid}({info['value']})"
            return nid
        return repr(val)[:60]

    def _capture_graph_edges(self, env: Dict[str, Any]) -> Dict[str, Optional[str]]:
        """Walk reachable custom node objects from watched variables and capture pointer edges."""
        edges: Dict[str, Optional[str]] = {}
        visited: Set[int] = set()
        queue: List[Any] = []

        for name in self.watch_vars:
            if name in env and _is_custom_node_object(env[name]):
                queue.append(env[name])
        # Also include any local custom node object even if not explicitly listed in watch_vars
        for name, val in env.items():
            if not name.startswith("__rt_") and _is_custom_node_object(val):
                queue.append(val)

        while queue and len(visited) < 64:
            obj = queue.pop(0)
            oid = id(obj)
            if oid in visited:
                continue
            visited.add(oid)
            nid = self._register_node(obj)
            for attr in POINTER_ATTRS:
                if hasattr(obj, attr):
                    target = getattr(obj, attr)
                    if target is None:
                        edges[f"{nid}.{attr}"] = None
                    elif _is_custom_node_object(target):
                        tid = self._register_node(target)
                        edges[f"{nid}.{attr}"] = tid
                        if id(target) not in visited:
                            queue.append(target)
        return edges

    def snapshot(self, env: Dict[str, Any]) -> Dict[str, Any]:
        """Capture watched variables + reachable node pointer edges for before/after diffing."""
        vars_snap: Dict[str, Any] = {}
        for name in self.watch_vars:
            if name in env:
                vars_snap[name] = self._serialize_scalar(env[name])
        edges_snap = self._capture_graph_edges(env)
        return {"vars": vars_snap, "edges": edges_snap}

    def _public_snapshot(self, snap: Dict[str, Any]) -> Dict[str, Any]:
        out = copy.deepcopy(snap["vars"])
        if snap["edges"]:
            out["__pointers__"] = {
                k: (v if v is not None else "None") for k, v in sorted(snap["edges"].items())
            }
        return out

    def _resolve_involved_vars(self, code_id: str, extra_names: Optional[Iterable[str]] = None) -> List[str]:
        el = self.code_table.get_by_id(code_id)
        names: List[str] = []
        if el is not None:
            for n in el.reads + el.writes:
                if n not in names:
                    names.append(n)
        for n in extra_names or []:
            if n not in names:
                names.append(n)
        return [self.var_ids[n] for n in names if n in self.var_ids]

    def _compute_diffs(self, before: Dict[str, Any], after: Dict[str, Any]) -> List[StateDiff]:
        diffs: List[StateDiff] = []

        # 1. Pointer edge relinks (linked lists, trees)
        b_edges = before.get("edges", {})
        a_edges = after.get("edges", {})
        for edge_key, new_target in a_edges.items():
            if edge_key not in b_edges:
                if new_target is not None:
                    diffs.append(
                        StateDiff(
                            op="relink",
                            target=edge_key,
                            before=None,
                            after=new_target,
                            location=edge_key,
                        )
                    )
            elif b_edges[edge_key] != new_target:
                diffs.append(
                    StateDiff(
                        op="relink",
                        target=edge_key,
                        before=b_edges[edge_key],
                        after=new_target,
                        location=edge_key,
                    )
                )

        # 2. Variable and array diffs
        b_vars = before.get("vars", {})
        a_vars = after.get("vars", {})
        for name, after_val in a_vars.items():
            if name not in b_vars:
                op = "node_create" if isinstance(after_val, str) and after_val.startswith("N") and "(" in after_val else "assign"
                diffs.append(StateDiff(op=op, target=name, before=None, after=after_val))
                continue
            before_val = b_vars[name]
            if before_val == after_val:
                continue

            if isinstance(before_val, list) and isinstance(after_val, list) and len(before_val) == len(after_val):
                changed_indices = [idx for idx, (x, y) in enumerate(zip(before_val, after_val)) if x != y]
                if (
                    len(changed_indices) == 2
                    and before_val[changed_indices[0]] == after_val[changed_indices[1]]
                    and before_val[changed_indices[1]] == after_val[changed_indices[0]]
                ):
                    i0, i1 = changed_indices
                    diffs.append(
                        StateDiff(
                            op="swap",
                            target=f"{name}[{i0}] <-> {name}[{i1}]",
                            before=[before_val[i0], before_val[i1]],
                            after=[after_val[i0], after_val[i1]],
                            location=f"indices=({i0}, {i1})",
                        )
                    )
                else:
                    for idx in changed_indices:
                        diffs.append(
                            StateDiff(
                                op="array_write",
                                target=f"{name}[{idx}]",
                                before=before_val[idx],
                                after=after_val[idx],
                                location=f"index={idx}",
                            )
                        )
            else:
                diffs.append(StateDiff(op="assign", target=name, before=before_val, after=after_val))

        return diffs

    def record_enter(self, code_id: str, line: int, func_name: str, env: Dict[str, Any]) -> str:
        self._check_limits()
        self._frame_counter += 1
        frame_id = f"{code_id}#{self._frame_counter}"
        self.call_stack.append((frame_id, func_name))
        depth = len(self.call_stack)

        snap = self.snapshot(env)
        args_desc = ", ".join(f"{k}={v}" for k, v in snap["vars"].items())
        self.events.append(
            ExecutionEvent(
                event_id=self._next_event_id(),
                code_id=code_id,
                line=line,
                event_type="call",
                frame_id=frame_id,
                depth=depth,
                function_name=func_name,
                involved_vars=self._resolve_involved_vars(code_id, snap["vars"].keys()),
                result_summary=f"进入函数 {func_name}({args_desc}) [深度={depth}]",
                diffs=[StateDiff(op="call", target=func_name, after=snap["vars"])],
                state_snapshot=self._public_snapshot(snap),
            )
        )
        return frame_id

    def record_exit(self, frame_id: str) -> None:
        if self.call_stack and self.call_stack[-1][0] == frame_id:
            self.call_stack.pop()

    def record_return(self, code_id: str, line: int, value: Any, env: Dict[str, Any]) -> Any:
        self._check_limits()
        frame_id, depth, fname = self._current_frame()
        snap = self.snapshot(env)
        ser_val = self._serialize_scalar(value)
        self.events.append(
            ExecutionEvent(
                event_id=self._next_event_id(),
                code_id=code_id,
                line=line,
                event_type="return",
                frame_id=frame_id,
                depth=depth,
                function_name=fname,
                involved_vars=self._resolve_involved_vars(code_id),
                result_summary=f"函数 {fname} 返回 {ser_val} [深度={depth}]",
                diffs=[StateDiff(op="return", target=fname, after=ser_val)],
                state_snapshot=self._public_snapshot(snap),
            )
        )
        return value

    def record_cond(self, code_id: str, line: int, expr: str, value: Any, env: Dict[str, Any]) -> Any:
        self._check_limits()
        outcome = bool(value)
        if code_id in self._cond_counts:
            self._cond_counts[code_id]["true" if outcome else "false"] += 1
        frame_id, depth, fname = self._current_frame()
        snap = self.snapshot(env)
        outcome_zh = "为真" if outcome else "为假"
        self.events.append(
            ExecutionEvent(
                event_id=self._next_event_id(),
                code_id=code_id,
                line=line,
                event_type="condition",
                frame_id=frame_id,
                depth=depth,
                function_name=fname,
                involved_vars=self._resolve_involved_vars(code_id),
                condition_value=outcome,
                result_summary=f"条件 `{expr}` 判断{outcome_zh}",
                diffs=[],
                state_snapshot=self._public_snapshot(snap),
            )
        )
        return value

    def record_for_iter(
        self,
        code_id: str,
        line: int,
        expr: str,
        iterable: Iterable[Any],
        env_getter,
    ):
        for item in iterable:
            self.record_cond(code_id, line, expr, True, env_getter())
            yield item
        self.record_cond(code_id, line, expr, False, env_getter())

    def record_update(
        self,
        code_id: str,
        line: int,
        code_str: str,
        is_init: bool,
        before_snap: Dict[str, Any],
        env: Dict[str, Any],
    ) -> None:
        self._check_limits()
        frame_id, depth, fname = self._current_frame()
        after_snap = self.snapshot(env)
        diffs = self._compute_diffs(before_snap, after_snap)

        if diffs:
            parts = []
            for d in diffs:
                if d.op == "relink":
                    parts.append(f"指针 {d.target}: {d.before} -> {d.after}")
                elif d.op == "swap":
                    parts.append(f"交换 {d.target} ({d.before} -> {d.after})")
                else:
                    parts.append(f"{d.target}: {d.before} -> {d.after}")
            summary = f"执行 `{code_str}`：" + "；".join(parts)
        else:
            summary = f"执行 `{code_str}`（监视状态无变化）"

        self.events.append(
            ExecutionEvent(
                event_id=self._next_event_id(),
                code_id=code_id,
                line=line,
                event_type="init" if is_init else "update",
                frame_id=frame_id,
                depth=depth,
                function_name=fname,
                involved_vars=self._resolve_involved_vars(code_id),
                result_summary=summary,
                diffs=diffs,
                state_snapshot=self._public_snapshot(after_snap),
            )
        )

    def build_branch_coverage(self) -> List[BranchCoverage]:
        report: List[BranchCoverage] = []
        for cond in self.manifest.watch_conditions:
            cid = cond["id"]
            counts = self._cond_counts.get(cid, {"true": 0, "false": 0})
            tc = counts["true"]
            fc = counts["false"]
            covered = tc > 0 and fc > 0
            note = ""
            if tc == 0 and fc == 0:
                note = f"条件 {cid} ({cond['expr']}) 在本次用例中从未执行。"
            elif tc == 0:
                note = f"条件 {cid} ({cond['expr']}) 在本次用例中从未为真。"
            elif fc == 0:
                note = f"条件 {cid} ({cond['expr']}) 在本次用例中从未为假。"
            if note:
                self.warnings.append(note)
            report.append(
                BranchCoverage(
                    code_id=cid,
                    line=cond["line"],
                    expr=cond["expr"],
                    true_count=tc,
                    false_count=fc,
                    fully_covered=covered,
                    note=note,
                )
            )
        return report


class _ASTInstrumentor(ast.NodeTransformer):
    """Instrument ONLY the code elements listed in Table 1's instrumentation manifest."""

    def __init__(self, code_table: CodeElementTable) -> None:
        self.code_table = code_table
        manifest = code_table.instrumentation_manifest()
        self.cond_by_line: Dict[int, Dict[str, Any]] = {c["line"]: c for c in manifest.watch_conditions}
        self.update_by_line: Dict[int, Dict[str, Any]] = {u["line"]: u for u in manifest.watch_updates}
        self.func_by_name: Dict[str, Dict[str, Any]] = {f["name"]: f for f in manifest.watch_functions}
        self.return_by_line: Dict[int, Dict[str, Any]] = {r["line"]: r for r in manifest.watch_returns}

    def _locals_call(self) -> ast.Call:
        return ast.Call(func=ast.Name(id="locals", ctx=ast.Load()), args=[], keywords=[])

    def visit_FunctionDef(self, node: ast.FunctionDef) -> ast.AST:
        node.body = self._transform_stmt_list(node.body)
        fn_meta = self.func_by_name.get(node.name)
        if not fn_meta:
            return node

        enter_assign = ast.Assign(
            targets=[ast.Name(id="__rt_frame_id", ctx=ast.Store())],
            value=ast.Call(
                func=ast.Name(id="__rt_enter", ctx=ast.Load()),
                args=[
                    ast.Constant(value=fn_meta["id"]),
                    ast.Constant(value=node.lineno),
                    ast.Constant(value=node.name),
                    self._locals_call(),
                ],
                keywords=[],
            ),
        )
        exit_call = ast.Expr(
            value=ast.Call(
                func=ast.Name(id="__rt_exit", ctx=ast.Load()),
                args=[ast.Name(id="__rt_frame_id", ctx=ast.Load())],
                keywords=[],
            )
        )
        wrapped_try = ast.Try(
            body=node.body,
            handlers=[],
            orelse=[],
            finalbody=[exit_call],
        )
        node.body = [enter_assign, wrapped_try]
        return node

    def visit_Return(self, node: ast.Return) -> ast.AST:
        ret_meta = self.return_by_line.get(node.lineno)
        if not ret_meta:
            return node
        val_expr = node.value if node.value is not None else ast.Constant(value=None)
        node.value = ast.Call(
            func=ast.Name(id="__rt_return", ctx=ast.Load()),
            args=[
                ast.Constant(value=ret_meta["id"]),
                ast.Constant(value=node.lineno),
                val_expr,
                self._locals_call(),
            ],
            keywords=[],
        )
        return node

    def visit_If(self, node: ast.If) -> ast.AST:
        cond_meta = self.cond_by_line.get(node.lineno)
        node.body = self._transform_stmt_list(node.body)
        node.orelse = self._transform_stmt_list(node.orelse)
        if cond_meta:
            node.test = ast.Call(
                func=ast.Name(id="__rt_cond", ctx=ast.Load()),
                args=[
                    ast.Constant(value=cond_meta["id"]),
                    ast.Constant(value=node.lineno),
                    ast.Constant(value=cond_meta["expr"]),
                    node.test,
                    self._locals_call(),
                ],
                keywords=[],
            )
        return node

    def visit_While(self, node: ast.While) -> ast.AST:
        cond_meta = self.cond_by_line.get(node.lineno)
        node.body = self._transform_stmt_list(node.body)
        node.orelse = self._transform_stmt_list(node.orelse)
        if cond_meta:
            node.test = ast.Call(
                func=ast.Name(id="__rt_cond", ctx=ast.Load()),
                args=[
                    ast.Constant(value=cond_meta["id"]),
                    ast.Constant(value=node.lineno),
                    ast.Constant(value=cond_meta["expr"]),
                    node.test,
                    self._locals_call(),
                ],
                keywords=[],
            )
        return node

    def visit_For(self, node: ast.For) -> ast.AST:
        cond_meta = self.cond_by_line.get(node.lineno)
        node.body = self._transform_stmt_list(node.body)
        node.orelse = self._transform_stmt_list(node.orelse)
        if cond_meta:
            node.iter = ast.Call(
                func=ast.Name(id="__rt_for_iter", ctx=ast.Load()),
                args=[
                    ast.Constant(value=cond_meta["id"]),
                    ast.Constant(value=node.lineno),
                    ast.Constant(value=cond_meta["expr"]),
                    node.iter,
                    ast.Lambda(
                        args=ast.arguments(
                            posonlyargs=[],
                            args=[],
                            kwonlyargs=[],
                            kw_defaults=[],
                            defaults=[],
                        ),
                        body=self._locals_call(),
                    ),
                ],
                keywords=[],
            )
        return node

    def _transform_stmt_list(self, stmts: List[ast.stmt]) -> List[ast.stmt]:
        new_stmts: List[ast.stmt] = []
        for stmt in stmts:
            update_meta = self.update_by_line.get(stmt.lineno)
            if update_meta and isinstance(stmt, (ast.Assign, ast.AugAssign, ast.AnnAssign, ast.Expr)):
                before_snap = ast.Assign(
                    targets=[ast.Name(id="__rt_before", ctx=ast.Store())],
                    value=ast.Call(
                        func=ast.Name(id="__rt_snap", ctx=ast.Load()),
                        args=[self._locals_call()],
                        keywords=[],
                    ),
                )
                after_hook = ast.Expr(
                    value=ast.Call(
                        func=ast.Name(id="__rt_update", ctx=ast.Load()),
                        args=[
                            ast.Constant(value=update_meta["id"]),
                            ast.Constant(value=stmt.lineno),
                            ast.Constant(value=update_meta["code"]),
                            ast.Constant(value=update_meta["kind"] == "init_stmt"),
                            ast.Name(id="__rt_before", ctx=ast.Load()),
                            self._locals_call(),
                        ],
                        keywords=[],
                    )
                )
                new_stmts.extend([before_snap, stmt, after_hook])
            else:
                transformed = self.visit(stmt)
                if isinstance(transformed, list):
                    new_stmts.extend(transformed)
                elif transformed is not None:
                    new_stmts.append(transformed)
        return new_stmts

    def visit_Module(self, node: ast.Module) -> ast.AST:
        node.body = self._transform_stmt_list(node.body)
        return node


def _parse_input_case(
    input_case: Any,
    entry_params: List[str],
    exec_ns: Dict[str, Any],
) -> Tuple[List[Any], Dict[str, Any]]:
    """Parse flexible user test-case inputs into positional/keyword arguments for the entry function.

    Supports:
      - Python dict (already parsed)
      - JSON object string, e.g. '{"a": [3, 7, 5]}'
      - Python literal / list, e.g. '[3, 7, 5]'
      - Keyword expression, e.g. 'a=[3, 7, 5], target=7'
      - Setup expression referencing user-defined classes/builders in exec_ns
    """
    if input_case is None or input_case == "":
        return [], {}

    if isinstance(input_case, dict):
        return [], copy.deepcopy(input_case)

    if not isinstance(input_case, str):
        if entry_params:
            return [], {entry_params[0]: copy.deepcopy(input_case)}
        return [copy.deepcopy(input_case)], {}

    text = input_case.strip()
    if not text:
        return [], {}

    # 1. Try JSON first
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return [], parsed
        if entry_params:
            return [], {entry_params[0]: parsed}
        return [parsed], {}
    except json.JSONDecodeError:
        pass

    # 2. Try evaluating as a call argument list: f(<text>)
    try:
        call_ast = ast.parse(f"__capture({text})", mode="eval")
        _validate_ast_safety(call_ast)
        captured_args: List[Any] = []
        captured_kwargs: Dict[str, Any] = {}

        def __capture(*args, **kwargs):
            captured_args.extend(args)
            captured_kwargs.update(kwargs)

        eval_ns = dict(exec_ns)
        eval_ns["__capture"] = __capture
        eval(compile(call_ast, "<input_case>", "eval"), eval_ns, eval_ns)
        if captured_args or captured_kwargs:
            return captured_args, captured_kwargs
    except Exception:
        pass

    # 3. Try executing as multi-statement setup snippet (e.g. "head = build_list([1,2,3]); x = 99")
    setup_ast = ast.parse(text, mode="exec")
    _validate_ast_safety(setup_ast)
    local_setup: Dict[str, Any] = {}
    exec(compile(setup_ast, "<input_case_setup>", "exec"), exec_ns, local_setup)
    kwargs = {p: local_setup[p] for p in entry_params if p in local_setup}
    if kwargs:
        return [], kwargs
    return [], local_setup


def trace_algorithm_execution(
    source_code: str,
    code_table: CodeElementTable,
    input_case: Any,
    *,
    max_steps: int = 300,
    timeout_sec: float = 3.0,
) -> ExecutionTraceTable:
    """Instrument `source_code` using Table 1's manifest, run `input_case` in a sandbox, and emit Table 2."""
    raw_tree = ast.parse(source_code)
    _validate_ast_safety(raw_tree)

    instrumentor = _ASTInstrumentor(code_table)
    inst_tree = instrumentor.visit(copy.deepcopy(raw_tree))
    ast.fix_missing_locations(inst_tree)

    recorder = _RuntimeRecorder(code_table=code_table, max_steps=max_steps, timeout_sec=timeout_sec)

    safe_builtins = _make_safe_builtins()
    safe_builtins["locals"] = locals  # needed inside instrumented functions (Python resolves local call)

    exec_ns: Dict[str, Any] = {
        "__builtins__": safe_builtins,
        "__name__": "__algopace_sandbox__",
        "__rt_enter": recorder.record_enter,
        "__rt_exit": recorder.record_exit,
        "__rt_return": recorder.record_return,
        "__rt_cond": recorder.record_cond,
        "__rt_for_iter": recorder.record_for_iter,
        "__rt_snap": recorder.snapshot,
        "__rt_update": recorder.record_update,
    }

    input_case_str = input_case if isinstance(input_case, str) else json.dumps(input_case, ensure_ascii=False)
    final_return: Any = None

    try:
        # Execute definitions (and script body if script-style)
        if not code_table.entry_function:
            # Inject input variables before running script-style code
            _, init_kwargs = _parse_input_case(input_case, [el.name for el in code_table.elements if el.kind == "input_var" and el.name], exec_ns)
            exec_ns.update(init_kwargs)
            exec(compile(inst_tree, "<algorithm_script>", "exec"), exec_ns, exec_ns)
        else:
            exec(compile(inst_tree, "<algorithm_module>", "exec"), exec_ns, exec_ns)
            entry_fn = exec_ns.get(code_table.entry_function)
            if not callable(entry_fn):
                raise ValueError(f"Entry function '{code_table.entry_function}' not found after execution")

            # Discover parameter names from AST
            entry_params: List[str] = []
            for node in raw_tree.body:
                if isinstance(node, ast.FunctionDef) and node.name == code_table.entry_function:
                    entry_params = [arg.arg for arg in node.args.args if arg.arg != "self"]
                    break

            args, kwargs = _parse_input_case(input_case, entry_params, exec_ns)
            ret = entry_fn(*args, **kwargs)
            final_return = recorder._serialize_scalar(ret)
    except _TraceLimitReached:
        pass

    branch_cov = recorder.build_branch_coverage()

    return ExecutionTraceTable(
        input_case=input_case_str,
        events=recorder.events,
        final_return=final_return,
        object_registry=recorder.object_registry,
        branch_coverage=branch_cov,
        truncated=recorder.truncated,
        warnings=recorder.warnings,
    )
