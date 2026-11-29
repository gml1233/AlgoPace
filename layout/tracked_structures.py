"""Route-3 Tracked Data Structure Wrappers & Sandbox Execution Tracer.

Instead of asking an LLM to manually log every state change and risk
state/log drift ("forgetting to record a swap"), LLM-written algorithm code
operates on thin tracked wrappers (`TrackedArray`, `TrackedStack`,
`TrackedLinkedList`, `TrackedTree`, `TrackedGraph`). Every operation mutates
real Python state AND automatically records:
  - exact semantic action events (`compare`, `swap`, `push`, `insert`, ...),
  - before/after snapshots,
  - running peak scale statistics (max length, max depth, max level width),
  - detected dynamic motion types (for Agent 2 corridor reservation).
"""

from __future__ import annotations

from collections import deque
from typing import Any, Dict, List, Optional, Tuple

from layout.models import AlgorithmTrace, TraceEvent


class TraceRecorder:
    """Central recorder attached to all Tracked* wrappers during sandbox execution."""

    def __init__(self, algorithm_name: str = "algorithm", input_summary: str = "") -> None:
        self.algorithm_name = algorithm_name
        self.input_summary = input_summary
        self.events: List[TraceEvent] = []
        self.peak_stats: Dict[str, Dict[str, Any]] = {}
        self.detected_motions: set[str] = set()
        self.structures: Dict[str, Any] = {}

    def register(self, structure_id: str, wrapper: Any, kind: str) -> None:
        self.structures[structure_id] = wrapper
        self.peak_stats.setdefault(
            structure_id,
            {
                "kind": kind,
                "max_len": 0,
                "max_depth": 0,
                "max_level_width": 0,
                "max_label_chars": 1,
                "pointers": [],
                "has_swap_arc": False,
                "tree_edges": [],
                "tree_root": None,
                "graph_nodes": [],
                "graph_edges": [],
                "rows": 1,
                "cols": 1,
                "sample_texts": [],
            },
        )

    def update_peak(self, structure_id: str, **kwargs: Any) -> None:
        stats = self.peak_stats[structure_id]
        for key, value in kwargs.items():
            if key in {"max_len", "max_depth", "max_level_width", "max_label_chars", "rows", "cols"}:
                stats[key] = max(int(stats.get(key, 0)), int(value))
            elif key == "pointer":
                if value and value not in stats["pointers"]:
                    stats["pointers"].append(str(value))
            elif key == "has_swap_arc":
                stats["has_swap_arc"] = bool(stats.get("has_swap_arc", False) or value)
            elif key == "sample_text":
                text = str(value)
                if text and text not in stats["sample_texts"] and len(stats["sample_texts"]) < 24:
                    stats["sample_texts"].append(text)
                stats["max_label_chars"] = max(int(stats.get("max_label_chars", 1)), len(text))
            else:
                stats[key] = value

    def emit_event(
        self,
        action: str,
        structure_id: str = "global",
        args: Optional[Dict[str, Any]] = None,
        snapshot: Optional[Dict[str, Any]] = None,
        note: str = "",
        code_line: Optional[int] = None,
        motion_tag: Optional[str] = None,
    ) -> TraceEvent:
        if motion_tag:
            self.detected_motions.add(motion_tag)
        event = TraceEvent(
            step_index=len(self.events),
            action=action,
            structure_id=structure_id,
            args=dict(args or {}),
            snapshot=dict(snapshot or {}),
            note=note,
            code_line=code_line,
        )
        self.events.append(event)
        return event

    def to_trace(
        self,
        code_lines: Optional[List[str]] = None,
        verified: bool = True,
        verification_note: str = "",
    ) -> AlgorithmTrace:
        final_state: Dict[str, Any] = {}
        for sid, wrapper in self.structures.items():
            if hasattr(wrapper, "snapshot"):
                final_state[sid] = wrapper.snapshot()
        return AlgorithmTrace(
            algorithm_name=self.algorithm_name,
            input_summary=self.input_summary,
            code_lines=list(code_lines or []),
            events=list(self.events),
            peak_stats=dict(self.peak_stats),
            detected_motions=sorted(self.detected_motions),
            final_state=final_state,
            verified=verified,
            verification_note=verification_note,
        )


