"""Static Python AST analyzer for extracting candidate code elements (Table 1 baseline)."""

from __future__ import annotations

import ast
from typing import Any, Dict, List, Optional, Set, Tuple
from pydantic import BaseModel, Field

from agents.algorithm_models import CodeElement, CodeElementTable


class ASTFunctionInfo(BaseModel):
    name: str
    line: int
    end_line: int
    params: List[str] = Field(default_factory=list)
    is_recursive: bool = False


class ASTAnalysisReport(BaseModel):
    """Structured static analysis output produced before Agent 1."""

    algorithm_name: str
    language: str = "python"
    source_code: str
    line_numbered_code: str
    entry_function: str = ""
    functions: List[ASTFunctionInfo] = Field(default_factory=list)
    classes: List[str] = Field(default_factory=list)
    candidate_elements: List[CodeElement] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)


def format_line_numbered_code(source_code: str) -> str:
    lines = source_code.splitlines()
    width = max(2, len(str(len(lines))))
    return "\n".join(f"{idx:>{width}} | {line}" for idx, line in enumerate(lines, start=1))


def _unparse_safe(node: ast.AST, source_lines: List[str]) -> str:
    try:
        return ast.unparse(node).strip()
    except Exception:
        lineno = getattr(node, "lineno", 1)
        if 1 <= lineno <= len(source_lines):
            return source_lines[lineno - 1].strip()
        return ""


def _collect_reads(node: Optional[ast.AST]) -> List[str]:
    if node is None:
        return []
    seen: List[str] = []
    for sub in ast.walk(node):
        if isinstance(sub, ast.Name) and isinstance(sub.ctx, ast.Load):
            if sub.id not in seen:
                seen.append(sub.id)
    return seen


def _collect_writes_and_reads_for_target(target: ast.AST) -> Tuple[List[str], List[str]]:
    writes: List[str] = []
    reads: List[str] = []
    if isinstance(target, ast.Name):
        writes.append(target.id)
    elif isinstance(target, (ast.Tuple, ast.List)):
        for elt in target.elts:
            w, r = _collect_writes_and_reads_for_target(elt)
            for item in w:
                if item not in writes:
                    writes.append(item)
            for item in r:
                if item not in reads:
                    reads.append(item)
    elif isinstance(target, ast.Subscript):
        # e.g. a[i] = ... -> mutates 'a', reads 'i'
        if isinstance(target.value, ast.Name):
            writes.append(target.value.id)
        else:
            for item in _collect_reads(target.value):
                if item not in writes:
                    writes.append(item)
        for item in _collect_reads(target.slice):
            if item not in reads:
                reads.append(item)
    elif isinstance(target, ast.Attribute):
        # e.g. s.next = p.next -> mutates object referenced by 's'
        if isinstance(target.value, ast.Name):
            writes.append(target.value.id)
        else:
            for item in _collect_reads(target.value):
                if item not in writes:
                    writes.append(item)
    return writes, reads


def _is_likely_aux_length_assign(node: ast.AST, writes: List[str]) -> bool:
    if not isinstance(node, ast.Assign) or len(writes) != 1:
        return False
    name = writes[0]
    if name in ("n", "length", "size", "m") and isinstance(node.value, ast.Call):
        if isinstance(node.value.func, ast.Name) and node.value.func.id == "len":
            return True
    return False


def _detect_recursive_calls(func_node: ast.FunctionDef) -> bool:
    for sub in ast.walk(func_node):
        if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Name):
            if sub.func.id == func_node.name:
                return True
    return False


