import subprocess
from dataclasses import replace

import pytest

from git_pr_bridge import mirror
from git_pr_bridge.clients import GitHub
from git_pr_bridge.config import Project
from git_pr_bridge.transport import Transport, git


@pytest.fixture
def repositories(tmp_path, monkeypatch):
    p = Project(
        "test",
        "example/test",
        "https://example.test",
        "ORG",
        "test",
        "user",
        mirror_all_default="develop",
    )
    t = Transport(p, tmp_path)
    src, dst = tmp_path / "src", tmp_path / "dst"
    src.mkdir()
    dst.mkdir()
    t.gh, t.bb = str(src), str(dst)
    git(dst, t.env, "init", "--bare", "-q")
    git(src, t.env, "init", "--initial-branch=develop", "-q")
    git(src, t.env, "config", "user.name", "Test")
    git(src, t.env, "config", "user.email", "test@example.org")
    git(src, t.env, "commit", "--allow-empty", "-qm", "first")
    # Exercise real Git refs without requiring git-lfs on CI.
    calls = []

    def run(repo, env, *args):
        if args[0] == "lfs":
            calls.append(args)
            return "pointer" if args[1] == "ls-files" else ""
        return git(repo, env, *args)

    monkeypatch.setattr(mirror, "git", run)
    return p, t, src, dst, calls


def test_all_refs_and_lfs(repositories):
    p, t, src, dst, calls = repositories
    git(src, t.env, "tag", "-a", "-m", "release", "v1")
    git(src, t.env, "branch", "user/work")
    git(src, t.env, "branch", p.prefix + "42")
    mirror.publish_all(p, t, False)
    assert not git(dst, t.env, "for-each-ref")
    assert [c[1] for c in calls] == ["ls-files"]
    calls.clear()
    mirror.publish_all(p, t, True)
    assert [c[1] for c in calls] == ["ls-files", "fetch", "push"]
    assert git(dst, t.env, "for-each-ref", "--format=%(refname)").splitlines() == [
        "refs/heads/develop",
        "refs/heads/user/work",
        "refs/tags/v1",
    ]
    assert git(dst, t.env, "rev-parse", "v1") == git(src, t.env, "rev-parse", "v1")
    calls.clear()
    git(src, t.env, "branch", "-D", "user/work")
    git(src, t.env, "tag", "-d", "v1")
    mirror.publish_all(p, t, True)
    assert not calls
    old = git(dst, t.env, "rev-parse", "develop")
    git(src, t.env, "commit", "--allow-empty", "-qm", "next")
    mirror.publish_all(p, t, True)
    assert git(dst, t.env, "rev-parse", "develop") != old
    assert git(dst, t.env, "rev-parse", "user/work", "v1^{}").splitlines() == [old, old]
    git(src, t.env, "tag", "v1")
    with pytest.raises(subprocess.CalledProcessError):
        mirror.publish_all(p, t, True)
    assert git(dst, t.env, "rev-parse", "v1^{}") == old


def test_divergence_and_missing_default(repositories):
    p, t, src, dst, _ = repositories
    with pytest.raises(ValueError, match="Missing source"):
        mirror.publish_all(replace(p, mirror_all_default="absent"), t, True)
    mirror.publish_all(p, t, True)
    old = git(dst, t.env, "rev-parse", "develop")
    git(src, t.env, "commit", "--allow-empty", "--amend", "-qm", "unrelated")
    with pytest.raises(subprocess.CalledProcessError):
        mirror.publish_all(p, t, True)
    assert git(dst, t.env, "rev-parse", "develop") == old


def test_lfs_failure_blocks_publication(repositories, monkeypatch):
    p, t, _, dst, _ = repositories
    run = mirror.git

    def fail(repo, env, *args):
        if args[:2] == ("lfs", "push"):
            raise RuntimeError("LFS failed")
        return run(repo, env, *args)

    monkeypatch.setattr(mirror, "git", fail)
    with pytest.raises(RuntimeError, match="LFS failed"):
        mirror.publish_all(p, t, True)
    assert not git(dst, t.env, "for-each-ref")


def test_public_source_is_read_only(repositories, monkeypatch):
    p, *_ = repositories
    monkeypatch.setattr(
        GitHub,
        "__call__",
        lambda self, path: dict(full_name=p.github, private=False, permissions={"push": True}),
    )
    with pytest.raises(ValueError, match="private"):
        GitHub(p).verify(write=False)
    public = GitHub(replace(p, pull_requests=False))
    public.verify(write=False)
    with pytest.raises(ValueError, match="private"):
        public.verify(write=True)
    with pytest.raises(ValueError, match="one mirror mode"):
        replace(p, mirror_branches=["main"])
    with pytest.raises(ValueError, match="overlaps"):
        replace(p, mirror_all_default=p.prefix + "1")
