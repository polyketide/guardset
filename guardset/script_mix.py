"""script_mix -- characters the eye cannot tell apart.

script-mix:ok
lang:cjk-by-design
    The fixtures below are written in Japanese, Chinese, Korean and Russian on purpose: a guard that
    decides whether two characters can be told apart has to be fed the characters. Latinising them
    would delete the test. (The marker is read by the originating repository's language guard, which
    otherwise requires code to be English.)

(That marker, on a line of its own, exempts this file from itself. It has to stand alone -- a marker
beside content exempts only its line -- and it has to be near the top, because the window is the
first 20 lines and is deliberately small. The reason the exemption is needed is in the last
paragraph.)

Three unrelated incidents in the repository this came from, all the same family:

* a Japanese annotation had one Hangul syllable where a Han character belongs. It survived a careful
  read of the rendered PDF at full resolution. It was found by scanning code points, and only because
  that one deliverable's build script happened to grow an assertion for it;
* a capital `I` typed where a lowercase `l` belonged, in an identifier used as a search key. One shape
  in most fonts, so the search returned nothing and read as "no such record";
* a zero-width space and a soft hyphen printed *inside* a DOI by the publisher, which truncated the
  captured identifier -- and the truncated form still resolved, to the wrong record.

What it always checks, because none of it is ever legitimate inside prose or code:

1. **Invisible characters** -- zero-width space, non-joiner and joiner, word joiner, soft hyphen, line
   and paragraph separators, NEL, and a BOM anywhere except the very first byte.
2. **A capital Greek letter with a Latin twin, welded into an otherwise-Latin token** -- Greek Omicron
   inside `Οrf`, say. Capitals only, and only touching Latin letters in the same token.

What it checks **once you say which scripts your text uses** (`script_mix.expected_scripts` in
`guardset.json`): any character from a script you did not name. That is the check that catches the
first incident above, and it cannot be on by default -- Hangul is a defect in a Japanese document and
the entire point of a Korean one. When the list is empty the result says so, in the notes, so a reader
is never left thinking the strongest rule ran.

Greek is exempt from that check even when you do not name it, because Greek is notation rather than
language: a paper in any language writes Delta and nu, and demanding a declaration for them floods a
scientific repository with findings that are all correct text.

Two rules are deliberately NOT here. **Lowercase Greek is never flagged**: `hν`, `ρuD`, `kτ` are
ordinary notation, and flagging them produced enough false positives in two rounds that the rule was
narrowed to capitals, whose scientific members (Δ Σ Π Ω Θ Λ Γ Φ Ψ Ξ) have no Latin lookalike at all.
**Latin `I` against `l` is not flagged**: both are legitimate Latin and nothing in the text says which
was meant. An unreliable check is worse than none, because it teaches people to skip the guard.

This file is exempt from itself, by the same `script-mix:ok` marker it honours in any file, and that
is not a convenience: its own fixtures have to contain the characters it detects or they assert
nothing. A guard is the one file whose test data is indistinguishable from the defect it hunts.
"""
from __future__ import annotations

import os
import sys
import unicodedata

from .core import FILE_EXEMPT_WINDOW, CONFIG_NAME, Finding, file_exempt as _file_exempt, Result, Scope, is_probably_text, tracked_files, selftest_only_main

MARKER = "script-mix:ok"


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

