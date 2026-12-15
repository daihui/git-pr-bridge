"""Synchronize one Bitbucket source and its private GitHub destination."""

import http.client
import json
import re
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlencode

from .config import Project

ERRORS = (
    OSError,
    ValueError,
    KeyError,
    RuntimeError,
    subprocess.SubprocessError,
    http.client.HTTPException,
)


def ci_status(gh, sha):
    statuses = gh(f"commits/{sha}/status?per_page=100")
    states = [s["state"] for s in statuses["statuses"]]
    # Combined state covers any legacy status contexts not on the first page.
    if statuses.get("total_count", 0):
        states.append(statuses["state"])
    page = 1
    while True:
        checks = gh(f"commits/{sha}/check-runs?filter=latest&per_page=100&page={page}")
        for run in checks["check_runs"]:
            if run["status"] != "completed":
                states.append("pending")
            elif run["conclusion"] not in ("skipped", "neutral"):
                states.append(run["conclusion"])
        if checks["total_count"] <= page * 100:
            break
        page += 1
    if any(s not in {"success", "pending"} for s in states):
        return "FAILED"
    return "INPROGRESS" if not states or "pending" in states else "SUCCESSFUL"


def branch_name(ref):
    name = ref["id"]
    if not name.startswith("refs/heads/"):
        raise ValueError("Expected a branch target")
    return name.removeprefix("refs/heads/")


