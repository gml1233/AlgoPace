"""Unit tests for AST static analyzer and targeted sandbox execution tracer (Table 1 & Table 2)."""

from __future__ import annotations

import pytest

from tools.ast_analyzer import analyze_python_code, build_default_code_element_table
from tools.execution_tracer import SandboxSecurityError, trace_algorithm_execution


FIND_MAX_CODE = """
def find_max(a):
    n = len(a)
    best = a[0]
    i = 1
    while i < n:
        if a[i] > best:
            best = a[i]
        i += 1
    return best
""".strip()


LINKED_LIST_INSERT_CODE = """
class ListNode:
    def __init__(self, val, nxt=None):
        self.val = val
        self.next = nxt

def build_list(values):
    head = None
    for v in reversed(values):
        head = ListNode(v, head)
    return head

def insert_after(head, target_val, new_val):
    p = head
    while p is not None:
        if p.val == target_val:
            s = ListNode(new_val)
            s.next = p.next
            p.next = s
            return head
        p = p.next
    return head
""".strip()


RECURSIVE_TREE_CODE = """
class TreeNode:
    def __init__(self, val, left=None, right=None):
        self.val = val
        self.left = left
        self.right = right

def preorder(node, out):
    if node is None:
        return out
    out.append(node.val)
    preorder(node.left, out)
    preorder(node.right, out)
    return out
""".strip()


BUBBLE_SWAP_CODE = """
def bubble_pass(a):
    i = 0
    while i < len(a) - 1:
        if a[i] > a[i + 1]:
            a[i], a[i + 1] = a[i + 1], a[i]
        i += 1
    return a
""".strip()


def test_find_max_ast_manifest_and_targeted_trace():
    ast_report = analyze_python_code(FIND_MAX_CODE, algorithm_name="查找数组最大值")
    assert ast_report.entry_function == "find_max"

    table1 = build_default_code_element_table(ast_report)
    manifest = table1.instrumentation_manifest()

    # Auxiliary variable `n = len(a)` should be excluded from watched vars by default
    assert "n" not in manifest.watch_vars
    assert {"a", "best", "i"}.issubset(set(manifest.watch_vars))

    trace = trace_algorithm_execution(FIND_MAX_CODE, table1, "[3, 7, 5]")
    assert trace.final_return == 7
    assert not trace.truncated

    # Verify C2 (if a[i] > best) evaluated both True (7 > 3) and False (5 > 7)
    cond_cov = {c.expr: c for c in trace.branch_coverage}
    assert "a[i] > best" in cond_cov
    assert cond_cov["a[i] > best"].true_count == 1
    assert cond_cov["a[i] > best"].false_count == 1
    assert cond_cov["a[i] > best"].fully_covered is True

    # Verify best updated 3 -> 7
    best_diffs = [
        d for ev in trace.events for d in ev.diffs if d.target == "best" and d.before == 3 and d.after == 7
    ]
    assert len(best_diffs) == 1


def test_branch_coverage_warning_on_sorted_input():
    ast_report = analyze_python_code(FIND_MAX_CODE, algorithm_name="查找数组最大值")
    table1 = build_default_code_element_table(ast_report)
    trace = trace_algorithm_execution(FIND_MAX_CODE, table1, "[1, 2, 3]")
    assert trace.final_return == 3
    # a[i] > best is never False on strictly increasing input
    assert any("从未为假" in w for w in trace.warnings)


def test_linked_list_pointer_relink_diffs():
    ast_report = analyze_python_code(LINKED_LIST_INSERT_CODE, algorithm_name="单链表插入")
    assert ast_report.entry_function == "insert_after"
    table1 = build_default_code_element_table(ast_report)

    trace = trace_algorithm_execution(
        LINKED_LIST_INSERT_CODE,
        table1,
        "head = build_list([1, 2, 3]); target_val = 2; new_val = 99",
    )

    relink_events = [
        (ev.line, d.target, d.before, d.after)
        for ev in trace.events
        for d in ev.diffs
        if d.op == "relink"
    ]
    # Must record BOTH pointer relinks in strict order:
    # 1) s.next = p.next (N_new.next: None -> N3)
    # 2) p.next = s      (N2.next: N3 -> N_new)
    assert len(relink_events) >= 2
    first_line, first_tgt, first_before, first_after = relink_events[0]
    second_line, second_tgt, second_before, second_after = relink_events[1]

    assert first_line < second_line
    assert first_tgt.endswith(".next")
    assert first_before is None
    assert first_after is not None
    assert second_tgt.endswith(".next")
    assert second_before == first_after
    assert second_after == first_tgt.split(".")[0]


def test_recursive_tree_call_stack_depth():
    ast_report = analyze_python_code(RECURSIVE_TREE_CODE, algorithm_name="二叉树前序遍历")
    assert ast_report.entry_function == "preorder"
    assert any(fn.name == "preorder" and fn.is_recursive for fn in ast_report.functions)

    table1 = build_default_code_element_table(ast_report)
    trace = trace_algorithm_execution(
        RECURSIVE_TREE_CODE,
        table1,
        "node = TreeNode(1, TreeNode(2), TreeNode(3)); out = []",
    )
    assert trace.final_return == [1, 2, 3]
    call_events = [ev for ev in trace.events if ev.event_type == "call"]
    max_depth = max(ev.depth for ev in call_events)
    assert max_depth >= 3  # root (1) -> child (2) -> None child (3)
    assert len({ev.frame_id for ev in call_events}) >= 5


def test_bubble_swap_diff_detection():
    ast_report = analyze_python_code(BUBBLE_SWAP_CODE, algorithm_name="冒泡单趟")
    table1 = build_default_code_element_table(ast_report)
    trace = trace_algorithm_execution(BUBBLE_SWAP_CODE, table1, "[5, 2, 8]")
    assert trace.final_return == [2, 5, 8]
    swap_diffs = [d for ev in trace.events for d in ev.diffs if d.op == "swap"]
    assert len(swap_diffs) == 1
    assert swap_diffs[0].before == [5, 2]
    assert swap_diffs[0].after == [2, 5]


def test_sandbox_blocks_dangerous_code_and_infinite_loops():
    unsafe_code = "import os\ndef bad(x):\n    return os.getcwd()\n"
    ast_report = analyze_python_code(unsafe_code, algorithm_name="unsafe")
    table1 = build_default_code_element_table(ast_report)
    with pytest.raises(SandboxSecurityError):
        trace_algorithm_execution(unsafe_code, table1, "1")

    inf_code = "def spin(x):\n    while True:\n        x += 1\n    return x\n"
    ast_inf = analyze_python_code(inf_code, algorithm_name="infinite")
    t_inf = build_default_code_element_table(ast_inf)
    trace = trace_algorithm_execution(inf_code, t_inf, "0", max_steps=15)
    assert trace.truncated is True
    assert len(trace.events) == 15
