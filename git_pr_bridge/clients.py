"""API clients restricted to the configured repositories."""

import base64
import http.client
import json
import os
import subprocess
from urllib.parse import quote, urlencode, urlsplit

from .config import Project


class GitHub:
    def __init__(self, project: Project):
        self.project = project

    def __call__(self, path, method="GET", **fields):
        api = f"repos/{self.project.github}/{path}".rstrip("/")
        cmd = ["gh", "api", "--hostname", "github.com", "--method", method, api]
        if fields:
            cmd += ["--input", "-"]
        result = subprocess.run(
            cmd,
            input=json.dumps(fields) if fields else None,
            text=True,
            capture_output=True,
            timeout=60,
        )
        if result.returncode:
            raise RuntimeError(f"GitHub {method} {path.split('?')[0]} failed")
        return json.loads(result.stdout)

    def branch_tip(self, branch):
        # Matching refs may return siblings such as pr-10 when pr-1 is absent.
        refs = self("git/matching-refs/heads/" + quote(branch, safe="/"))
        for ref in refs:
            if ref["ref"] == "refs/heads/" + branch:
                return ref["object"]["sha"]
        return ""

    def verify(self, write):
        info = self("")
        if info["full_name"] != self.project.github:
            raise ValueError("Unexpected GitHub repository")
        if (write or self.project.pull_requests) and not info["private"]:
            raise ValueError("Expected the configured private GitHub repository")
        if write and not info["permissions"]["push"]:
            raise ValueError("Missing GitHub write access")


def bitbucket_auth(project: Project):
    if project.token_env:
        value = os.environ.get(project.token_env)
        if not value:
            raise ValueError(f"Missing {project.token_env}")
        return "Bearer " + value
    url = f"{project.bitbucket_url}/scm/{project.project.lower()}/{project.slug}.git"
    result = subprocess.run(
        ["git", "credential", "fill"],
        input=f"url={url}\nusername={project.username}\n\n",
        text=True,
        capture_output=True,
        timeout=10,
        check=True,
    )
    fields = dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)
    if fields["username"] != project.username:
        raise ValueError("Unexpected Bitbucket Git account")
    auth = fields["username"] + ":" + fields["password"]
    return "Basic " + base64.b64encode(auth.encode()).decode()


class Bitbucket:
    def __init__(self, project: Project):
        self.url = urlsplit(project.bitbucket_url)
        self.authorization = bitbucket_auth(project)

    def request(self, path, method="GET", **fields):
        headers = {"Authorization": self.authorization, "Content-Type": "application/json"}
        connection = (
            http.client.HTTPSConnection
            if self.url.scheme == "https"
            else http.client.HTTPConnection
        )
        conn = connection(self.url.hostname, self.url.port, timeout=30)
        try:
            conn.request(
                method, self.url.path + path, json.dumps(fields) if fields else None, headers
            )
            response = conn.getresponse()
            if not 200 <= response.status < 300:
                raise RuntimeError(f"Bitbucket {method} {path} returned {response.status}")
            data = response.read()
            return json.loads(data) if data else None
        finally:
            conn.close()

    def pages(self, path, **params):
        start = 0
        while True:
            result = self.request(path + "?" + urlencode(dict(params, start=start, limit=100)))
            yield from result["values"]
            if result["isLastPage"]:
                return
            if result["nextPageStart"] <= start:
                raise ValueError("Invalid Bitbucket page cursor")
            start = result["nextPageStart"]
