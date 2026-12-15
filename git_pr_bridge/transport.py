"""Transfer Git objects in a project-specific bare cache without executing the worktree."""

import os
import shlex
import subprocess
from pathlib import Path

from .config import Project


def git(repo, env, *args):
    return subprocess.run(
        ["git", "-C", str(repo), "-c", "core.hooksPath=/dev/null", *args],
        env=env,
        check=True,
        stdout=subprocess.PIPE,
        text=True,
        timeout=180,
    ).stdout.strip()


class Transport:
    def __init__(self, project: Project, root: Path, github=None):
        self.github = github
        self.repo = root / "objects.git"
        self.bb = project.bb_git
        self.gh = project.gh_url + ".git"
        self.prefix = project.prefix
        self.env = dict(os.environ, GIT_TERMINAL_PROMPT="0", GIT_NO_REPLACE_OBJECTS="1")
        if project.token_env:
            self.env.pop(project.token_env, None)
        ssh = [
            "ssh",
            "-o",
            "BatchMode=yes",
            "-o",
            "StrictHostKeyChecking=yes",
            "-o",
            "ConnectTimeout=15",
        ]
        if project.ssh_key:
            ssh += ["-i", str(Path(project.ssh_key).expanduser()), "-o", "IdentitiesOnly=yes"]
        self.bb_env = dict(self.env, GIT_SSH_COMMAND=shlex.join(ssh))

    def fetch(self, env, remote, ref):
        self.repo.mkdir(exist_ok=True)
        git(self.repo, self.env, "init", "--bare", "--quiet")
        git(self.repo, self.env, "check-ref-format", ref)
        git(self.repo, env, "fetch", "--quiet", "--no-tags", remote, ref)
        return git(self.repo, self.env, "rev-parse", "FETCH_HEAD^{commit}")

    def head(self, env, remote, ref):
        current = git(self.repo, env, "ls-remote", "--refs", remote, ref).split()
        return current[0] if current else ""

    def stage(self, number, source, previous, source_ref):
        ref = source_ref or f"refs/pull-requests/{number}/from"
        if not ref.startswith(("refs/heads/", "refs/pull-requests/")):
            raise ValueError("Invalid source reference")
        if self.fetch(self.bb_env, self.bb, ref) != source:
            raise ValueError("Bitbucket PR changed during fetch, retry next round")
        target = f"refs/heads/{self.prefix}{number}"
        current = (
            self.github.branch_tip(f"{self.prefix}{number}")
            if self.github
            else self.head(self.env, self.gh, target)
        )
        if current == source:
            return
        if current and current != previous:
            raise ValueError("Unexpected GitHub branch tip, refusing to overwrite")
        # Follow a contributor's rebase only if the known previous head still matches.
        git(
            self.repo,
            self.env,
            "push",
            "--quiet",
            f"--force-with-lease={target}:{current}",
            self.gh,
            f"{source}:{target}",
        )

    def mirror(self, branch, apply):
        """Publish a selected branch by fast-forward only. Never prune target refs."""
        ref = f"refs/heads/{branch}"
        self.repo.mkdir(exist_ok=True)
        current = self.head(self.bb_env, self.bb, ref)
        if self.github:
            tip = self.github.branch_tip(branch)
            if not tip:
                raise ValueError(f"Missing GitHub branch: {branch}")
            if current == tip:
                return
        source = self.fetch(self.env, self.gh, ref)
        if current == source:
            return
        print(f"{branch}: {current[:12] or 'new'} -> {source[:12]}")
        if current:
            destination = self.fetch(self.bb_env, self.bb, ref)
            git(self.repo, self.env, "merge-base", "--is-ancestor", destination, source)
        if apply:
            git(self.repo, self.bb_env, "push", "--quiet", self.bb, f"{source}:{ref}")
            if self.head(self.bb_env, self.bb, ref) != source:
                raise RuntimeError(f"{branch} verification failed")
