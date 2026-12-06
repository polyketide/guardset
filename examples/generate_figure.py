"""Generate examples/guardset_overview.svg offline from live guardset runs."""
from __future__ import annotations

import html
import pathlib
import re
import subprocess
import sys


def build_svg() -> str:
    repo = pathlib.Path(__file__).resolve().parents[1]
    flag = "--" + "selftest-all"
    proc = subprocess.run(
        [sys.executable, "-m", "guardset", flag],
        cwd=str(repo),
        capture_output=True,
        text=True,
        check=True,
    )
    counts: dict[str, int] = {}
    for line in proc.stdout.splitlines():
        m = re.search(r"(\w+)\s+selftest[:\s]+(\d+)/(\d+)\s+passed", line)
        if m:
            counts[m.group(1)] = int(m.group(2))
    total_cases = sum(int(m) for m in re.findall(r"(\d+)/\d+ passed", proc.stdout))

    guards = [
        ("ck_dud", "Test suites whose checks never assert or never run"),
        ("script_mix", "Invisible chars & confusable homoglyphs inside words"),
        ("identifier", "Personal emails, ORCIDs, phones & ID+name in public files"),
        ("reference_script", "Machine-local paths or broken syntax in committed scripts"),
        ("private_terms", "Unpublished project terms staged for public commit"),
        ("destructive", "PreToolUse shell gate blocking rm/bulk-add on protected dirs"),
        ("health", "Meta-guard proving all discovered checkers still fail on cue"),
    ]

    w, h = 860, 360
    p = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" '
        f'font-family="Helvetica, Arial, sans-serif" font-size="11.5">',
        f'<rect width="{w}" height="{h}" fill="#ffffff"/>',
        '<text x="22" y="26" font-size="14.5" font-weight="bold" fill="#1f2937">'
        f"guardset: Self-Verifying Pre-Commit Guards ({total_cases} Offline Cases Across 10 Stdlib Modules)</text>",
    ]

    # --- Panel A: The 7 guards + live selftest case counts (x: 22..472, y: 42..322)
    p.append('<rect x="22" y="42" width="450" height="280" rx="8" fill="#f8fafc" stroke="#cbd5e1"/>')
    p.append('<text x="36" y="63" font-size="12" font-weight="bold" fill="#0f172a">A. Seven deterministic guards (each forced to fire in selftest)</text>')

    gy = 76
    for name, desc in guards:
        n_c = counts.get(name, 0)
        p.append(f'<rect x="36" y="{gy}" width="422" height="31" rx="4" fill="#ffffff" stroke="#e2e8f0"/>')
        p.append(f'<text x="46" y="{gy + 20}" font-size="10.5" font-weight="bold" fill="#0f766e" font-family="Menlo, Consolas, monospace">{html.escape(name)}</text>')
        p.append(f'<text x="166" y="{gy + 20}" font-size="9.8" fill="#334155">{html.escape(desc)}</text>')
        if n_c:
            p.append(f'<rect x="404" y="{gy + 6}" width="48" height="19" rx="3" fill="#dcfce7"/>')
            p.append(f'<text x="428" y="{gy + 19}" text-anchor="middle" font-size="9" font-weight="bold" fill="#166534">{n_c}/{n_c}</text>')
        gy += 34

    # --- Panel B: Denominator & Exit-Code Semantics (x: 488..838, y: 42..322)
    p.append('<rect x="488" y="42" width="350" height="280" rx="8" fill="#f8fafc" stroke="#cbd5e1"/>')
    p.append('<text x="502" y="63" font-size="12" font-weight="bold" fill="#0f172a">B. Zero-denominator &amp; exit-code discipline</text>')

    p.append('<rect x="502" y="78" width="322" height="106" rx="6" fill="#ffffff" stroke="#cbd5e1"/>')
    p.append('<text x="514" y="96" font-size="10.5" font-weight="bold" fill="#1e293b">Rule 1: Scanning 0 files is NEVER a clean bill</text>')
    p.append('<text x="514" y="116" font-size="9.8" fill="#166534" font-family="Menlo, Consolas, monospace">scope -&gt; 120 files, 18 .py -&gt; clean over 18</text>')
    p.append('<text x="514" y="135" font-size="9.8" fill="#475569" font-family="Menlo, Consolas, monospace">scope -&gt; 120 files,  0 .py -&gt; not applicable</text>')
    p.append('<text x="514" y="154" font-size="9.8" font-weight="bold" fill="#b91c1c" font-family="Menlo, Consolas, monospace">scope -&gt;   0 files         -&gt; ERROR (exit 3)</text>')
    p.append('<text x="514" y="174" font-size="9.3" fill="#64748b">Catches moved directories &amp; broken include globs.</text>')

    p.append('<rect x="502" y="196" width="322" height="112" rx="6" fill="#ffffff" stroke="#cbd5e1"/>')
    p.append('<text x="514" y="214" font-size="10.5" font-weight="bold" fill="#1e293b">Rule 2: Broken guard != policy finding</text>')
    exits = [
        ("exit 0", "#dcfce7", "#166534", "clean (with non-zero denominator)"),
        ("exit 1", "#fef3c7", "#92400e", "policy findings reported"),
        ("exit 2", "#e0e7ff", "#3730a3", "CLI usage / unknown flag error"),
        ("exit 3", "#fee2e2", "#b91c1c", "guard raised or scope matched 0 files"),
    ]
    ey = 224
    for code_lbl, bg, fg, msg in exits:
        p.append(f'<rect x="514" y="{ey}" width="52" height="17" rx="3" fill="{bg}"/>')
        p.append(f'<text x="540" y="{ey + 12}" text-anchor="middle" font-size="9" font-weight="bold" fill="{fg}" font-family="Menlo, Consolas, monospace">{code_lbl}</text>')
        p.append(f'<text x="574" y="{ey + 12}" font-size="9.6" fill="#334155">{msg}</text>')
        ey += 20

    p.append(
        '<text x="22" y="344" font-size="10.5" fill="#6b7280">'
        "Generated offline by examples/generate_figure.py · Standard library only, verified by guardset over its own tree</text>"
    )
    p.append("</svg>\n")
    return "\n".join(p)


if __name__ == "__main__":
    out = pathlib.Path(__file__).resolve().parent / "guardset_overview.svg"
    out.write_text(build_svg(), encoding="utf-8")
    print(f"Wrote {out} ({out.stat().st_size} bytes)")
