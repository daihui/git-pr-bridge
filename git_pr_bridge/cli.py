"""Run configured Bitbucket PR imports and explicitly selected fast-forward mirrors."""

import argparse
import fcntl
import os
import sys
from pathlib import Path

from .clients import Bitbucket, GitHub
from .config import load_projects
from .mirror import publish_all
from .sync import ERRORS, Bridge
from .transport import Transport


def run_project(project, root, apply):
    folder = root / f"{project.name}-{project.namespace}"
    folder.mkdir(mode=0o700, exist_ok=True)
    with (folder / "sync.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        print(f"[{project.name}] {project.project}/{project.slug} <-> {project.github}")
        gh = GitHub(project)
        gh.verify(write=project.pull_requests and apply)
        transport = Transport(project, folder, gh)
        failed = False
        if project.pull_requests:
            try:
                failed = Bridge(project, folder, Bitbucket(project), gh, transport).sweep(apply)
            except ERRORS as exc:
                failed = True
                print(f"{project.name} PR import: {exc}", file=sys.stderr)
        if project.mirror_all_default:
            try:
                publish_all(project, transport, apply)
            except ERRORS as exc:
                failed = True
                print(f"{project.name} full mirror: {exc}", file=sys.stderr)
        for branch in project.mirror_branches:
            try:
                transport.mirror(branch, apply)
            except ERRORS as exc:
                failed = True
                print(f"{project.name} mirror {branch}: {exc}", file=sys.stderr)
        return failed


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--config", type=Path, default=Path.home() / ".config/git-pr-bridge/projects.toml"
    )
    parser.add_argument(
        "--state-dir", type=Path, default=Path.home() / ".local/state/git-pr-bridge"
    )
    parser.add_argument("--project", help="Only process this configured project")
    parser.add_argument("--apply", action="store_true", help="Publish changes (default: preview)")
    args = parser.parse_args(argv)
    os.environ["GIT_TERMINAL_PROMPT"] = "0"
    try:
        projects = load_projects(args.config)
        if args.project is not None:
            projects = [p for p in projects if p.name == args.project]
            if not projects:
                parser.error("unknown project")
        root = args.state_dir.expanduser()
        root.mkdir(mode=0o700, exist_ok=True, parents=True)
        if root.stat().st_mode & 0o077:
            parser.error("state directory must be private (chmod 700)")
    except (OSError, ValueError, TypeError) as exc:
        parser.error(str(exc))
    failed = False
    for project in projects:
        try:
            if run_project(project, root, args.apply):
                failed = True
        except ERRORS as exc:
            failed = True
            print(f"{project.name}: {exc}", file=sys.stderr)
    return int(failed)
