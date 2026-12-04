"""Properties of the package as a whole, and the claims its documentation makes about itself.

These do not repeat the per-module selftests. They run them as a gate, and then check the things a
reader is entitled to assume: that it really is standard-library only, that every module answers the
same flag, that the escape hatches mean one thing rather than four, and that the package passes the
guards it asks other people to adopt.
"""
from __future__ import annotations

import ast
import importlib
import json
import os
import pathlib
import re
import subprocess
import sys

import pytest

import guardset
from guardset import core, runner

MODULES = ("core", "diffread", "ck_dud", "script_mix", "identifier", "reference_script",
           "private_terms", "destructive", "health", "runner")
PKG_DIR = pathlib.Path(guardset.__file__).parent
REPO = PKG_DIR.parent
README = REPO / "README.md"

STDLIB_ALLOWED = {
    "__future__", "argparse", "ast", "collections", "dataclasses", "fnmatch", "glob", "importlib",
    "io", "json", "os", "pathlib", "re", "shlex", "shutil", "subprocess", "sys", "tempfile",
    "time", "tokenize", "traceback", "unicodedata", "zipfile",
}


@pytest.mark.parametrize("name", MODULES)
def test_each_module_selftest_passes(name):
    mod = importlib.import_module(f"guardset.{name}")
    assert mod.main(["--selftest"]) == 0


