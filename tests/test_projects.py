from dataclasses import replace
from pathlib import Path

import pytest

from git_pr_bridge import cli
from git_pr_bridge.clients import GitHub
from git_pr_bridge.config import Project, load_projects
from git_pr_bridge.transport import Transport, git


def mapping(name):
    return f"""
[[projects]]
name="{name}"
github="acme/{name}"
bitbucket_url="https://bb.example.org/bitbucket"
project="EX"
slug="{name}"
username="robot"
"""


def test_duplicate_and_unknown_config(tmp_path):
    config = tmp_path / "projects.toml"
    config.write_text(mapping("demo") + mapping("other").replace("acme/other", "acme/demo"))
    with pytest.raises(ValueError, match="Duplicate"):
        load_projects(config)
    config.write_text(mapping("demo") + 'mirror_branches=["bridge/pr-7"]')
    with pytest.raises(ValueError, match="overlaps"):
        load_projects(config)
    config.write_text(mapping("demo") + 'pull_requests="false"')
    with pytest.raises(ValueError, match="boolean"):
        load_projects(config)
    config.write_text(mapping("demo"))
    with pytest.raises(SystemExit):
        cli.main(["--config", str(config), "--project", "missing"])


def test_second_project_runs_when_first_fails(tmp_path, monkeypatch):
    config = tmp_path / "projects.toml"
    config.write_text(mapping("engine") + mapping("docs"))
    args = ["--config", str(config), "--state-dir", str(tmp_path / "state")]
    runs = []

    def run(project, root, apply):
        runs.append((project.name, apply))
        if project.name == "engine":
            raise RuntimeError("unavailable")

    monkeypatch.setattr(cli, "run_project", run)
    assert cli.main(args) == 1
    assert runs == [("engine", False), ("docs", False)]
    runs.clear()
    assert cli.main([*args, "--project", "docs", "--apply"]) == 0
    assert runs == [("docs", True)]


def test_project_isolation_and_state(tmp_path, monkeypatch):
    config = tmp_path / "projects.toml"
    config.write_text(mapping("engine") + mapping("docs"))
    first, second = load_projects(config)
    paths = []

    def sweep(self, apply):
        assert self.transport.repo.parent == self.path.parent
        paths.append(self.path)
        assert not self.path.exists()
        self.path.write_text('{"7": {}}')
        return False

    monkeypatch.setattr(cli.Bridge, "sweep", sweep)
    monkeypatch.setattr(cli, "Bitbucket", lambda project: object())
    monkeypatch.setattr(cli.GitHub, "verify", lambda self, write: None)
    assert not cli.run_project(first, tmp_path, True)
    assert not cli.run_project(second, tmp_path, True)
    assert paths[0] != paths[1]
    assert replace(first, github="another/engine").namespace != first.namespace
    assert replace(first, username="new-bot").namespace == first.namespace


@pytest.mark.parametrize("private,push", [(False, True), (True, False)])
def test_guard_destination(tmp_path, private, push, monkeypatch):
    cfg = tmp_path / "config"
    cfg.write_text(mapping("demo"))
    project = load_projects(cfg)[0]
    info = dict(full_name=project.github, private=private, permissions=dict(push=push))
    monkeypatch.setattr(GitHub, "__call__", lambda self, path: info)
    with pytest.raises(ValueError):
        GitHub(project).verify(write=True)


def test_fast_forward_preview_and_refusal(tmp_path):
    import subprocess

    project = Project(
        name="docs",
        github="example/docs",
        project="TEAM",
        slug="docs",
        bitbucket_url="https://bb.example.org",
        username="bot",
        pull_requests=False,
        mirror_branches=["main"],
    )
    transport = Transport(project, tmp_path)
    upstream = tmp_path / "upstream"
    target = tmp_path / "mirror.git"
    upstream.mkdir()
    target.mkdir()
    transport.gh, transport.bb = str(upstream), str(target)
    env = transport.env
    git(upstream, env, "init", "-q", "--initial-branch=main")
    git(target, env, "init", "-q", "--bare")
    git(upstream, env, "config", "user.name", "Test")
    git(upstream, env, "config", "user.email", "user@example.org")
    git(upstream, env, "commit", "--allow-empty", "-qm", "base")
    initial = git(upstream, env, "rev-parse", "HEAD")
    transport.mirror("main", False)
    assert not git(target, env, "for-each-ref")
    transport.mirror("main", True)
    assert git(target, env, "rev-parse", "main") == initial
    git(upstream, env, "commit", "--allow-empty", "-qm", "second")
    transport.mirror("main", True)
    accepted = git(target, env, "rev-parse", "main")
    assert accepted != initial
    git(upstream, env, "switch", "-c", "independent", initial)
    git(upstream, env, "commit", "--allow-empty", "-qm", "different")
    git(upstream, env, "branch", "-f", "main", "HEAD")
    with pytest.raises(subprocess.CalledProcessError):
        transport.mirror("main", True)
    assert git(target, env, "rev-parse", "main") == accepted


def test_example_loads():
    assert load_projects(Path("projects.example.toml"))[0].mirror_branches == []


def test_github_branch_tip_ignores_prefix_neighbors(monkeypatch):
    project = Project("sample", "example/sample", "https://bb.example.org", "TEAM", "source", "bot")
    refs = [{"ref": "refs/heads/bridge/pr-10", "object": {"sha": "a" * 40}}]
    monkeypatch.setattr(GitHub, "__call__", lambda self, path: refs)
    gh = GitHub(project)
    assert gh.branch_tip("bridge/pr-1") == ""
    assert gh.branch_tip("bridge/pr-10") == "a" * 40


def test_unchanged_mirror_does_not_fetch_or_push(tmp_path, monkeypatch):
    project = Project("docs", "example/docs", "https://bb.example.org", "TEAM", "docs", "bot")
    gh = GitHub(project)
    transport = Transport(project, tmp_path, gh)
    monkeypatch.setattr(transport, "head", lambda *args: "c" * 40)
    monkeypatch.setattr(gh, "branch_tip", lambda branch: "c" * 40)
    monkeypatch.setattr(transport, "fetch", lambda *args: pytest.fail("unnecessary fetch"))
    transport.mirror("main", True)
    monkeypatch.setattr(gh, "branch_tip", lambda branch: "")
    with pytest.raises(ValueError, match="Missing GitHub branch"):
        transport.mirror("main", True)
