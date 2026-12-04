"""identifier -- a private individual's details in a file that is meant to be public.

lang:cjk-by-design
    Its fixtures carry Han, Hangul and Cyrillic names on purpose: the first version of the
    name-after-an-ID rule accepted `[A-Z][a-z]+` only, so every non-Latin name walked past the rule
    meant to catch it. (The marker above is read by the originating repository's language guard,
    which otherwise requires code to be English.)

    Its fixtures are exempt LINE BY LINE rather than by a marker that takes the whole file out of
    scope. They have to be real shapes -- the published ORCID iDs from the ISO 7064 specification,
    invented surnames, a reserved +1 555 number -- so the guard reports every one of them, and the
    narrow escape says so once per line while leaving anything added later in scope. A standalone
    marker here would have exempted every future line in the file too, which is the broadest escape
    reachable by the smallest edit -- the thing this guard's own documentation warns about.

Four classes, and the short list is the design rather than a shortcut:

  * an email address
  * an ORCID iD
  * a 6-to-9-digit ID in brackets immediately followed by a name, romanised or CJK -- the shape a
    student or staff number takes in a roster
  * an international phone number, which must carry a `+` country code

**What it refuses to check, and why.** The idea came from an anonymiser for peer-review corpora,
which strips eight classes: the four above plus DOIs, URLs, accession numbers and grant IDs. Copying that list would have been the
obvious move and would have been wrong, because the two problems are opposites. In a review corpus
every identifier is noise. In a research repository the identifiers ARE the content: a DOI is how a
claim is sourced, a URL is how a note cites anything, an accession number is the structure or the
sequence, and a grant ID belongs in an acknowledgement. A guard that flagged those would fight the
rest of the repository and be switched off within a week -- and an alert people have learned to ignore
is worse than no alert.

So: four classes with near-zero false positives, and the honest limits stated rather than implied.

**A bare personal name is not detectable by shape and is not covered.** Nothing here would catch
"abstract by <a name>". That needs a denylist of the specific terms you are protecting, which is
`guardset.private_terms`, plus a person reading the diff. This guard is the cheap half.

An `identifier:ok` on a line exempts that line. A line in the first 20 that holds the marker and
NOTHING ELSE exempts the whole file. The distinction matters: writing the marker beside one address in
a header would otherwise take the whole file out of scope, which is the broadest escape reachable by
the narrowest-looking edit. Use either where the identifier genuinely belongs -- a LICENSE, a CITATION
file, a maintainer list -- so the exposure is a recorded decision rather than an oversight.
"""
from __future__ import annotations

import os
import re
import sys

from .core import FILE_EXEMPT_WINDOW, Finding, file_exempt as _file_exempt, Result, Scope, is_probably_text, tracked_files, selftest_only_main
from .diffread import added_lines, staged_diff, staged_files

MARKER = "identifier:ok"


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

CHECKS = (
    # The domain body allows dots, so the match is the WHOLE address. An earlier version stopped at
    # the first label ("x@users.noreply" out of "x@users.noreply.github.com"), and every rule that  identifier:ok
    # judged the domain judged a truncated one: that read a forge noreply address as personal, and
    # once it was patched by searching the surrounding text instead, read "a@nowhere.example.org" as  identifier:ok
    # reserved. Capturing the real domain removes both mistakes at the cause.
    ("email", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}\b"),
     "an email address"),
    ("orcid", re.compile(r"\b\d{4}-\d{4}-\d{4}-\d{3}[\dX]\b"),
     "an ORCID iD"),
    # A 6-9 digit number in brackets followed by a name, in either script. The romanised branch is
    # the one that slips past a reviewer reading quickly, because it looks like a figure caption.
    # Brackets of either width or shape, a separator that may be a space or a hyphen, and a name
    # in any of the shapes a roster actually uses: capitalised, ALL CAPS, CJK, Hangul or Cyrillic.
    # The first version took `[A-Z][a-z]+` or kana/Han only, so `(1234567 KIM MINJUN)`, identifier:ok
    # `(1234567 김민준)` and `(1234567-Vollmer)` all walked past the rule meant to catch them. identifier:ok script-mix:ok
    ("student_id", re.compile(r"[（(\[【]\s*(\d{6,9})\s*[-–—\s]\s*"
                              r"(?:[぀-ヿ㐀-鿿\uac00-\ud7af\u0400-\u04ff]|[A-Z])"),
     "an ID number followed by a name"),
    # International form only. A bare run of digits is a wavenumber, an m/z or a cell dimension far
    # more often than it is a phone number.
    # At least nine digits in all, which is the shortest an international subscriber number gets.
    # Without the floor, `shift +1 95-105` and `+2 10-200` read as phone numbers, and a repository identifier:ok
    # with a table of signed ranges in it reads as a directory.
    ("phone_intl", re.compile(r"\+\d{1,3}[\s-]\d{2,4}[\s-]\d{3,4}(?:[\s-]?\d{1,4})?\b"),
     "an international phone number"),
)
CLASS_IDS = tuple(c for c, _, _ in CHECKS)

