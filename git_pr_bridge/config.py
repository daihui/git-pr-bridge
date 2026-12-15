"""Project mappings and private state directories."""

import hashlib
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")


@dataclass(frozen=True)
class Project:
    name: str
    github: str
    bitbucket_url: str
    project: str
    slug: str
    username: str
    ssh_key: str = ""
    ssh_port: int = 7999
    token_env: str = ""
    prefix: str = "bridge/pr-"
    mirror_branches: tuple[str, ...] = ()
    pull_requests: bool = True
    build_prefix: str = ""
    mirror_all_default: str = ""
    github_read_key: str = ""
    github_known_hosts: str = ""

    def __post_init__(self):
        url = urlsplit(self.bitbucket_url)
        if (
            url.scheme not in {"http", "https"}
            or not url.hostname
            or url.username is not None
            or url.query
            or url.fragment
            or self.bitbucket_url.endswith("/")
        ):
            raise ValueError(f"{self.name}: invalid Bitbucket base URL")
        parts = self.github.split("/")
        if len(parts) != 2 or not all(
            NAME.fullmatch(x) for x in (*parts, self.name, self.project, self.slug)
        ):
            raise ValueError("Invalid project or repository name")
        if not self.username or any(c in self.username for c in "\r\n:"):
            raise ValueError(f"{self.name}: invalid Bitbucket username")
        if not 0 < self.ssh_port <= 65535:
            raise ValueError("Invalid SSH port")
        if self.token_env and not re.fullmatch("[A-Za-z_][A-Za-z0-9_]*", self.token_env):
            raise ValueError("Use an environment variable name for token_env")
        if not isinstance(self.pull_requests, bool):
            raise ValueError("pull_requests must be a boolean")
        if not isinstance(self.mirror_branches, (list, tuple)) or not (
            self.pull_requests or self.mirror_branches or self.mirror_all_default
        ):
            raise ValueError("Choose pull_requests, mirror_branches or mirror_all_default")
        if not isinstance(self.mirror_all_default, str):
            raise ValueError("mirror_all_default must name the primary branch")
        if self.mirror_all_default and self.mirror_branches:
            raise ValueError("Choose only one mirror mode")
        if (self.github_read_key or self.github_known_hosts) and not self.mirror_all_default:
            raise ValueError("GitHub read keys are only used by mirror_all_default")
        if self.github_known_hosts and not self.github_read_key:
            raise ValueError("github_known_hosts requires github_read_key")
        branches = [self.mirror_all_default] if self.mirror_all_default else self.mirror_branches
        for branch in (self.prefix + "1", *branches):
            if not all(
                NAME.fullmatch(piece) and ".." not in piece and not piece.endswith((".lock", "."))
                for piece in branch.split("/")
            ):
                raise ValueError(f"Invalid branch: {branch}")
        if not self.prefix or any(b.startswith(self.prefix) for b in branches):
            raise ValueError("Reserved PR prefix overlaps a mirror branch")

    @property
    def repo_path(self):
        return f"projects/{self.project}/repos/{self.slug}"

    @property
    def pulls(self):
        return f"/rest/api/1.0/{self.repo_path}/pull-requests"

    @property
    def bb_git(self):
        host = urlsplit(self.bitbucket_url).hostname
        return f"ssh://git@{host}:{self.ssh_port}/{self.project.lower()}/{self.slug}.git"

    @property
    def gh_url(self):
        return f"https://github.com/{self.github}"

    @property
    def namespace(self):
        # Changes to credentials or polling intervals must not lose an existing pairing.
        identity = f"{self.bitbucket_url}/{self.repo_path} {self.github} {self.prefix}"
        return hashlib.sha256(identity.encode()).hexdigest()[:16]


def load_projects(path: Path) -> list[Project]:
    with path.open("rb") as stream:
        data = tomllib.load(stream)
    if set(data) != {"projects"} or not data["projects"]:
        raise ValueError("Expected [[projects]] entries")
    projects = [Project(**entry) for entry in data["projects"]]
    # A single owner of the target branch namespace and of each source PR.
    for keys in (
        [p.name for p in projects],
        [p.github.lower() for p in projects],
        [(p.bitbucket_url.lower(), p.repo_path.lower()) for p in projects],
    ):
        if len(keys) != len(set(keys)):
            raise ValueError("Duplicate project name, GitHub repository or Bitbucket repository")
    return projects