def analyze_python_code(source_code: str, algorithm_name: str = "") -> ASTAnalysisReport:
    """Parse Python source code into a deterministic static AST report with stable candidate IDs."""
    source_code = source_code.strip("\n")
    source_lines = source_code.splitlines()
    tree = ast.parse(source_code)

    classes: List[str] = []
    functions: List[ASTFunctionInfo] = []
    top_level_funcs: List[ast.FunctionDef] = []

    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            classes.append(node.name)
        elif isinstance(node, ast.FunctionDef):
            top_level_funcs.append(node)
            params = [arg.arg for arg in node.args.args if arg.arg != "self"]
            functions.append(
                ASTFunctionInfo(
                    name=node.name,
                    line=node.lineno,
                    end_line=getattr(node, "end_lineno", node.lineno),
                    params=params,
                    is_recursive=_detect_recursive_calls(node),
                )
            )

    # Pick entry function: last non-helper top-level function, or first if only one.
    entry_function = ""
    if top_level_funcs:
        preferred = [
            f for f in top_level_funcs if not f.name.startswith("_") and not f.name.startswith("build_")
        ]
        target_funcs = preferred or top_level_funcs
        # Prefer the first non-helper function unless another calls it as a helper.
        called_names: Set[str] = set()
        for f in target_funcs:
            for sub in ast.walk(f):
                if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Name) and sub.func.id != f.name:
                    called_names.add(sub.func.id)
        roots = [f for f in target_funcs if f.name not in called_names]
        entry_function = (roots[0] if roots else target_funcs[0]).name

    elements: List[CodeElement] = []
    v_idx = 0
    c_idx = 0
    u_idx = 0
    f_idx = 0

    registered_vars: Dict[str, CodeElement] = {}
    builtin_names = set(dir(__builtins__)) if isinstance(__builtins__, dict) else set(dir(__builtins__))
    ignored_names = builtin_names | set(classes) | {fn.name for fn in functions}

    def register_var(name: str, kind: str, line: int, watch: bool = True) -> None:
        nonlocal v_idx
        if not name or name.startswith("_") or name in ignored_names:
            return
        if name in registered_vars:
            # Promote aux_var if later used as key_var, never downgrade input_var
            existing = registered_vars[name]
            if existing.kind == "aux_var" and kind == "key_var":
                existing.kind = "key_var"
                existing.watch = True
            return
        v_idx += 1
        el = CodeElement(
            id=f"V{v_idx}",
            kind=kind,  # type: ignore[arg-type]
            code=name,
            line=line,
            end_line=line,
            name=name,
            role="",
            watch=watch,
        )
        registered_vars[name] = el
        elements.append(el)

    def add_condition(kind: str, expr_node: ast.AST, line: int, end_line: int, extra_reads: Optional[List[str]] = None) -> None:
        nonlocal c_idx
        c_idx += 1
        reads = _collect_reads(expr_node)
        for r in extra_reads or []:
            if r not in reads:
                reads.append(r)
        reads = [r for r in reads if r not in ignored_names]
        elements.append(
            CodeElement(
                id=f"C{c_idx}",
                kind=kind,  # type: ignore[arg-type]
                code=_unparse_safe(expr_node, source_lines),
                line=line,
                end_line=end_line,
                watch=True,
                reads=reads,
            )
        )

    def add_update(stmt: ast.AST, is_init: bool, writes: List[str], reads: List[str], watch: bool = True) -> None:
        nonlocal u_idx
        u_idx += 1
        clean_reads = [r for r in reads if r not in ignored_names]
        clean_writes = [w for w in writes if w not in ignored_names]
        elements.append(
            CodeElement(
                id=f"U{u_idx}",
                kind="init_stmt" if is_init else "update_stmt",
                code=_unparse_safe(stmt, source_lines),
                line=stmt.lineno,
                end_line=getattr(stmt, "end_lineno", stmt.lineno),
                watch=watch,
                reads=clean_reads,
                writes=clean_writes,
            )
        )

    def add_func_element(kind: str, code: str, line: int, end_line: int, name: Optional[str] = None, reads: Optional[List[str]] = None) -> None:
        nonlocal f_idx
        f_idx += 1
        clean_reads = [r for r in (reads or []) if r not in ignored_names]
        elements.append(
            CodeElement(
                id=f"F{f_idx}",
                kind=kind,  # type: ignore[arg-type]
                code=code,
                line=line,
                end_line=end_line,
                name=name,
                watch=True,
                reads=clean_reads,
            )
        )

    seen_var_writes: Set[str] = set()

    def walk_block(stmts: List[ast.stmt], inside_control_flow: bool) -> None:
        for stmt in stmts:
            if isinstance(stmt, ast.Assign):
                writes: List[str] = []
                reads = _collect_reads(stmt.value)
                for tgt in stmt.targets:
                    w, r = _collect_writes_and_reads_for_target(tgt)
                    for item in w:
                        if item not in writes:
                            writes.append(item)
                    for item in r:
                        if item not in reads:
                            reads.append(item)

                is_aux = _is_likely_aux_length_assign(stmt, writes)
                for w in writes:
                    register_var(w, "aux_var" if is_aux else "key_var", stmt.lineno, watch=not is_aux)

                is_sub_or_attr = any(isinstance(t, (ast.Subscript, ast.Attribute)) for t in stmt.targets)
                is_first_assign = (
                    not inside_control_flow
                    and not is_sub_or_attr
                    and all(w not in seen_var_writes for w in writes)
                )
                seen_var_writes.update(writes)
                add_update(stmt, is_init=is_first_assign, writes=writes, reads=reads, watch=not is_aux)

            elif isinstance(stmt, ast.AugAssign):
                w, r = _collect_writes_and_reads_for_target(stmt.target)
                reads = r + _collect_reads(stmt.value)
                for item in w:
                    if item not in reads:
                        reads.append(item)
                    register_var(item, "key_var", stmt.lineno, watch=True)
                seen_var_writes.update(w)
                add_update(stmt, is_init=False, writes=w, reads=reads, watch=True)

            elif isinstance(stmt, ast.AnnAssign) and stmt.value is not None:
                w, r = _collect_writes_and_reads_for_target(stmt.target)
                reads = r + _collect_reads(stmt.value)
                for item in w:
                    register_var(item, "key_var", stmt.lineno, watch=True)
                is_first = not inside_control_flow and all(x not in seen_var_writes for x in w)
                seen_var_writes.update(w)
                add_update(stmt, is_init=is_first, writes=w, reads=reads, watch=True)

            elif isinstance(stmt, ast.While):
                add_condition(
                    "loop_condition",
                    stmt.test,
                    stmt.lineno,
                    getattr(stmt.test, "end_lineno", stmt.lineno),
                )
                walk_block(stmt.body, inside_control_flow=True)
                if stmt.orelse:
                    walk_block(stmt.orelse, inside_control_flow=True)

            elif isinstance(stmt, ast.For):
                loop_vars, _ = _collect_writes_and_reads_for_target(stmt.target)
                for lv in loop_vars:
                    register_var(lv, "key_var", stmt.lineno, watch=True)
                    seen_var_writes.add(lv)
                for_header = f"for {_unparse_safe(stmt.target, source_lines)} in {_unparse_safe(stmt.iter, source_lines)}"
                nonlocal c_idx
                c_idx += 1
                reads = [r for r in _collect_reads(stmt.iter) if r not in ignored_names]
                elements.append(
                    CodeElement(
                        id=f"C{c_idx}",
                        kind="loop_condition",
                        code=for_header,
                        line=stmt.lineno,
                        end_line=getattr(stmt.iter, "end_lineno", stmt.lineno),
                        watch=True,
                        reads=reads,
                        writes=loop_vars,
                    )
                )
                walk_block(stmt.body, inside_control_flow=True)
                if stmt.orelse:
                    walk_block(stmt.orelse, inside_control_flow=True)

            elif isinstance(stmt, ast.If):
                add_condition(
                    "branch_condition",
                    stmt.test,
                    stmt.lineno,
                    getattr(stmt.test, "end_lineno", stmt.lineno),
                )
                walk_block(stmt.body, inside_control_flow=True)
                if stmt.orelse:
                    walk_block(stmt.orelse, inside_control_flow=True)

            elif isinstance(stmt, ast.Return):
                add_func_element(
                    kind="return_stmt",
                    code=_unparse_safe(stmt, source_lines),
                    line=stmt.lineno,
                    end_line=getattr(stmt, "end_lineno", stmt.lineno),
                    reads=_collect_reads(stmt.value),
                )

            elif isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call):
                call = stmt.value
                func_name = _unparse_safe(call.func, source_lines)
                if isinstance(call.func, ast.Name) and call.func.id in {f.name for f in functions}:
                    add_func_element(
                        kind="func_call",
                        code=_unparse_safe(call, source_lines),
                        line=stmt.lineno,
                        end_line=getattr(stmt, "end_lineno", stmt.lineno),
                        name=func_name,
                        reads=_collect_reads(call),
                    )
                elif isinstance(call.func, ast.Attribute) and call.func.attr in ("append", "pop", "insert", "remove", "sort", "reverse"):
                    writes = [call.func.value.id] if isinstance(call.func.value, ast.Name) else []
                    reads = _collect_reads(call)
                    for w in writes:
                        register_var(w, "key_var", stmt.lineno, watch=True)
                    add_update(stmt, is_init=False, writes=writes, reads=reads, watch=True)

    if top_level_funcs:
        for fn in top_level_funcs:
            if fn.name.startswith("build_"):
                continue
            param_names = [arg.arg for arg in fn.args.args if arg.arg != "self"]
            add_func_element(
                kind="func_def",
                code=f"def {fn.name}({', '.join(param_names)})",
                line=fn.lineno,
                end_line=fn.lineno,
                name=fn.name,
                reads=param_names,
            )
            for p in param_names:
                register_var(p, "input_var", fn.lineno, watch=True)
                seen_var_writes.add(p)
            walk_block(fn.body, inside_control_flow=False)
    else:
        # Script-style snippet without def wrapper
        walk_block(tree.body, inside_control_flow=False)

    return ASTAnalysisReport(
        algorithm_name=algorithm_name or entry_function or "algorithm",
        language="python",
        source_code=source_code,
        line_numbered_code=format_line_numbered_code(source_code),
        entry_function=entry_function,
        functions=functions,
        classes=classes,
        candidate_elements=elements,
    )