@pytest.mark.parametrize("name", MODULES)
def test_each_module_imports_only_the_standard_library(name):
    tree = ast.parse((PKG_DIR / f"{name}.py").read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert alias.name.split(".")[0] in STDLIB_ALLOWED, f"{name}: {alias.name}"
        elif isinstance(node, ast.ImportFrom) and not node.level:
            assert (node.module or "").split(".")[0] in STDLIB_ALLOWED, f"{name}: {node.module}"


@pytest.mark.parametrize("name", MODULES)
def test_every_module_answers_the_same_flag(name):
    """`--selftest` is the one interface `health` discovers and `reference_script` insists works."""
    mod = importlib.import_module(f"guardset.{name}")
    assert hasattr(mod, "main")
    r = subprocess.run([sys.executable, "-m", f"guardset.{name}", "--selftest"],
                       capture_output=True, text=True, timeout=600, cwd=str(REPO))
    assert r.returncode == 0, r.stdout + r.stderr


@pytest.mark.parametrize("name", MODULES)
def test_every_module_has_the_same_command_line_contract(name):
    """`--help` explains and exits 0; a flag nobody knows is a usage error, never a silent run.

    Both halves were broken, in opposite directions. Two modules checked `"--flag" in argv` and so
    could not tell a flag from a typo: `--help` printed a health report, and a mistyped flag ran the
    guard over the current directory and said `clean`. The other five answered `--help` with a usage
    message on stderr and exit 2 -- a usage ERROR for the one flag that should always be safe to
    try. The usage line was also built from `__name__`, which is `"__main__"` under `python -m`, so
    it named `guardset.__main__` whatever module you were actually running.
    """
    h = subprocess.run([sys.executable, "-m", f"guardset.{name}", "--help"],
                       capture_output=True, text=True, timeout=120, cwd=str(REPO))
    assert h.returncode == 0, f"--help should explain, not fail: {h.stdout + h.stderr}"
    assert name in h.stdout, f"usage names the wrong module: {h.stdout!r}"

    u = subprocess.run([sys.executable, "-m", f"guardset.{name}", "--definitely-not-a-flag"],
                       capture_output=True, text=True, timeout=120, cwd=str(REPO))
    assert u.returncode == 2, f"an unknown flag must be a usage error, got {u.returncode}"


def test_the_entry_point_runs_every_selftest():
    r = subprocess.run([sys.executable, "-m", "guardset", "--selftest-all"],
                       capture_output=True, text=True, timeout=900, cwd=str(REPO))
    assert r.returncode == 0
    assert f"{len(MODULES)}/{len(MODULES)} modules passed" in r.stdout


def test_a_guard_name_runs_that_guard_rather_than_its_module_cli():
    """`guardset ck_dud script_mix` must CHECK, not print a docstring and exit 0."""
    r = subprocess.run([sys.executable, "-m", "guardset", "ck_dud", "--repo", str(REPO),
                        "--allow-empty"], capture_output=True, text=True, timeout=600, cwd=str(REPO))
    assert "ck_dud:" in r.stdout and "over" in r.stdout


def test_dunder_all_matches_the_modules_that_exist():
    assert sorted(guardset.__all__) == sorted(MODULES)
    for name in guardset.__all__:
        assert (PKG_DIR / f"{name}.py").is_file()


def test_version_is_a_release_number():
    parts = guardset.__version__.split(".")
    assert len(parts) == 3 and all(p.isdigit() for p in parts)


# --- the rules that outrank any single guard ----------------------------------------------------

def test_a_zero_denominator_is_not_a_clean_bill(tmp_path):
    rc, _, errors = runner.run_all(str(tmp_path), ["ck_dud"])
    assert rc == runner.EXIT_BROKEN
    assert any("not a clean bill" in e for e in errors)


def test_and_can_be_allowed_explicitly(tmp_path):
    rc, _, _ = runner.run_all(str(tmp_path), ["ck_dud"], allow_empty=True)
    assert rc == runner.EXIT_CLEAN


def test_a_broken_guard_is_a_different_exit_code_from_a_finding(tmp_path):
    saved = dict(runner.GUARDS)
    try:
        runner.GUARDS["boom"] = lambda repo, **kw: (_ for _ in ()).throw(RuntimeError("x"))
        rc, _, errors = runner.run_all(str(tmp_path), ["boom"])
        assert rc == runner.EXIT_BROKEN != runner.EXIT_FINDINGS
        assert any("raised" in e for e in errors)
    finally:
        runner.GUARDS.clear()
        runner.GUARDS.update(saved)


@pytest.mark.parametrize("name", ["ck_dud", "script_mix", "identifier", "reference_script",
                                  "private_terms", "health"])
def test_every_guard_reports_a_denominator(name):
    """Either a denominator, or the reason there is none. Never a bare `clean`.

    `private_terms` over this repository is the second case: it ships no term list and this
    repository configures none, so it checked nothing and has to say so. What it may not do is read
    as a clean bill, and what the runner may not do is let a not-applicable result pass unprinted.
    """
    mod = importlib.import_module(f"guardset.{name}")
    res = mod.run(str(REPO))
    assert isinstance(res.scanned, int)
    if res.applicable:
        assert "over" in res.summary()
    else:
        assert "not applicable" in res.summary()
        assert res.notes, f"{name}: not applicable and silent about why"
        assert res.scanned == 0


# --- one meaning per escape hatch ----------------------------------------------------------------

@pytest.mark.parametrize("name", ["script_mix", "identifier", "private_terms", "reference_script"])
def test_every_file_exemption_uses_the_shared_rule(name):
    """Three guards once had three different answers to 'does this marker exempt the file?'."""
    mod = importlib.import_module(f"guardset.{name}")
    marker = mod.MARKER
    assert mod.file_exempt(f"# {marker}\nbody\n", is_source=True)
    assert not mod.file_exempt(f"x = 1  # {marker}\n", is_source=True)
    assert not mod.file_exempt("\n" * (core.FILE_EXEMPT_WINDOW + 2) + f"# {marker}\n",
                               is_source=True)


def test_the_shared_rule_is_defined_once():
    defines = [n for n in MODULES
               if "_COMMENTISH = str.maketrans" in (PKG_DIR / f"{n}.py").read_text(encoding="utf-8")]
    assert defines == ["core"], f"the standalone-marker rule is written out in {defines}"


# --- the package against its own guards ----------------------------------------------------------

def test_the_package_passes_the_guards_it_asks_others_to_adopt():
    """A guard set that cannot pass its own checks has no business being adopted."""
    history = REPO / ".guardset-health.jsonl"
    existed = history.exists()
    r = subprocess.run([sys.executable, "-m", "guardset", "script_mix", "identifier",
                        "reference_script", "health", "--repo", str(REPO)],
                       capture_output=True, text=True, timeout=900, cwd=str(REPO))
    if not existed and history.exists():
        history.unlink()
    assert r.returncode == runner.EXIT_CLEAN, r.stdout + r.stderr


def test_the_test_files_here_are_not_duds():
    """ck_dud over this very directory: the suite that checks for dud suites may not be one."""
    from guardset import ck_dud
    res = ck_dud.run(str(REPO), core.Scope(include=("tests/*",)))
    assert res.scanned > 0
    assert res.findings == [], [str(f) for f in res.findings]


# --- the README's own numbers --------------------------------------------------------------------

def _readme() -> str:
    assert README.is_file()
    return README.read_text(encoding="utf-8")


def test_the_readme_selftest_count_is_the_real_one():
    claimed = int(re.search(r"runs ([\d,]+) cases", _readme()).group(1).replace(",", ""))
    r = subprocess.run([sys.executable, "-m", "guardset", "--selftest-all"],
                       capture_output=True, text=True, timeout=900, cwd=str(REPO))
    actual = sum(int(m) for m in re.findall(r"(\d+)/\d+ passed", r.stdout))
    assert claimed == actual, f"README says {claimed}, the selftests run {actual}"


def test_the_readme_pytest_count_is_the_real_one():
    claimed = int(re.search(r"# ([\d,]+) further tests", _readme()).group(1).replace(",", ""))
    r = subprocess.run([sys.executable, "-m", "pytest", "--collect-only", "-q",
                        "-p", "no:cacheprovider", "tests"],
                       capture_output=True, text=True, timeout=600, cwd=str(REPO))
    collected = len([ln for ln in r.stdout.splitlines() if "::" in ln])
    assert claimed == collected, f"README says {claimed}, pytest collects {collected}"


def test_the_readme_lists_exactly_the_guards_that_exist():
    text = _readme()
    for name in runner.GUARDS:
        assert f"`{name}`" in text, f"{name} is not documented"
    assert "`destructive`" in text


def test_the_readme_exemption_window_matches_the_code():
    claimed = int(re.search(r"first (\d+) lines", _readme()).group(1))
    assert claimed == core.FILE_EXEMPT_WINDOW


def test_the_config_keys_the_readme_shows_are_the_ones_read(tmp_path):
    """Every guardset.json key shown in the README has to be one some module actually reads.

    Scoped to the Configuration section's own code block: the README also shows an agent-hook
    snippet, whose keys belong to the agent and not to this package. An earlier version scraped every
    `"key":` in the file and failed on those.
    """
    section = _readme().split("## Configuration", 1)[1].split("##", 1)[0]
    block = re.search(r"```json\n(.*?)```", section, re.S)
    assert block, "the Configuration section has no json example"
    shown = set(re.findall(r'"(\w+)":', block.group(1)))
    sources = "\n".join((PKG_DIR / f"{n}.py").read_text(encoding="utf-8") for n in MODULES)
    unknown = {k for k in shown
               if f'"{k}"' not in sources and k not in runner.GUARDS and k != "guardset"}
    assert not unknown, f"the README shows config keys nothing reads: {sorted(unknown)}"