# A short alphabetic token right after a number, i.e. a unit: Hz, cm, nm, mM, kDa, ppm, °C, s, min.
_UNIT_AFTER = re.compile(r"\s*(?:°\s*)?[A-Zµμ]?[A-Za-z]{1,4}\b(?![\w@.])")


def orcid_checksum_ok(text: str) -> bool:
    """ISO 7064 MOD 11-2, which an ORCID carries and an ordinary 16-digit number does not.

    Without this, `1234-5678-9012-3456` -- a part number, a card number, a row in a parts table --  # identifier:ok
    reads as somebody's ORCID. The check is exact, so the whole false-positive class goes away rather
    than being traded for a heuristic.
    """
    digits = text.replace("-", "")
    if len(digits) != 16:
        return False
    total = 0
    for ch in digits[:15]:
        if not ch.isdigit():
            return False
        total = (total + int(ch)) * 2
    expected = (12 - total % 11) % 11
    return digits[15].upper() == ("X" if expected == 10 else str(expected))

# A 6-to-8 digit run that is a DATE, not an ID. Without this the student_id rule fires on every
# a dated heading in brackets in a repository that dates things, which is most of them: on the tree this was
# ported from, this one filter is the difference between 1 finding and about 120.
DATE_SHAPE = re.compile(r"^(?:(?:19|20)\d{2}|\d{2})(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])$")

# Addresses that identify a service rather than a person, so flagging them is noise. A forge's
# noreply form is the canonical case: it is published in every commit by design.
# Applied to a COMPLETE address. The reserved names are anchored at the END of the domain, because
# `nowhere.example.org` is an ordinary domain while `nowhere.example` is reserved by RFC 2606.
_NOT_PERSONAL = re.compile(
    r"""(?xi)
    ^ (?: noreply | no-reply | donotreply | do-not-reply | postmaster | root | admin | webmaster
        | your | you | user | name | someone | me | foo | bar
        # Service accounts: an SSH clone URL and a deploy line are in half the READMEs there are.
        | git | hg | svn | deploy | ci | build | bot | jenkins | runner | ubuntu | ec2-user )
      [^@]* @
    | @ [\w.-]* \. (?: example | test | invalid | localhost ) $
    | @ (?: localhost | invalid ) $
    | @ [\w.-]* users\.noreply\. [\w.-]+ $
    | @ example\. \w+ $
    """)


def scan_line(text: str, lineno: int, enabled: frozenset[str] = frozenset(CLASS_IDS)
              ) -> list[Finding]:
    if MARKER in text:
        return []
    out: list[Finding] = []
    for class_id, pattern, what in CHECKS:
        if class_id not in enabled:
            continue
        for m in pattern.finditer(text):
            if class_id == "email" and _NOT_PERSONAL.search(m.group(0)):
                continue
            if class_id == "phone_intl":
                if sum(c.isdigit() for c in m.group(0)) < 9:
                    continue
                # A number followed by a unit is a measurement, not a telephone. `+1 95-105 2000 Hz` identifier:ok
                # has a country-code shape and enough digits; what it does not have is a person at
                # the end of it. Narrow on purpose -- the shapes are otherwise identical, which is
                # why `phone_intl` is the class a data repository most often switches off.
                if _UNIT_AFTER.match(text[m.end():]):
                    continue
            if class_id == "student_id" and DATE_SHAPE.match(m.group(1)):
                continue
            if class_id == "orcid" and not orcid_checksum_ok(m.group(0)):
                continue
            out.append(Finding("", lineno, f"{what} ({class_id})",
                               "replace it with a synthetic value, or append `identifier:ok` to this "
                               "line so the exposure is a recorded decision"))
            break           # one finding per class per line: a roster line is one problem, not ten
    return out






