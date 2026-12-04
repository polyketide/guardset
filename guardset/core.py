"""core -- what every guard in this package shares: a scope, a result, and two rules about reporting.

**A guard that scanned nothing may not report clean.** Every check returns how many files or lines it
actually looked at, the runner refuses a zero denominator unless you pass `--allow-empty`, and the
count is printed next to the verdict. A pattern that silently stops matching, a scope that no longer
resolves, a directory that moved: all of them look exactly like a repository with no problems, and
that is the failure this rule exists to make impossible.

**A guard that found nothing and a guard that broke are different answers.** They are separated by
exit code -- 0 clean, 1 findings, 2 usage error, 3 the guard itself failed -- because a pre-commit
chain that reads any non-zero exit as "a violation" turns a crashed tool into a blocked commit with a
misleading message, and a chain that ignores non-zero turns it into silence.

Scope is configuration, never a built-in list of one repository's folders. `guardset.json` at the
repository root, if present, supplies `include`, `exclude` and `suffixes`; otherwise everything in the
repository is in scope except the usual machine-generated directories. The scripts this package came
from hard-coded their own layout, which is correct for one repository and wrong for anyone else's:
pointed at a different tree, every path test silently answered "out of scope" and the guards reported
clean on files they had never read.
"""
from __future__ import annotations

import fnmatch
import io
import json
import os
import tokenize
import sys
import subprocess
from dataclasses import dataclass, field

CONFIG_NAME = "guardset.json"

# Directories that are machine-generated or another tool's business. Excluded unless the config says
# otherwise; listed rather than guessed so the reason for each is reviewable.
DEFAULT_EXCLUDE = (
    ".git/*", ".hg/*", ".svn/*",
    ".venv/*", "venv/*", "env/*", "node_modules/*",
    "__pycache__/*", "*/__pycache__/*", "*.egg-info/*",
    ".pytest_cache/*", ".mypy_cache/*", ".ruff_cache/*", ".tox/*",
    "dist/*", "build/*", ".idea/*", ".vscode/*",
    # Somebody else's code, held to somebody else's conventions.
    "vendor/*", "third_party/*", "thirdparty/*", "external/*", "site-packages/*",
)

TEXT_SUFFIXES = frozenset({
    ".md", ".txt", ".rst", ".py", ".pyi", ".sh", ".bash", ".zsh", ".fish",
    ".json", ".jsonl", ".yaml", ".yml", ".toml", ".ini", ".cfg",
    ".csv", ".tsv", ".html", ".htm", ".css", ".js", ".ts", ".tsx", ".jsx",
    ".c", ".h", ".cpp", ".hpp", ".rs", ".go", ".java", ".rb", ".pl", ".r", ".sql",
    ".tex", ".bib", ".xml", ".svg", ".gitignore", ".env.example",
})

BINARY_SUFFIXES = frozenset({
    ".pdf", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".tiff", ".bmp", ".ico",
    ".zip", ".gz", ".bz2", ".xz", ".tar", ".7z", ".whl",
    ".docx", ".xlsx", ".pptx", ".doc", ".xls", ".ppt", ".odt",
    ".so", ".dylib", ".dll", ".exe", ".o", ".a", ".pyc", ".pyo",
    ".mp3", ".mp4", ".wav", ".mov", ".avi", ".ttf", ".otf", ".woff", ".woff2",
    ".sqlite", ".sqlite3", ".db", ".pkl", ".npy", ".npz", ".h5", ".parquet",
})


def _matches(path: str, pattern: str) -> bool:
    """One rule for include and exclude, so the two cannot drift apart.

    A pattern matches when fnmatch accepts the whole path, when it accepts any single path segment
    (so `__pycache__/*` catches a nested one), or when a trailing `*` is read as a prefix.
    """
    if fnmatch.fnmatch(path, pattern):
        return True
    if pattern.endswith("/*"):
        head = pattern[:-2]
        if path == head or path.startswith(head + "/") or f"/{head}/" in f"/{path}":
            return True
    if pattern.endswith("*") and path.startswith(pattern[:-1]):
        return True
    return any(fnmatch.fnmatch(seg, pattern) for seg in path.split("/"))


