"""reference_script -- can a script you committed still run?

reference-script:ok

(That standalone marker exempts this file from H1. It has to: the patterns it hunts appear in its
own docstring, in the regexes themselves, and in a selftest case for each rule. See file_exempt.)

Three executable files in one repository were found pointing at a session scratchpad that had been
deleted months earlier. One imported a module from the path it had lived at *before* it was committed,
so it had been unrunnable for nine versions while sitting in the directory looking like test coverage.
Another parsed all of its input, built both of its figures, and died on the first write, because its
output path was that same dead directory: all of the work and none of the result. None of the three was
found by a check. The first was hit by accident, and the other two by grepping for the prefix
afterwards.

Four checks. The first three are decidable and block; the fourth is reported and never blocks.

  H1  no session-scoped or machine-local path in LIVE CODE: a session scratchpad, a bare `/tmp/...`,
      somebody's Downloads folder, a macOS per-session temp directory. Each rule has an id and can
      be switched off per project (`{"reference_script": {"disable": ["tmp"]}}`), because a test
      writing to /tmp is common enough that flagging it everywhere gets the whole guard disabled
      instead. **Comments are exempt**, and
      that is deliberate -- a comment recording "this used to point at X" is the documentation you
      want, and treating it as a violation punishes writing the lesson down. Comments are removed by
      tokenising, not by a regex, so a path inside a string still counts and a `#` inside a string
      does not start a comment.
  H2  the file parses.
  H3  if the file ADVERTISES `--selftest`, running it must exit 0. A selftest that does not run is
      this same defect one level up. **Off by default**, because it executes the repository's own
      code: pass `--run-selftests` to turn it on, and the result says plainly when it did not run.
  S1  does the file expose `--selftest` at all. Reported only. A backlog of older files that predate
      the convention must not block everyone, or the guard gets switched off and then nothing is
      checked.

A file that does not parse keeps its paths reported rather than hidden: H2 says it is broken, and
suppressing H1 as well would mean a syntactically broken file could carry a dead path invisibly.
"""
from __future__ import annotations

import ast
import io
import os
import re
import subprocess
import sys
import tokenize

from .core import FILE_EXEMPT_WINDOW, Finding, file_exempt as _file_exempt, Result, Scope, tracked_files, selftest_only_main
from .diffread import staged_files

# (id, pattern, what it is). The id is what `guardset.json` names to switch a rule off:
#     {"reference_script": {"disable": ["tmp"]}}
# `tmp` is the one projects most often want off, because a test writing to /tmp is common practice
# even though `tempfile.mkdtemp()` is the portable form. Switching one rule off beats a noisy guard
# that somebody disables entirely, which is how a repository ends up with no check at all.
SESSION_PATTERNS = (
    ("scratchpad", re.compile(r"/private/tmp/claude-\d+/"), "a session scratchpad"),
    ("var_folders", re.compile(r"/(?:private/)?var/folders/"), "a macOS per-session temp directory"),
    ("tmp", re.compile(r"(?<![\w/])/tmp/(?!$)"), "a machine-local /tmp path"),
    ("personal_folder", re.compile(r"/(?:Users|home)/[^/\"'\s]+/(?:Downloads|Desktop|Documents)/"),
     "a personal folder"),
)
RULE_IDS = tuple(i for i, _, _ in SESSION_PATTERNS)

_ADVERTISES = re.compile(r"""['"]--selftest['"]|\bselftest\b""")
_MISSING_DEP = re.compile(r"ModuleNotFoundError|ImportError", re.I)
SCRIPT_SUFFIXES = (".py", ".sh", ".bash")


def strip_comments(src: str, path: str) -> str:
    """Source with comments removed, so H1 judges live code only.

    Tokenising rather than regex: `#` inside a string does not start a comment, and a path inside a
    string is live code. An unparseable file is returned unchanged -- H2 reports that, and hiding its
    paths too would let a broken file carry a dead one invisibly.
    """
    if path.endswith(".py"):
        try:
            toks = list(tokenize.generate_tokens(io.StringIO(src).readline))
        except (tokenize.TokenError, IndentationError, SyntaxError):
            return src
        return "".join(t.string for t in toks if t.type != tokenize.COMMENT)
    # Shell: drop a # that starts a word and is not inside single or double quotes.
    out = []
    for line in src.split("\n"):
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


MARKER = "reference-script:ok"