class Bridge:
    def __init__(self, project: Project, root: Path, bb, gh, transport):
        self.project = project
        self.path = root / "prs.json"
        self.bb = bb
        self.gh = gh
        self.transport = transport

    def lookup(self, number):
        project = self.project
        branch = project.prefix + str(number)
        owner = project.github.split("/")[0]
        query = urlencode(
            {
                "state": "all",
                "head": f"{owner}:{branch}",
                "per_page": 100,
                "sort": "created",
                "direction": "desc",
            }
        )
        for pr in self.gh("pulls?" + query):
            head = pr["head"]
            if head["ref"] != branch or (head.get("repo") or {}).get("full_name") != project.github:
                continue
            marker = f"<!-- {project.project.lower()}-pr:{number} -->"
            if marker not in (pr["body"] or ""):
                raise ValueError("Existing GitHub PR is not managed by this bridge")
            return pr
        return None

    def report(self, number, state, comment_id):
        project = self.project
        link = f"{project.gh_url}/pull/{state['github']}"
        heading = f"{project.project} GitHub sync · {link}"
        text = f"{heading}\n\n{state['phase']} · CI {state['ci']} · {state['sha'][:12]}"
        path = f"{project.pulls}/{number}"
        comment = None
        if comment_id:
            comment = self.bb.request(f"{path}/comments/{comment_id}")
        else:
            for activity in self.bb.pages(path + "/activities"):
                item = activity.get("comment") or {}
                if (
                    item.get("text", "").startswith(heading + "\n")
                    and item["author"]["name"] == project.username
                ):
                    comment = item
                    break
        if comment is None:
            comment = self.bb.request(path + "/comments", "POST", text=text)
        elif comment["text"] != text:
            comment = self.bb.request(
                f"{path}/comments/{comment['id']}", "PUT", text=text, version=comment["version"]
            )
        self.bb.request(
            f"/rest/build-status/1.0/commits/{state['sha']}",
            "POST",
            key=f"{project.build_prefix or project.namespace}-GH-PR-{number}",
            name=f"GitHub PR #{state['github']}",
            state=state["ci"],
            url=link,
            description=state["phase"],
        )
        return comment["id"]

    def ensure_pull(self, pull, saved, base):
        project = self.project
        number = int(pull["id"])
        source = pull["fromRef"]["latestCommit"]
        previous = saved.get("sha")
        pr = self.lookup(number)
        if pr:
            tip = pr["head"]["sha"]
            if pr["state"] == "closed" and tip == source:
                return pr
            if pr["state"] == "open" and previous and tip not in (previous, source):
                raise ValueError("Unexpected changes to the managed GitHub PR")
            previous = previous or tip
        if not pr or pr["state"] == "closed" or pr["head"]["sha"] != source:
            same_repo = pull["fromRef"]["repository"]["id"] == pull["toRef"]["repository"]["id"]
            source_ref = pull["fromRef"]["id"] if same_repo else None
            self.transport.stage(number, source, previous, source_ref)
        if not pr or pr["state"] == "closed":
            link = f"{project.bitbucket_url}/{project.repo_path}/pull-requests/{number}/overview"
            author = pull["author"]["user"]["name"].replace("`", "").replace("\n", " ")
            return self.gh(
                "pulls",
                "POST",
                head=project.prefix + str(number),
                base=base,
                title=f"[{project.project} #{number}] {pull['title']}"[:240],
                body=f"<!-- {project.project.lower()}-pr:{number} -->\nSource: {link}\n"
                f"Bitbucket author: `{author}`\n\n"
                "Review on GitHub. Send revisions through the Bitbucket PR.",
            )
        if pr["base"]["ref"] != base:
            return self.gh(f"pulls/{pr['number']}", "PATCH", base=base)
        if pr["head"]["sha"] != source:
            return self.gh(f"pulls/{pr['number']}")
        return pr

    def reconcile(self, pull, saved, apply):
        number = int(pull["id"])
        source = pull["fromRef"]["latestCommit"]
        base = branch_name(pull["toRef"])
        if not re.fullmatch("[0-9a-f]{40}", source) or base.startswith(self.project.prefix):
            raise ValueError("Unsupported head or bridge target")
        if not apply:
            print(f"Preview Bitbucket PR {number}: {source[:12]} -> {self.project.prefix}{number}")
            return saved
        pr = self.ensure_pull(pull, saved, base)
        # A successful Git push may be visible on the branch before the PR API.
        # Only repeat the read, never republish a ref or send CI for a stale head.
        for delay in (1, 2, 4):
            if pr["head"]["sha"] == source and pr["base"]["ref"] == base:
                break
            if pr["state"] != "open":
                break
            time.sleep(delay)
            pr = self.gh(f"pulls/{pr['number']}")
        if pr["head"]["sha"] != source or pr["base"]["ref"] != base:
            raise ValueError("GitHub has not observed the expected PR head and base yet")
        phase = "GitHub 评审中"
        if pr.get("merged_at"):
            phase = "GitHub 已合入 " + pr["merge_commit_sha"][:12]
        elif pr["state"] == "closed":
            phase = "GitHub 已关闭，未合并"
        ci = ci_status(self.gh, source)
        state = dict(sha=source, github=pr["number"], base=base, phase=phase, ci=ci)
        print(f"Bitbucket #{number} -> GitHub #{pr['number']} {source[:12]} {phase} {ci}")
        if all(saved.get(k) == v for k, v in state.items()):
            return saved
        fresh = self.bb.request(f"{self.project.pulls}/{number}")
        if (
            fresh["state"] != "OPEN"
            or fresh["fromRef"]["latestCommit"] != source
            or branch_name(fresh["toRef"]) != base
        ):
            raise ValueError("Bitbucket changed while reconciling, retry next round")
        previous_id = saved.get("comment") if saved.get("github") == pr["number"] else None
        state["comment"] = self.report(number, state, previous_id)
        return state

    def withdraw(self, number, saved):
        # A missing row in a paginated result cannot by itself authorize closure.
        pull = self.bb.request(f"{self.project.pulls}/{number}")
        if pull["state"] not in ("DECLINED", "MERGED"):
            return False
        pr = self.lookup(number)
        if pr and pr["number"] == saved["github"] and pr["state"] == "open":
            if pr["head"]["sha"] != saved["sha"]:
                raise ValueError("Unexpected GitHub head during withdrawal")
            self.gh(f"pulls/{pr['number']}", "PATCH", state="closed")
        return True

    def sweep(self, apply):
        state = json.loads(self.path.read_text()) if self.path.exists() else {}
        failed = False
        pulls = {str(p["id"]): p for p in self.bb.pages(self.project.pulls, state="OPEN")}
        print(f"{len(pulls)} open Bitbucket PR(s)")
        for key in sorted(pulls.keys() | state.keys()):
            try:
                if key in pulls:
                    state[key] = self.reconcile(pulls[key], state.get(key, {}), apply)
                elif apply and self.withdraw(int(key), state[key]):
                    del state[key]
                if apply:
                    temp = self.path.with_suffix(".tmp")
                    temp.write_text(json.dumps(state, sort_keys=True) + "\n")
                    temp.replace(self.path)
            except ERRORS as exc:
                failed = True
                print(f"Bitbucket #{key}: {exc}", file=sys.stderr)
        return failed
