"""private_terms -- terms you are not ready to publish, in a file that is heading out.

A name, a codename, an unpublished construct, a collaborator's project: things no pattern can
recognise, because the only thing wrong with them is that they are yours and not yet public. The guard
takes a list and looks for it. The list is the part that matters, and it is the part this package
deliberately does not ship: there is no default, and the terms live wherever you keep secrets.

**With no list, this guard reports a denominator of ZERO rather than a clean bill.** It cannot do its
job without one, and a check that says "clean" when it has nothing to check for is how a term reaches
a public repository with a green tick beside it. Point `private_terms.terms_file` in `guardset.json` at
a file (one term per line, `#` comments ignored) that your `.gitignore` excludes.

**A pure move is read as a move, not as an addition.** The usual mode judges only what a commit ADDS,
which is right: a backlog in files nobody is touching must not block a commit that has nothing to do
with it. But moving a block of text from one file to another, byte for byte, shows up in git as
removals in one place and additions in another, and judging additions alone refuses a change that
introduces nothing. So an added line carrying a term is excused when the identical line is removed
from an in-scope file in the same staged diff. Four limits keep that from becoming a hole:

  * one removal excuses one addition, so pasting the same line twice is still caught once;
  * a near-copy is not a move -- the comparison is byte for byte;
  * a line removed from an OUT-of-scope file excuses nothing, or a term could be laundered from an
    unscreened file into a screened one;
  * the archive scan (`scan_archive`) is unaffected and still reads every line of every member.

Matching is whole-word by default, with one deliberate asymmetry: the right-hand boundary forbids a
letter rather than any word character, so a codename carrying a version or batch suffix (`halcyn2`,
`halcyn-1`) is still that codename. An inflected form (`halcyns`) is not matched -- give it its own
line, or switch the list to `substring` mode, where breadth is the point.

The marker `private:ok` on a line exempts it, for a term that has become public. A standalone marker
in the first 20 lines exempts the file, in staged mode as well as whole-file mode.
"""
from __future__ import annotations

import os
import re
import sys
import zipfile
from collections import Counter

from .core import FILE_EXEMPT_WINDOW, Finding, file_exempt as _file_exempt, Result, Scope, is_probably_text, tracked_files, selftest_only_main
from .diffread import (REMOVED_SIDE, added_lines, removed_lines, staged_diff,
                       staged_files)

MARKER = "private:ok"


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


def load_terms(path: str) -> list[str]:
    """One term per line; blank lines and `#` comments ignored. Missing file raises."""
    with open(path, encoding="utf-8") as fh:
        out = []
        for line in fh:
            line = line.split("#", 1)[0].strip()
            if line:
                out.append(line)
    return out


def _compiled(terms: list[str], whole_word: bool) -> list[tuple[str, re.Pattern]]:
    """Each term as a pattern. Whole-word by default, because a substring match on a short term is
    how a four-letter token in a sibling of this package came to be flagged inside an ordinary
    English word: the pattern matched a shape, not a meaning. Set `private_terms.substring` for codenames, where breadth is the point."""
    out = []
    for t in terms:
        if whole_word and re.match(r"^\w", t) and re.search(r"\w$", t):
            # The right boundary forbids a LETTER, not a word character, so a codename with a
            # version or batch suffix is still the same codename: `zymotrope2` and `zymotrope-1`
            # match, `azymotrope` does not. With `(?!\w)` the suffixed form walked straight past the
            # list. An inflection (`zymotropes`) still needs its own entry or `substring` mode, and
            # the docstring says so rather than implying the rule is tighter than it is.
            out.append((t, re.compile(r"(?<![A-Za-z])" + re.escape(t) + r"(?![A-Za-z])", re.I)))
        else:
            out.append((t, re.compile(re.escape(t), re.I)))
    return out


def scan_line(text: str, patterns: list[tuple[str, re.Pattern]]) -> list[str]:
    """The terms present on this line. A line carrying the marker is exempt."""
    if MARKER in text:
        return []
    return [t for t, rx in patterns if rx.search(text)]




