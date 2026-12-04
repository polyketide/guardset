"""`python -m guardset` -- run the guards over a repository.

    python -m guardset                        every guard, over the current directory
    python -m guardset ck_dud script_mix      only those
    python -m guardset --staged               judge only what the commit adds, where supported
    python -m guardset --module destructive --explain    one module's own command line
    python -m guardset --selftest-all         every module's selftest

A bare guard name means "run that guard", never "hand the rest of the arguments to that module":
those are different things and the first draft of this file conflated them, so `guardset ck_dud
script_mix` printed a docstring instead of checking anything and still exited 0. `--module` is the
explicit way in.
"""
from __future__ import annotations

import importlib
import sys

MODULES = ("core", "diffread", "ck_dud", "script_mix", "identifier", "reference_script",
           "private_terms", "destructive", "health", "runner")


def _selftest_all() -> int:
    failed = []
    for name in MODULES:
        mod = importlib.import_module(f"guardset.{name}")
        rc = mod.main(["--selftest"]) if hasattr(mod, "main") else mod._selftest()
        if rc:
            failed.append(name)
    print(f"\n{len(MODULES) - len(failed)}/{len(MODULES)} modules passed"
          + (f"; failed: {', '.join(failed)}" if failed else ""))
    return 1 if failed else 0


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == "--selftest-all":
        return _selftest_all()
    if argv and argv[0] == "--selftest":
        return _selftest_all()
    if argv and argv[0] == "--module":
        if len(argv) < 2 or argv[1] not in MODULES:
            print(f"--module wants one of: {', '.join(MODULES)}", file=sys.stderr)
            return 2
        return importlib.import_module(f"guardset.{argv[1]}").main(argv[2:])
    from .runner import main as run_main
    return run_main(argv)


if __name__ == "__main__":
    sys.exit(main())
