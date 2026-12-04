"""diffread -- read a `git diff -U0` by POSITION, not by guessing which lines are headers.

Every guard that judges only what a commit ADDS needs the same two readers, and both are easy to get
subtly wrong in the same way. In one file's `git diff -U0` output, each line before the first `@@` is
header (`diff --git`, `index`, `---`, `+++`, mode and rename lines), and after it every line starting
with `+` is an added line, whatever its own text says.

Telling the header apart by text instead -- `not line.startswith("+++")` -- skips any added line whose
own text begins with `++`, and the running line number with it, so every later finding in that hunk is
reported one line early. Reading by position cannot make that mistake.

Split on "\\n" only. `str.splitlines()` also breaks at a form feed, at U+2028 and at U+0085, which git
keeps *inside* a line, so using it silently renumbers everything after such a character -- and a guard
that hunts invisible characters is exactly the one that will meet them.

Why this is a shared module here, when the scripts it came from each carried their own copy: those run
as standalone files in a pre-commit chain that treats a non-zero exit as "the guard found something",
so a shared import that failed would have read as a violation rather than as a broken tool. Inside an
installed package the import either works or raises at startup, and `guardset.runner` keeps the two
cases apart by exit code (findings 1, internal error 3). The duplication was a correct answer to a
different shape, not something the originals got wrong.
"""
from __future__ import annotations

import sys
import re
import subprocess

from .core import selftest_only_main

_HUNK = re.compile(r"@@ -\d+(?:,\d+)? \+(\d+)")


def added_lines(diff: str) -> list[tuple[int, str]]:
    """[(line number in the new file, text)] for every added line in ONE file's diff."""
    out: list[tuple[int, str]] = []
    lineno, in_hunks = 0, False
    for line in diff.split("\n"):
        if line.startswith("@@"):
            in_hunks = True
            m = _HUNK.match(line)
            if m:
                lineno = int(m.group(1))
        elif in_hunks and line.startswith("+"):
            out.append((lineno, line[1:]))
            lineno += 1
        elif in_hunks and line.startswith(" "):
            # A context line starts with exactly one space and occupies a line in the new file, so the
            # count has to advance past it. Only a leading space: git also emits
            # `\ No newline at end of file`, which occupies no line, and treating anything that is
            # not "-" as context shifted every later finding by one when a file lacked its final
            # newline. With -U0 there are no context lines at all, which is why the scripts this came
            # from never met either case.
            lineno += 1
    return out


def removed_lines(diff: str) -> list[str]:
    """[text] for every removed line in ONE file's diff, read by position for the same reason."""
    out: list[str] = []
    in_hunks = False
    for line in diff.split("\n"):
        if line.startswith("@@"):
            in_hunks = True
        elif in_hunks and line.startswith("-"):
            out.append(line[1:])
    return out


ADDED_SIDE = "ACMRT"      # anything that exists after the commit and can carry an added line
REMOVED_SIDE = "MDRT"     # anything whose content went away, including the source of a rename


def staged_files(repo: str = ".", filters: str = ADDED_SIDE) -> list[str]:
    """Paths staged for commit, by git's --diff-filter.

    The default includes **R**: a RENAMED path was missing from the first version, which filtered on
    "ACM". Git reports a rename as one R entry, so a file that was moved and edited in the same
    commit appeared in no list at all and its added lines were never read. Measured: an embargoed
    term and a personal email address both reached a commit that way, and because another modified
    file supplied a non-zero denominator, the zero-denominator rule did not catch it either. T is
    there for the same reason: a type change keeps the path and changes the content.
    """
    r = subprocess.run(["git", "-C", repo, "diff", "--cached", "--name-only",
                        f"--diff-filter={filters}"], capture_output=True)
    return [p for p in r.stdout.decode("utf-8", "replace").split("\n") if p]