def file_exempt(path_or_src: str, is_source: bool = False) -> bool:
    """The shared rule from `core`, with this module's marker bound. Accepts a path or the source."""
    if is_source:
        return _file_exempt(path_or_src, MARKER)
    try:
        with open(path_or_src, encoding="utf-8", errors="ignore") as fh:
            head = "".join(next(fh, "") for _ in range(FILE_EXEMPT_WINDOW))
    except OSError:
        return True
    return _file_exempt(head, MARKER)






def _search_unmarked(live: str, pattern: re.Pattern, original: str):
    """(matched text, line number) for the first match on a line that does NOT carry the marker.

    Matched against the comment-stripped text but the marker is looked up in the ORIGINAL line,
    because the marker is usually written AS a comment and stripping removes it first. Joining the
    tokens keeps the newlines, so the two texts agree on line numbers.

    H1 exempted comments only, which is right for a path somebody wrote down as history -- but a
    guard's own fixtures have to be STRINGS, and a selftest proving this rule fires needs a session
    path in live code. Without a line marker the only escape was to delete the fixture, so the rule
    would have shipped untested. The canonical user of this marker is a test.
    """
    orig_lines = original.split("\n")
    for i, line in enumerate(live.split("\n"), 1):
        if i <= len(orig_lines) and MARKER in orig_lines[i - 1]:
            continue
        if MARKER in line:
            continue
        found = pattern.search(line)
        if found:
            return found.group(0), i
    return None


def check_source(src: str, path: str,
                 disable: frozenset[str] = frozenset()) -> tuple[list[Finding], list[Finding], bool]:
    """(hard, soft, advertises_selftest) for one file's source, without running anything."""
    hard: list[Finding] = []
    soft: list[Finding] = []
    live = strip_comments(src, path)

    for rule_id, pattern, what in SESSION_PATTERNS:
        if rule_id in disable:
            continue
        m = _search_unmarked(live, pattern, src)
        if m:
            matched, lineno = m
            hard.append(Finding(path, lineno, f"live code points at {what}",
                                f"{matched!r}; a comment recording an old path is exempt, and so "
                                f"is a line carrying `{MARKER}`"))
            break                       # one is enough to act on; the rest are the same defect

    if path.endswith(".py"):
        try:
            ast.parse(src)
        except SyntaxError as exc:
            hard.append(Finding(path, exc.lineno, f"does not parse: {exc.msg}"))

    advertises = bool(_ADVERTISES.search(src))
    if not advertises:
        soft.append(Finding(path, None, "exposes no --selftest",
                            "reported only: a backlog of older files must not block everyone"))
    return hard, soft, advertises


