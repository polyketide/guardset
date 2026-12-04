"""ck_dud -- a test file that reports PASS under pytest no matter what its checks say.

The shape. A suite written before pytest arrived collects its results with a local helper -- `ck`,
`check`, `expect` -- that appends to a module-level list, and only a `main()` at the bottom ever reads
that list and decides the exit code. Run as `python -m tests.test_x` it works. Run under **pytest**
nothing reads the list: pytest calls each `test_*` function directly, the function returns normally,
and a FAILING check reports as a PASSING test.

It is worth being precise about how quiet that is. In the repository this came from, forcing one check
to false left pytest saying "5 passed" while the module's own entry point correctly reported 17 of 18
failed. Twenty files shared the shape and 87 `test_*` functions were contributing nothing. Every check
in them happened to be green, so nothing was hidden -- and nothing was guarded either, which is the
half a guard has to fix.

Three forms, all decidable from the source, so all three block rather than warn:

  A. a module defines its own collector (`def ck(...)`, `def check(...)`, `def expect(...)`) that
     appends to a list, and its `test_*` functions do not assert;
  B. a module has `test_*` functions and no real check in them at all -- a dud by construction;
  C. a `test_*.py` with no `test_*` function, which pytest silently never runs.

What counts as a real check is deliberately broad, because the cost of a false positive here is
somebody passing `--no-verify` and never looking again: a bare `assert`, `unittest`'s `self.assertX`,
`pytest.raises`, `pytest.fail`, `raise AssertionError`, and the `assert_*` helpers that numpy, pandas
and polars ship. If your project has its own raising helper, name it in `guardset.json` under
`ck_dud.check_names` and it will be treated the same way.

The fix for forms A and B is one shared factory that raises under pytest and keeps the command-line
tally; for form C, a thin entry point such as `def test_suite(): assert main() == 0`.
"""
from __future__ import annotations

import os
import re
import sys

from .core import CONFIG_NAME, Finding, Result, Scope, strip_py_comments, tracked_files, selftest_only_main

# A collector of its own: `def ck(` / `def check(` / `def expect(` at module level.
_OWN_COLLECTOR = re.compile(r"(?m)^def (ck|check|expect|verify|_ck)\s*\(")
_TEST_FN = re.compile(r"(?m)^\s*def (test_\w+)")
_BARE_ASSERT = re.compile(r"(?<![_a-zA-Z])assert[\s(]")

# `test_*.py` names that are conventionally helpers rather than suites. pytest collects them and
# finds nothing, which is intended by whoever named them that way.
HELPER_NAMES = frozenset({"test_helpers.py", "test_utils.py", "test_util.py", "test_base.py",
                          "test_common.py", "test_fixtures.py", "test_data.py", "conftest.py"})

# Things that really do check. Broad on purpose; extend with ck_dud.check_names in the config.
_REAL_CHECKS = (
    r"self\.assert\w+\s*\(",
    # hamcrest, assertpy and the other fluent styles: `assert_that(x).is_equal_to(y)`. The bare
    # `assert` pattern deliberately does not match `assert_that(`, so without this the whole fluent
    # family read as having no checks at all.
    r"(?<![\w.])assert_that\s*\(",
    r"\bexpect\s*\([^)]*\)\s*\.\s*to\b",
    r"(?m)^\s*>>> ",                             # a doctest is a check
    r"(?:pytest|_pytest)\.(?:raises|fail|warns|approx)\b",
    r"raise\s+AssertionError",
    r"(?:np|numpy|pd|pandas|pl|polars)\.testing\.assert_\w+",
    r"assert_(?:frame_equal|series_equal|array_equal|allclose|almost_equal)\s*\(",
    r"unittest\.TestCase",
)


# A check helper the file got from somewhere else. The distinction that matters is not the helper's
# name but WHERE it came from: a collector defined in this file and read only by this file's own
# `main()` is the dud (form A), while a helper obtained from another module is that module's contract
# to keep -- and the common fix for this very defect is exactly such a factory. Requiring every
# project to name its helper in a config file before the guard stops shouting was worse: run
# unconfigured against a repository that had already adopted a shared factory, the first draft of
# this port reported 17 healthy suites as duds.
_IMPORTED_CHECK = re.compile(
    r"(?m)^(?:from\s+[\w.]+\s+import\s+|import\s+)[^\n]*\b(ck|check|expect|verify|must|require|"
    r"make_ck|make_check|checker)\b")
_FACTORY_CALL = re.compile(r"(?m)^\s*\w+\s*,\s*(ck|check|expect|verify)\s*=\s*[\w.]+\s*\(")




_FIXTURE_DELEGATE = re.compile(r"(?m)^\s*def test_\w+\(\s*(?!self\b)(\w+)[^)]*\)\s*:")