def staged_diff(path: str, repo: str = ".") -> str:
    """One staged file's `git diff -U0`, decoded strictly.

    Read as BYTES and decoded here rather than with `text=True`: a staged file that is not UTF-8 made
    the original scripts raise `UnicodeDecodeError`, which their hook read as a violation and which
    blocked the commit for a reason that had nothing to do with what the guard checks.
    """
    r = subprocess.run(["git", "-C", repo, "diff", "--cached", "-U0", "--", path],
                       capture_output=True)
    return r.stdout.decode("utf-8", "replace")


def _selftest() -> int:
    ok = n = 0

    def case(name: str, cond: bool) -> None:
        nonlocal ok, n
        n += 1
        if cond:
            ok += 1
        else:
            print(f"  FAIL {name}")

    d = ("diff --git a/f.py b/f.py\nindex 1..2 100644\n--- a/f.py\n+++ b/f.py\n"
         "@@ -1,0 +5,2 @@\n+first\n+second\n")
    case("added lines carry their new-file line numbers", added_lines(d) == [(5, "first"), (6, "second")])
    case("the +++ header is not read as an added line",
         "+ b/f.py" not in [t for _, t in added_lines(d)])

    # The defect reading by text instead of position produces: an added line whose own text starts
    # with "++" must still be counted, and must not shift what follows.
    d2 = ("diff --git a/f.md b/f.md\nindex 1..2 100644\n--- a/f.md\n+++ b/f.md\n"
          "@@ -1,0 +10,2 @@\n+++ a heading in the content\n+after\n")
    case("an added line beginning with ++ is counted", len(added_lines(d2)) == 2)
    case("and does not shift the next line's number", added_lines(d2)[1][0] == 11)

    d3 = ("diff --git a/f.md b/f.md\n--- a/f.md\n+++ b/f.md\n"
          "@@ -1,2 +1,2 @@\n-gone\n+arrived\n")
    case("removed lines are read", removed_lines(d3) == ["gone"])
    case("the --- header is not read as a removed line", "- a/f.md" not in removed_lines(d3))
    case("added and removed are separated", added_lines(d3) == [(1, "arrived")])

    # A context line occupies a line in the new file, so the numbering has to advance past it.
    d4 = ("diff --git a/f.md b/f.md\n--- a/f.md\n+++ b/f.md\n"
          "@@ -1,3 +1,4 @@\n context\n+added\n")
    case("a context line advances the line number", added_lines(d4) == [(2, "added")])

    # splitlines() would break at these; split("\n") must not.
    for ch, label in (("\x0c", "form feed"), (" ", "line separator"), ("\u0085", "NEL")):  # script-mix:ok
        d5 = (f"diff --git a/f.md b/f.md\n--- a/f.md\n+++ b/f.md\n"
              f"@@ -1,0 +1,2 @@\n+before{ch}after\n+next\n")
        got = added_lines(d5)
        case(f"a {label} inside a line does not renumber", got == [(1, f"before{ch}after"), (2, "next")])

    d6 = ("diff --git a/f b/f\n--- a/f\n+++ b/f\n@@ -1,0 +1,2 @@\n+one\n"
          "\\ No newline at end of file\n+two\n")
    case("the no-newline marker occupies no line", added_lines(d6) == [(1, "one"), (2, "two")])
    case("a no-newline marker is not read as removed", removed_lines(d6) == [])

    case("the added side includes renames", "R" in ADDED_SIDE)
    case("the removed side includes renames and deletions",
         "R" in REMOVED_SIDE and "D" in REMOVED_SIDE)
    case("the added side does not include plain deletions", "D" not in ADDED_SIDE)

    case("an empty diff yields nothing", added_lines("") == [] and removed_lines("") == [])
    case("a diff with no hunk yields nothing",
         added_lines("diff --git a/f b/f\n+++ b/f\n") == [])

    print(f"diffread selftest {ok}/{n} passed")
    return 0 if ok == n else 1

def main(argv: list[str] | None = None) -> int:
    """`--selftest` is the one flag every module in this package answers to, so `health` can
    discover it and `reference_script` can insist it works."""
    argv = sys.argv[1:] if argv is None else argv
    return selftest_only_main(argv, _selftest, "diffread")


if __name__ == "__main__":
    sys.exit(main())