def split_moved(hits: list[tuple[str, int, str, str]],
                removed: list[str]) -> tuple[list, list]:
    """(blocking, moved). A hit is MOVED when its exact line was removed from an in-scope file.

    One removal excuses at most one addition, so the same line pasted twice still blocks once.
    """
    pool = Counter(removed)
    blocking, moved = [], []
    for hit in hits:
        line = hit[-1]
        if pool[line] > 0:
            pool[line] -= 1
            moved.append(hit)
        else:
            blocking.append(hit)
    return blocking, moved


def run(repo: str = ".", scope: Scope | None = None, staged_only: bool = True,
        terms: list[str] | None = None, whole_word: bool = True) -> Result:
    scope = scope or Scope.load(repo, guard="private_terms")
    res = Result("private_terms", unit="line" if staged_only else "file")

    if terms is None:
        terms_file = ""
        cfg = os.path.join(repo, "guardset.json")
        if os.path.isfile(cfg):
            import json
            with open(cfg, encoding="utf-8") as fh:
                section = (json.load(fh) or {}).get("private_terms", {})
            terms_file = section.get("terms_file", "") or ""
            whole_word = not section.get("substring", False)
        if not terms_file:
            res.notes.append("no private_terms.terms_file configured, so NOTHING was checked. "
                             "This guard cannot work without a list; it is reported as not "
                             "applicable rather than clean, and rather than failing a commit that "
                             "never asked for it.")
            res.applicable = False
            return res
        full = terms_file if os.path.isabs(terms_file) else os.path.join(repo, terms_file)
        try:
            terms = load_terms(full)
        except OSError as exc:
            raise ValueError(f"private_terms.terms_file {terms_file!r} cannot be read: {exc}. A "
                             f"missing list must not read as 'nothing to hide'.") from exc
    if not terms:
        res.notes.append("the term list is empty, so NOTHING was checked; not applicable rather "
                         "than clean")
        res.applicable = False
        return res

    patterns = _compiled(terms, whole_word)

    if staged_only:
        hits: list[tuple[str, int, str, str]] = []
        removed: list[str] = []
        for rel in staged_files(repo, filters=REMOVED_SIDE):
            if scope.allows(rel):
                removed += removed_lines(staged_diff(rel, repo))
        for rel in staged_files(repo):
            if not scope.allows(rel):
                continue
            res.in_scope += 1
            full = os.path.join(repo, rel)
            if os.path.isfile(full) and file_exempt(full):
                res.notes.append(f"{rel}: exempt by a standalone `{MARKER}`")
                continue
            for lineno, text in added_lines(staged_diff(rel, repo)):
                res.scanned += 1
                for term in scan_line(text, patterns):
                    hits.append((rel, lineno, term, text))
        blocking, moved = split_moved(hits, removed)
        for rel, lineno, term, _ in blocking:
            res.findings.append(Finding(rel, lineno, "an embargoed term was added",
                                        "append `private:ok` only if the term has become public"))
        if moved:
            res.notes.append(f"{len(moved)} line(s) carrying a term are MOVED, not added (the same "
                             f"line was removed from an in-scope file in this diff); not blocking")
    else:
        for rel in tracked_files(repo):
            full = os.path.join(repo, rel)
            if not scope.allows(rel):
                continue
            res.in_scope += 1
            if not is_probably_text(full) or file_exempt(full):
                continue
            try:
                with open(full, encoding="utf-8", errors="ignore") as fh:
                    text = fh.read()
            except OSError:
                continue
            res.scanned += 1
            for n, line in enumerate(text.split("\n"), 1):
                for term in scan_line(line, patterns):
                    res.findings.append(Finding(rel, n, "an embargoed term is present"))
    return res.settle(("nothing staged" if staged_only else "no text file in scope")
                      + "; nothing was checked", by_nature=staged_only)


def scan_archive(path: str, terms: list[str], whole_word: bool = True) -> Result:
    """Every line of every text member of a zip, before it goes anywhere.

    The last gate before an upload, and deliberately not diff-based: what leaves is the whole file,
    not the part of it that changed, so the move exemption has no business here.
    """
    res = Result(f"private_terms[{os.path.basename(path)}]", unit="member")
    patterns = _compiled(terms, whole_word)
    with zipfile.ZipFile(path) as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            res.scanned += 1
            for term, rx in patterns:
                if rx.search(info.filename):
                    res.findings.append(Finding(f"{path}:{info.filename}", None,
                                                "an embargoed term is in a member's NAME"))
            try:
                body = zf.read(info).decode("utf-8", "replace")
            except (OSError, zipfile.BadZipFile):
                continue
            for n, line in enumerate(body.split("\n"), 1):
                for term in scan_line(line, patterns):
                    res.findings.append(Finding(f"{path}:{info.filename}", n,
                                                "an embargoed term is present"))
    return res


