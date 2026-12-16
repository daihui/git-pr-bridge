# Git PR Bridge

[![Tests](https://github.com/daihui/git-pr-bridge/actions/workflows/test.yml/badge.svg)](https://github.com/daihui/git-pr-bridge/actions/workflows/test.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

English · [简体中文](README.zh-CN.md)

Open a pull request on Bitbucket Server or Data Center, review it on **private GitHub**, and see the result back on Bitbucket. You can also publish branches and tags from GitHub to Bitbucket independently.

```mermaid
flowchart LR
    B[Bitbucket] -->|Open PRs and commits| G[Private GitHub]
    G -->|PR status and CI results| B
    S[Public or private GitHub] -->|Optional branch and tag publishing| B
```

The bridge polls one or more repository pairs. It preserves Git authors and commit IDs. The GitHub account running the bridge opens each PR with a link to the source and the Bitbucket author's name. Review and merge permissions stay with each platform.

## Choose what to sync

| Goal | Project settings | Behavior |
| --- | --- | --- |
| Review Bitbucket PRs on GitHub | `pull_requests = true` | Imports all open PRs into a private repository. Updates a Bitbucket comment and build status. |
| Publish selected branches | `mirror_branches = ["main"]` | Fast-forward only. Does not transfer tags or Git LFS objects. |
| Publish all branches and tags | `mirror_all_default = "main"` | Publishes the default branch first, skips imported PR branches and transfers Git LFS objects. |

Choose at most one publishing mode. Both preserve destination-only refs and stop on divergent history. **For a public GitHub source, explicitly set `pull_requests = false`.** PR import defaults to enabled.

## Quick start

On Linux, install Python 3.11+, Git, OpenSSH and the GitHub CLI. Full publishing also requires Git LFS. The Python runtime uses only the standard library.

```bash
git clone https://github.com/daihui/git-pr-bridge.git
cd git-pr-bridge
gh auth login
gh auth setup-git
install -d -m 700 ~/.config/git-pr-bridge
install -m 600 projects.example.toml ~/.config/git-pr-bridge/projects.toml
```

1. Edit the copied [configuration](projects.example.toml). Add one `[[projects]]` section per repository pair. Each repository may appear only once. For PR import, create the target branch on GitHub first.
2. Set up Bitbucket SSH access and trusted host keys. For PR import, use a Git credential helper or set `token_env` to the **name** of an environment variable holding the token. Use HTTPS for the API.
3. Review [what crosses each repository boundary](SECURITY.md). Imported branches can trigger same-repository CI workflows on GitHub.

Preview one project from the checkout. Replace `engine` if you changed the example name.

```bash
python3 -m git_pr_bridge --project engine
```

Preview reads remote data and may update local caches. It does not write to either host. After checking the project and direction, apply the changes.

```bash
python3 -m git_pr_bridge --project engine --apply
```

Omit `--project` to process all mappings. Use `--config` and `--state-dir` to override the default paths. Alternatively, run `python3 -m pip install .` in a virtual environment and use `git-pr-bridge`.

## Operating notes

- **PR updates.** Send revisions through Bitbucket. The bridge manages `bridge/pr-<number>` by default and checks the previous GitHub head before replacing it. When a tracked source PR is declined or merged, the bridge closes its matching open GitHub PR. It does not merge PRs automatically.
- **Publishing.** Use a single writer for each destination branch. Full publishing checks the resulting refs and pauses if it finds a repository-specific `.lfsconfig` on the default branch before a transfer. PR import transfers Git objects only.
- **State and retries.** Keep project names and branch prefixes stable. Each project has its own lock, state and bare Git cache under `~/.local/state/git-pr-bridge`. A failed project sets a nonzero exit status while the others continue. Correct the error and rerun.
- **Accounts.** Bitbucket identities can vary by project. Full publishing supports a separate GitHub read key and known-hosts file. The GitHub API uses the active CLI account. Run separate services with separate configuration and state for different GitHub accounts.

## Optional systemd timer

After a successful manual run, install the user service from the checkout. The first start **applies all configured mappings**. The timer waits five minutes after each run finishes. Make sure the service can access the required tools and credentials without prompts.

```bash
install -d -m 700 ~/.local/share/git-pr-bridge/git_pr_bridge ~/.config/systemd/user
install -m 600 git_pr_bridge/*.py ~/.local/share/git-pr-bridge/git_pr_bridge/
install -m 600 systemd/git-pr-bridge.* ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user start git-pr-bridge.service
systemctl --user enable --now git-pr-bridge.timer
journalctl --user -u git-pr-bridge.service -n 25
```

Before upgrading, run `systemctl --user disable --now git-pr-bridge.timer` and let the active service finish before replacing files.

[Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) · [Changelog](CHANGELOG.md) · [MIT License](LICENSE)
