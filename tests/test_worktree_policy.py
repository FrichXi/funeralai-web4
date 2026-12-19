from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from worktree_policy import automation_worktree_allowed, is_linked_to_canonical_repo


def test_linked_worktree_requires_canonical_common_git_dir(tmp_path: Path):
    canonical = tmp_path / "canonical"
    worktree = tmp_path / "worktree"
    canonical.mkdir()
    worktree.mkdir()

    with patch(
        "worktree_policy.git_path",
        return_value=(canonical / ".git").resolve(),
    ):
        assert is_linked_to_canonical_repo(worktree, canonical)

    with patch(
        "worktree_policy.git_path",
        return_value=(tmp_path / "other" / ".git").resolve(),
    ):
        assert not is_linked_to_canonical_repo(worktree, canonical)


def test_automation_exception_is_content_only_and_explicit(tmp_path: Path):
    canonical = tmp_path / "canonical"
    worktree = tmp_path / "codex-worktree"

    with patch("worktree_policy.is_linked_to_canonical_repo", return_value=True):
        assert automation_worktree_allowed(
            worktree,
            "content",
            enabled=True,
            canonical_root=canonical,
        )
        assert not automation_worktree_allowed(
            worktree,
            "release",
            enabled=True,
            canonical_root=canonical,
        )
        assert not automation_worktree_allowed(
            worktree,
            "content",
            enabled=False,
            canonical_root=canonical,
        )


def test_append_worktrees_never_receive_the_exception(tmp_path: Path):
    with patch("worktree_policy.is_linked_to_canonical_repo", return_value=True):
        assert not automation_worktree_allowed(
            tmp_path / "append-20260815",
            "content",
            enabled=True,
            canonical_root=tmp_path / "canonical",
        )


def test_scheduled_checkout_is_isolated_reusable_and_preserves_local_work(tmp_path):
    import pytest
    from scheduled_update import git, prepare

    origin, canonical, checkout = [tmp_path / x for x in ("origin", "main", "weekday")]
    git(tmp_path, "init", "-q", "-b", "main", str(origin))
    (origin / "post").write_text("first")
    git(origin, "add", "post")
    git(origin, "-c", "user.name=test", "-c", "user.email=test@example.org", "commit", "-qm", "init")
    git(tmp_path, "clone", "-q", str(origin), str(canonical))
    (canonical / "post").write_text("private changes")
    prepare(canonical, checkout)
    assert git(checkout, "branch", "--show-current") == ""
    assert (checkout / "post").read_text() == "first"
    (origin / "post").write_text("second")
    git(origin, "-c", "user.name=test", "-c", "user.email=test@example.org", "commit", "-qam", "new")
    prepare(canonical, checkout)
    assert (checkout / "post").read_text() == "second"
    assert (canonical / "post").read_text() == "private changes"
    (checkout / "pending").write_text("keep")
    with pytest.raises(RuntimeError, match="Uncommitted"):
        prepare(canonical, checkout)
    assert (checkout / "pending").read_text() == "keep"
    with pytest.raises(RuntimeError, match="detached"):
        prepare(canonical, canonical)


def test_icloud_placeholder_read_before_fetch(tmp_path, monkeypatch):
    import scheduled_update as job
    import pytest
    from types import SimpleNamespace
    from unittest.mock import Mock

    pack = tmp_path / ".git/objects/pack/pack-test.pack"
    pack.parent.mkdir(parents=True)
    pack.write_bytes(b"test")
    original = Path.stat

    def stat(path, **kwargs):
        result = original(path, **kwargs)
        if path == pack:
            return SimpleNamespace(st_flags=job.DATALESS, st_mode=result.st_mode)
        return result

    monkeypatch.setattr(Path, "stat", stat)
    git = Mock()
    monkeypatch.setattr(job, "git", git)
    with patch.object(Path, "open", side_effect=TimeoutError("offline")):
        with pytest.raises(RuntimeError, match="iCloud download failed"):
            job.prepare(tmp_path, tmp_path / "work")
    git.assert_not_called()
