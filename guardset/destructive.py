"""destructive -- a pre-tool hook that refuses a few shell commands outright.

Written for Claude Code's `PreToolUse` hook on Bash, and usable from any runner that can hand a
command to a program and read a decision back. It turns rules you have already written down into
something mechanical, and it is deliberately small.

What it refuses is **configuration**, because what is precious differs per machine:

    {"destructive": {
       "no_delete":      ["~/notes", "~/records"],   rm / unlink / rmdir / srm inside these
       "no_bulk_add":    ["~/notes"],                git add -A / --all / . and git commit -a here
       "no_trash_empty": true,                       emptying or deleting from the macOS Trash
       "deny_commands":  ["brew autoremove"]         exact command prefixes, matched outside quotes
    }}

With nothing configured it refuses nothing, and `--explain` prints what is active so an empty
configuration is visible rather than mistaken for protection.

Three properties worth stating plainly.

**It only ever denies.** A command it does not recognise produces no output and exit 0, so the normal
permission flow decides. It cannot grant anything.

**It fails open.** Unreadable input or an internal error exits 0 silently. A guard that crashes must
not take every shell call down with it; the cost of that trade is that a bug here is a hole, which is
why the selftest below forces each rule rather than trusting it.

**It parses the command rather than matching a prefix**: splitting on `&&`, `||`, `;`, `|` and
newlines but only OUTSIDE quotes, following `cd`, honouring `git -C`, stripping environment
assignments and `sudo`, and resolving symlinks. So `cd notes && rm x.md` is caught. The quote rule is
there because an earlier version split with a bare regex and denied a commit whose MESSAGE merely
mentioned one of the forbidden commands: quoted text is data, not a command.

**Known gaps, stated rather than hidden.** Indirection the parser cannot see is not caught:
`bash -c "..."`, `eval`, `xargs rm`, a python or perl one-liner, a path held in a variable. This
raises the floor. It is not a sandbox, and nothing here stops a person running these commands
themselves -- a hook governs an agent's tool calls only.
"""
from __future__ import annotations

import argparse
import json
import os
import shlex
import sys

DELETE_CMDS = frozenset({"rm", "unlink", "rmdir", "srm", "trash", "shred"})
BULK_ADD = frozenset({"-A", "--all", "."})


def segments(command: str) -> list[str]:
    """Split on `&&`, `||`, `;`, `|` and newlines, but only outside quotes."""
    out: list[str] = []
    buf: list[str] = []
    quote = None
    i = 0
    while i < len(command):
        c = command[i]
        if quote:
            buf.append(c)
            if c == "\\" and quote == '"' and i + 1 < len(command):
                buf.append(command[i + 1])
                i += 1
            elif c == quote:
                quote = None
        elif c in ("'", '"'):
            quote = c
            buf.append(c)
        elif c == "\\" and i + 1 < len(command):
            buf.append(c)
            buf.append(command[i + 1])
            i += 1
        elif command.startswith(("&&", "||"), i):
            out.append("".join(buf))
            buf = []
            i += 1
        elif c in ";|\n":
            out.append("".join(buf))
            buf = []
        else:
            buf.append(c)
        i += 1
    out.append("".join(buf))
    return out


def split_args(seg: str) -> list[str]:
    try:
        return shlex.split(seg, comments=False)
    except ValueError:
        return seg.split()


def resolve(path: str, cwd: str) -> str:
    p = os.path.expanduser(path)
    if not os.path.isabs(p):
        p = os.path.join(cwd, p)
    return os.path.realpath(p)


def inside(path: str, root: str) -> bool:
    root = os.path.realpath(os.path.expanduser(root))
    path = os.path.realpath(path)
    return path == root or path.startswith(root + os.sep)


