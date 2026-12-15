from copy import deepcopy
from pathlib import Path

import pytest

from git_pr_bridge.config import Project
from git_pr_bridge.sync import Bridge
from git_pr_bridge.transport import Transport, git

PROJECT = Project(
    name="demo",
    github="example/acme",
    project="GROUP",
    slug="acme",
    username="sync-bot",
    bitbucket_url="https://bb.example.com",
)


class Company:
    def __init__(self):
        self.pull = {
            "id": 7,
            "title": "Change handling",
            "state": "OPEN",
            "author": {"user": {"name": "colleague"}},
            "fromRef": {"latestCommit": "a" * 40, "repository": {"id": 3}, "id": "refs/heads/fix"},
            "toRef": {"id": "refs/heads/main", "repository": {"id": 3}},
        }
        self.comment = None
        self.builds = []
        self.posts = 0

    def pages(self, path, **params):
        if path == PROJECT.pulls:
            return [deepcopy(self.pull)] if self.pull["state"] == "OPEN" else []
        assert path == PROJECT.pulls + "/7/activities"
        return [{"comment": self.comment}] if self.comment else []

    def request(self, path, method="GET", **data):
        if path == PROJECT.pulls + "/7":
            return deepcopy(self.pull)
        if "/comments" in path:
            if method == "POST":
                self.posts += 1
                self.comment = dict(id=5, version=0, author={"name": "sync-bot"}, **data)
            if method == "PUT":
                assert data["version"] == self.comment["version"]
                self.comment.update(text=data["text"], version=data["version"] + 1)
            return self.comment
        assert path == f"/rest/build-status/1.0/commits/{self.pull['fromRef']['latestCommit']}"
        self.builds.append(data)


class Upstream:
    def __init__(self):
        self.pulls = []
        self.sha = ""
        self.result = "pending"

    def __call__(self, path, method="GET", **data):
        if path.startswith("pulls?"):
            assert "head=example%3Abridge%2Fpr-7" in path
            return deepcopy(self.pulls[::-1])
        if path == "pulls":
            assert method == "POST" and data["base"] == "main"
            self.pulls.append(
                dict(
                    number=len(self.pulls) + 1,
                    state="open",
                    body=data["body"],
                    head=dict(ref=data["head"], sha=self.sha, repo={"full_name": PROJECT.github}),
                    base=dict(ref=data["base"]),
                )
            )
        elif path.endswith("/status?per_page=100"):
            return {"statuses": []}
        elif "check-runs" in path:
            checks = (
                []
                if self.result == "pending"
                else [{"status": "completed", "conclusion": self.result}]
            )
            return {"check_runs": checks, "total_count": len(checks)}
        else:
            assert path == "pulls/1"
            self.pulls[-1].update(data)
        return deepcopy(self.pulls[-1])


@pytest.fixture()
def pair(tmp_path, monkeypatch):
    upstream = Upstream()

    def stage(number, source, previous, source_ref):
        assert source_ref == "refs/heads/fix"
        assert number == 7
        upstream.sha = source
        if upstream.pulls and upstream.pulls[-1]["state"] == "open":
            upstream.pulls[-1]["head"]["sha"] = source

    bb = Company()
    tr = Transport(PROJECT, tmp_path)
    monkeypatch.setattr(tr, "stage", stage)
    return bb, upstream, Bridge(PROJECT, tmp_path, bb, upstream, tr)


def test_updates_and_feedback_are_idempotent(tmp_path, pair):
    bb, gh, bridge = pair
    assert not bridge.sweep(False)
    assert not gh.pulls and not list(tmp_path.iterdir())
    assert not bridge.sweep(True)
    assert "colleague" in gh.pulls[0]["body"]
    assert bb.builds[-1]["state"] == "INPROGRESS"
    assert not bridge.sweep(True)
    assert len(bb.builds) == 1
    (tmp_path / "prs.json").unlink()
    assert not bridge.sweep(True)
    bb.pull["fromRef"]["latestCommit"] = "b" * 40
    gh.result = "failure"
    assert not bridge.sweep(True)
    assert bb.builds[-1]["state"] == "FAILED"
    gh.pulls[0].update(state="closed", merged_at="today", merge_commit_sha="c" * 40)
    gh.result = "success"
    assert not bridge.sweep(True)
    assert not bridge.sweep(True)
    assert len(gh.pulls) == bb.posts == 1
    assert "已合入 cccccccccccc" in bb.comment["text"]
    assert bb.builds[-1]["state"] == "SUCCESSFUL"
    assert bb.pull["state"] == "OPEN"


