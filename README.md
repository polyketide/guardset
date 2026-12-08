# guardset

[![ci](https://github.com/polyketide/guardset/actions/workflows/ci.yml/badge.svg)](https://github.com/polyketide/guardset/actions/workflows/ci.yml)

Pre-commit checks for the mistakes a language model makes in a repository, and a health check that
proves the checks can still fail.

Seven guards, each answering one question, each blocking rather than warning when the answer is
decidable from the source, and each carrying a `--selftest` that forces it to fire. The seventh,
`health`, asks whether any checker in the repository has gone quiet -- and it finds them by running
every file that answers `--selftest`, which in this repository is ten, the six other guards plus the
shared modules they rest on.

**No dependencies.** Standard library only, on Python 3.10 or newer, and a test fails if that stops
being true. `python -m guardset --selftest-all` runs 398 cases in about a second.

```bash
pip install git+https://github.com/polyketide/guardset
python -m guardset --selftest-all
python -m guardset            # run every guard over the current directory
```

![guardset seven pre-commit guards and zero-denominator exit-code discipline](examples/guardset_overview.svg)

*Generated offline by `examples/generate_figure.py` directly from `guardset`'s module self-tests.*

## Quick Demo (Input → Command → Output)

| Step | Clickable sample file(s) | Format & contents |
| :--- | :--- | :--- |
| **Input** | [`examples/demo/sample_project/tests/test_rates.py`](examples/demo/sample_project/tests/test_rates.py) · [`protocol_note.md`](examples/demo/sample_project/docs/protocol_note.md) | Sample project tree audited across `ck_dud`, `script_mix`, `identifier`, and `reference_script` |
| **Runner** | [`examples/demo/run_demo.sh`](examples/demo/run_demo.sh) | Reproducible CLI pre-commit audit script |
| **Output** | [`examples/demo/guardset_clean_output.txt`](examples/demo/guardset_clean_output.txt) | Per-guard clean verdicts with explicit non-zero denominators (contrasted below with `exit 1` on a vacuous `assert True` test and Greek/Latin homoglyph) |

```bash
python3 -m guardset ck_dud script_mix identifier reference_script --repo examples/demo/sample_project
```

![guardset CLI terminal run screenshot](examples/demo/terminal_demo.png)

## Contents

- [The guards](#the-guards)
- [Two rules that outrank any single guard](#two-rules-that-outrank-any-single-guard)
- [Install and use](#install-and-use)
- [Configuration](#configuration)
- [Escape hatches](#escape-hatches)
- [As a pre-commit hook](#as-a-pre-commit-hook)
- [Exit codes](#exit-codes)
- [Tests](#tests)
- [What it will not do](#what-it-will-not-do)
- [Provenance](#provenance) and [License](#license)

## The guards

| guard | the question it answers | blocks on |
|---|---|---|
| `ck_dud` | does this test file report PASS whatever its checks say? | a local result collector with no assert; `test_*` functions with no check at all; a `test_*.py` with no `test_*` function, which pytest never runs |
| `script_mix` | are there characters here the eye cannot tell apart? | invisible characters; a capital Greek letter with a Latin twin welded into a Latin word; optionally, any script you did not declare |
| `identifier` | is a private individual's detail in a file meant to be public? | an email address, an ORCID iD, an ID number followed by a name, an international phone number |
| `reference_script` | can a script you committed still run? | a session or machine-local path in live code; a file that does not parse; optionally, an advertised `--selftest` that fails |
| `private_terms` | is a term you are not ready to publish on its way out? | a term from your own list, reading a pure move as a move rather than an addition |
| `destructive` | should this shell command run at all? | deleting inside a protected directory, `git add -A` in a protected repository, emptying the Trash, commands on your deny list |
| `health` | can these guards still fail? | a guard whose `--selftest` fails; one that has never passed; bash-4 syntax in a shell guard on a bash-3 machine |

Each is importable on its own (`from guardset import ck_dud`) and runnable on its own
(`python -m guardset.ck_dud --selftest`).

### What each one refuses to check, and why

The short lists are the design, not a shortcut. Every one of these guards was narrowed after a false
positive, because a check people learn to ignore is worse than no check: the first thing a noisy guard
teaches is `--no-verify`.

- **`identifier` checks four classes, not eight.** The idea came from an anonymiser for peer-review
  corpora, which also strips DOIs, URLs, accession numbers and grant IDs. In a review corpus every
  identifier is noise; in a research repository the identifiers *are* the content. A guard that flagged
  a DOI would fight the rest of the repository and be switched off within a week.
- **`script_mix` never flags lowercase Greek, and never flags Greek at all under the declared-scripts
  rule.** `hν`, `ρuD`, `kτ` are ordinary notation. Greek is notation rather than language: a paper in
  any language writes Delta and nu, and requiring Greek to be declared produced 463 files of findings
  on the repository this came from, every one of them correct text. The dangerous half -- a capital
  Greek letter with a Latin twin inside a Latin word -- is caught by its own rule, with no declaration
  needed. Latin `I` against `l` is not flagged either: both are legitimate and nothing in the text
  says which was meant.
- **`script_mix` does not decide for you which scripts are foreign.** Hangul is a defect in a Japanese
  document and the entire point of a Korean one, so that check stays off until you declare your
  scripts -- and the result says, in the notes, that it did not run.
- **`reference_script` does not execute anything unless you ask.** Running a repository's own scripts
  to see whether their selftests pass means running its code; `--run-selftests` turns it on, and the
  result says plainly when it did not run.
- **`ck_dud` treats an imported check helper as somebody else's contract.** A collector defined in the
  file and read only by that file is the defect; a helper obtained from another module is the standard
  fix for it. An earlier draft demanded you name your helper in a config file first, and reported 17
  healthy suites as duds until you did.

## Two rules that outrank any single guard

**A guard that scanned nothing may not report clean.** Every check reports its denominator, the runner
refuses a zero one unless you pass `--allow-empty`, and the count is printed beside the verdict:

```text
script_mix: clean over 1284 files
ck_dud: not applicable here
  note: no test_*.py in scope; nothing was checked
private_terms: not applicable here
  note: no private_terms.terms_file configured, so NOTHING was checked ...
```

```text
script_mix: clean over 0 files
  note: no text file in scope; nothing was checked
  note: the scope resolved to no file at all, which is not the same as having nothing to check;
        treating it as a broken scope, not a clean bill
ERROR a denominator of zero is not a clean bill: script_mix looked at nothing.
```

Those two look identical from inside a guard -- both end with nothing scanned -- and the difference
is the whole rule. A repository with no test files has nothing for `ck_dud` to do; a scope whose
`include` stopped matching has everything for it to do and no way to know. So the denominator that
decides is **the files the scope resolved to**, not the files of the guard's own kind: walk real
files and find none of yours, and that is "not applicable"; resolve to nothing at all, and that is
the alarm. Collapsing the two is not hypothetical -- an early fix made a repository without tests
not-applicable, which also made a broken scope not-applicable, and switched the headline rule off.

A scope that stopped resolving, a directory that moved, a pattern that quietly stopped matching: all
of them look exactly like a repository with no problems.

**A guard that broke is not a guard that found something.** They are separated by exit code, because a
chain that reads any non-zero exit as "a violation" turns a crashed tool into a blocked commit with a
misleading message, and one that ignores non-zero turns it into silence.

`health` is the same rule one level up. It **discovers** the guards rather than taking a list, because
a hard-coded list is how a new guard joins a repository and is never health-checked. Discovering
*zero* guards where you declared they live -- an `include` in `guardset.json` -- is a failure of
`health` itself and never a clean bill; so is a scope that resolved to no file at all. In a
repository that never claimed to have a guard, finding none is simply a repository without guards,
and saying so beats failing: the first version failed, which made the `python -m guardset` above exit
3 on every ordinary repository, and a tool that always fails is a tool nobody runs. It records every run, and reports
two shapes from that history: a guard that has never passed, and a guard that has never done anything
but pass. The first is a gate nobody can satisfy. The second may be a healthy guard or one whose
checks cannot fail, and `health` says so rather than guessing.

## Install and use

Python 3.10 or newer. Nothing else.

```bash
pip install git+https://github.com/polyketide/guardset        # use it

git clone https://github.com/polyketide/guardset && cd guardset
pip install -e ".[dev]"        # develop it; dev brings pytest, the package itself needs nothing
python -m pytest -q
```

```bash
python -m guardset                                  # every guard, over the current directory
python -m guardset ck_dud script_mix                # only those
python -m guardset --staged                         # judge only what the commit adds, where supported
python -m guardset --repo ../other-project
python -m guardset --module destructive --explain   # one module's own command line
python -m guardset --selftest-all                   # every module's selftest
```

Installing also puts a `guardset` command on the path.

A bare guard name means *run that guard*, never *hand the rest of the arguments to that module*. An
early draft conflated the two, so `guardset ck_dud script_mix` printed a docstring and exited 0 while
checking nothing; `--module` is the explicit way in, and a test pins the difference.

## Configuration

`guardset.json` at the repository root. Everything is optional, and a guard's own section overrides
the top level. A file that exists but does not parse raises rather than falling back to the defaults,
because a scope that silently reverts is how a guard comes to read a different set of files than its
owner believes.

```json
{
  "include": ["src/*", "docs/*"],
  "exclude": ["vendor/*"],

  "identifier":       { "disable": ["phone_intl"] },
  "reference_script": { "disable": ["tmp"] },
  "script_mix":       { "expected_scripts": ["latin", "han", "hiragana", "katakana"] },
  "ck_dud":           { "check_names": ["must"], "shared_factory": "from mypkg._ck import make_ck" },
  "private_terms":    { "terms_file": ".private-terms", "substring": false },
  "destructive":      { "no_delete": ["~/notes"], "no_bulk_add": ["~/notes"],
                        "no_trash_empty": true, "deny_commands": ["brew autoremove"] }
}
```

With no file at all, everything in the repository is in scope except the usual machine-generated
directories, and the rules that need a declaration say that they did not run. An unknown rule id or
script name is refused with the list of known ones, rather than ignored.

**`private_terms` ships no list and never will.** The terms are the thing you are protecting. Point
`terms_file` at a file your `.gitignore` excludes; with nothing configured the guard reports a
denominator of zero rather than a clean bill, and a configured file that cannot be read raises.

## Escape hatches

Four of the guards honour a marker -- the four that judge the text of a file:
`script-mix:ok`, `identifier:ok`, `private:ok`, `reference-script:ok`. The other three have nothing
for a marker to sit on: `ck_dud` and `health` judge a whole file's behaviour rather than a line in
it, and `destructive` judges a command that was never in a file.

- On a line **with other content**, it exempts that line.
- On a line of its **own**, within the first 20 lines, it exempts the whole file.

The distinction is load-bearing. Writing a marker beside one offending value in a header would
otherwise take the entire file out of scope: the broadest escape reachable by the narrowest-looking
edit. One implementation in `guardset.core` serves every guard, after three of them turned out to have
three subtly different answers to the same question, and a test asserts the rule is written out once.

Use a marker where the thing genuinely belongs -- a LICENSE, a CITATION file, a maintainer list, a
test fixture -- so the exposure is a recorded decision rather than an oversight. The guards in this
package are themselves the clearest case: a guard's fixtures cannot be told apart from the defect it
hunts, so `script_mix` and `reference_script` exempt their own source on a line of its own, with the
reason beside it. `identifier` deliberately does not: its fixtures are exempt one line at a time, so
that anything added to that file later is still read. A standalone marker would have been the
broadest escape reachable by the smallest edit, which is what this section warns about.

## As a pre-commit hook

```bash
#!/bin/sh
# .git/hooks/pre-commit
python -m guardset --staged || exit 1
```

`--staged` judges only what the commit adds, where the guard supports it. That matters: a backlog in
files nobody is touching must not block a commit that has nothing to do with it, or the hook gets
bypassed and then nothing is checked at all.

`destructive` is a different shape -- it judges one shell command handed to it on stdin, as a
`PreToolUse` hook for an agent rather than a check over a tree:

```json
{"hooks": {"PreToolUse": [{"matcher": "Bash",
  "hooks": [{"type": "command", "command": "python -m guardset.destructive"}]}]}}
```

It only ever denies; a command it does not recognise produces no output and exit 0, so the normal
permission flow decides. It fails open on malformed input, because a guard that crashes must not take
every shell call down with it -- and the cost of that trade is that a bug in it is a hole, which is
why its selftest forces each rule and each malformed input rather than trusting them.

Failing open covers malformed **input**, not a malformed **invocation**: a flag it does not know is a
usage error (exit 2), not an allow. A hook whose command line is wrong has never once checked
anything, and reporting that as "allowed" would hide the misconfiguration for as long as the hook
stays installed.

## Exit codes

| code | meaning |
|---|---|
| 0 | clean |
| 1 | findings |
| 2 | usage error |
| 3 | a guard raised, or looked at nothing |

A refusal is a one-line message, not a traceback.

## Tests

```bash
python -m guardset --selftest-all   # 398 cases, no pytest needed, about a second
python -m pytest -q                 # 65 further tests, needs pytest
```

The selftests live in the modules, so they run anywhere the package runs, including from an installed
copy with nothing else present. The pytest suite does not repeat them; it checks what spans modules:

- that every module really does import only the standard library,
- that every module answers the same `--selftest` flag, which is the interface `health` discovers,
- that the file-exemption rule is written out exactly once and means one thing in all four guards
  that have one,
- that every module answers `--help` with its own name and exit 0, and an unknown flag with exit 2,
- that a zero denominator is not a clean bill and a broken guard is not a finding,
- that **the package passes the guards it asks you to adopt**, and that the test files here are not
  themselves duds,
- and that the numbers in this README are still true: one test reads this file, pulls them out and
  checks them, which is why the paragraph you are reading cannot quietly go stale.

CI runs the selftests on 3.10 and 3.12 with **nothing installed at all**, the pytest suite separately,
and the package against its own repository.

Every selftest case here is a judgement about one input -- this must fire, this must not -- rather
than a number this implementation happened to produce. There are no regression-pinned values to
mistake for an independent reference.

## What it will not do

- **It will not find a bare personal name.** No pattern recognises one. That needs `private_terms`
  with your own list, plus a person reading the diff.
- **`destructive` is not a sandbox.** Indirection its parser cannot see is not caught: `bash -c`,
  `eval`, `xargs rm`, a python one-liner, a path held in a variable. It raises the floor.
- **It will not tell you the code is correct.** Every guard here is about a property of the text, not
  of the behaviour. `ck_dud` tells you a test file can fail; it does not tell you the test is right.
- **It will not judge what it cannot see.** Scope is yours to set, and a guard that was pointed at the
  wrong place reports a denominator so you can tell.
- **It cannot grant anything.** Every guard either objects or says nothing.

Passing every check means the text is self-consistent and nothing obvious is leaking. It does not mean
the change is a good idea.

## Provenance

These guards were extracted from a private research repository, where each of them was written after
something went wrong. The incidents are kept in the module docstrings, because a rule without its
reason is the first thing somebody deletes. See [PROVENANCE.md](PROVENANCE.md) for what was changed on
the way out and how the extraction is checked.

## License

MIT. See `LICENSE`.
