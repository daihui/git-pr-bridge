# Git PR Bridge

[![测试](https://github.com/daihui/git-pr-bridge/actions/workflows/test.yml/badge.svg)](https://github.com/daihui/git-pr-bridge/actions/workflows/test.yml)
[![许可证 MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

[English](README.md) · 简体中文

在 Bitbucket Server 或 Data Center 发起 PR，在 **GitHub 私有仓库**完成评审，再回到 Bitbucket 查看合并和 CI 状态。也可以单独将 GitHub 的分支和标签发布到 Bitbucket。

```mermaid
flowchart LR
    B[Bitbucket] -->|开放的 PR 和提交| G[GitHub 私有仓库]
    G -->|PR 状态和 CI 结果| B
    S[GitHub 公开或私有仓库] -->|按需发布分支和标签| B
```

## 选择同步方向

| 目标 | 每个项目的配置 | 行为 |
| --- | --- | --- |
| 将 PR 送到 GitHub 评审 | `pull_requests = true` | 回流所有开放 PR，更新 Bitbucket 评论及构建状态 |
| 发布指定分支 | `mirror_branches = ["main"]` | 仅快进更新，不传标签和 Git LFS 对象 |
| 发布全部分支和标签 | `mirror_all_default = "main"` | 先发布默认分支，跳过回流分支，传输 Git LFS 对象 |

两种发布模式只能选一种。**公开 GitHub 仓库只可作为发布来源，必须显式设置 `pull_requests = false`。** 省略这个字段时默认启用 PR 回流。

## 如何使用

要求 Linux、Python 3.11+、Git、OpenSSH 和 GitHub CLI。发布全部分支和标签还需要 Git LFS。运行时只使用 Python 标准库。检出仓库后可直接运行 `python3 -m git_pr_bridge`，或通过 `pip install .` 安装 `git-pr-bridge` 命令。

1. 运行 `gh auth login` 与 `gh auth setup-git`，确认当前 GitHub 账号对目标私有仓库有对应权限。GitHub PR 由这个账号创建，正文注明 Bitbucket 作者和原 PR，Git 提交保留原作者和 SHA。
2. 配置 Bitbucket 的 SSH 密钥和可信主机。在 Git 凭据管理器保存相应账号的 HTTP(S) 凭据，或用 `token_env` 指定提供访问令牌的环境变量名。服务账号需要读取 PR、评论及写入构建状态的权限。建议使用 HTTPS。
3. 复制 [示例配置](projects.example.toml) 并填入已获准同步的项目。阅读[安全说明](SECURITY.md)，检查回流范围和目标 CI 的执行环境，同步的 PR 在 GitHub 上按同仓分支触发工作流。

```bash
git clone https://github.com/daihui/git-pr-bridge.git
cd git-pr-bridge
install -d -m 700 ~/.config/git-pr-bridge
install -m 600 projects.example.toml ~/.config/git-pr-bridge/projects.toml
# 编辑配置后预演，再单独启用一个项目
python3 -m git_pr_bridge --project engine
```

核对预演的仓库和同步方向后再执行写入。

```bash
python3 -m git_pr_bridge --project engine --apply
```

省略 `--project` 会处理全部已配置项目。`--config` 和 `--state-dir` 可覆盖默认位置。默认预演会访问远端并可更新本地 Git 缓存，远端写入需要 `--apply`。

### 给另一个项目接入

在同一个 TOML 文件中追加独立的一段。每个 Bitbucket 项目仓库和 GitHub 仓库各自只能映射一次。

```toml
[[projects]]
name = "compiler"
github = "example-org/toolchain"
bitbucket_url = "https://code.example.org/bitbucket"
project = "TOOLS"
slug = "compiler"
username = "buildbot"
ssh_key = "~/.ssh/team-sync"
token_env = "TEAM_BITBUCKET_TOKEN"
pull_requests = true
mirror_branches = []
```

- **PR 回流**会读取该仓库所有开放 PR，向 GitHub 同名目标分支提交，默认使用 `bridge/pr-<编号>`。GitHub 需已有目标分支。源提交变化时用已知旧提交校验回流分支，防止覆盖手工变更。已跟踪的 Bitbucket PR 被拒绝或合并后，工具会关闭对应的开放 GitHub PR。GitHub 的 PR 状态、合并结果与 CI 状态写回 Bitbucket 评论和构建状态。工具不会自动合并 PR。
- **分支发布**由 `mirror_branches = ["main"]` 显式启用。只对指定分支执行正常推送，分叉时停止该分支并返回失败，保留目标历史。适用于普通 Git 分支。LFS 对象、标签和分支删除需单独处理。若已有发布任务，请只保留一个写入者，并让发布任务跳过回流前缀。
- **全部分支和标签**使用 `mirror_all_default = "main"`，值为该仓库实际的默认分支。与非空的 `mirror_branches` 互斥。先发布默认分支，再发布其余变更。跳过回流前缀，保留目标独有分支和标签，拒绝改写历史和已有标签。逐项核验发布后的提交号。切换时先预演，停用旧发布任务后再执行 `--apply`。
- **Git LFS** 全分支模式需要运行机安装 Git LFS 并加入服务的 PATH。Git 引用变化时先检查全部历史，传输 LFS 对象后再发布引用。预演不上传对象。若默认分支含 `.lfsconfig`，需先审核端点，任务会停止。PR 回流仍仅传输 Git 对象。
- **公开 GitHub 仓库**仅可配置 `pull_requests = false` 作为发布来源。启用回流的项目会在每轮操作前核验 GitHub 仓库仍为私有。
- **隔离和恢复**使用 `~/.local/state/git-pr-bridge` 下独立的文件锁、状态记录和裸仓库。状态目录权限为 0700。重复轮询会复用已关联 PR 和评论。某个项目访问失败时其余项目仍继续，整轮退出码为非零。请保持项目名称、回流前缀和仓库对应关系稳定。
- **身份**由每个项目的 `username`、`ssh_key` 和 `token_env` 选择 Bitbucket 身份。所有项目默认沿用执行进程的 GitHub 登录。不同 GitHub 身份可分别用独立的配置、服务环境和状态目录启动。

全分支模式下可配置 `github_read_key` 和 `github_known_hosts`，使用独立只读 SSH 身份获取快照。未指定时使用 Git HTTPS。API 查询和 PR 回流继续使用 GitHub CLI 和 Git HTTPS 的登录身份。

## 定时运行

以下为首次安装。先准备好该用户的非交互登录和配置文件。更新时先停定时器并等待当前服务退出，再替换程序副本。

```bash
install -d -m 700 ~/.local/share/git-pr-bridge/git_pr_bridge ~/.config/systemd/user
install -m 600 git_pr_bridge/*.py ~/.local/share/git-pr-bridge/git_pr_bridge/
install -m 600 systemd/git-pr-bridge.* ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user start git-pr-bridge.service
systemctl --user enable --now git-pr-bridge.timer
systemctl --user status git-pr-bridge.timer
journalctl --user -u git-pr-bridge.service -n 25
```

每轮结束五分钟后再执行。首次启动服务就会应用已配置的映射。服务环境可在本机通过 `systemctl --user edit git-pr-bridge.service` 指向受限的 EnvironmentFile。避免把登录信息写入仓库。暂停用 `systemctl --user disable --now git-pr-bridge.timer`。

## 验证

```bash
python3 -m pytest -q
ruff check .
```

测试使用本地 Git 传输和模拟 API，覆盖跨项目隔离、未授权目标拒绝、部分失败重试、重复轮询、作者与提交保留、CI 回传、撤回和分叉拒绝。

[贡献指南](CONTRIBUTING.md) · [安全说明](SECURITY.md) · [更新记录](CHANGELOG.md) · [MIT 许可证](LICENSE)
