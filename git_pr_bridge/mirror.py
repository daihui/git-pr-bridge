"""Publish all source branches and tags using a dedicated fetch-only snapshot."""

import shlex
from pathlib import Path

from .transport import git


def _refs(output):
    result = {}
    for line in output.splitlines():
        oid, ref = line.split()
        if ref.startswith(("refs/heads/", "refs/tags/")) and not ref.endswith("^{}"):
            result[ref] = oid
    return result


def _source(project, transport):
    if not project.github_read_key:
        return transport.gh, transport.env
    ssh = [
        "ssh",
        "-o",
        "BatchMode=yes",
        "-o",
        "IdentitiesOnly=yes",
        "-o",
        "StrictHostKeyChecking=yes",
        "-o",
        "ConnectTimeout=15",
        "-i",
        str(Path(project.github_read_key).expanduser()),
    ]
    if project.github_known_hosts:
        hosts = Path(project.github_known_hosts).expanduser()
        ssh += ["-o", f"UserKnownHostsFile={hosts}"]
    return f"git@github.com:{project.github}.git", dict(
        transport.env,
        GIT_SSH_COMMAND=shlex.join(ssh),
        GIT_CONFIG_NOSYSTEM="1",
        GIT_CONFIG_GLOBAL="/dev/null",
    )


def publish_all(project, transport, apply):
    # The PR staging cache may contain Bitbucket-only objects. Never publish from it.
    repo = transport.repo.parent / "snapshot.git"
    repo.mkdir(mode=0o700, exist_ok=True)
    source, read = _source(project, transport)
    write = transport.bb_env
    git(repo, read, "init", "--bare", "--quiet")
    git(repo, read, "config", "remote.origin.url", source)
    git(repo, write, "config", "remote.bitbucket.url", transport.bb)
    primary = "refs/heads/" + project.mirror_all_default
    reserved = "refs/heads/" + project.prefix
    git(
        repo,
        read,
        "fetch",
        "--quiet",
        "--prune",
        "--no-tags",
        "origin",
        "+refs/heads/*:refs/heads/*",
        "+refs/tags/*:refs/tags/*",
        "^" + reserved + "*",
    )
    snapshot = _refs(
        git(
            repo,
            read,
            "for-each-ref",
            "--format=%(objectname) %(refname)",
            "refs/heads",
            "refs/tags",
        )
    )
    # An earlier prefix configuration can leave excluded refs in the local cache.
    if any(ref.startswith(reserved) for ref in snapshot):
        raise ValueError("Reserved PR branch in mirror snapshot")
    if primary not in snapshot:
        raise ValueError(f"Missing source branch {primary}")
    git(repo, read, "symbolic-ref", "HEAD", primary)

    def destination():
        return _refs(git(repo, write, "ls-remote", "--refs", "--heads", "--tags", "bitbucket"))

    before = destination()
    changed = [ref for ref, oid in snapshot.items() if before.get(ref) != oid]
    print(
        f"{len(snapshot)} source refs, {len(changed)} changed, "
        f"{len(before.keys() - snapshot.keys())} destination-only preserved"
    )
    if not changed:
        return
    if git(repo, read, "ls-tree", "HEAD", ".lfsconfig"):
        raise ValueError("Repository-specific LFS configuration requires review")
    if git(repo, read, "lfs", "ls-files", "--all", "--long"):
        print("LFS pointers found")
        if apply:
            git(repo, read, "lfs", "fetch", "--all", "origin")
            git(repo, write, "lfs", "push", "--all", "bitbucket")
    # First establish the default branch. No force, no target deletion, even for tags.
    batches = [[primary]] if primary in changed else []
    batches.append([ref for ref in changed if ref != primary])
    for group in batches:
        if group:
            opts = [] if apply else ["--dry-run"]
            git(
                repo,
                write,
                "push",
                "--porcelain",
                *opts,
                "bitbucket",
                *(f"{ref}:{ref}" for ref in group),
            )
    if apply:
        actual = destination()
        missing = [ref for ref, oid in snapshot.items() if actual.get(ref) != oid]
        if missing:
            raise RuntimeError(f"Failed verification: {', '.join(missing)}")
        print("Published snapshot verified")