@dataclass(frozen=True)
class Scope:
    """Which paths a guard may look at. Empty `include` means everything not excluded."""

    include: tuple[str, ...] = ()
    exclude: tuple[str, ...] = DEFAULT_EXCLUDE
    suffixes: frozenset[str] | None = None        # None: any suffix this guard accepts
    # True when a `guardset.json` named an `include` -- the owner said where to look. It separates
    # "nothing is here" from "nothing is where you SAID it would be", which `health` needs: finding
    # no guard under a declared include is a broken declaration, while finding none in a repository
    # that never claimed to have any is simply a repository without guards.
    declared: bool = False

    def allows(self, path: str) -> bool:
        # removeprefix, not lstrip: `lstrip("./")` strips a CHARACTER SET, so it turned
        # ".git/config" into "git/config" and every ".git/*" exclusion stopped matching -- the
        # guards would then have read the repository's own metadata as source. Caught by the
        # selftest below, which is why that case is pinned.
        p = path.replace(os.sep, "/")
        while p.startswith("./"):
            p = p[2:]
        if any(_matches(p, pat) for pat in self.exclude):
            return False
        if self.suffixes is not None and os.path.splitext(p)[1].lower() not in self.suffixes:
            return False
        if not self.include:
            return True
        return any(_matches(p, pat) for pat in self.include)

    @classmethod
    def load(cls, repo: str = ".", guard: str | None = None) -> "Scope":
        """Read `guardset.json` if it is there. A guard's own section overrides the top level.

        A config file that exists but cannot be parsed raises: a scope silently falling back to the
        default is how a guard comes to read a different set of files than its owner believes.
        """
        path = os.path.join(repo, CONFIG_NAME)
        data: dict = {}
        if os.path.isfile(path):
            with open(path, encoding="utf-8") as fh:
                try:
                    data = json.load(fh)
                except json.JSONDecodeError as exc:
                    raise ValueError(f"{CONFIG_NAME} is not valid JSON: {exc}") from exc
            if not isinstance(data, dict):
                raise ValueError(f"{CONFIG_NAME} must hold a JSON object")
        section = dict(data)
        if guard and isinstance(data.get(guard), dict):
            section.update(data[guard])
        sfx = section.get("suffixes")
        return cls(
            include=tuple(section.get("include", ()) or ()),
            declared=bool(section.get("include")),
            exclude=tuple(section.get("exclude", DEFAULT_EXCLUDE) or DEFAULT_EXCLUDE),
            suffixes=frozenset(s.lower() for s in sfx) if sfx else None,
        )


@dataclass
class Finding:
    """One thing a guard objects to. `path` and `line` locate it; `why` is said to a person."""

    path: str
    line: int | None
    why: str
    detail: str = ""

    def __str__(self) -> str:
        where = f"{self.path}:{self.line}" if self.line else self.path
        return f"{where}: {self.why}" + (f"  {self.detail}" if self.detail else "")


