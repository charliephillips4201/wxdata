from __future__ import annotations

import importlib.util
import sys
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]


def load_checker():
    path = REPO_ROOT / "scripts" / "check_github_notebooks.py"
    spec = importlib.util.spec_from_file_location("check_github_notebooks", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_canonical_notebook_set_is_valid_and_safe():
    checker = load_checker()
    paths = checker.canonical_paths()
    assert len(paths) == 17
    summaries = []
    findings = []
    for path in paths:
        summary, notebook_findings = checker.inspect_notebook(path)
        findings.extend(notebook_findings)
        if summary is not None:
            summaries.append(summary)
    assert findings == []
    assert len(summaries) == 17
    assert all(summary.path.stat().st_size < 50 * 1024 * 1024 for summary in summaries)


def test_github_support_input_allowlist_is_complete_and_small():
    checker = load_checker()
    files, findings = checker.support_input_files()
    assert findings == []
    assert len(files) == 113
    assert sum(path.stat().st_size for path in files) < 70 * 1024 * 1024
    assert max(path.stat().st_size for path in files) < 11 * 1024 * 1024
    assert all(not checker.is_ignored(path) for path in files)
    assert checker.inspect_publishable_text(files) == []


def test_notebook_distribution_boundary_is_documented_and_ignored():
    checker = load_checker()
    manifests, findings = checker.required_manifest_files()
    assert findings == []
    publishable = [*checker.canonical_paths(), *manifests]
    assert checker.check_git_boundary(publishable, require_tracked=False) == []

    start_here = checker.PAPER_ROOT / "documentation" / "START_HERE.md"
    input_guide = checker.PAPER_ROOT / "documentation" / "NOTEBOOK_INPUTS.md"
    release_contents = checker.PAPER_ROOT / "documentation" / "RELEASE_CONTENTS.md"
    for path in (start_here, input_guide, release_contents):
        text = path.read_text(encoding="utf-8")
        assert checker.DOI in text
    assert "17 notebooks" in start_here.read_text(encoding="utf-8")
    assert "113 files" in input_guide.read_text(encoding="utf-8")
    assert "exactly these five files" in release_contents.read_text(encoding="utf-8")