class TrackedArray:
    """Auto-recording array / sequential list wrapper."""

    def __init__(
        self,
        values: List[Any],
        recorder: TraceRecorder,
        structure_id: str = "main_array",
        code_line: Optional[int] = None,
    ) -> None:
        self._data: List[Any] = list(values)
        self._rec = recorder
        self.structure_id = structure_id
        self._pointers: Dict[str, int] = {}
        self._rec.register(structure_id, self, kind="array")
        self._sync_peaks()
        self._rec.emit_event(
            action="init",
            structure_id=structure_id,
            args={"values": list(self._data)},
            snapshot=self.snapshot(),
            note=f"Initialize array {structure_id}",
            code_line=code_line,
        )

    def _sync_peaks(self) -> None:
        self._rec.update_peak(self.structure_id, max_len=len(self._data))
        for item in self._data:
            self._rec.update_peak(self.structure_id, sample_text=str(item))

    def snapshot(self) -> Dict[str, Any]:
        return {"values": list(self._data), "pointers": dict(self._pointers)}

    def __len__(self) -> int:
        return len(self._data)

    def __getitem__(self, idx: int) -> Any:
        return self._data[idx]

    def compare(self, i: int, j: int, note: str = "", code_line: Optional[int] = None) -> int:
        a, b = self._data[i], self._data[j]
        res = -1 if a < b else (1 if a > b else 0)
        self._rec.emit_event(
            action="compare",
            structure_id=self.structure_id,
            args={"i": i, "j": j, "a": a, "b": b, "result": res},
            snapshot=self.snapshot(),
            note=note or f"Compare [{i}]={a} and [{j}]={b}",
            code_line=code_line,
        )
        return res

    def swap(self, i: int, j: int, note: str = "", code_line: Optional[int] = None) -> None:
        before = list(self._data)
        self._data[i], self._data[j] = self._data[j], self._data[i]
        self._rec.update_peak(self.structure_id, has_swap_arc=True)
        self._rec.emit_event(
            action="swap",
            structure_id=self.structure_id,
            args={"i": i, "j": j, "before": before, "after": list(self._data)},
            snapshot=self.snapshot(),
            note=note or f"Swap [{i}] and [{j}]",
            code_line=code_line,
            motion_tag="swap_arc",
        )

    def set(self, idx: int, val: Any, note: str = "", code_line: Optional[int] = None) -> None:
        old = self._data[idx]
        self._data[idx] = val
        self._sync_peaks()
        self._rec.emit_event(
            action="set",
            structure_id=self.structure_id,
            args={"index": idx, "old": old, "new": val},
            snapshot=self.snapshot(),
            note=note or f"Set [{idx}] = {val}",
            code_line=code_line,
        )

    def append(self, val: Any, note: str = "", code_line: Optional[int] = None) -> None:
        self._data.append(val)
        self._sync_peaks()
        self._rec.emit_event(
            action="append",
            structure_id=self.structure_id,
            args={"value": val, "index": len(self._data) - 1},
            snapshot=self.snapshot(),
            note=note or f"Append {val}",
            code_line=code_line,
            motion_tag="cross_zone_flight",
        )

    def pop(self, idx: int = -1, note: str = "", code_line: Optional[int] = None) -> Any:
        val = self._data.pop(idx)
        self._rec.emit_event(
            action="pop",
            structure_id=self.structure_id,
            args={"value": val, "index": idx},
            snapshot=self.snapshot(),
            note=note or f"Pop {val}",
            code_line=code_line,
        )
        return val

    def move_pointer(self, name: str, idx: int, note: str = "", code_line: Optional[int] = None) -> None:
        prev = self._pointers.get(name)
        self._pointers[name] = idx
        self._rec.update_peak(self.structure_id, pointer=name)
        self._rec.emit_event(
            action="move_pointer",
            structure_id=self.structure_id,
            args={"pointer": name, "from": prev, "to": idx},
            snapshot=self.snapshot(),
            note=note or f"Move pointer {name} -> {idx}",
            code_line=code_line,
            motion_tag="pointer_track",
        )