@dataclass
class Result:
    """What a guard reports: what it objected to, and how much it actually looked at.

    `scanned` is not decoration. A guard reporting no findings over a denominator of zero has not
    said the repository is clean; it has said it did not look, and the runner treats the two
    differently.
    """

    guard: str
    findings: list[Finding] = field(default_factory=list)
    scanned: int = 0
    unit: str = "file"
    notes: list[str] = field(default_factory=list)
    # Files the SCOPE resolved to, which is a different number from `scanned`: a guard whose subject
    # is a kind of file (a test file, a script) walks the whole scope and reads the few that are its
    # own. Keeping the two apart is what lets "nothing to do here" be told from "the scope stopped
    # resolving", which otherwise look identical -- both end with scanned == 0.
    in_scope: int = 0
    # False when the guard had nothing to work with BY NATURE rather than by accident: no test file in
    # a repository full of other files, a term list that was never configured, a deletion-only commit.
    # Set it through `settle()` rather than by hand, so the distinction is decided in one place. A
    # scope that silently stopped resolving is NOT this, and must still fail: the runner refuses a zero
    # denominator, and reading the two as one is how that rule gets switched off by accident. The first
    # version had no distinction at all and failed the documented quickstart on any repository without
    # a term list; the second collapsed them the other way and took the headline rule down with it.
    applicable: bool = True

    def settle(self, nothing_of_my_kind: str, *, by_nature: bool = False) -> "Result":
        """Decide, once, whether a zero `scanned` is "nothing to do" or "the scope broke".

        `by_nature` is for a guard whose subject is not a file in the tree at all -- a term list that
        was never configured, a staged set that is empty. Everything else is judged by the scope: if
        the scope resolved to files and none of them were this guard's kind, there was nothing to do;
        if it resolved to nothing, that is the alarm and the guard stays applicable so the runner
        fails. Either way the note is appended, so "it did not look" is never silent.
        """
        if self.scanned:
            return self
        self.notes.append(nothing_of_my_kind)
        # The only case that stays applicable -- and so fails the run -- is a scope that resolved to
        # no file whatsoever. Having walked real files and found none of this guard's kind is the
        # ordinary "nothing to do", and so is a subject that is not a file at all (`by_nature`).
        broken_scope = not by_nature and self.in_scope == 0
        self.applicable = broken_scope
        if broken_scope:
            self.notes.append("the scope resolved to no file at all, which is not the same as having "
                              "nothing to check; treating it as a broken scope, not a clean bill")
        return self

    @property
    def clean(self) -> bool:
        return not self.findings

    def summary(self) -> str:
        n = len(self.findings)
        head = f"{self.guard}: {'clean' if not n else f'{n} finding(s)'}"
        if not self.applicable:
            return f"{self.guard}: not applicable here"
        return f"{head} over {self.scanned} {self.unit}{'' if self.scanned == 1 else 's'}"


# Comment punctuation and whitespace, removed to decide whether a line holds NOTHING but a marker.
_COMMENTISH = str.maketrans("", "", "#/*<>!-=\"' \t\r\n")


# The package's exit-code contract. It lives here rather than in `runner` because `core` is what
# every module imports; a module that needed the usage code had to hard-code a 2 before this.
EXIT_CLEAN, EXIT_FINDINGS, EXIT_USAGE, EXIT_BROKEN = 0, 1, 2, 3

def selftest_only_main(argv, selftest, module: str) -> int:
    """`main` for a module whose only option is `--selftest`: five of them had a copy each.

    Two defects came with the copies. The usage line was built from `__name__`, which is
    `"__main__"` under `python -m`, so the message a mistyped flag produced named a module that does
    not exist. And `--help` was answered with that usage on stderr and exit 2 -- a usage ERROR for
    the one flag whose whole purpose is to be safe to try. `module` is passed explicitly because the
    only way to know a module's import name from inside it is to be told.
    """
    usage = (f"usage: python -m guardset.{module} --selftest\n"
             f"       python -m guardset {module}   (to run it over a repository)")
    if "--help" in argv or "-h" in argv:
        print(usage)
        return 0
    if "--selftest" in argv or not argv:
        return selftest()
    print(usage, file=sys.stderr)
    return EXIT_USAGE

FILE_EXEMPT_WINDOW = 20


def file_exempt(src: str, marker: str) -> bool:
    """True when one of the first `FILE_EXEMPT_WINDOW` lines holds NOTHING but `marker`.

    Standalone, not merely present. Writing a marker beside one offending value in a header would
    otherwise take the whole file out of scope: the broadest escape reachable by the narrowest-looking
    edit. A line that carries the marker alongside content is a LINE exemption for that line.

    One implementation, used by every guard here, because three guards had three subtly different
    answers to the same question -- one exempted a file for any marker in the window, two required it
    to stand alone -- and an escape whose meaning depends on which guard is asking is not an escape
    anyone can reason about. The window is small on purpose, so a marker cannot hide deep in a file.
    """
    for line in src.split("\n")[:FILE_EXEMPT_WINDOW]:
        if marker in line and not line.replace(marker, "").translate(_COMMENTISH):
            return True
    return False