def build_default_code_element_table(ast_report: ASTAnalysisReport) -> CodeElementTable:
    """Build a deterministic Table 1 baseline from ASTAnalysisReport (usable offline or as Agent 1 base)."""
    enriched: List[CodeElement] = []
    for el in ast_report.candidate_elements:
        role = el.role
        if not role:
            if el.kind == "input_var":
                role = f"输入参数 {el.name or el.code}"
            elif el.kind == "key_var":
                role = f"关键状态变量 {el.name or el.code}"
            elif el.kind == "aux_var":
                role = f"辅助变量 {el.name or el.code}"
            elif el.kind == "loop_condition":
                role = f"循环控制条件：{el.code}"
            elif el.kind == "branch_condition":
                role = f"分支判断条件：{el.code}"
            elif el.kind == "init_stmt":
                role = f"初始化语句：{el.code}"
            elif el.kind == "update_stmt":
                role = f"状态更新语句：{el.code}"
            elif el.kind == "func_def":
                role = f"算法函数入口：{el.name or el.code}"
            elif el.kind == "func_call":
                role = f"递归/子过程调用：{el.code}"
            elif el.kind == "return_stmt":
                role = f"返回计算结果：{el.code}"
        enriched.append(el.model_copy(update={"role": role}))

    return CodeElementTable(
        algorithm_name=ast_report.algorithm_name,
        language=ast_report.language,
        source_code=ast_report.source_code,
        entry_function=ast_report.entry_function,
        core_idea=f"{ast_report.algorithm_name} 的核心执行流程与状态维护",
        invariants=[],
        elements=enriched,
    )
