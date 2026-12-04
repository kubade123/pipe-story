"""Windows/macOS are case-insensitive: `./jobs.svelte` from Jobs.svelte resolved to
Jobs.svelte itself and broke the Windows build. Fail on Linux for any such clash."""
import subprocess
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _key(path: str) -> str:
    k = path.lower()
    # `x.svelte.ts` is imported as `./x.svelte`, which collides with X.svelte
    for ext in (".ts", ".js"):
        if k.endswith(".svelte" + ext):
            return k[: -len(ext)]
    for ext in (".ts", ".js"):
        if k.endswith(ext):
            return k[: -len(ext)]
    return k


def test_no_case_or_extension_collisions():
    files = subprocess.run(
        ["git", "ls-files", "app/src", "mobile/src"],
        cwd=ROOT, capture_output=True, text=True, check=True,
    ).stdout.split()
    groups = defaultdict(list)
    for f in files:
        groups[_key(f)].append(f)
    bad = [g for g in groups.values() if len(g) > 1]
    assert not bad, f"case-insensitive name collisions: {bad}"