def tracked_files(repo: str = ".") -> list[str]:
    """Files git knows about, which is a better default than walking the tree.

    Falls back to a walk when git lists nothing, so the guards also work on a plain folder and on a
    repository whose index is empty. The fallback is silent, and that is a known limitation rather
    than a feature: in a fresh repository with nothing committed, untracked files are scanned and
    nothing says so. `walked_instead()` answers the question for a caller that wants to say.
    """
    r = subprocess.run(["git", "-C", repo, "ls-files", "-z"], capture_output=True)
    if r.returncode == 0:
        out = [p for p in r.stdout.decode("utf-8", "replace").split("\0") if p]
        if out:
            return out
    found: list[str] = []
    for root, dirs, files in os.walk(repo):
        dirs[:] = [d for d in dirs if d not in {".git", ".venv", "node_modules", "__pycache__"}]
        for fn in files:
            found.append(os.path.relpath(os.path.join(root, fn), repo).replace(os.sep, "/"))
    return sorted(found)


def strip_py_comments(src: str) -> str:
    """Python source with comment text blanked out, everything else byte-identical.

    Blanked by POSITION rather than rebuilt from tokens. Joining `token.string` values drops the
    whitespace between tokens, so `def test_a` came back as `deftest_a` and every pattern that
    expected a space stopped matching -- a stripper that silently rewrites the code it hands on is
    worse than no stripper, because the guard then judges text nobody wrote. An unparseable file is
    returned unchanged: a caller that also checks syntax will say so, and hiding its content would
    let a broken file carry anything invisibly.
    """
    try:
        toks = list(tokenize.generate_tokens(io.StringIO(src).readline))
    except (tokenize.TokenError, IndentationError, SyntaxError):
        return src
    lines = src.split("\n")
    for tok in toks:
        if tok.type != tokenize.COMMENT:
            continue
        row = tok.start[0] - 1
        if row != tok.end[0] - 1 or row >= len(lines):
            continue
        line = lines[row]
        lines[row] = line[:tok.start[1]] + " " * (tok.end[1] - tok.start[1]) + line[tok.end[1]:]
    return "\n".join(lines)


def strip_sh_comments(src: str) -> str:
    """Shell source with comments removed. A `#` inside single or double quotes is not a comment."""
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


def walked_instead(repo: str = ".") -> bool:
    """True when `tracked_files` fell back to walking rather than asking git."""
    r = subprocess.run(["git", "-C", repo, "ls-files", "-z"], capture_output=True)
    return r.returncode != 0 or not [p for p in r.stdout.decode("utf-8", "replace").split("\0") if p]


def is_probably_text(path: str) -> bool:
    """Suffix first, then a NUL-byte probe, because an extension is a hint and not a guarantee."""
    ext = os.path.splitext(path)[1].lower()
    if ext in BINARY_SUFFIXES:
        return False
    if ext in TEXT_SUFFIXES:
        return True
    try:
        with open(path, "rb") as fh:
            return b"\0" not in fh.read(8192)
    except OSError:
        return False


