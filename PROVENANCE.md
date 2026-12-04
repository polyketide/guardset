# Provenance

## Where this came from

`guardset` was extracted from a private research repository where each of these guards was written
after something went wrong. The private repository is not public and will not be. What came across is
the mechanism: the checks, the reasons they exist, and the discipline about denominators and exit
codes. What did not come across is everything that made them specific to one repository — its folder
layout, its languages, its skill conventions, its term list, and the projects those terms protect.

This package is not a mirror of that repository and cannot be recombined into it.

Twenty-one guard scripts live in that repository, fourteen of them in its pre-commit chain. Seven are
here. The fourteen left out check conventions that are particular to it — the versioning of its own
components, a four-plane invariant, router recall, language lanes, cross-reference integrity, a
commit helper that knows the layout of a memory library — and would mean nothing to anyone else. A
public guard that checks a private convention is just noise with a license.

## How the extraction works

The modules here are hand-reviewed **ports**, not copies, and the port is the canonical version: it is
what gets released, and the private originals are not a fallback. A build script in the private
repository stages the ports and refuses to finish unless every gate passes — a whitelist of named
files rather than a blacklist of exclusions, because for a public repository one missed exclusion is
permanent.

The gates, each of which aborts the build:

1. **Whitelist copy.** Only the named files are staged. A named file that is missing aborts.
2. **Token scan** over a private list of terms that must never appear, with a positive control so a
   scan that silently matches nothing cannot pass.
3. **Shape sweep** for what leaks without containing any particular word: internal dates, initials,
   journal names, manuscript status, references to private work, local paths, the workspace name.
4. **Selftests and the test suite**, run against the staged tree, from the staged tree.
5. **The package against its own guards**, because a guard set that cannot pass its own checks has no
   business being published.

## What was changed on the way out, and why

- **Scope became configuration.** Every original hard-coded its own repository's folders. Pointed at a
  different tree, each path test silently answered "out of scope" and the guard reported clean on
  files it had never read. Scope is now `guardset.json`, and a config file that exists but does not
  parse raises rather than reverting to a default.
- **One reader for a diff, instead of six copies.** The originals each carried their own
  `added_lines`, deliberately: they run as standalone files in a hook chain that treats any non-zero
  exit as a violation, so a shared import that failed would have read as a finding rather than as a
  broken tool. Inside an installed package the import either works or raises at startup, and the
  runner keeps the two apart by exit code. The duplication was a correct answer to a different shape.
- **One rule for the file-level escape.** Three guards had three subtly different answers to "does
  this marker exempt the whole file?" — one accepted any marker in the window, two required it to
  stand alone. The strict rule now lives once in `core`, and a test asserts it is written out once.
  An escape whose meaning depends on which guard is asking is not an escape anyone can reason about.
- **A declared-scripts check instead of an assumed one.** `script_mix` assumed Hangul and Cyrillic
  were always defects, which is true of a repository written in Chinese, Japanese and English and
  false of a Korean or Russian one. The universal rules stay on by default; the rest waits for you to
  declare your scripts, and says in its notes that it did not run.
- **Greek became notation rather than language.** Declaring the three languages of the original
  repository and flagging everything else produced 463 files of findings, every one an ordinary Greek
  letter in a formula. Greek is now exempt from that rule, and the narrow capital-Greek-in-a-Latin-word
  rule, which is the half that catches homoglyph abuse, needs no declaration.
- **Executing a repository's code became opt-in.** `reference_script` runs a script's own `--selftest`
  to see whether it still works. On its own repository that is fine. Published, it would mean a
  stranger running this tool on an untrusted checkout executes that checkout's code, so it is behind
  `--run-selftests` and the result says when it did not run.
- **An imported check helper is no longer a dud.** `ck_dud` hard-coded the one shared factory its
  repository used. The port's first draft required every project to name its helper in a config file
  first, and reported 17 healthy suites as duds until it was. The distinction that actually matters is
  whether the collector is defined in the file or obtained from elsewhere.
- **A false-positive filter that was nearly lost.** `identifier` skips a bracketed number that is a
  date. The port omitted it at first, and reported about 120 findings where the original reported one,
  all of them dated headings.