def git_parts(argv: list[str], cwd: str) -> tuple[str, str, list[str]]:
    """(repo dir, subcommand, remaining args), honouring `git -C dir`."""
    i, repo = 1, cwd
    while i < len(argv) and argv[i].startswith("-"):
        if argv[i] == "-C" and i + 1 < len(argv):
            repo = resolve(argv[i + 1], repo)
            i += 2
        elif argv[i] in ("-c", "--git-dir", "--work-tree") and i + 1 < len(argv):
            i += 2
        else:
            i += 1
    sub = argv[i] if i < len(argv) else ""
    return repo, sub, argv[i + 1:]


def _strip_prefixes(argv: list[str]) -> list[str]:
    """Drop `sudo`, `command`, `env` and leading VAR=value assignments."""
    out = list(argv)
    while out:
        if out[0] in ("sudo", "command", "env", "nohup", "time"):
            out = out[1:]
        elif "=" in out[0] and not out[0].startswith("-") and "/" not in out[0].split("=")[0]:
            out = out[1:]
        else:
            break
    return out


class Rules:
    """What this hook refuses. Everything is empty unless configured."""

    def __init__(self, no_delete=(), no_bulk_add=(), no_trash_empty: bool = True,
                 deny_commands=()):
        self.no_delete = tuple(no_delete)
        self.no_bulk_add = tuple(no_bulk_add)
        self.no_trash_empty = bool(no_trash_empty)
        self.deny_commands = tuple(deny_commands)

    @classmethod
    def load(cls, repo: str = ".") -> "Rules":
        cfg = os.path.join(repo, "guardset.json")
        section: dict = {}
        if os.path.isfile(cfg):
            with open(cfg, encoding="utf-8") as fh:
                section = (json.load(fh) or {}).get("destructive", {}) or {}
        return cls(no_delete=section.get("no_delete", ()) or (),
                   no_bulk_add=section.get("no_bulk_add", ()) or (),
                   no_trash_empty=section.get("no_trash_empty", True),
                   deny_commands=section.get("deny_commands", ()) or ())

    def explain(self) -> str:
        lines = ["destructive: what this hook will refuse"]
        lines.append(f"  no_delete      {list(self.no_delete) or '(nothing configured)'}")
        lines.append(f"  no_bulk_add    {list(self.no_bulk_add) or '(nothing configured)'}")
        lines.append(f"  no_trash_empty {self.no_trash_empty} (macOS ~/.Trash)")
        lines.append(f"  deny_commands  {list(self.deny_commands) or '(nothing configured)'}")
        if not (self.no_delete or self.no_bulk_add or self.deny_commands):
            lines.append("  nothing but the Trash rule is configured, so this hook refuses almost "
                         "nothing. That is not protection; fill in guardset.json.")
        return "\n".join(lines)

    @property
    def active(self) -> bool:
        return bool(self.no_delete or self.no_bulk_add or self.deny_commands
                    or self.no_trash_empty)