def _selftest() -> int:
    import json as _json
    import subprocess
    import tempfile
    ok = n = 0

    def case(name: str, cond: bool) -> None:
        nonlocal ok, n
        n += 1
        if cond:
            ok += 1
        else:
            print(f"  FAIL {name}")

    # A synthetic list: the real one never appears in a published file, including this one.
    terms = ["zymotrope", "quillfish", "halcyn"]
    pats = _compiled(terms, whole_word=True)

    case("a term is found", scan_line("the zymotrope assay", pats) == ["zymotrope"])
    case("matching ignores case", scan_line("ZYMOTROPE", pats) == ["zymotrope"])
    case("an absent term is not found", scan_line("nothing here", pats) == [])
    case("the marker exempts the line", scan_line(f"zymotrope  {MARKER}", pats) == [])
    # Whole-word by default. The lesson came from a sibling guard whose four-letter token matched
    # inside an ordinary English word, so the pattern caught a shape rather than a meaning.
    case("a term is not matched inside a longer word",
         scan_line("the halcyon days", pats) == [])
    case("nor as a suffix", scan_line("archalcyn", pats) == [])
    # A version or batch suffix does not make it a different term.
    case("a trailing digit does not evade the list", scan_line("halcyn2 batch", pats) == ["halcyn"])
    case("nor a hyphenated suffix", scan_line("halcyn-1", pats) == ["halcyn"])
    case("an inflection still needs its own entry, and that is stated",
         scan_line("halcyns", pats) == [])
    case("but it is matched as a word", scan_line("the HALCYN panel", pats) == ["halcyn"])
    sub = _compiled(terms, whole_word=False)
    case("substring mode is available for codenames",
         scan_line("halcyning", sub) == ["halcyn"])

    # The file-level exemption has to mean the same thing in staged mode as in whole-file mode.
    with tempfile.TemporaryDirectory() as d:
        rg = lambda *a: subprocess.run(["git", "-C", d, *a], capture_output=True)
        rg("init", "-q"); rg("config", "user.email", "t@test.invalid"); rg("config", "user.name", "t")
        with open(os.path.join(d, "roster.md"), "w", encoding="utf-8") as fh:
            fh.write(f"<!-- {MARKER} -->\nthe zymotrope assay\n")
        rg("add", "-A")
        whole = run(d, staged_only=False, terms=terms)
        staged = run(d, staged_only=True, terms=terms)
        case("a standalone marker exempts the file in whole-file mode", whole.clean)
        case("and in staged mode as well", staged.clean)

    # Escapes.
    # The move exemption and its four limits.
    hits = [("a.md", 1, "zymotrope", "the zymotrope assay")]
    case("a line removed in the same diff is a move",
         split_moved(hits, ["the zymotrope assay"])[0] == [])
    case("and is reported as moved", len(split_moved(hits, ["the zymotrope assay"])[1]) == 1)
    case("a line removed nowhere still blocks", len(split_moved(hits, [])[0]) == 1)
    twice = hits + [("b.md", 2, "zymotrope", "the zymotrope assay")]
    b, mv = split_moved(twice, ["the zymotrope assay"])
    case("one removal excuses exactly one addition", len(b) == 1 and len(mv) == 1)
    case("a near-copy is not a move",
         len(split_moved(hits, ["the  zymotrope assay"])[0]) == 1)

    with tempfile.TemporaryDirectory() as d:
        # No list configured: a zero denominator, never a clean bill.
        r = run(d)
        case("with no list the denominator is zero", r.scanned == 0)
        case("and it is reported as not applicable rather than clean",
             r.applicable is False and any("not applicable" in x for x in r.notes))
        with open(os.path.join(d, "guardset.json"), "w", encoding="utf-8") as fh:
            _json.dump({"private_terms": {"terms_file": "missing-list.txt"}}, fh)
        try:
            run(d)
            case("a configured but missing list raises", False)
        except ValueError as exc:
            case("a configured but missing list raises", "must not read as" in str(exc))
        with open(os.path.join(d, "terms.txt"), "w", encoding="utf-8") as fh:
            fh.write("# a comment\n\nzymotrope\nquillfish\n")
        case("the list is read, comments and blanks dropped",
             load_terms(os.path.join(d, "terms.txt")) == ["zymotrope", "quillfish"])

    # Whole-file mode, and the standalone-marker rule.
    with tempfile.TemporaryDirectory() as d:
        with open(os.path.join(d, "a.md"), "w", encoding="utf-8") as fh:
            fh.write("clean\nthe zymotrope assay\n")
        with open(os.path.join(d, "b.md"), "w", encoding="utf-8") as fh:
            fh.write(f"the zymotrope assay  {MARKER}\n")
        with open(os.path.join(d, "c.md"), "w", encoding="utf-8") as fh:
            fh.write(f"<!-- {MARKER} -->\nthe zymotrope assay\n")
        r = run(d, staged_only=False, terms=terms)
        case("whole-file mode finds the term", len(r.findings) == 1)
        case("and locates it", r.findings[0].path == "a.md" and r.findings[0].line == 2)
        case("a marker beside content does not exempt the file",
             not file_exempt(os.path.join(d, "b.md")))
        case("a standalone marker does", file_exempt(os.path.join(d, "c.md")))

    # The archive gate reads every line, with no move exemption.
    with tempfile.TemporaryDirectory() as d:
        z = os.path.join(d, "upload.zip")
        with zipfile.ZipFile(z, "w") as zf:
            zf.writestr("pkg/clean.md", "nothing to see\n")
            zf.writestr("pkg/dirty.md", "the zymotrope assay\n")
            zf.writestr("pkg/quillfish-notes.md", "harmless body\n")
        r = scan_archive(z, terms)
        case("an archive member's body is read", any(f.line == 1 for f in r.findings))
        case("an archive member's NAME is read too",
             any("NAME" in f.why for f in r.findings))
        case("the archive denominator counts members", r.scanned == 3)
        case("a clean member is not reported", not any("clean.md" in f.path for f in r.findings))

    # Staged mode end to end, in a throwaway repository.
    with tempfile.TemporaryDirectory() as d:
        run_git = lambda *a: subprocess.run(["git", "-C", d, *a], capture_output=True)
        run_git("init", "-q")
        run_git("config", "user.email", "t@test.invalid")
        run_git("config", "user.name", "t")
        with open(os.path.join(d, "src.md"), "w", encoding="utf-8") as fh:
            fh.write("header\nthe zymotrope assay\nfooter\n")
        run_git("add", "-A")
        run_git("commit", "-qm", "base")
        # a genuinely new line
        with open(os.path.join(d, "new.md"), "w", encoding="utf-8") as fh:
            fh.write("a fresh zymotrope mention\n")
        run_git("add", "-A")
        r = run(d, staged_only=True, terms=terms)
        case("a newly added term blocks", len(r.findings) == 1)
        run_git("reset", "-q")
        os.remove(os.path.join(d, "new.md"))
        # a pure move: the same line out of src.md and into dst.md
        with open(os.path.join(d, "src.md"), "w", encoding="utf-8") as fh:
            fh.write("header\nfooter\n")
        with open(os.path.join(d, "dst.md"), "w", encoding="utf-8") as fh:
            fh.write("the zymotrope assay\n")
        run_git("add", "-A")
        r = run(d, staged_only=True, terms=terms)
        case("a pure move does not block", r.clean)
        case("and is reported as a move", any("MOVED" in x for x in r.notes))

    print(f"private_terms selftest {ok}/{n} passed")
    return 0 if ok == n else 1

def main(argv: list[str] | None = None) -> int:
    """`--selftest` is the one flag every module in this package answers to, so `health` can
    discover it and `reference_script` can insist it works."""
    argv = sys.argv[1:] if argv is None else argv
    return selftest_only_main(argv, _selftest, "private_terms")


if __name__ == "__main__":
    sys.exit(main())