- **Rules became switchable per project.** `reference_script`'s `/tmp` rule and `identifier`'s phone
  rule are the ones projects most often want off. Switching one off beats a noisy guard somebody
  disables entirely, which is how a repository ends up with no check at all. An unknown rule id is
  refused with the list of known ones.
- **`destructive` became configuration instead of four fixed rules**, since what is precious differs
  per machine, and gained `--explain` so an empty configuration is visible rather than mistaken for
  protection.
- **A zero denominator was told from nothing to do — twice, in opposite directions.** The first
  version had no distinction: a guard that found nothing failed the run, which made the documented
  pre-commit recipe exit non-zero on a deletion-only commit, the documented quickstart exit non-zero
  on any repository without a term list, and `health` exit 3 on every repository that has no guards
  of its own. The fix for that collapsed the two the other way and switched the headline rule off:
  a repository with no test files became "not applicable", and so did a scope whose `include` had
  stopped matching, which is the exact failure the rule exists to catch. What separates them is a
  second number — the files the scope resolved to, not the files of this guard's kind — and one
  `Result.settle` that every guard routes through. Three shapes, checked end to end: an empty tree
  fails, a tree of ordinary files with no test file passes, an `include` pointing at a directory
  that is not there fails.
- **One command-line contract, after seven modules had three.** Five answered `--help` with a usage
  message on stderr and exit 2 — a usage *error* for the one flag that must always be safe to try —
  and built that message from `__name__`, which is `"__main__"` under `python -m`, so it named a
  module that does not exist. Two others tested `"--flag" in argv`, which cannot tell a flag from a
  typo: `--help` printed a health report, and a mistyped flag ran the guard over the current
  directory and reported `clean`. Now every module answers `--help` with its own name and exit 0,
  and an unknown flag with exit 2, pinned by a test over all of them. For `destructive` that
  distinction is load-bearing: it fails open on malformed *input*, by design, but a malformed
  *invocation* is a hook that has never checked anything, and reporting that as "allowed" would hide
  the misconfiguration for as long as the hook stays installed.
- **`health` learned to invoke a module correctly.** It ran each guard by file path, which breaks a
  relative import inside a package: run against its own package it reported five healthy guards as
  failing. A false red is as bad as a false green, which is that module's own argument. It also now
  discovers a guard by whether it *answers* `--selftest` rather than by whether its text mentions the
  string — discovering by the string picked up an `__init__.py` whose docstring merely described the
  convention, ran it, and reported it as a guard that had never once failed.
- **Dates and incident detail were rewritten, not deleted.** Each docstring still says what went
  wrong, because a rule without its reason is the first thing somebody deletes. What went out are the
  calendar dates, the file paths and the project names.

## What was verified, and how

- **`script_mix`**: 1,948 files of the original repository, scanned by both implementations under the
  same declared scripts. Zero disagreements in either direction.
- **`diffread`**: 300 synthetic `-U0` diffs compared against the original's reader. Identical. The
  port also handles two cases the original never met — a context line, and git's
  `\ No newline at end of file` marker — and the second of those was a bug the port introduced and
  the comparison caught.
- **`ck_dud`**: the original repository's 53 test files. Both implementations report them clean.
- **`identifier`**: the original repository, 1,851 files in scope. Both report the same single
  finding, in the same file, on the same line, once the original's two hard-coded exemptions are
  expressed as configuration.
- **`reference_script`**: the port found five findings the original did not, which turned out to be
  directories the original's artefact definition never covered. Real findings, reported upstream.
- **`private_terms`**: the move exemption is checked end to end in a throwaway git repository — a line
  moved between two files does not block, a genuinely new line does.
- **Every guard**: a selftest with a case for each rule and a must-not-fire case for each false
  positive that narrowed it. "Each rule" is a reading of the code, not something a test enforces —
  nothing here proves a rule added tomorrow comes with a case. The one mechanical check in that
  direction is `health`, which reports a guard whose selftest has never once failed.

The comparison harnesses are not shipped: they import the private originals. Those figures are claims
about work done before release that this repository cannot re-run. What it can re-run is in `tests/`
and in each module's `--selftest`.

## What is not covered

- Nothing here has been checked against a repository other than the two it was built from. The
  defaults are a guess at what a stranger's tree looks like.
- `destructive` is not a sandbox, and its own docstring lists the indirection it cannot see.
- A guard that passes says the text is self-consistent. None of them says the code is correct.