class TrackedStack:
    """Auto-recording stack (e.g. sequential stack or recursion call stack)."""

    def __init__(
        self,
        recorder: TraceRecorder,
        structure_id: str = "aux_stack",
        initial: Optional[List[Any]] = None,
    ) -> None:
        self._items: List[Any] = list(initial or [])
        self._rec = recorder
        self.structure_id = structure_id
        self._rec.register(structure_id, self, kind="stack")
        self._sync_peaks()
        self._rec.emit_event(
            action="init",
            structure_id=structure_id,
            args={"items": list(self._items)},
            snapshot=self.snapshot(),
            note=f"Initialize stack {structure_id}",
        )

    def _sync_peaks(self) -> None:
        self._rec.update_peak(self.structure_id, max_len=len(self._items), max_depth=len(self._items))
        for item in self._items:
            self._rec.update_peak(self.structure_id, sample_text=str(item))

    def snapshot(self) -> Dict[str, Any]:
        return {"items": list(self._items)}

    def __len__(self) -> int:
        return len(self._items)

    def push(self, val: Any, note: str = "", code_line: Optional[int] = None) -> None:
        self._items.append(val)
        self._sync_peaks()
        self._rec.emit_event(
            action="push",
            structure_id=self.structure_id,
            args={"value": val, "depth": len(self._items)},
            snapshot=self.snapshot(),
            note=note or f"Push {val}",
            code_line=code_line,
            motion_tag="cross_zone_flight",
        )

    def pop(self, note: str = "", code_line: Optional[int] = None) -> Any:
        val = self._items.pop()
        self._rec.emit_event(
            action="pop",
            structure_id=self.structure_id,
            args={"value": val, "depth": len(self._items)},
            snapshot=self.snapshot(),
            note=note or f"Pop {val}",
            code_line=code_line,
            motion_tag="cross_zone_flight",
        )
        return val

    def peek(self) -> Any:
        return self._items[-1]


class TrackedLinkedList:
    """Auto-recording singly linked list wrapper."""

    def __init__(
        self,
        values: List[Any],
        recorder: TraceRecorder,
        structure_id: str = "main_linked_list",
    ) -> None:
        self._nodes: List[Dict[str, Any]] = [
            {"id": f"node_{i}", "val": v} for i, v in enumerate(values)
        ]
        self._next_id = len(self._nodes)
        self._pointers: Dict[str, int] = {}
        self._rec = recorder
        self.structure_id = structure_id
        self._rec.register(structure_id, self, kind="linked_list")
        self._sync_peaks()
        self._rec.emit_event(
            action="init",
            structure_id=structure_id,
            args={"values": list(values)},
            snapshot=self.snapshot(),
            note=f"Initialize linked list {structure_id}",
        )

    def _sync_peaks(self) -> None:
        self._rec.update_peak(self.structure_id, max_len=len(self._nodes))
        for node in self._nodes:
            self._rec.update_peak(self.structure_id, sample_text=str(node["val"]))

    def snapshot(self) -> Dict[str, Any]:
        return {"nodes": [dict(n) for n in self._nodes], "pointers": dict(self._pointers)}

    def __len__(self) -> int:
        return len(self._nodes)

    def move_pointer(self, name: str, idx: int, note: str = "", code_line: Optional[int] = None) -> None:
        self._pointers[name] = idx
        self._rec.update_peak(self.structure_id, pointer=name)
        self._rec.emit_event(
            action="move_pointer",
            structure_id=self.structure_id,
            args={"pointer": name, "index": idx},
            snapshot=self.snapshot(),
            note=note or f"Move {name} to position {idx}",
            code_line=code_line,
            motion_tag="pointer_track",
        )

    def insert(self, idx: int, val: Any, note: str = "", code_line: Optional[int] = None) -> str:
        node_id = f"node_{self._next_id}"
        self._next_id += 1
        self._nodes.insert(idx, {"id": node_id, "val": val})
        self._sync_peaks()
        self._rec.emit_event(
            action="insert_node",
            structure_id=self.structure_id,
            args={"index": idx, "node_id": node_id, "value": val},
            snapshot=self.snapshot(),
            note=note or f"Insert {val} at index {idx}",
            code_line=code_line,
            motion_tag="relink",
        )
        return node_id

    def delete(self, idx: int, note: str = "", code_line: Optional[int] = None) -> Any:
        removed = self._nodes.pop(idx)
        self._rec.emit_event(
            action="delete_node",
            structure_id=self.structure_id,
            args={"index": idx, "node_id": removed["id"], "value": removed["val"]},
            snapshot=self.snapshot(),
            note=note or f"Delete {removed['val']} at index {idx}",
            code_line=code_line,
            motion_tag="relink",
        )
        return removed["val"]