def _has_real_check(text: str, extra: tuple[str, ...] = ()) -> bool:
    live = strip_py_comments(text)
    if _BARE_ASSERT.search(live):
        return True
    # A test that takes a fixture and calls it is delegating the check to that fixture, which is
    # that fixture's contract to keep -- the same reasoning as an imported helper.
    for m in _FIXTURE_DELEGATE.finditer(live):
        if re.search(r"(?<![\w.])" + re.escape(m.group(1)) + r"\s*[.(]", live[m.end():]):
            return True
    if _IMPORTED_CHECK.search(live) or _FACTORY_CALL.search(live):
        return True
    pats = list(_REAL_CHECKS) + [re.escape(name) + r"\s*\(" for name in extra]
    return any(re.search(p, live) for p in pats)


def inspect(text: str, name: str, shared_factory: str = "",
            check_names: tuple[str, ...] = ()) -> list[Finding]:
    """Findings for one test module's source. Empty list means it is not a dud."""
    out: list[Finding] = []
    uses_shared = bool(shared_factory) and shared_factory in text
    own = _OWN_COLLECTOR.search(text)
    tests = _TEST_FN.findall(text)
    real = _has_real_check(text, check_names)

    if not tests:
        if os.path.basename(name) in HELPER_NAMES:
            return out        # a conventionally-named helper module, not a suite pytest should run
        out.append(Finding(name, None,
                           "no test_* function, so pytest never runs this file",
                           "add a thin entry point, e.g. `def test_suite(): assert main() == 0`"))
        return out            # forms A and B are about the test functions, and there are none

    if own and not uses_shared and not real:
        line = text[:own.start()].count("\n") + 1
        out.append(Finding(name, line,
                           f"defines its own `{own.group(1)}()` collector and never asserts",
                           "under pytest nothing reads what it collected, so a failing check still "
                           "reports PASS"))
    elif not real and not uses_shared:
        out.append(Finding(name, None,
                           f"{len(tests)} test_* function(s) with no assert and no known check helper",
                           "pytest will report this file as passing whatever its checks say"))
    return out


def run(repo: str = ".", scope: Scope | None = None) -> Result:
    scope = scope or Scope.load(repo, guard="ck_dud")
    cfg_extra: tuple[str, ...] = ()
    shared = ""
    cfg = os.path.join(repo, CONFIG_NAME)
    if os.path.isfile(cfg):
        import json
        with open(cfg, encoding="utf-8") as fh:
            section = (json.load(fh) or {}).get("ck_dud", {})
        cfg_extra = tuple(section.get("check_names", ()) or ())
        shared = section.get("shared_factory", "") or ""

    res = Result("ck_dud", unit="test file")
    for rel in tracked_files(repo):
        if not scope.allows(rel):
            continue
        res.in_scope += 1
        base = os.path.basename(rel)
        if not (base.startswith("test_") and base.endswith(".py")):
            continue
        try:
            with open(os.path.join(repo, rel), encoding="utf-8", errors="replace") as fh:
                text = fh.read()
        except OSError:
            continue
        res.scanned += 1
        res.findings += inspect(text, rel, shared, cfg_extra)
    return res.settle("no test_*.py in scope; nothing was checked")


