"""Start the weekday update before Git checkout, so startup failures reach the task."""
from __future__ import annotations

import fcntl
import os
import stat
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from worktree_policy import CANONICAL_ROOT, git_path, is_linked_to_canonical_repo

CHECKOUT = Path.home() / ".local/share/funeralai-web4/weekday"
DATALESS = getattr(stat, "SF_DATALESS", 0x40000000)


def _read_placeholder(path: Path) -> None:
    # A normal read asks File Provider to materialize the file before Git mmaps it.
    try:
        with path.open("rb") as stream:
            while stream.read(1024 * 1024):
                pass
    except OSError as exc:
        raise RuntimeError(f"iCloud download failed for {path}: {exc}") from exc


def hydrate(paths) -> None:
    pending = [p for p in paths if not p.is_symlink() and p.is_file()
               and getattr(p.stat(), "st_flags", 0) & DATALESS]
    if pending:
        print(f"Reading {len(pending)} iCloud placeholders under {pending[0].parent}", flush=True)
        with ThreadPoolExecutor(max_workers=12) as pool:
            list(pool.map(_read_placeholder, pending))


def git(root: Path, *args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=root, text=True, timeout=180).strip()


def prepare(root: Path, checkout: Path) -> None:
    objects = root / ".git/objects"
    hydrate([root / ".git/packed-refs", objects / "pack/multi-pack-index",
             objects / "info/commit-graph"])
    hydrate(objects.glob("pack/pack-*.*"))
    hydrate(objects.glob("info/commit-graphs/*"))
    hydrate(objects.glob("[0-9a-f][0-9a-f]/*"))
    hydrate((root / ".git/refs").rglob("*"))
    git(root, "fetch", "origin", "main")
    if not checkout.exists():
        git(root, "worktree", "add", "--detach", str(checkout), "origin/main")
    if (checkout.is_symlink() or not is_linked_to_canonical_repo(checkout, root)
            or git_path(checkout, "--show-toplevel") != checkout.resolve()
            or git(checkout, "branch", "--show-current")):
        raise RuntimeError(f"Expected a dedicated detached worktree: {checkout}")
    if git(checkout, "status", "--porcelain"):
        raise RuntimeError(f"Uncommitted work preserved at {checkout}. Inspect before resuming.")
    git(checkout, "merge", "--ff-only", "origin/main")
    # A push failure leaves a clean detached checkout ahead of origin. Only
    # allow the pipeline's own pending content commits to travel with a retry.
    ahead = git(checkout, "log", "--format=%s", "origin/main..HEAD")
    if ahead:
        from repo_profiles import unexpected_paths
        paths = git(checkout, "diff", "--name-only", "-z", "origin/main", "HEAD").split("\0")
        if (set(ahead.splitlines()) != {"content: sync generated data"}
                or unexpected_paths("content", [p for p in paths if p])):
            raise RuntimeError(f"Unexpected local commits preserved at {checkout}")
    print(f"Ready: {checkout} at {git(checkout, 'rev-parse', '--short', 'HEAD')}", flush=True)


def main() -> int:
    if Path(__file__).resolve().parents[1] != CANONICAL_ROOT.resolve():
        raise RuntimeError(f"Start scheduled_update.py from {CANONICAL_ROOT}")
    CHECKOUT.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    lock = os.open(CHECKOUT.parent, os.O_RDONLY)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        prepare(CANONICAL_ROOT, CHECKOUT)
        return subprocess.run(
            [sys.executable, "-u", "-m", "scripts.run_pipeline", "update"], cwd=CHECKOUT,
        ).returncode
    finally:
        os.close(lock)


if __name__ == "__main__":
    sys.exit(main())