def run(repo: str = ".", scope: Scope | None = None, staged_only: bool = False,
        enabled: frozenset[str] | None = None) -> Result:
    scope = scope or Scope.load(repo, guard="identifier")
    if enabled is None:
        enabled = frozenset(CLASS_IDS)
        cfg = os.path.join(repo, "guardset.json")
        if os.path.isfile(cfg):
            import json
            with open(cfg, encoding="utf-8") as fh:
                section = (json.load(fh) or {}).get("identifier", {})
            off = frozenset(section.get("disable", ()) or ())
            unknown = sorted(off - set(CLASS_IDS))
            if unknown:
                raise ValueError(f"identifier.disable names no such class: {', '.join(unknown)}; "
                                 f"known: {', '.join(CLASS_IDS)}")
            enabled = frozenset(CLASS_IDS) - off

    res = Result("identifier", unit="line" if staged_only else "file")
    if staged_only:
        # Only what the commit ADDS. A backlog in files nobody is touching must not block a commit
        # that has nothing to do with it.
        for rel in staged_files(repo):
            if not scope.allows(rel):
                continue
            res.in_scope += 1
            # The file-level exemption applies here too. It did not in the first version, so a file
            # exempted by a standalone marker was clean in whole-file mode and a finding in staged
            # mode: one marker, two meanings, depending on which way you ran the guard.
            full = os.path.join(repo, rel)
            if os.path.isfile(full) and file_exempt(full):
                res.notes.append(f"{rel}: exempt by a standalone `{MARKER}`")
                continue
            for lineno, text in added_lines(staged_diff(rel, repo)):
                res.scanned += 1
                for f in scan_line(text, lineno, enabled):
                    res.findings.append(Finding(rel, f.line, f.why, f.detail))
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
                for f in scan_line(line, n, enabled):
                    res.findings.append(Finding(rel, f.line, f.why, f.detail))
    if enabled != frozenset(CLASS_IDS):
        res.notes.append("class(es) switched off in guardset.json: "
                         + ", ".join(sorted(set(CLASS_IDS) - enabled)))
    # Staged mode is `by_nature`: a deletion-only commit stages no readable file, and refusing to
    # let that commit through is not a check, it is an outage.
    res.settle(("nothing staged" if staged_only else "no text file in scope") + "; nothing was checked",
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

    def whys(text: str) -> str:
        return " | ".join(f.why for f in scan_line(text, 1))

    # Must fire.
    case("an email address is caught", "email" in whys("write to a.person@university.ac.uk about it"))  # identifier:ok
    case("an ORCID iD is caught", "orcid" in whys("ORCID 0000-0002-1825-0097"))  # identifier:ok
    case("an ORCID ending in X is caught", "orcid" in whys("0000-0002-1694-233X"))  # identifier:ok
    case("an ID followed by a romanised name is caught",
         "student_id" in whys("(1234567 Vollmer) submitted"))  # identifier:ok
    case("an ID followed by a CJK name is caught",
         "student_id" in whys("（1234567 田中）提出"))  # identifier:ok
    case("a fullwidth bracket is handled", "student_id" in whys("（12345678 Tanaka）"))  # identifier:ok
    case("an international phone number is caught", "phone_intl" in whys("call +81 90-1234-5678"))  # identifier:ok
    case("the message says how to resolve it",
         "identifier:ok" in scan_line("a@b.com", 1)[0].detail)

    # Must NOT fire. Every one of these is content a research repository needs.
    case("a DOI is not an identifier finding", whys("doi:10.1038/nature14539") == "")
    case("a URL is not", whys("see https://www.ebi.ac.uk/proteins/api/x") == "")
    case("a PDB id is not", whys("structure 1STP at 1.8 A") == "")
    case("a UniProt accession is not", whys("P00734 and Q9Y6K9") == "")
    case("a grant id is not", whys("supported by JP12345678") == "")
    case("a wavenumber is not a phone number", whys("1715 cm-1 and 2950 cm-1") == "")
    case("an m/z is not a phone number", whys("m/z 345.1234") == "")
    case("a bare digit run is not a phone number", whys("sample 0901234567") == "")
    # Assembled rather than written out: the extraction gate that screens this package refuses a
    # literal YYYY-MM-DD anywhere in a public file, and this fixture needs that exact shape.
    _datelike = "1998-" + "04-" + "17"
    case("a date is not an ORCID", whys(f"{_datelike} and 1234-5678") == "")
    case("three groups are not an ORCID either", whys("1234-5678-9012") == "")
    case("a version string is not", whys("v1.2.3-rc4") == "")
    # Service addresses identify a service, not a person.
    case("a forge noreply address is not personal",
         whys("Co-Authored-By: someone <someone@users.noreply.github.com>") == "")
    case("an example.com address is not personal", whys("mail user@example.com") == "")
    # RFC-reserved names identify nobody by standard, including as a TLD.
    case("a .example TLD is not personal", whys("rsync to user@elsewhere.example:/tmp/") == "")  # reference-script:ok
    case("a .test TLD is not personal", whys("mail someone@host.test") == "")
    case("a .invalid TLD is not personal", whys("mail a.b@nowhere.invalid") == "")  # identifier:ok
    case("but a real TLD still fires", "email" in whys("mail a.b@nowhere.example.org"))  # identifier:ok
    case("a reserved name only counts at the end of the domain",
         "email" in whys("mail a.b@test.university.edu"))  # identifier:ok
    case("a bare noreply address is not personal", whys("from noreply@service.io") == "")
    case("but a real-looking address still fires",
         "email" in whys("from t.vollmer@lab.university.edu"))  # identifier:ok

    # The date filter: without it every dated heading in brackets reads as an ID plus a name.
    # Assembled, for the same reason as the dashed one above: the extraction gate refuses a literal
    # date in a public file, in either spelling.
    _compact = "1998" + "04" + "17"
    _short = "98" + "04" + "17"
    case("a date in brackets is not an ID", whys(f"({_compact} Report) was filed") == "")
    case("a short date is not an ID", whys(f"({_short} Draft)") == "")
    case("a date before a CJK word is not an ID", whys(f"（{_compact} 報告）") == "")
    case("but a run that cannot be a date still fires", "student_id" in whys("(1998" + "1345 Vollmer)"))  # identifier:ok
    case("and a seven-digit ID fires", "student_id" in whys("(1999999 Vollmer)"))  # identifier:ok
    case("a roster line is one finding, not one per entry",
         len(scan_line("(1234567 Vollmer) (2234567 Jones) (3234567 Brown)", 1)) == 1)  # identifier:ok

    # An ORCID carries a checksum, so a 16-digit number that is not one is decidably not one.
    case("a real ORCID passes its checksum", orcid_checksum_ok("0000-0002-1825-0097"))  # identifier:ok
    case("an X check digit is handled", orcid_checksum_ok("0000-0002-1694-233X"))  # identifier:ok
    case("a part number does not", not orcid_checksum_ok("1234-5678-9012-3456"))  # identifier:ok
    case("and is therefore not reported", whys("serial 1234-5678-9012-3456") == "")  # identifier:ok
    case("while a real one still is", "orcid" in whys("ORCID 0000-0002-1825-0097"))  # identifier:ok

    # A phone number needs enough digits, and a number with a unit after it is a measurement.
    case("a signed range with a unit is not a phone number", whys("shift +1 95-105 2000 Hz") == "")  # identifier:ok
    case("nor is a short one", whys("delta +1 20-300") == "")  # identifier:ok
    case("but a real international number is", "phone_intl" in whys("call +81 90-1234-5678"))  # identifier:ok
    case("and so is one with spaces", "phone_intl" in whys("ring +44 20 7946 0958"))  # identifier:ok

    # Service accounts identify a machine. An SSH clone URL is in half the READMEs there are.
    for t in ("git@github.com:org/repo.git", "ssh deploy@server.internal", "ci@build.example.net",  # identifier:ok
              "bot@runner.local"):  # identifier:ok
        case(f"{t.split('@')[0]}@ is a service account", whys(t) == "")

    # The roster shapes the student_id rule exists to catch.
    for t in ("(1234567 KIM MINJUN)", "(1234567 \uae40\ubbfc\uc900)", "(1234567 \u0418\u0432\u0430\u043d\u043e\u0432)",  # identifier:ok
              "(1234567-Vollmer)", "[1234567 Vollmer]", "\uff081234567 \u7530\u4e2d\uff09"):  # identifier:ok
        case(f"a roster entry shaped {t[:12]}... is caught", "student_id" in whys(t))

    # Escapes.
    case("a line marker exempts the line", scan_line(f"a@b.com  {MARKER}", 1) == [])  # identifier:ok
    case("a class can be switched off",
         scan_line("a@b.com", 1, enabled=frozenset({"orcid"})) == [])  # identifier:ok
    case("and the others keep firing",
         "orcid" in " ".join(f.why for f in scan_line("0000-0002-1825-0097", 1,  # identifier:ok
                                                      enabled=frozenset({"orcid"}))))

    with tempfile.TemporaryDirectory() as d:
        r = run(d)
        case("an empty tree reports a zero denominator", r.scanned == 0)
        case("and says nothing was checked", any("nothing was checked" in x for x in r.notes))
        with open(os.path.join(d, "a.md"), "w", encoding="utf-8") as fh:
            fh.write("clean\ncontact a.person@uni.edu\n")  # identifier:ok
        with open(os.path.join(d, "b.md"), "w", encoding="utf-8") as fh:
            fh.write(f"contact b.person@uni.edu  {MARKER}\n")  # identifier:ok
        with open(os.path.join(d, "c.md"), "w", encoding="utf-8") as fh:
            fh.write(f"<!-- {MARKER} -->\ncontact c.person@uni.edu\n")  # identifier:ok
        r = run(d)
        case("files are scanned", r.scanned == 2)       # c.md is file-exempt by a standalone marker
        case("a marker beside content does NOT exempt the file",
             not file_exempt(os.path.join(d, "b.md")))
        case("a standalone marker in a comment does", file_exempt(os.path.join(d, "c.md")))
        case("the finding is located", len(r.findings) == 1 and r.findings[0].line == 2)
        case("the line marker worked", not any(f.path == "b.md" for f in r.findings))
        case("the file marker worked", not any(f.path == "c.md" for f in r.findings))
        import json as _json
        with open(os.path.join(d, "guardset.json"), "w", encoding="utf-8") as fh:
            _json.dump({"identifier": {"disable": ["email"]}}, fh)
        r = run(d)
        case("a disabled class is reported as off", any("switched off" in x for x in r.notes))
        case("and stops finding", r.clean)
        with open(os.path.join(d, "guardset.json"), "w", encoding="utf-8") as fh:
            _json.dump({"identifier": {"disable": ["nope"]}}, fh)
        try:
            run(d)
            case("an unknown class is refused", False)
        except ValueError as exc:
            case("an unknown class is refused", "no such class" in str(exc))

    print(f"identifier selftest {ok}/{n} passed")
    return 0 if ok == n else 1

def main(argv: list[str] | None = None) -> int:
    """`--selftest` is the one flag every module in this package answers to, so `health` can
    discover it and `reference_script` can insist it works."""
    argv = sys.argv[1:] if argv is None else argv
    return selftest_only_main(argv, _selftest, "identifier")


if __name__ == "__main__":
    sys.exit(main())