def run_selftest(full: str, path: str, timeout: float = 120) -> list[Finding]:
    """Run the file's own `--selftest`. Executes repository code, so the caller opts in."""
    exe = [sys.executable, full] if path.endswith(".py") else ["bash", full]
    try:
        p = subprocess.run(exe + ["--selftest"], capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return [Finding(path, None, f"advertises --selftest but it did not finish in {timeout:g}s")]
    except OSError as exc:
        return [Finding(path, None, f"advertises --selftest but could not be executed: {exc}")]
    if p.returncode == 0:
        return []
    noise = (p.stderr or "") + (p.stdout or "")
    if _MISSING_DEP.search(noise):
        # A missing third-party dependency is the environment's problem, not the file's.
        return []
    tail = (p.stderr or p.stdout or "").strip().split("\n")[-1][:160]
    return [Finding(path, None, f"advertises --selftest but it exits {p.returncode}", tail)]


def run(repo: str = ".", scope: Scope | None = None, staged_only: bool = False,
        run_selftests: bool = False, timeout: float = 120,
        disable: frozenset[str] | None = None) -> Result:
    scope = scope or Scope.load(repo, guard="reference_script")
    if disable is None:
        disable = frozenset()
        cfg = os.path.join(repo, "guardset.json")
        if os.path.isfile(cfg):
            import json
            with open(cfg, encoding="utf-8") as fh:
                section = (json.load(fh) or {}).get("reference_script", {})
            disable = frozenset(section.get("disable", ()) or ())
    unknown = sorted(disable - set(RULE_IDS))
    if unknown:
        raise ValueError(f"reference_script.disable names no such rule: {', '.join(unknown)}; "
                         f"known: {', '.join(RULE_IDS)}")
    paths = staged_files(repo) if staged_only else tracked_files(repo)
    res = Result("reference_script", unit="script")
    exempt = 0
    for rel in paths:
        if not scope.allows(rel):
            continue
        res.in_scope += 1
        if not rel.endswith(SCRIPT_SUFFIXES):
            continue
        full = os.path.join(repo, rel)
        if not os.path.isfile(full):
            continue
        try:
            with open(full, encoding="utf-8", errors="replace") as fh:
                src = fh.read()
        except OSError:
            continue
        if file_exempt(src, is_source=True):
            # NOT counted: the denominator says how much was actually read, and counting an exempt
            # file made a tree of nothing but exempt scripts report "clean over N scripts" having
            # checked none of them -- the exact shape the denominator rule exists to prevent.
            exempt += 1
            res.notes.append(f"{rel}: exempt from H1 by a standalone `{MARKER}`")
            hard, soft, advertises = [], [], bool(_ADVERTISES.search(src))
        else:
            res.scanned += 1
            hard, soft, advertises = check_source(src, rel, disable)
        res.findings += hard
        res.notes += [str(f) for f in soft]
        if advertises and run_selftests:
            res.findings += run_selftest(full, rel, timeout)
    if exempt:
        res.notes.append(f"{exempt} script(s) exempt by a standalone marker, not counted in the "
                         f"denominator")
    if disable:
        res.notes.append(f"rule(s) switched off in guardset.json: {', '.join(sorted(disable))}")
    if not run_selftests:
        res.notes.append("H3 did NOT run: --run-selftests was not given, so no script was executed "
                         "and 'advertises --selftest but it fails' was not checked")
    # `by_nature` in staged mode for the same reason as in `identifier`: a commit that stages no
    # script at all is an ordinary commit, and refusing it is an outage rather than a check.
    res.settle(("nothing staged" if staged_only else "no script in scope") + "; nothing was checked",
               by_nature=staged_only)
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

    def hard(src: str, path: str = "a.py") -> str:
        return " | ".join(f.why for f in check_source(src, path)[0])

    # H1 must fire on live code...
    case("a session scratchpad in live code is caught",
         "session scratchpad" in hard('P = "/private/tmp/claude-5' + '01/x/scratchpad/m.py"\n'))
    case("a bare /tmp path is caught", "/tmp" in hard('OUT = "/tmp/out.png"\n'))
    case("a Downloads folder is caught",
         "personal folder" in hard('P = "/Users/someone/Downloads/x.csv"\n'))
    case("a home Downloads folder is caught too",
         "personal folder" in hard('P = "/home/someone/Downloads/x.csv"\n'))
    case("a per-session temp directory is caught",
         "per-session" in hard('P = "/var/folders/ab/cd/T/x"\n'))
    case("the finding quotes what it matched", "'/tmp/" in str(check_source('x="/tmp/a"\n', "a.py")[0][0]))

    # ...and must NOT fire on a comment recording one, which is the documentation we want.
    case("the same path in a comment is exempt",
         hard('# used to read /private/tmp/claude-501/x/scratchpad/m.py\nP = "data/m.py"\n') == "")
    case("a trailing comment is exempt", hard('P = "data/m.py"  # was /tmp/old.png\n') == "")
    case("a # inside a string is not a comment",
         "/tmp" in hard('P = "/tmp/a#b.png"\n'))
    case("a path inside a docstring still counts",
         "/tmp" in hard('"""writes to /tmp/out.png"""\n'))

    # Shell comment stripping
    case("a shell comment is exempt",
         hard('# old: /tmp/x\nOUT=data/x\n', "a.sh") == "")
    case("a shell live path is caught", "/tmp" in hard('OUT=/tmp/x\n', "a.sh"))
    case("a # inside shell single quotes is not a comment",
         "/tmp" in hard("OUT='/tmp/a#b'\n", "a.sh"))

    # H2
    case("a file that does not parse is caught", "does not parse" in hard("def f(\n"))
    case("and its paths are still reported, not hidden",
         "/tmp" in hard('P = "/tmp/x"\ndef f(\n'))

    # S1 and advertising
    case("a file with no --selftest is reported softly",
         any("no --selftest" in f.why for f in check_source("print(1)\n", "a.py")[1]))
    case("and that is never a hard finding", check_source("print(1)\n", "a.py")[0] == [])
    case("advertising is detected from the flag string",
         check_source('if "--selftest" in sys.argv: pass\n', "a.py")[2] is True)
    case("advertising is detected from the word",
         check_source("def selftest(): return 0\n", "a.py")[2] is True)
    case("a clean file with a selftest has nothing to report",
         check_source('P="data/x"\nif "--selftest" in sys.argv: pass\n', "a.py")[0] == []
         and check_source('P="data/x"\nif "--selftest" in sys.argv: pass\n', "a.py")[1] == [])

    # H3, and the fact that it is off by default
    with tempfile.TemporaryDirectory() as d:
        good = os.path.join(d, "good.py")
        with open(good, "w", encoding="utf-8") as fh:
            fh.write("import sys\nif '--selftest' in sys.argv:\n    sys.exit(0)\n")
        bad = os.path.join(d, "bad.py")
        with open(bad, "w", encoding="utf-8") as fh:
            fh.write("import sys\nif '--selftest' in sys.argv:\n    print('nope')\n    sys.exit(1)\n")
        nodep = os.path.join(d, "nodep.py")
        with open(nodep, "w", encoding="utf-8") as fh:
            fh.write("import nonexistent_third_party_xyz\n")
        case("a passing selftest reports nothing", run_selftest(good, "good.py") == [])
        f = run_selftest(bad, "bad.py")
        case("a failing selftest is caught", f and "exits 1" in f[0].why)
        case("and the message carries its last line", f and "nope" in f[0].detail)
        case("a missing third-party dependency is not the file's fault",
             run_selftest(nodep, "nodep.py") == [])

        r = run(d)
        case("H3 is off by default", any("H3 did NOT run" in x for x in r.notes))
        case("so a failing selftest is not reported by default",
             not any("exits 1" in f.why for f in r.findings))
        r = run(d, run_selftests=True)
        case("and is reported once asked for",
             any("exits 1" in f.why for f in r.findings))
        case("the denominator counts the scripts", r.scanned == 3)

    case("a line carrying the marker is exempt",
         hard(f'P = "/tmp/x"  # {MARKER}\n') == "")
    case("and a line without it still fires", "/tmp" in hard('P = "/tmp/x"\n'))
    # The file-level form, which this module itself needs.
    case("a standalone marker in the first 20 lines exempts the file",
         file_exempt(f'"""a guard.\n{MARKER}\n"""\nP = "/tmp/x"\n', is_source=True))
    case("a marker beside content does not exempt the file",
         not file_exempt(f'P = "/tmp/x"  # {MARKER}\n', is_source=True))
    case("a marker past the first 20 lines does not either",
         not file_exempt("\n" * 25 + f"# {MARKER}\n", is_source=True))
    case("this module exempts itself",
         file_exempt(open(__file__, encoding="utf-8").read(), is_source=True))

    with tempfile.TemporaryDirectory() as d:
        with open(os.path.join(d, "all_exempt.py"), "w", encoding="utf-8") as fh:
            fh.write(f'"""a guard.\n{MARKER}\n"""\nP = "/tmp/x"\n')
        r = run(d)
        case("an exempt script is not counted in the denominator", r.scanned == 0)
        case("so a tree of exempt scripts is not applicable rather than clean",
             r.applicable is False)
        case("and the exemption is reported", any("exempt by a standalone" in x for x in r.notes))

    case("a disabled rule stops firing",
         check_source('OUT = "/tmp/x"\n', "a.py", disable=frozenset({"tmp"}))[0] == [])
    case("and the others keep firing",
         "personal folder" in " ".join(
             f.why for f in check_source('P = "/Users/x/Downloads/y"\n', "a.py",
                                         disable=frozenset({"tmp"}))[0]))
    with tempfile.TemporaryDirectory() as d:
        import json as _json
        with open(os.path.join(d, "guardset.json"), "w", encoding="utf-8") as fh:
            _json.dump({"reference_script": {"disable": ["nope"]}}, fh)
        try:
            run(d)
            case("an unknown rule id is refused", False)
        except ValueError as exc:
            case("an unknown rule id is refused", "no such rule" in str(exc))

    with tempfile.TemporaryDirectory() as d:
        r = run(d)
        case("an empty tree reports a zero denominator", r.scanned == 0)
        case("and says nothing was checked", any("nothing was checked" in x for x in r.notes))

    print(f"reference_script selftest {ok}/{n} passed")
    return 0 if ok == n else 1

def main(argv: list[str] | None = None) -> int:
    """`--selftest` is the one flag every module in this package answers to, so `health` can
    discover it and `reference_script` can insist it works."""
    argv = sys.argv[1:] if argv is None else argv
    return selftest_only_main(argv, _selftest, "reference_script")


if __name__ == "__main__":
    sys.exit(main())
