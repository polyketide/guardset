"""guardset -- pre-commit guards for the mistakes a language model makes in a repository.

Each guard answers one question, blocks rather than warns when the answer is decidable from the
source, and carries a `--selftest` that forces it to fire. Two rules hold across all of them:

* **A guard that scanned nothing may not report clean.** Every check reports its denominator, and the
  runner refuses a zero one unless you ask for it. A scope that stopped resolving looks exactly like a
  repository with no problems.
* **Found nothing and broke are different answers**, separated by exit code: 0 clean, 1 findings,
  2 usage, 3 the guard itself failed.

    guardset.ck_dud            a test file that reports PASS whatever its checks say
    guardset.script_mix        characters the eye cannot tell apart
    guardset.identifier        personal identifiers in files meant to be public
    guardset.reference_script  a shipped script that no longer runs, or carries a local path
    guardset.private_terms     embargoed terms, reading a pure move as a move
    guardset.destructive       a hook that refuses destructive shell commands
    guardset.health            whether these guards can still fail

Scope is configuration (`guardset.json`), never a built-in list of one repository's folders.
"""
__version__ = "0.1.0"

__all__ = ["ck_dud", "core", "destructive", "diffread", "health", "identifier",
           "private_terms", "reference_script", "runner", "script_mix"]
