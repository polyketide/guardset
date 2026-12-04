"""health -- check the checkers. Can each guard in this repository still run, and can it still fail?

The rule behind this file, written down long before anything measured it: **a gate nobody can satisfy
and a gate that never speaks are the same failure**, because both are silent on the day they should
not be. A check that is permanently red gets ignored; a check that is permanently green gets trusted.

And the incident that forced it. A commit helper called `mapfile`, a bash-4 builtin, inside the block
that stamped a placeholder with a real hash. The only bash on that machine was 3.2, which macOS has
shipped since 2007. So on every commit for four days that block died with `mapfile: command not
found` and left the placeholders unstamped. Nothing noticed: it was dead code inside a guard, in the
half of the guard whose output nobody reads.

Four checks.

  **G1 Discover, never hard-code.** Every `*.py` under the configured directories whose source
  contains `--selftest` is a guard. A hard-coded list is how a new guard joins a repository and is
  never health-checked. **Discovering zero guards is a FAILURE of this tool, not a clean bill** --
  the same rule the rest of the package applies to its own denominators. This module is itself
  discovered and run: a meta-guard exempt from its own gate would be the always-green shape in its
  purest form.

  **G2 Run each one** as a subprocess with a timeout, and append one JSON line per run to a history
  file. Exit codes are recorded as they come, with 124 for a timeout (the shell convention) and 126
  when the file could not be executed at all. The history belongs outside version control: it is a
  per-machine observation log, and the bug above was machine-specific.

  **G3 Read the history for the two silent shapes.** A guard with at least `--min-runs` recorded runs
  that has *never* passed is permanently red. One that has never done anything *but* pass may be fine
  -- or may be a guard whose checks cannot fail, which is the shape this package's own selftests exist
  to rule out. G3 reports it as a question, not a verdict, because "always green" is the normal state
  of a healthy guard and only a human knows which kind theirs is.

  **G4 Look for bash-4 syntax in shell guards** when the bash that will run them is 3.2: `mapfile`,
  `readarray`, `declare -A`, `${var^^}`, `&>>`. This is the incident above, mechanised. A finding here
  is legitimately zero on a machine with a modern bash, which is the harder case to get right rather
  than the easier one: G4 reports which bash it judged against, so a zero means something.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time

from .core import Finding, Result, Scope, tracked_files

DEFAULT_HISTORY = ".guardset-health.jsonl"
BASH4_PATTERNS = (
    (re.compile(r"(?<![\w-])mapfile\b"), "mapfile (bash 4)"),
    (re.compile(r"(?<![\w-])readarray\b"), "readarray (bash 4)"),
    (re.compile(r"declare\s+-A\b"), "declare -A, an associative array (bash 4)"),
    (re.compile(r"\$\{\w+\^\^?\}"), "${var^^} case conversion (bash 4)"),
    (re.compile(r"&>>"), "&>> append-both redirection (bash 4)"),
)


# A guard is a file that RESPONDS to --selftest, not one that mentions it. Discovering by the bare
# string picked up this package's own `__init__.py`, whose docstring merely describes the convention:
# it was then run, did nothing, exited 0, and showed up as a guard that had never once failed. A
# non-guard reported as permanently healthy is the exact shape G3 exists to question, manufactured by
# the discovery rule itself.
_RESPONDS = re.compile(r"""(?m)^\s*def\s+_?selftest\s*\(|["']--selftest["']\s*(?:in|==)""")


def responds_to_selftest(text: str) -> bool:
    return bool(_RESPONDS.search(text))


def discover(repo: str = ".", scope: Scope | None = None,
             counter: Result | None = None) -> list[str]:
    """Every tracked `*.py` or `*.sh` in scope that actually answers `--selftest`.

    `counter`, when given, has its `in_scope` raised for every file the scope admitted, guard or not.
    That is what tells "this repository has no guards" from "the scope resolved to nothing", which
    this guard of all guards may not confuse.
    """
    scope = scope or Scope.load(repo, guard="health")
    out = []
    for rel in tracked_files(repo):
        if not scope.allows(rel):
            continue
        if counter is not None:
            counter.in_scope += 1
        if not rel.endswith((".py", ".sh")):
            continue
        try:
            with open(os.path.join(repo, rel), encoding="utf-8", errors="ignore") as fh:
                if responds_to_selftest(fh.read()):
                    out.append(rel)
        except OSError:
            continue
    return sorted(out)


def strip_sh_comments(text: str) -> str:
    """Shell source without comments, so G4 judges live code. Same reason as reference_script."""
    out = []
    for line in text.split("\n"):
        sq = dq = False
        cut = None
        for i, ch in enumerate(line):
            if ch == "'" and not dq:
                sq = not sq
            elif ch == '"' and not sq:
                dq = not dq
            elif ch == "#" and not sq and not dq and (i == 0 or line[i - 1] in " \t"):
                cut = i
                break
        out.append(line if cut is None else line[:cut])
    return "\n".join(out)


def bash_version(exe: str = "bash") -> tuple[int, int] | None:
    path = shutil.which(exe)
    if not path:
        return None
    try:
        r = subprocess.run([path, "-c", "echo ${BASH_VERSINFO[0]}.${BASH_VERSINFO[1]}"],
                           capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return None
    m = re.match(r"(\d+)\.(\d+)", (r.stdout or "").strip())
    return (int(m.group(1)), int(m.group(2))) if m else None


def module_invocation(repo: str, rel: str) -> list[str]:
    """How to run this file so its own imports work.

    A module inside a package must be run as `-m package.module`: invoking it by path puts its own
    directory on sys.path instead of its parent, and every relative import then fails with
    "attempted relative import with no known parent package". Running health against its OWN package
    is what surfaced this -- five of its guards were reported as failing when only the invocation was
    wrong. A false red is as bad as a false green, which is the whole point of this module.
    """
    full = os.path.join(repo, rel)
    if not rel.endswith(".py"):
        return ["bash", full]
    parts = rel[:-3].split("/")
    pkg: list[str] = []
    probe = repo
    for i, part in enumerate(parts[:-1]):
        probe = os.path.join(probe, part)
        if os.path.isfile(os.path.join(probe, "__init__.py")):
            if not pkg:
                pkg = parts[i:-1]
        else:
            pkg = []
    if pkg:
        return [sys.executable, "-m", ".".join(pkg + [parts[-1]])]
    return [sys.executable, full]


def run_one(repo: str, rel: str, timeout: float = 120) -> dict:
    """One guard's `--selftest`, as a history record."""
    exe = module_invocation(repo, rel)
    started = time.time()
    try:
        p = subprocess.run(exe + ["--selftest"], capture_output=True, text=True, timeout=timeout,
                           cwd=repo)
        rc, err = p.returncode, (p.stderr or "").strip().split("\n")[-1][:200]
    except subprocess.TimeoutExpired:
        rc, err = 124, f"did not finish in {timeout:g}s"
    except OSError as exc:
        rc, err = 126, str(exc)[:200]
    return {"guard": rel, "rc": rc, "seconds": round(time.time() - started, 3),
            "at": time.strftime("%Y-%m-%dT%H:%M:%S"), "error": err if rc else ""}


def append_history(path: str, record: dict) -> None:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")


def load_history(path: str) -> list[dict]:
    if not os.path.isfile(path):
        return []
    out = []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                continue          # a torn last line from an interrupted run is not a reason to stop
    return out


def history_shapes(records: list[dict], min_runs: int = 3) -> tuple[list[str], list[str]]:
    """(always red, always green) among guards with at least `min_runs` recorded runs."""
    by: dict[str, list[int]] = {}
    for r in records:
        if isinstance(r.get("guard"), str) and isinstance(r.get("rc"), int):
            by.setdefault(r["guard"], []).append(r["rc"])
    red = [g for g, rcs in by.items() if len(rcs) >= min_runs and all(rc != 0 for rc in rcs)]
    green = [g for g, rcs in by.items() if len(rcs) >= min_runs and all(rc == 0 for rc in rcs)]
    return sorted(red), sorted(green)


def bash_smell(repo: str, guards: list[str],
               ver: tuple[int, int] | None = None) -> tuple[list[Finding], str]:
    """(findings, what bash was judged against). Empty findings on a modern bash means something.

    `ver` is injectable so the selftest can force the bash-3 branch on any machine. Asserting that
    the findings are empty on a bash-4 host is a test that cannot fail, which is the one thing this
    module exists to object to.
    """
    ver = ver if ver is not None else bash_version()
    label = f"bash {ver[0]}.{ver[1]}" if ver else "no bash found"
    if not ver or ver[0] >= 4:
        return [], label
    out: list[Finding] = []
    for rel in guards:
        if not rel.endswith(".sh"):
            continue
        try:
            with open(os.path.join(repo, rel), encoding="utf-8", errors="ignore") as fh:
                live = strip_sh_comments(fh.read())
        except OSError:
            continue
        for pattern, what in BASH4_PATTERNS:
            m = pattern.search(live)
            if m:
                out.append(Finding(rel, live[:m.start()].count("\n") + 1,
                                   f"uses {what} but the bash here is {label}",
                                   "it will fail at runtime, and inside a guard that failure is "
                                   "silent"))
    return out, label


def run(repo: str = ".", scope: Scope | None = None, timeout: float = 120,
        min_runs: int = 3, history: str | None = None, execute: bool = True) -> Result:
    res = Result("health", unit="guard")
    scope = scope or Scope.load(repo, guard="health")
    guards = discover(repo, scope, counter=res)
    res.scanned = len(guards)

    # G1: discovering nothing where guards were DECLARED to live is this tool's own failure, not a
    # clean bill -- and so is a scope that resolved to no file at all. But a stranger's repository
    # that simply has no guards in it has nothing of this guard's kind, and failing there made the
    # documented `python -m guardset` exit 3 on every ordinary repository, which is the fastest way
    # to teach somebody to stop running it.
    if not guards:
        if scope.declared or res.in_scope == 0:
            res.findings.append(Finding(repo, None,
                                        "no guard discovered: nothing in scope mentions --selftest",
                                        "a health check that found no checkers has not confirmed "
                                        "health; widen health.include or check the scope"))
            return res
        return res.settle("no file in this repository answers --selftest, so there is no guard here "
                          "to health-check", by_nature=True)

    hist_path = os.path.join(repo, history or DEFAULT_HISTORY)
    if execute:
        for rel in guards:
            record = run_one(repo, rel, timeout)
            append_history(hist_path, record)
            if record["rc"] != 0:
                res.findings.append(Finding(rel, None,
                                            f"its --selftest exits {record['rc']}",
                                            record["error"]))
    else:
        res.notes.append("G2 did NOT run: execute=False, so no guard was exercised in this pass")

    records = load_history(hist_path)
    red, green = history_shapes(records, min_runs)
    # Only guards that still exist. A shape reported for a file that is no longer a guard is noise,
    # and the history is a per-machine log that outlives the files in it -- so a guard that has
    # VANISHED from discovery is reported separately, because that is information rather than noise.
    current = set(guards)
    gone = sorted({r["guard"] for r in records if isinstance(r.get("guard"), str)} - current)
    red = [g for g in red if g in current]
    green = [g for g in green if g in current]
    if gone:
        res.notes.append(f"{len(gone)} guard(s) in the history are no longer discovered: "
                         f"{', '.join(gone[:6])}" + ("..." if len(gone) > 6 else "")
                         + ". Removed on purpose, renamed, or dropped out of scope -- worth knowing "
                           "which.")
    for g in red:
        res.findings.append(Finding(g, None,
                                    f"has never passed in {min_runs}+ recorded runs",
                                    "a permanently red gate gets ignored, which is the same failure "
                                    "as one that never speaks"))
    if green:
        res.notes.append(f"{len(green)} guard(s) have never been anything but green over "
                         f"{min_runs}+ runs: {', '.join(green[:6])}"
                         + ("..." if len(green) > 6 else "")
                         + ". Normal for a healthy guard, and also the shape of one whose checks "
                           "cannot fail. Only you know which.")

    smell, bash_label = bash_smell(repo, guards)
    res.findings += smell
    res.notes.append(f"G4 judged shell guards against {bash_label}")
    return res


def _selftest() -> int:
    import tempfile
    ok = n = 0

    def case(name: str, cond: bool) -> None:
        nonlocal ok, n
        n += 1
        if cond:
            ok += 1
        else:
            print(f"  FAIL {name}")

    # How a file has to be invoked so its own imports work.
    with tempfile.TemporaryDirectory() as d:
        os.makedirs(os.path.join(d, "pkg"))
        open(os.path.join(d, "pkg", "__init__.py"), "w").close()
        open(os.path.join(d, "pkg", "m.py"), "w").close()
        open(os.path.join(d, "loose.py"), "w").close()
        case("a module inside a package is run with -m",
             module_invocation(d, "pkg/m.py")[1:] == ["-m", "pkg.m"])
        case("a loose script is run by path",
             module_invocation(d, "loose.py")[1].endswith("loose.py"))
        case("a shell guard is run with bash", module_invocation(d, "x.sh")[0] == "bash")

    # G1
    with tempfile.TemporaryDirectory() as d:
        case("discovering nothing is itself a finding",
             any("no guard discovered" in f.why for f in run(d, execute=False).findings))
        with open(os.path.join(d, "g.py"), "w", encoding="utf-8") as fh:
            fh.write("import sys\nif '--selftest' in sys.argv:\n    sys.exit(0)\n")
        with open(os.path.join(d, "plain.py"), "w", encoding="utf-8") as fh:
            fh.write("print('no selftest here')\n")
        with open(os.path.join(d, "prose.py"), "w", encoding="utf-8") as fh:
            fh.write('"""This module explains that guards carry a --selftest flag."""\n')
        found = discover(d)
        case("a file that answers --selftest is discovered", "g.py" in found)
        case("a file that does not is skipped", "plain.py" not in found)
        # Discovering by the bare string found this package's own __init__, whose docstring only
        # describes the convention; it then ran, did nothing, and read as permanently healthy.
        case("a file that only MENTIONS the flag is not a guard", "prose.py" not in found)
        case("a def selftest counts as answering",
             responds_to_selftest("def selftest():\n    return 0\n"))
        case("a prose mention does not",
             not responds_to_selftest("# pass --selftest to run it\n"))

        # G2
        with open(os.path.join(d, "bad.py"), "w", encoding="utf-8") as fh:
            fh.write("import sys\nif '--selftest' in sys.argv:\n"
                     "    sys.stderr.write('deliberate\\n')\n    sys.exit(1)\n")
        r = run(d, execute=True, history="h.jsonl")
        case("a failing guard is a finding", any("exits 1" in f.why for f in r.findings))
        case("and its message is carried", any("deliberate" in (f.detail or "") for f in r.findings))
        case("a passing guard is not a finding", not any(f.path == "g.py" for f in r.findings))
        # g.py and bad.py mention --selftest; plain.py does not.
        case("the denominator counts the guards discovered", r.scanned == 2)
        hist = load_history(os.path.join(d, "h.jsonl"))
        case("history is appended, one line per guard", len(hist) == 2)
        case("a record carries the exit code and a timestamp",
             all("rc" in x and "at" in x for x in hist))

        # G2 can be skipped, and says so
        r = run(d, execute=False, history="h.jsonl")
        case("G2 can be skipped", any("G2 did NOT run" in x for x in r.notes))

        # G3
        for _ in range(3):
            append_history(os.path.join(d, "h2.jsonl"), {"guard": "red.py", "rc": 1})
            append_history(os.path.join(d, "h2.jsonl"), {"guard": "grn.py", "rc": 0})
        append_history(os.path.join(d, "h2.jsonl"), {"guard": "mix.py", "rc": 0})
        append_history(os.path.join(d, "h2.jsonl"), {"guard": "mix.py", "rc": 1})
        append_history(os.path.join(d, "h2.jsonl"), {"guard": "mix.py", "rc": 0})
        red, green = history_shapes(load_history(os.path.join(d, "h2.jsonl")), min_runs=3)
        # And through run(), where a shape for a vanished guard must be reported as vanished.
        rv = run(d, execute=False, history="h2.jsonl")
        case("a guard in the history but not on disk is reported as gone",
             any("no longer discovered" in x for x in rv.notes))
        case("and is not reported as a red shape",
             not any("red.py" in f.path for f in rv.findings))
        case("a permanently red guard is found", red == ["red.py"])
        case("a permanently green guard is found", green == ["grn.py"])
        case("a guard that has done both is neither", "mix.py" not in red + green)
        case("too few runs is not a shape",
             history_shapes([{"guard": "x.py", "rc": 1}], min_runs=3) == ([], []))
        with open(os.path.join(d, "torn.jsonl"), "w", encoding="utf-8") as fh:
            fh.write('{"guard": "a.py", "rc": 0}\n{"guard": "b.py"\n')
        case("a torn last line does not stop the read", len(load_history(os.path.join(d, "torn.jsonl"))) == 1)

        # G4
        with open(os.path.join(d, "sh4.sh"), "w", encoding="utf-8") as fh:
            fh.write("#!/bin/bash\n# --selftest\nmapfile -t X < f\n")
        with open(os.path.join(d, "sh3.sh"), "w", encoding="utf-8") as fh:
            fh.write("#!/bin/bash\n# --selftest\nwhile read -r L; do echo $L; done < f\n")
        with open(os.path.join(d, "shc.sh"), "w", encoding="utf-8") as fh:
            fh.write("#!/bin/bash\n# --selftest\n# we used to call mapfile here\necho ok\n")
        # Forced on both branches, whatever bash this machine has.
        smell3, label3 = bash_smell(d, ["sh4.sh", "sh3.sh", "shc.sh"], ver=(3, 2))
        case("bash-4 syntax is caught when the bash is 3", any(f.path == "sh4.sh" for f in smell3))
        case("portable shell is not", not any(f.path == "sh3.sh" for f in smell3))
        case("a commented mention is not", not any(f.path == "shc.sh" for f in smell3))
        case("the message names the version it judged against", "3.2" in label3)
        smell5, label5 = bash_smell(d, ["sh4.sh", "sh3.sh", "shc.sh"], ver=(5, 2))
        case("the same syntax is fine when the bash is 5", smell5 == [])
        case("and the version is still named", "5.2" in label5)
        case("the real machine's bash is reported too",
             "bash" in bash_smell(d, [])[1] or "no bash" in bash_smell(d, [])[1])
        case("the bash it judged against is always named",
             "bash" in label3 and "bash" in label5)
        case("a comment in shell source is stripped",
             "mapfile" not in strip_sh_comments("# mapfile\necho ok\n"))
        case("a # inside quotes is not a comment",
             "#x" in strip_sh_comments("echo '#x'\n"))

    print(f"health selftest {ok}/{n} passed")
    return 0 if ok == n else 1


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    # argparse rather than `"--flag" in argv`: that spelling cannot tell a flag from a typo, so
    # `--help` printed a health report and a mistyped flag ran the guard over the wrong tree and
    # said `clean`. An invocation nobody can mistype is part of a guard being trustworthy.
    ap = argparse.ArgumentParser(prog="guardset.health", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--repo", default=".", help="repository root to check (default: .)")
    ap.add_argument("--timeout", type=float, default=120, help="seconds per guard")
    ap.add_argument("--min-runs", type=int, default=3,
                    help="runs of history before the never-failed shape is reported")
    ap.add_argument("--history", default=None, help="history file, relative to the repository")
    ap.add_argument("--no-execute", action="store_true",
                    help="discover and read history, but run nothing")
    ap.add_argument("--selftest", action="store_true", help="run this module's own checks")
    a = ap.parse_args(argv)
    if a.selftest:
        return _selftest()
    r = run(a.repo, timeout=a.timeout, min_runs=a.min_runs, history=a.history,
            execute=not a.no_execute)
    print(r.summary())
    for f in r.findings:
        print(f"  {f}")
    for note in r.notes:
        print(f"  note: {note}")
    return 1 if r.findings else 0


if __name__ == "__main__":
    sys.exit(main())