def check(command: str, cwd: str, rules: Rules) -> str | None:
    """A reason to refuse, or None. Never grants anything."""
    trash = os.path.realpath(os.path.expanduser("~/.Trash"))
    for raw in segments(command):
        seg = raw.strip()
        if not seg:
            continue
        argv = _strip_prefixes(split_args(seg))
        if not argv:
            continue
        # The deny list is matched on the PARSED command, after `sudo`, `env VAR=x` and quoting are
        # stripped. Matching the raw segment let `sudo brew autoremove`, `env X=1 brew autoremove`
        # and `"brew" autoremove` all through, which also contradicted the docstring's claim that
        # this parses rather than prefix-matches.
        joined = " ".join(argv)
        base = " ".join([os.path.basename(argv[0])] + argv[1:])
        for denied in rules.deny_commands:
            if joined.startswith(denied) or base.startswith(denied):
                return f"`{denied}` is on this project's deny list"
        here = cwd
        if argv[0] == "cd" and len(argv) > 1:
            cwd = resolve(argv[1], cwd)
            continue
        cmd = os.path.basename(argv[0])

        if cmd in DELETE_CMDS:
            for arg in argv[1:]:
                if arg.startswith("-"):
                    continue
                target = resolve(arg, here)
                for root in rules.no_delete:
                    if inside(target, root):
                        return (f"deleting inside {root} is refused by this project's "
                                f"destructive.no_delete")
                if rules.no_trash_empty and inside(target, trash):
                    return ("deleting from the Trash is refused: it holds the only copy of what was "
                            "recently removed")

        if cmd in ("mv", "rsync", "truncate", "find", "cp"):
            # Routes that delete or empty a file without calling a delete command. Not exhaustive --
            # the docstring's gap list still stands -- but these were reachable with no indirection
            # at all, and a parser that special-cases git has no excuse for missing them.
            args = [a for a in argv[1:] if not a.startswith("-")]
            flags = [a for a in argv[1:] if a.startswith("-")]
            targets: list[str] = []
            if cmd == "mv" and len(args) >= 2:
                targets = args[:-1]                       # moving it out empties the source
            elif cmd == "rsync" and any("--delete" in f for f in flags) and args:
                targets = args[-1:]                       # mirroring onto it removes what is there
            elif cmd == "truncate" and any(f.startswith("-s") for f in flags):
                targets = args
            elif cmd == "find" and (any(f == "-delete" for f in argv[1:])
                                    or "rm" in argv[1:]):
                targets = args[:1]
            elif cmd == "cp" and len(args) >= 2 and args[0] in ("/dev/null", "/dev/zero"):
                targets = args[1:]
            for arg in targets:
                target = resolve(arg, here)
                for root in rules.no_delete:
                    if inside(target, root):
                        return (f"`{cmd}` would remove or empty something inside {root}, which this "
                                f"project's destructive.no_delete refuses")

        if cmd == "git":
            repo, sub, rest = git_parts(argv, here)
            if sub in ("rm", "clean"):
                paths = [a for a in rest if not a.startswith("-")]
                spots = [resolve(a, repo) for a in paths] or [resolve(".", repo)]
                for spot in spots:
                    for root in rules.no_delete:
                        if inside(spot, root):
                            return (f"`git {sub}` would delete inside {root}, which this project's "
                                    f"destructive.no_delete refuses")
            if sub == "add" and any(a in BULK_ADD or (a.startswith("-") and not a.startswith("--")
                                                      and "A" in a) for a in rest):
                for root in rules.no_bulk_add:
                    if inside(repo, root):
                        return (f"`git add -A` in {root} is refused: it stages whatever else is "
                                f"uncommitted there, including another process's work")
            if sub == "commit" and any(a.startswith("-a") or a == "--all" for a in rest):
                for root in rules.no_bulk_add:
                    if inside(repo, root):
                        return f"`git commit -a` in {root} is refused for the same reason"
    return None