# Script ranges, named the way a person would declare them in a config file. Not exhaustive Unicode:
# these are the families that actually collide in documents, plus the common non-Latin ones so that
# declaring them is possible.
SCRIPTS: dict[str, tuple[tuple[int, int], ...]] = {
    "latin": ((0x0041, 0x005A), (0x0061, 0x007A), (0x00C0, 0x024F), (0x1E00, 0x1EFF)),
    "greek": ((0x0370, 0x03FF), (0x1F00, 0x1FFF)),
    "cyrillic": ((0x0400, 0x04FF), (0x0500, 0x052F), (0x2DE0, 0x2DFF), (0xA640, 0xA69F)),
    "hangul": ((0x1100, 0x11FF), (0x3130, 0x318F), (0xA960, 0xA97F), (0xAC00, 0xD7FF)),
    "han": ((0x3400, 0x4DBF), (0x4E00, 0x9FFF), (0xF900, 0xFAFF), (0x20000, 0x2FA1F)),
    "hiragana": ((0x3040, 0x309F),),
    "katakana": ((0x30A0, 0x30FF), (0x31F0, 0x31FF), (0xFF65, 0xFF9F)),
    "arabic": ((0x0600, 0x06FF), (0x0750, 0x077F), (0xFB50, 0xFDFF)),
    "hebrew": ((0x0590, 0x05FF),),
    "devanagari": ((0x0900, 0x097F),),
    "thai": ((0x0E00, 0x0E7F),),
    "armenian": ((0x0530, 0x058F),),
    "georgian": ((0x10A0, 0x10FF),),
}

# Needs no declaring: CJK punctuation, the fullwidth forms, and the kana extensions.
NEUTRAL = ((0x3000, 0x303F), (0xFF00, 0xFF64), (0xFFE0, 0xFFEF), (0x31C0, 0x31EF))

# Greek is NOTATION, not language. A paper written in any language uses Delta, nu and sigma, so
# requiring Greek to be declared floods every scientific repository: run against the one this came
# from, declaring its three languages, that rule alone produced 146 findings in three files and 463
# files' worth overall, every one of them an ordinary Greek letter in a formula. The dangerous half of
# Greek -- a capital with a Latin twin welded into a Latin word -- is caught by its own rule above,
# which does not depend on any declaration. So Greek is exempt from the declared-scripts check, and
# `expected_scripts` may still name it without effect.
NOTATION = frozenset({"greek"})

# Never legitimate inside prose or code in any language, so always flagged.
INVISIBLE = {
    0x200B: "ZERO WIDTH SPACE",
    0x2060: "WORD JOINER",
    0xFEFF: "BOM / ZERO WIDTH NO-BREAK SPACE",
    # Invisible in most editors, and yet JavaScript and str.splitlines() both end a line at these.
    # One of them reached five files in the repository this came from before anything noticed.
    0x2028: "LINE SEPARATOR",
    0x2029: "PARAGRAPH SEPARATOR",
    0x0085: "NEXT LINE",
}

# Invisible, and sometimes REQUIRED. A zero-width non-joiner carries meaning in Persian and in
# Devanagari; a zero-width joiner builds an emoji sequence and joins Indic conjuncts; a soft hyphen
# is ordinary German or HTML typesetting. They are also exactly what a publisher prints inside a DOI,
# which is the case this guard was written for -- so they are flagged by default and excusable three
# ways: a script that uses them is adjacent, the joiner sits between two pictographs, or the project
# switches the rule off with `script_mix.allow_joiners`.
CONTEXTUAL = {
    0x200C: "ZERO WIDTH NON-JOINER",
    0x200D: "ZERO WIDTH JOINER",
    0x00AD: "SOFT HYPHEN",
}
# Scripts whose orthography uses a joiner, so one beside their letters is not a finding.
JOINER_SCRIPTS = frozenset({"arabic", "devanagari", "hebrew", "thai"})

# Capital Greek letters that have a Latin twin. The asymmetry is the whole rule: the capitals science
# uses have no Latin lookalike, so a Latin-looking capital Greek letter is almost never deliberate.
GREEK_CONFUSABLE = frozenset("ΑΒΕΖΗΙΚΜΝΟΡΤΥΧ")


def _in(cp: int, ranges) -> bool:
    return any(lo <= cp <= hi for lo, hi in ranges)


def script_of(ch: str) -> str | None:
    """The declared-script name for a character, or None when it needs no declaring."""
    cp = ord(ch)
    if cp < 0x80 or _in(cp, NEUTRAL) or not ch.isalpha():
        return None
    for name, ranges in SCRIPTS.items():
        if _in(cp, ranges):
            return name
    return None