class TrackedTree:
    """Auto-recording binary/general tree wrapper with exact peak depth & width tracking."""

    def __init__(
        self,
        recorder: TraceRecorder,
        structure_id: str = "main_tree",
        root_id: Optional[str] = None,
        root_val: Any = None,
    ) -> None:
        self._rec = recorder
        self.structure_id = structure_id
        self.root_id: Optional[str] = None
        self.nodes: Dict[str, Any] = {}
        self.children: Dict[str, List[str]] = {}
        self._rec.register(structure_id, self, kind="tree")
        if root_id is not None:
            self.insert(None, root_id, root_val, note=f"Create root {root_val}")

    def _compute_metrics(self) -> Tuple[int, int, List[Tuple[str, str]]]:
        if not self.root_id or self.root_id not in self.nodes:
            return 0, 0, []
        max_depth = 0
        level_counts: Dict[int, int] = {}
        edges: List[Tuple[str, str]] = []
        queue: deque[Tuple[str, int]] = deque([(self.root_id, 1)])
        visited = {self.root_id}
        while queue:
            nid, depth = queue.popleft()
            max_depth = max(max_depth, depth)
            level_counts[depth] = level_counts.get(depth, 0) + 1
            for cid in self.children.get(nid, []):
                edges.append((nid, cid))
                if cid not in visited and cid in self.nodes:
                    visited.add(cid)
                    queue.append((cid, depth + 1))
        max_width = max(level_counts.values()) if level_counts else 0
        return max_depth, max_width, edges

    def _sync_peaks(self) -> None:
        depth, width, edges = self._compute_metrics()
        self._rec.update_peak(
            self.structure_id,
            max_len=len(self.nodes),
            max_depth=depth,
            max_level_width=width,
            tree_edges=edges,
            tree_root=self.root_id,
        )
        for val in self.nodes.values():
            self._rec.update_peak(self.structure_id, sample_text=str(val))

    def snapshot(self) -> Dict[str, Any]:
        _, _, edges = self._compute_metrics()
        return {"root": self.root_id, "nodes": dict(self.nodes), "edges": edges}

    def insert(
        self,
        parent_id: Optional[str],
        node_id: str,
        val: Any,
        note: str = "",
        code_line: Optional[int] = None,
    ) -> None:
        self.nodes[node_id] = val
        self.children.setdefault(node_id, [])
        if parent_id is None:
            self.root_id = node_id
        else:
            self.children.setdefault(parent_id, [])
            if node_id not in self.children[parent_id]:
                self.children[parent_id].append(node_id)
        self._sync_peaks()
        self._rec.emit_event(
            action="insert_tree_node",
            structure_id=self.structure_id,
            args={"parent": parent_id, "node_id": node_id, "value": val},
            snapshot=self.snapshot(),
            note=note or f"Insert tree node {node_id}={val}",
            code_line=code_line,
        )

    def visit(self, node_id: str, note: str = "", code_line: Optional[int] = None) -> None:
        self._rec.emit_event(
            action="visit_node",
            structure_id=self.structure_id,
            args={"node_id": node_id, "value": self.nodes.get(node_id)},
            snapshot=self.snapshot(),
            note=note or f"Visit {node_id}",
            code_line=code_line,
        )