def _selftest() -> int:
    ok = n = 0

    def case(name: str, cond: bool) -> None:
        nonlocal ok, n
        n += 1
        if cond:
            ok += 1
        else:
            print(f"  FAIL {name}")

    def whys(text: str, **kw) -> str:
        return " | ".join(f.why for f in inspect(text, "t.py", **kw))

    # Must fire.
    own = ("R = []\n"
           "def ck(name, cond):\n    R.append((name, cond))\n"
           "def test_a():\n    ck('x', True)\n")
    case("form A: its own collector with no assert is caught", "own `ck()`" in whys(own))
    case("form A reports the collector's line", inspect(own, "t.py")[0].line == 2)
    case("form A: `check` is caught too",
         "own `check()`" in whys(own.replace("ck(", "check(").replace("def check", "def check")))
    noassert = "def helper(a, b):\n    pass\ndef test_a():\n    helper('x', True)\n"
    case("form B: a test function with no check at all is caught", "no assert" in whys(noassert))
    notests = "def main():\n    assert 1 == 1\n    return 0\n"
    case("form C: a file pytest cannot collect is caught", "never runs this file" in whys(notests))
    case("form C says what to add", "entry point" in inspect(notests, "t.py")[0].detail)

    # Must NOT fire. Each of these is a real suite, and a guard people stop trusting is worse than none.
    case("a bare assert passes", whys("def test_a():\n    assert 1 == 1\n") == "")
    case("unittest passes",
         whys("import unittest\nclass T(unittest.TestCase):\n"
              "    def test_a(self):\n        self.assertEqual(1, 1)\n") == "")
    case("pytest.raises passes",
         whys("import pytest\ndef test_a():\n    with pytest.raises(ValueError):\n        f()\n") == "")
    case("pytest.fail passes",
         whys("import pytest\ndef test_a():\n    if x:\n        pytest.fail('no')\n") == "")
    case("raise AssertionError passes",
         whys("def test_a():\n    if x:\n        raise AssertionError('no')\n") == "")
    case("numpy's assert helpers pass",
         whys("import numpy as np\ndef test_a():\n    np.testing.assert_allclose(a, b)\n") == "")
    case("pandas' assert helpers pass",
         whys("def test_a():\n    assert_frame_equal(a, b)\n") == "")
    case("an indented test function is seen",
         whys("class T:\n    def test_a(self):\n        assert 1\n") == "")
    case("a shared factory is accepted when named",
         whys("from mypkg._ck import make_ck\nR, ck = make_ck()\ndef test_a():\n    ck('x', True)\n",
              shared_factory="from mypkg._ck import make_ck") == "")
    case("a project's own helper is accepted when configured",
         whys("def test_a():\n    must('x', True)\n", check_names=("must",)) == "")
    # The false positives an ordinary test suite would hit, and the comment false negative.
    case("a fluent assertion library passes",
         whys("def test_a():\n    assert_that(1).is_equal_to(1)\n") == "")
    case("hamcrest passes",
         whys("from hamcrest import assert_that\ndef test_a():\n    assert_that(1, equal_to(1))\n")
         == "")
    case("a test that takes a fixture and calls it passes",
         whys("def test_a(checker):\n    checker.expect(1, 1)\n") == "")
    case("a doctest counts as a check",
         whys('def f():\n    """\n    >>> f()\n    1\n    """\ndef test_a():\n    pass\n') == "")
    case("a conventionally-named helper module is not a dud",
         inspect("def build(x):\n    return x\n", "tests/test_helpers.py") == [])
    case("but an ordinary file with no test function still is",
         inspect("def build(x):\n    return x\n", "tests/test_thing.py") != [])
    case("an assert inside a COMMENT is not a check",
         "no assert" in whys("def helper(a, b):\n    pass\n"
                             "def test_a():\n    # assert (later)\n    helper(1, 2)\n"))

    case("the word 'assertion' in prose is not an assert",
         "no assert" in whys("def test_a():\n    log('assertion failed maybe')\n"))
    # An imported helper is the other module's contract, and is also the standard fix for this very
    # defect: flagging it made the first draft report 17 healthy suites as duds.
    case("a helper imported from elsewhere is accepted",
         whys("from pkg.eval._ck import make_ck\nR, ck = make_ck()\n"
              "def test_a():\n    ck('x', True)\n") == "")
    case("the factory-unpacking line alone is enough",
         whys("import pkg\nR, ck = pkg.make_ck()\ndef test_a():\n    ck('x', True)\n") == "")
    case("but a collector DEFINED here is still form A",
         "own `ck()`" in whys("from pkg import something\nR = []\n"
                              "def ck(n, c):\n    R.append(c)\ndef test_a():\n    ck('x', True)\n"))

    # The denominator rule.
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        r = run(d)
        case("an empty tree reports a zero denominator", r.scanned == 0)
        case("and says it checked nothing", any("nothing was checked" in x for x in r.notes))
        case("a zero denominator is not a finding", r.clean)
        os.makedirs(os.path.join(d, "tests"))
        with open(os.path.join(d, "tests", "test_dud.py"), "w", encoding="utf-8") as fh:
            fh.write(own)
        with open(os.path.join(d, "tests", "test_good.py"), "w", encoding="utf-8") as fh:
            fh.write("def test_a():\n    assert 1\n")
        r = run(d)
        case("a real tree is scanned", r.scanned == 2)
        case("and the dud is the only finding",
             len(r.findings) == 1 and r.findings[0].path.endswith("test_dud.py"))
        case("the summary carries the denominator", "over 2 test files" in r.summary())

    # "Nothing of my kind" against "the scope stopped resolving". Both end with scanned == 0, and
    # collapsing them is how the zero-denominator rule gets switched off by accident -- it happened
    # here: an earlier fix made a repository with no tests not-applicable, which also made a scope
    # that matched nothing not-applicable, and the runner stopped failing on it.
    with tempfile.TemporaryDirectory() as d:
        with open(os.path.join(d, "app.py"), "w", encoding="utf-8") as fh:
            fh.write("x = 1\n")
        r = run(d)
        case("a tree with files but no test file is not applicable",
             r.scanned == 0 and r.in_scope == 1 and r.applicable is False)
        case("and says which of the two it was",
             any("no test_*.py in scope" in x for x in r.notes)
             and not any("broken scope" in x for x in r.notes))

        with open(os.path.join(d, "guardset.json"), "w", encoding="utf-8") as fh:
            fh.write('{"include": ["a-directory-that-is-not-here/*"]}')
        r = run(d)
        case("a scope that resolves to nothing stays APPLICABLE, so the runner fails it",
             r.scanned == 0 and r.in_scope == 0 and r.applicable is True)
        case("and names it a broken scope rather than nothing to do",
             any("broken scope" in x for x in r.notes))

    print(f"ck_dud selftest {ok}/{n} passed")
    return 0 if ok == n else 1

def main(argv: list[str] | None = None) -> int:
    """`--selftest` is the one flag every module in this package answers to, so `health` can
    discover it and `reference_script` can insist it works."""
    argv = sys.argv[1:] if argv is None else argv
    return selftest_only_main(argv, _selftest, "ck_dud")


if __name__ == "__main__":
    sys.exit(main())