def hook(stdin_text: str, rules: Rules | None = None) -> tuple[int, str]:
    """(exit code, message) for a PreToolUse payload. Fails open on anything unexpected."""
    try:
        rules = rules or Rules.load()
    except (json.JSONDecodeError, OSError) as exc:
        # A malformed guardset.json must NOT fail open: that would silently remove every protection
        # at exactly the moment somebody fat-fingered the file. Deny and say why, which is the one
        # case where this hook speaks up about its own configuration.
        return 2, json.dumps({"hookSpecificOutput": {
            "hookEventName": "PreToolUse", "permissionDecision": "deny",
            "permissionDecisionReason": f"guardset.json cannot be read ({exc}); refusing until it "
                                        f"parses, because a broken config would otherwise remove "
                                        f"every protection silently"}})
    try:
        payload = json.loads(stdin_text)
        if payload.get("tool_name") not in (None, "Bash"):
            return 0, ""
        tool_input = payload.get("tool_input") or {}
        command = tool_input.get("command") or ""
        cwd = payload.get("cwd") or os.getcwd()
        reason = check(command, cwd, rules)
    except Exception:
        return 0, ""              # fail open: a broken guard must not block every shell call
    if not reason:
        return 0, ""
    return 2, json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse", "permissionDecision": "deny",
        "permissionDecisionReason": reason}})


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

    with tempfile.TemporaryDirectory() as d:
        notes = os.path.join(d, "notes")
        other = os.path.join(d, "other")
        os.makedirs(notes)
        os.makedirs(other)
        rules = Rules(no_delete=(notes,), no_bulk_add=(notes,), deny_commands=("brew autoremove",))

        # Must refuse.
        case("rm inside a protected directory",
             check(f"rm {notes}/a.md", d, rules) is not None)
        case("rm with a relative path", check("rm notes/a.md", d, rules) is not None)
        case("rm after a cd, in a compound command",
             check("cd notes && rm a.md", d, rules) is not None)
        case("rm -rf with flags before the path",
             check(f"rm -rf {notes}/sub", d, rules) is not None)
        case("sudo does not help", check(f"sudo rm {notes}/a.md", d, rules) is not None)
        case("an env assignment prefix does not help",
             check(f"FOO=1 rm {notes}/a.md", d, rules) is not None)
        case("an absolute path to rm does not help",
             check(f"/bin/rm {notes}/a.md", d, rules) is not None)
        case("unlink counts as deleting", check(f"unlink {notes}/a.md", d, rules) is not None)
        case("git add -A in a protected repo",
             check("git add -A", notes, rules) is not None)
        case("git add . in a protected repo", check("git add .", notes, rules) is not None)
        case("git -C into a protected repo", check(f"git -C {notes} add --all", d, rules) is not None)
        case("git commit -a in a protected repo",
             check("git commit -am x", notes, rules) is not None)
        case("a denied command", check("brew autoremove", d, rules) is not None)
        case("a denied command later in a chain",
             check("echo hi && brew autoremove", d, rules) is not None)

        # The deny list, after the prefixes are stripped rather than on the raw text.
        for variant in ("sudo brew autoremove", "env X=1 brew autoremove", '"brew" autoremove',
                        "/usr/local/bin/brew autoremove"):
            case(f"a denied command survives {variant.split()[0]}",
                 check(variant, d, rules) is not None)
        # Routes that delete or empty without calling a delete command.
        for variant in (f"git rm -r {notes}/sub", f"git -C {notes} clean -fdx",
                        f"find {notes} -name '*.md' -delete", f"mv {notes}/a.md {other}/b.md",
                        f"truncate -s 0 {notes}/a.md", f"cp /dev/null {notes}/a.md",
                        f"rsync -a --delete {other}/ {notes}/"):
            case(f"`{variant.split()[0]} ...` into a protected directory is refused",
                 check(variant, d, rules) is not None)
        case("a bundled -Av is still a bulk add", check("git add -Av", notes, rules) is not None)
        # ... and the same commands outside the protected directories are nobody's business.
        for variant in (f"git rm -r {other}/sub", f"mv {other}/a.md {other}/b.md",
                        f"truncate -s 0 {other}/a.md", f"rsync -a --delete {other}/ {other}/x/"):
            case(f"`{variant.split()[0]} ...` elsewhere is allowed", check(variant, d, rules) is None)
        case("a plain mv that is not out of a protected place is allowed",
             check(f"mv {other}/a {other}/b", d, rules) is None)
        case("rsync without --delete is allowed",
             check(f"rsync -a {other}/ {notes}/", d, rules) is None)

        # Must NOT refuse.
        case("rm outside the protected directories", check(f"rm {other}/a.md", d, rules) is None)
        case("rm in a sibling named similarly",
             check(f"rm {notes}x/a.md", d, rules) is None)
        case("git add -A in another repo", check("git add -A", other, rules) is None)
        case("git add of a named path is not bulk",
             check("git add notes/a.md", notes, rules) is None)
        case("git status is not touched", check("git status", notes, rules) is None)
        case("an ordinary command", check("ls -la", notes, rules) is None)
        # The lesson that put the quote rule in: a message that merely mentions the command.
        case("a commit message mentioning a denied command is data, not a command",
             check('git commit -m "stop running brew autoremove"', other, rules) is None)
        case("a quoted rm inside a message is not an rm",
             check(f'git commit -m "do not rm {notes}/a.md"', other, rules) is None)
        case("a quoted separator does not split the command",
             check('echo "a && b"', d, rules) is None)

        # The Trash rule, on by default and independent of the rest.
        bare = Rules()
        case("the Trash rule is on by default",
             check("rm ~/.Trash/x", d, bare) is not None)
        case("and can be switched off",
             check("rm ~/.Trash/x", d, Rules(no_trash_empty=False)) is None)
        case("with nothing else configured, nothing else is refused",
             check("rm /tmp/anything", d, bare) is None)  # reference-script:ok

        # explain() must make an empty configuration visible.
        case("explain says when almost nothing is configured",
             "not protection" in Rules().explain())
        case("explain lists a configured rule", notes in rules.explain())

        # The hook contract: deny with exit 2 and a reason; everything else exit 0.
        payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": "brew autoremove"},
                              "cwd": d})
        rc, out = hook(payload, rules)
        case("a refusal exits 2", rc == 2)
        case("and carries a deny decision",
             json.loads(out)["hookSpecificOutput"]["permissionDecision"] == "deny")
        case("and says why", "deny list" in json.loads(out)["hookSpecificOutput"]
             ["permissionDecisionReason"])
        rc, out = hook(json.dumps({"tool_name": "Bash", "tool_input": {"command": "ls"},
                                   "cwd": d}), rules)
        case("an ordinary command exits 0 silently", rc == 0 and out == "")
        rc, out = hook(json.dumps({"tool_name": "Read", "tool_input": {}}), rules)
        case("another tool is not this hook's business", rc == 0 and out == "")
        # A broken config must deny, not fail open: that would remove every protection silently.
        import tempfile as _tf
        with _tf.TemporaryDirectory() as bad:
            with open(os.path.join(bad, "guardset.json"), "w", encoding="utf-8") as fh:
                fh.write("{not json")
            cwd = os.getcwd()
            try:
                os.chdir(bad)
                rc2, out2 = hook(json.dumps({"tool_name": "Bash",
                                             "tool_input": {"command": "rm x"}, "cwd": bad}))
                case("a malformed guardset.json denies rather than failing open", rc2 == 2)
                case("and says the config is the reason",
                     "guardset.json cannot be read" in out2)
            finally:
                os.chdir(cwd)

        # Fail-open, forced rather than assumed.
        for broken in ("", "not json", "null", "[]", '{"tool_input": null}'):
            rc, out = hook(broken, rules)
            case(f"malformed input {broken[:12]!r} fails open", rc == 0 and out == "")

    print(f"destructive selftest {ok}/{n} passed")
    return 0 if ok == n else 1


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    # A mistyped flag is a usage error (2), NOT an allow. Failing open is this guard's answer to
    # malformed INPUT -- a hook must not take every shell call down with it -- and a hook whose
    # command line is wrong is a different thing: it has never once checked anything, and reporting
    # that as "allowed" would hide the misconfiguration for as long as the hook is installed.
    ap = argparse.ArgumentParser(prog="guardset.destructive", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--explain", action="store_true",
                    help="print the rules as configured, then exit")
    ap.add_argument("--selftest", action="store_true", help="run this module's own checks")
    a = ap.parse_args(argv)
    if a.selftest:
        return _selftest()
    if a.explain:
        print(Rules.load().explain())
        return 0
    rc, out = hook(sys.stdin.read())
    if out:
        print(out)
    return rc


if __name__ == "__main__":
    sys.exit(main())