def _name(ch: str) -> str:
    return unicodedata.name(ch, f"U+{ord(ch):04X}")


def _tokens(text: str):
    """Runs of letters, so a 'word' can be judged as a unit. Yields (start, token)."""
    start, buf = 0, []
    for i, ch in enumerate(text):
        if ch.isalpha():
            if not buf:
                start = i
            buf.append(ch)
        elif buf:
            yield start, "".join(buf)
            buf = []
    if buf:
        yield start, "".join(buf)


def _pictographic(ch: str) -> bool:
    """Roughly: is this an emoji? The ranges a joiner legitimately sits between."""
    if not ch:
        return False
    cp = ord(ch)
    return (0x1F000 <= cp <= 0x1FAFF or 0x2600 <= cp <= 0x27BF or 0x1F1E6 <= cp <= 0x1F1FF
            or cp in (0x2640, 0x2642, 0x2764, 0xFE0F))


def scan_line(text: str, lineno: int, first_line: bool = False,
              expected: frozenset[str] = frozenset(),
              allow_joiners: bool = False) -> list[Finding]:
    """Findings on one line. A line carrying the marker is exempt."""
    if MARKER in text:
        return []
    out: list[Finding] = []

    for i, ch in enumerate(text):
        cp = ord(ch)
        if cp in INVISIBLE:
            if cp == 0xFEFF and first_line and i == 0:
                continue                     # a BOM at the very start of a file is legitimate
            out.append(Finding("", lineno, f"invisible character {INVISIBLE[cp]}",
                               f"U+{cp:04X} at column {i + 1}"))
        elif cp in CONTEXTUAL and not allow_joiners:
            before = text[i - 1] if i else ""
            after = text[i + 1] if i + 1 < len(text) else ""
            if script_of(before) in JOINER_SCRIPTS or script_of(after) in JOINER_SCRIPTS:
                continue                     # its orthography uses one
            if cp == 0x200D and _pictographic(before) and _pictographic(after):
                continue                     # an emoji sequence
            out.append(Finding("", lineno, f"invisible character {CONTEXTUAL[cp]}",
                               f"U+{cp:04X} at column {i + 1}; required in some scripts -- see "
                               f"script_mix.allow_joiners if yours is one"))

    for _, tok in _tokens(text):
        greek = [c for c in tok if c in GREEK_CONFUSABLE]
        latin = [c for c in tok if c.isascii() and c.isalpha()]
        if greek and latin:
            out.append(Finding("", lineno,
                               f"Greek {_name(greek[0])} inside the Latin word {tok!r}",
                               "a capital Greek letter with a Latin twin; if you meant the Latin "
                               "letter, type it"))

    if expected:
        for i, ch in enumerate(text):
            name = script_of(ch)
            if name and name not in expected and name not in NOTATION:
                out.append(Finding("", lineno,
                                   f"{name} {_name(ch)} where only "
                                   f"{', '.join(sorted(expected))} was declared",
                                   f"U+{ord(ch):04X} at column {i + 1}"))
    return out


    return any(MARKER in line for line in head)


def scan_text(text: str, path: str, expected: frozenset[str] = frozenset(),
              allow_joiners: bool = False) -> list[Finding]:
    out: list[Finding] = []
    for n, line in enumerate(text.split("\n"), 1):
        for f in scan_line(line, n, first_line=(n == 1), expected=expected,
                           allow_joiners=allow_joiners):
            out.append(Finding(path, f.line, f.why, f.detail))
    return out