def test_withdrawal_closes_only_the_linked_pr(tmp_path, pair):
    bb, gh, bridge = pair
    assert not bridge.sweep(True)
    bb.pull["state"] = "DECLINED"
    assert not bridge.sweep(True)
    assert gh.pulls[0]["state"] == "closed"


def test_retry_after_comment_and_reject_unmanaged_pr(tmp_path, pair, monkeypatch):
    bb, gh, bridge = pair
    original = bb.request

    def fail_build(path, *args, **kwargs):
        if "build-status" in path:
            raise RuntimeError("write interrupted")
        return original(path, *args, **kwargs)

    monkeypatch.setattr(bb, "request", fail_build)
    assert bridge.sweep(True) == 1
    monkeypatch.setattr(bb, "request", original)
    assert bridge.sweep(True) == 0
    assert bb.posts == len(gh.pulls) == 1
    gh.pulls[0]["body"] = "unmanaged"
    assert bridge.sweep(True) == 1
    assert len(bb.builds) == 1


def test_stage_preserves_author_sha_and_protects_unexpected_head(tmp_path, monkeypatch):
    # Two local Git repositories exercise the same PR refs and compare-and-swap push.
    source = tmp_path / "source"
    target = tmp_path / "target.git"
    source.mkdir()
    target.mkdir()
    env = {"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"}
    git(target, env, "init", "--bare", "-q")
    git(source, env, "init", "--initial-branch=main", "-q")
    git(source, env, "config", "user.name", "Colleague")
    git(source, env, "config", "user.email", "author@example.invalid")
    transport = Transport(PROJECT, tmp_path)
    transport.gh = str(target)
    transport.bb = str(source)
    branch = "bridge/pr-7"

    def commit(message):
        git(source, env, "commit", "--allow-empty", "-q", "-m", message)
        sha = git(source, env, "rev-parse", "HEAD").strip()
        git(source, env, "update-ref", "refs/pull-requests/7/from", sha)
        return sha

    initial = commit("baseline")
    git(source, env, "push", str(target), "main:main")
    head = commit("review")
    transport.stage(7, head, None, None)
    assert git(target, env, "rev-parse", branch).strip() == head
    assert git(target, env, "show", "-s", "--format=%an", branch).strip() == "Colleague"
    assert git(target, env, "rev-parse", "main").strip() == initial
    newer = commit("review update")
    with pytest.raises(ValueError, match="changed during fetch"):
        transport.stage(7, head, head, None)
    with pytest.raises(ValueError, match="refusing to overwrite"):
        transport.stage(7, newer, initial, None)
    transport.stage(7, newer, head, "refs/heads/main")
    assert git(target, env, "rev-parse", branch).strip() == newer
    assert git(target, env, "rev-parse", "main").strip() == initial
    assert not (Path(tmp_path) / "objects.git" / "index").exists()


@pytest.mark.parametrize("lag", [2, 10])
def test_lagging_pr_read_does_not_republish_or_report_stale_ci(pair, monkeypatch, lag):
    bb, gh, bridge = pair
    assert not bridge.sweep(True)
    stale = deepcopy(gh.pulls[0])
    bb.pull["fromRef"]["latestCommit"] = "b" * 40
    reads = []
    writes = []
    stage = bridge.transport.stage

    def delayed(path, method="GET", **data):
        if path == "pulls/1" and method == "GET":
            reads.append(path)
            if len(reads) <= lag:
                return stale
        return gh(path, method, **data)

    def record_stage(*args):
        writes.append(args)
        return stage(*args)

    monkeypatch.setattr(bridge, "gh", delayed)
    monkeypatch.setattr(bridge.transport, "stage", record_stage)
    monkeypatch.setattr("git_pr_bridge.sync.time.sleep", lambda delay: None)
    assert bridge.sweep(True) == (lag > 4)
    assert len(writes) == 1
    assert len(reads) == min(lag + 1, 4)
    assert len(bb.builds) == (1 if lag > 4 else 2)
    assert len(gh.pulls) == bb.posts == 1
