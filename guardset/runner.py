"""runner -- run the guards, and enforce the two rules that outrank any single check.

**A zero denominator is not a clean bill.** If a guard looked at nothing, the run fails and says which
guard and why, unless `--allow-empty` is given. A scope that stopped resolving, a directory that
moved, a pattern that quietly stopped matching: all of them look exactly like a repository with no
problems, and this is the only place that difference can be caught once rather than in seven guards.

**A guard that broke is not a guard that found something.** Exit codes: 0 clean, 1 findings,
2 usage error, 3 a guard raised. A pre-commit chain that reads any non-zero as "a violation" turns a
crashed tool into a blocked commit with a misleading message; one that ignores non-zero turns it into
silence. Three is there so neither happens.

`destructive` is not in this list: it is a hook that judges one command on stdin, not a check over a
tree, so it has nothing to report here. `guardset destructive --explain` prints what it would refuse.
"""
from __future__ import annotations

import argparse
import sys
import traceback

from . import ck_dud, health, identifier, private_terms, reference_script, script_mix
from .core import Result, Scope

GUARDS = {
    "ck_dud": ck_dud.run,
    "script_mix": script_mix.run,
    "identifier": identifier.run,
    "reference_script": reference_script.run,
    "private_terms": private_terms.run,
    "health": health.run,
}

# Re-exported from core, where the contract lives, so `from .runner import EXIT_CLEAN` still works.
from .core import EXIT_CLEAN, EXIT_FINDINGS, EXIT_USAGE, EXIT_BROKEN  # noqa: F401


def run_all(repo: str = ".", names: list[str] | None = None, staged_only: bool = False,
            allow_empty: bool = False) -> tuple[int, list[Result], list[str]]:
    """(exit code, results, errors). Never raises for a guard's own failure."""
    chosen = names or list(GUARDS)
    results: list[Result] = []
    errors: list[str] = []
    usage: list[str] = []
    for name in chosen:
        fn = GUARDS.get(name)
        if fn is None:
            usage.append(f"{name}: no such guard; known: {', '.join(GUARDS)}")
            continue
        try:
            kwargs = {}
            if name in ("identifier", "private_terms", "reference_script"):
                kwargs["staged_only"] = staged_only
            results.append(fn(repo, **kwargs))
        except Exception:
            errors.append(f"{name} raised:\n{traceback.format_exc(limit=4)}")

    if usage:
        # A name nobody could have meant is the caller's mistake, not a broken guard: code 2, as the
        # documented table says. The first version returned 3 for it, which made the table wrong and
        # made "3" mean two different things.
        return EXIT_USAGE, results, usage + errors
    if errors:
        return EXIT_BROKEN, results, errors
    empty = [r.guard for r in results if r.scanned == 0 and r.applicable]
    if empty and not allow_empty:
        errors.append("a denominator of zero is not a clean bill: "
                      + ", ".join(empty)
                      + " looked at nothing. Fix the scope, or pass --allow-empty if that is "
                        "genuinely expected (an empty repository, a guard with no term list).")
        return EXIT_BROKEN, results, errors
    return (EXIT_FINDINGS if any(r.findings for r in results) else EXIT_CLEAN), results, errors


def report(results: list[Result], errors: list[str], out=sys.stdout) -> None:
    for r in results:
        print(r.summary(), file=out)
        for f in r.findings:
            print(f"  {f}", file=out)
        for note in r.notes:
            print(f"  note: {note}", file=out)
    for e in errors:
        print(f"ERROR {e}", file=out)


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if "--selftest" in argv:
        return _selftest()
    ap = argparse.ArgumentParser(prog="guardset", description=__doc__.split("\n")[0])
    ap.add_argument("guards", nargs="*", help=f"which to run (default: all of {', '.join(GUARDS)})")
    ap.add_argument("--repo", default=".")
    ap.add_argument("--staged", action="store_true",
                    help="judge only what the commit adds, where the guard supports it")
    ap.add_argument("--allow-empty", action="store_true",
                    help="permit a guard that looked at nothing")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args(argv)
    rc, results, errors = run_all(a.repo, a.guards or None, a.staged, a.allow_empty)
    report(results, errors)
    return rc


def _selftest() -> int:
    import os
    import tempfile
    ok = n = 0

    def case(name: str, cond: bool) -> None:
        nonlocal ok, n
        n += 1
        if cond:
            ok += 1
        else:
            print(f"  FAIL {name}")

    case("every named guard resolves", all(callable(f) for f in GUARDS.values()))
    case("the exit codes are the documented ones",
         (EXIT_CLEAN, EXIT_FINDINGS, EXIT_USAGE, EXIT_BROKEN) == (0, 1, 2, 3))

    with tempfile.TemporaryDirectory() as d:
        # An empty tree: every guard looks at nothing, which must NOT read as clean.
        rc, results, errors = run_all(d, ["ck_dud"])
        case("a zero denominator is not clean", rc == EXIT_BROKEN)
        case("and says so in words", any("not a clean bill" in e for e in errors))
        rc, _, _ = run_all(d, ["ck_dud"], allow_empty=True)
        case("--allow-empty permits it", rc == EXIT_CLEAN)
        # A guard with nothing to work with BY NATURE is not a broken scope.
        from .core import Result as _R
        saved = dict(GUARDS)
        try:
            GUARDS["na"] = lambda repo, **kw: _R("na", scanned=0, applicable=False,
                                                 notes=["nothing configured"])
            rc, res, errors = run_all(d, ["na"])
            case("a not-applicable guard does not fail the run", rc == EXIT_CLEAN)
            case("and still says it looked at nothing",
                 any("nothing configured" in x for r in res for x in r.notes))
        finally:
            GUARDS.clear()
            GUARDS.update(saved)

        # A real finding exits 1.
        with open(os.path.join(d, "test_dud.py"), "w", encoding="utf-8") as fh:
            fh.write("R = []\ndef ck(a, b):\n    R.append(b)\ndef test_a():\n    ck('x', True)\n")
        rc, results, _ = run_all(d, ["ck_dud"])
        case("a finding exits 1", rc == EXIT_FINDINGS)
        case("and the result carries it", any(r.findings for r in results))

        # A clean tree exits 0.
        with open(os.path.join(d, "test_dud.py"), "w", encoding="utf-8") as fh:
            fh.write("def test_a():\n    assert 1 == 1\n")
        rc, _, _ = run_all(d, ["ck_dud"])
        case("a clean tree exits 0", rc == EXIT_CLEAN)

        # An unknown name is an error, not a silent skip.
        rc, _, errors = run_all(d, ["nope"])
        case("an unknown guard is a usage error, not a broken guard",
             rc == EXIT_USAGE and any("no such guard" in e for e in errors))

        # A guard that raises is exit 3, distinct from a finding.
        broken = dict(GUARDS)
        try:
            def boom(repo, **kw):
                raise RuntimeError("deliberate")
            GUARDS["boom"] = boom
            rc, _, errors = run_all(d, ["boom"])
            case("a guard that raises exits 3", rc == EXIT_BROKEN)
            case("and is reported as raising", any("raised" in e for e in errors))
            case("which is a different code from a finding", EXIT_BROKEN != EXIT_FINDINGS)
        finally:
            GUARDS.clear()
            GUARDS.update(broken)

    print(f"runner selftest {ok}/{n} passed")
    return 0 if ok == n else 1


if __name__ == "__main__":
    sys.exit(main())
