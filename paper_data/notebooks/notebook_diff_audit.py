"""Audit raw state analog notebooks against their BA source notebooks.

The audit compares code-cell source only. It ignores markdown, execution counts,
and outputs because the state notebooks are meant to be reviewer-facing analogs,
not byte-for-byte notebook copies.
"""

from __future__ import annotations

import csv
import difflib
import json
from pathlib import Path


NOTEBOOK_DIR = Path(__file__).resolve().parent
PACKAGE_ROOT = NOTEBOOK_DIR.parent
OUTPUT_DIR = PACKAGE_ROOT / "notebook_outputs" / "notebook_diff_audit"
MARKER = "STATE ANALOG CHANGE"

NOTEBOOK_PAIRS = [
    ("ba_stress_event_catalog.ipynb", "state_stress_event_catalog.ipynb"),
    ("pairwise_pooling_heatmap.ipynb", "state_pairwise_pooling_heatmap.ipynb"),
    ("reference_ba_coalition_paths.ipynb", "state_reference_coalition_paths.ipynb"),
    ("seasonal_reference_pooling_benefit_maps.ipynb", "state_seasonal_reference_pooling_benefit_maps.ipynb"),
]


def code_cells(path: Path) -> list[str]:
    notebook = json.loads(path.read_text(encoding="utf-8"))
    return [
        "".join(cell.get("source", []))
        for cell in notebook.get("cells", [])
        if cell.get("cell_type") == "code"
    ]


def audit_pair(ba_name: str, state_name: str) -> tuple[dict[str, object], list[dict[str, object]]]:
    ba_path = NOTEBOOK_DIR / ba_name
    state_path = NOTEBOOK_DIR / state_name
    if not ba_path.is_file() or not state_path.is_file():
        return (
            {
                "ba_notebook": ba_name,
                "state_notebook": state_name,
                "status": "missing",
                "changed_cells": "",
                "changed_line_count": 0,
                "unmarked_change_count": 1,
                "unexpected_change_count": 1,
            },
            [
                {
                    "ba_notebook": ba_name,
                    "state_notebook": state_name,
                    "cell_index": "",
                    "change_type": "missing_notebook",
                    "ba_line": "",
                    "state_line": "",
                    "marked": False,
                }
            ],
        )

    ba_cells = code_cells(ba_path)
    state_cells = code_cells(state_path)
    details = []
    changed_cells = set()
    for cell_index in range(max(len(ba_cells), len(state_cells))):
        ba_lines = ba_cells[cell_index].splitlines() if cell_index < len(ba_cells) else []
        state_lines = state_cells[cell_index].splitlines() if cell_index < len(state_cells) else []
        cell_marked = any(MARKER in line for line in state_lines)
        matcher = difflib.SequenceMatcher(None, ba_lines, state_lines)
        for tag, i1, i2, j1, j2 in matcher.get_opcodes():
            if tag == "equal":
                continue
            changed_cells.add(cell_index)
            removed = ba_lines[i1:i2] or [""]
            added = state_lines[j1:j2] or [""]
            span = max(len(removed), len(added))
            marked = cell_marked or any(MARKER in line for line in added)
            for offset in range(span):
                details.append(
                    {
                        "ba_notebook": ba_name,
                        "state_notebook": state_name,
                        "cell_index": cell_index,
                        "change_type": tag,
                        "ba_line": removed[offset] if offset < len(removed) else "",
                        "state_line": added[offset] if offset < len(added) else "",
                        "marked": marked,
                    }
                )
    unmarked = [row for row in details if not row["marked"]]
    summary = {
        "ba_notebook": ba_name,
        "state_notebook": state_name,
        "status": "ok" if not unmarked else "check",
        "changed_cells": "|".join(str(value) for value in sorted(changed_cells)),
        "changed_line_count": len(details),
        "unmarked_change_count": len(unmarked),
        "unexpected_change_count": len(unmarked),
    }
    return summary, details


def write_csv(path: Path, rows: list[dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = list(rows[0]) if rows else []
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def main() -> int:
    summary_rows = []
    detail_rows = []
    for ba_name, state_name in NOTEBOOK_PAIRS:
        summary, details = audit_pair(ba_name, state_name)
        summary_rows.append(summary)
        detail_rows.extend(details)

    write_csv(OUTPUT_DIR / "notebook_diff_audit_summary.csv", summary_rows)
    write_csv(OUTPUT_DIR / "notebook_diff_audit_details.csv", detail_rows or [{"status": "no changes"}])

    unexpected = sum(int(row["unexpected_change_count"]) for row in summary_rows)
    print(f"Wrote notebook diff audit to {OUTPUT_DIR.relative_to(PACKAGE_ROOT)}")
    if unexpected:
        print(f"Unexpected or unmarked changed lines: {unexpected}")
        return 1
    print("No unexpected code-cell differences found.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