class TrackedGraph:
    """Auto-recording graph wrapper for BFS/DFS/Dijkstra/MST algorithms."""

    def __init__(self, recorder: TraceRecorder, structure_id: str = "main_graph") -> None:
        self._rec = recorder
        self.structure_id = structure_id
        self.nodes: List[str] = []
        self.edges: List[Tuple[str, str, Optional[Any]]] = []
        self._rec.register(structure_id, self, kind="graph")

    def _sync_peaks(self) -> None:
        self._rec.update_peak(
            self.structure_id,
            max_len=len(self.nodes),
            graph_nodes=list(self.nodes),
            graph_edges=[(u, v) for u, v, _ in self.edges],
        )
        for n in self.nodes:
            self._rec.update_peak(self.structure_id, sample_text=str(n))

    def snapshot(self) -> Dict[str, Any]:
        return {"nodes": list(self.nodes), "edges": list(self.edges)}

    def add_edge(self, u: str, v: str, weight: Optional[Any] = None, code_line: Optional[int] = None) -> None:
        for node in (u, v):
            if node not in self.nodes:
                self.nodes.append(node)
        self.edges.append((u, v, weight))
        self._sync_peaks()
        self._rec.emit_event(
            action="add_edge",
            structure_id=self.structure_id,
            args={"u": u, "v": v, "weight": weight},
            snapshot=self.snapshot(),
            note=f"Add edge ({u}, {v})",
            code_line=code_line,
        )

    def visit(self, node: str, note: str = "", code_line: Optional[int] = None) -> None:
        self._rec.emit_event(
            action="visit_graph_node",
            structure_id=self.structure_id,
            args={"node": node},
            snapshot=self.snapshot(),
            note=note or f"Visit {node}",
            code_line=code_line,
        )


_SAFE_BUILTINS: Dict[str, Any] = {
    "range": range,
    "len": len,
    "min": min,
    "max": max,
    "sum": sum,
    "abs": abs,
    "enumerate": enumerate,
    "zip": zip,
    "sorted": sorted,
    "reversed": reversed,
    "list": list,
    "dict": dict,
    "set": set,
    "tuple": tuple,
    "int": int,
    "float": float,
    "str": str,
    "bool": bool,
    "True": True,
    "False": False,
    "None": None,
}


def run_tracked_script(
    python_code: str,
    algorithm_name: str = "algorithm",
    input_summary: str = "",
    code_lines: Optional[List[str]] = None,
) -> AlgorithmTrace:
    """Execute a pure-Python tracked algorithm script inside a restricted namespace.

    The script receives `recorder`, `TrackedArray`, `TrackedStack`,
    `TrackedLinkedList`, `TrackedTree`, and `TrackedGraph` in globals.
    """
    recorder = TraceRecorder(algorithm_name=algorithm_name, input_summary=input_summary)
    sandbox_globals: Dict[str, Any] = {
        "__builtins__": dict(_SAFE_BUILTINS),
        "recorder": recorder,
        "TrackedArray": TrackedArray,
        "TrackedStack": TrackedStack,
        "TrackedLinkedList": TrackedLinkedList,
        "TrackedTree": TrackedTree,
        "TrackedGraph": TrackedGraph,
    }
    try:
        exec(compile(python_code, "<tracked_algorithm>", "exec"), sandbox_globals, sandbox_globals)
        return recorder.to_trace(
            code_lines=code_lines or python_code.strip().splitlines(),
            verified=True,
            verification_note="Executed cleanly in tracked sandbox",
        )
    except Exception as exc:
        return recorder.to_trace(
            code_lines=code_lines or python_code.strip().splitlines(),
            verified=False,
            verification_note=f"Tracked sandbox execution error: {exc}",
        )