def run(repo: str = ".", scope: Scope | None = None,
        expected: frozenset[str] | None = None) -> Result:
    scope = scope or Scope.load(repo, guard="script_mix")
    allow_joiners = False
    if expected is None:
        expected = frozenset()
        cfg = os.path.join(repo, CONFIG_NAME)
        if os.path.isfile(cfg):
            import json
            with open(cfg, encoding="utf-8") as fh:
                section = (json.load(fh) or {}).get("script_mix", {})
            expected = frozenset(s.lower() for s in section.get("expected_scripts", ()) or ())
            allow_joiners = bool(section.get("allow_joiners", False))
    else:
        allow_joiners = False

    res = Result("script_mix", unit="file")
    unknown = sorted(expected - set(SCRIPTS))
    if unknown:
        raise ValueError(f"expected_scripts names no such script: {', '.join(unknown)}; "
                         f"known: {', '.join(sorted(SCRIPTS))}")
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
        res.findings += scan_text(text, rel, expected, allow_joiners)
    if not expected:
        res.notes.append("script_mix.expected_scripts is empty, so the unexpected-script check did "
                         "NOT run; only invisible characters and Greek-in-Latin were checked")
    res.settle("no text file in scope; nothing was checked")
    return res


def _selftest() -> int:
    ok = n = 0

    def case(name: str, cond: bool) -> None:
        nonlocal ok, n
        n += 1
        if cond:
            ok += 1
        else:
            print(f"  FAIL {name}")

    def whys(text: str, expected=frozenset()) -> str:
        return " | ".join(f.why for f in scan_line(text, 1, expected=expected))

    # --- always on: invisible characters
    case("a zero-width space is caught", "ZERO WIDTH SPACE" in whys("a​b"))
    case("a soft hyphen is caught", "SOFT HYPHEN" in whys("10.1000­xyz"))
    case("a line separator is caught", "LINE SEPARATOR" in whys("a b"))
    case("NEL is caught", "NEXT LINE" in whys("a\u0085b"))
    case("a BOM mid-line is caught", "BOM" in whys("a﻿b"))
    case("a BOM at the very start of the file is not",
         scan_line("﻿heading", 1, first_line=True) == [])
    case("the column is reported", "column 2" in str(scan_line("a​b", 1)[0]))

    # Invisible but sometimes required: flagged, and excusable three ways.
    case("a zero-width non-joiner is flagged in Latin text", "NON-JOINER" in whys("a\u200cb"))
    case("but not beside Arabic, whose orthography uses it", whys("\u0645\u200c\u0631") == "")
    case("nor beside Devanagari", whys("\u0915\u200d\u0937") == "")
    case("a joiner between two emoji is a sequence, not a defect",
         whys("\U0001F468\u200d\U0001F469") == "")
    case("a soft hyphen is flagged in Latin text", "SOFT HYPHEN" in whys("Silben\u00adtrennung"))
    case("and the message points at the switch", "allow_joiners" in str(scan_line("a\u200cb", 1)[0]))
    case("the switch turns them off", scan_line("a\u200cb", 1, allow_joiners=True) == [])
    case("but never turns off the always-invisible ones",
         "ZERO WIDTH SPACE" in " ".join(f.why for f in scan_line("a\u200bb", 1,
                                                                 allow_joiners=True)))

    # --- always on: a capital Greek letter welded into a Latin word
    case("Greek Omicron inside a Latin word is caught", "GREEK CAPITAL LETTER OMICRON" in whys("Οrf"))
    case("Greek Rho inside a Latin word is caught", "RHO" in whys("Ρrotein"))
    # The two rounds of false positives that narrowed this rule, pinned so a widening breaks a test.
    case("a capital Greek letter science uses is not flagged", whys("ΔTm") == "")
    case("lowercase Greek in a formula is not flagged", whys("hν") == "")
    case("lowercase Greek against Latin is not flagged", whys("ρuD") == "" and whys("kτ") == "")
    case("standalone Greek is not flagged", whys("Ω") == "" and whys("ΑΒΓ") == "")
    case("ordinary Latin is not flagged", whys("Orf and protein") == "")
    case("accented Latin is not flagged", whys("Schrödinger café") == "")

    # --- the declared-scripts check, off unless asked for
    ja = "明示された"
    bad_ja = "명示された"          # one Hangul syllable where a Han character belongs
    jp = frozenset({"han", "hiragana", "katakana", "latin"})
    case("the original defect is caught once the scripts are declared",
         "hangul" in whys(bad_ja, jp))
    case("correct Japanese is not flagged", whys(ja, jp) == "")
    case("Japanese mixing Han, kana and Latin is fine", whys("PCR法でDNAを増幅した", jp) == "")
    case("Chinese is fine under the same declaration", whys("本实验测定了活性", jp) == "")
    case("the same Hangul is FINE when Korean is declared",
         whys(bad_ja, jp | {"hangul"}) == "")
    case("Korean with Hanja is fine when both are declared",
         whys("한국어 漢字", frozenset({"hangul", "han"})) == "")
    case("Cyrillic is caught when only Latin is declared",
         "cyrillic" in whys("pаper", frozenset({"latin"})))
    case("Cyrillic is fine when declared",
         whys("бумага", frozenset({"latin", "cyrillic"})) == "")
    case("nothing is declared, so no script is flagged", whys(bad_ja) == "")
    # Greek is notation: requiring it to be declared flooded a scientific repository with 463 files
    # of correct text, so it is exempt from this rule and covered only by the narrow Latin-token one.
    case("an ordinary Greek letter needs no declaring", whys("ΔG = -RT ln K", jp) == "")
    case("lowercase Greek needs no declaring either", whys("σ and ν and μ", jp) == "")
    case("declaring greek explicitly is harmless", whys("ΔG", jp | {"greek"}) == "")
    case("but Greek inside a Latin word is still caught under a declaration",
         "GREEK CAPITAL LETTER OMICRON" in whys("Οrf", jp))
    case("CJK punctuation needs no declaring", whys("試験、と。", jp) == "")
    case("fullwidth forms need no declaring", whys("ＡＢ１２", jp) == "")
    case("digits and ASCII punctuation are never flagged",
         whys("v1.2-3 (x)", frozenset({"latin"})) == "")

    # --- the escapes
    case("a line carrying the marker is exempt", scan_line(f"a​b  {MARKER}", 1) == [])
    case("this file exempts itself", file_exempt(__file__))
    case("and by source as well as by path",
         file_exempt(open(__file__, encoding="utf-8").read(), is_source=True))

    # --- the denominator rule and the off-rule note
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        r = run(d)
        case("an empty tree reports a zero denominator", r.scanned == 0)
        case("and says nothing was checked", any("nothing was checked" in x for x in r.notes))
        case("and says the declared-scripts check did not run",
             any("did NOT run" in x for x in r.notes))
        with open(os.path.join(d, "a.md"), "w", encoding="utf-8") as fh:
            fh.write("clean line\nbad​line\n")
        with open(os.path.join(d, "b.md"), "w", encoding="utf-8") as fh:
            fh.write("all fine here\n")
        r = run(d)
        case("files are scanned", r.scanned == 2)
        case("the finding carries its path and line",
             len(r.findings) == 1 and r.findings[0].path == "a.md" and r.findings[0].line == 2)
        import json as _json
        with open(os.path.join(d, CONFIG_NAME), "w", encoding="utf-8") as fh:
            _json.dump({"script_mix": {"expected_scripts": ["latin"]}}, fh)
        r = run(d)
        case("a declared list turns the third rule on",
             not any("did NOT run" in x for x in r.notes))
        with open(os.path.join(d, CONFIG_NAME), "w", encoding="utf-8") as fh:
            _json.dump({"script_mix": {"expected_scripts": ["klingon"]}}, fh)
        try:
            run(d)
            case("an unknown script name raises", False)
        except ValueError as exc:
            case("an unknown script name raises", "no such script" in str(exc))

    print(f"script_mix selftest {ok}/{n} passed")
    return 0 if ok == n else 1

def main(argv: list[str] | None = None) -> int:
    """`--selftest` is the one flag every module in this package answers to, so `health` can
    discover it and `reference_script` can insist it works."""
    argv = sys.argv[1:] if argv is None else argv
    return selftest_only_main(argv, _selftest, "script_mix")


if __name__ == "__main__":
    sys.exit(main())