def _selftest() -> int:
    import json as _json
    import tempfile
    ok = n = 0

    def case(name: str, cond: bool) -> None:
        nonlocal ok, n
        n += 1
        if cond:
            ok += 1
        else:
            print(f"  FAIL {name}")

    s = Scope()
    case("an ordinary source file is in scope", s.allows("scripts/x.py"))
    # The lstrip defect: a dot directory must stay excluded.
    case(".git is excluded", not s.allows(".git/config"))
    case(".git is excluded with a ./ prefix", not s.allows("./.git/config"))
    case("a nested .git is excluded", not s.allows("vendor/.git/config"))
    for p in (".venv/lib/x.py", "node_modules/a/b.js", "pkg/__pycache__/x.pyc", "dist/w.whl",
              ".pytest_cache/v/x", "build/lib/x.py", "x.egg-info/PKG-INFO"):
        case(f"{p.split('/')[0]} is excluded", not s.allows(p))
    case("a file merely NAMED like an excluded dir is still in scope", s.allows("docs/build.md"))
    for p_ in ("vendor/lib/test_x.py", "third_party/a/b.py", "external/x/y.py"):
        case(f"{p_.split('/')[0]} is excluded", not s.allows(p_))

    inc = Scope(include=("docs/*", "README.md"))
    case("include allows what it names", inc.allows("docs/a/b.md") and inc.allows("README.md"))
    case("include blocks what it does not", not inc.allows("src/a.py"))
    case("include still respects exclude", not inc.allows("docs/.git/config"))

    sfx = Scope(suffixes=frozenset({".md"}))
    case("a suffix filter keeps .md", sfx.allows("a.md"))
    case("a suffix filter drops .py", not sfx.allows("a.py"))

    with tempfile.TemporaryDirectory() as d:
        case("no config file gives the defaults", Scope.load(d).exclude == DEFAULT_EXCLUDE)
        with open(os.path.join(d, CONFIG_NAME), "w", encoding="utf-8") as fh:
            _json.dump({"include": ["docs/*"], "identifier": {"include": ["public/*"]}}, fh)
        case("a config file is read", Scope.load(d).include == ("docs/*",))
        case("a guard's own section overrides the top level",
             Scope.load(d, guard="identifier").include == ("public/*",))
        case("a guard with no section falls back to the top level",
             Scope.load(d, guard="ck_dud").include == ("docs/*",))
        with open(os.path.join(d, CONFIG_NAME), "w", encoding="utf-8") as fh:
            fh.write("{not json")
        try:
            Scope.load(d)
            case("a broken config raises rather than silently defaulting", False)
        except ValueError as exc:
            case("a broken config raises rather than silently defaulting", "not valid JSON" in str(exc))

    case("a standalone marker exempts a file", file_exempt('# keep:ok\nbody\n', "keep:ok"))
    case("in a comment with punctuation too", file_exempt('<!-- keep:ok -->\nbody\n', "keep:ok"))
    case("inside a docstring line of its own", file_exempt('"""keep:ok"""\nbody\n', "keep:ok"))
    case("a marker beside content does not", not file_exempt('x = 1  # keep:ok\n', "keep:ok"))
    case("nor does one past the window",
         not file_exempt("\n" * (FILE_EXEMPT_WINDOW + 2) + "# keep:ok\n", "keep:ok"))
    case("nor an absent marker", not file_exempt("body\n", "keep:ok"))

    r = Result("demo", [Finding("a.md", 3, "why")], scanned=2)
    case("a finding reads as path:line", str(r.findings[0]) == "a.md:3: why")
    case("a finding without a line reads as the path", str(Finding("a.md", None, "why")) == "a.md: why")
    case("the summary carries the denominator", "over 2 files" in r.summary())
    case("one file is not pluralised", "over 1 file" in Result("d", scanned=1).summary())
    case("clean is about findings, not the denominator", Result("d", scanned=0).clean is True)
    case("a guard with nothing to work with says so",
         "not applicable" in Result("d", scanned=0, applicable=False).summary())
    case("and an applicable guard still shows its denominator",
         "over 0 files" in Result("d", scanned=0).summary())

    case("a plain folder is walked, not asked", walked_instead(tempfile.mkdtemp()))
    # The stripper must not rewrite the code it hands on.
    src = "def test_a(checker):\n    checker.expect(1, 1)  # note\n"
    out = strip_py_comments(src)
    case("stripping a comment keeps every other byte",
         out == "def test_a(checker):\n    checker.expect(1, 1)        \n")
    case("the spacing between tokens survives", "def test_a" in out)
    case("a # inside a string is not a comment",
         strip_py_comments('P = "a#b"\n') == 'P = "a#b"\n')
    case("an unparseable file comes back unchanged", strip_py_comments("def f(\n") == "def f(\n")
    case("shell comments go", "mapfile" not in strip_sh_comments("# mapfile\necho ok\n"))
    case("a # inside shell quotes stays", "#x" in strip_sh_comments("echo '#x'\n"))
    case("a binary suffix is not text", not is_probably_text("a.png"))
    case("a text suffix is text", is_probably_text("a.md"))

    print(f"core selftest {ok}/{n} passed")
    return 0 if ok == n else 1

def main(argv: list[str] | None = None) -> int:
    """`--selftest` is the one flag every module in this package answers to, so `health` can
    discover it and `reference_script` can insist it works."""
    argv = sys.argv[1:] if argv is None else argv
    return selftest_only_main(argv, _selftest, "core")


if __name__ == "__main__":
    sys.exit(main())
