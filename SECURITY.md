# Security · 安全说明

## Before enabling a project

- Import only repositories approved for transfer. All open Bitbucket PRs are in scope. Git history, author details, PR titles and source links reach the private GitHub repository. The GitHub PR link, status, commit ID and CI result return to Bitbucket.
- Imported branches belong to the GitHub destination repository. Review the destination's workflow permissions, runner access and secret handling before enabling import. Treat incoming changes as untrusted.
- Use HTTPS for the Bitbucket API and verify SSH host keys. Grant only the access needed for each direction. Keep credentials, project configuration, state and logs outside the checkout. Use permissions `0600` for configuration files and `0700` for state directories.
- Preview one project before using `--apply`. Full publishing includes branch and tag history and Git LFS objects. Confirm who can read the destination.

## 接入项目前

- 只同步已获批准的仓库。回流覆盖 Bitbucket 上所有开放 PR。Git 历史、作者信息、PR 标题和原始链接会进入 GitHub 私有仓库。GitHub PR 链接、状态、提交号和 CI 结果会回传到 Bitbucket。
- 回流分支属于 GitHub 目标仓库。启用前请检查工作流权限、Runner 访问范围及密钥使用方式。按不受信任的代码处理外部提交。
- Bitbucket API 使用 HTTPS，SSH 需核验主机密钥。按同步方向授予必要权限。凭据、项目配置、状态和日志保存在仓库外。建议配置文件权限为 `0600`，状态目录为 `0700`。
- 在使用 `--apply` 前先预演单个项目。全量发布包含分支、标签历史和 Git LFS 对象，请确认目标仓库的读者范围。

## Private reports · 私下报告

Use GitHub's **Report a vulnerability** option if available. Otherwise, request a private contact from the maintainer without posting sensitive details in a public issue.

如 GitHub 提供 **Report a vulnerability**，请使用该入口。否则请联系维护者获取私下沟通方式，勿在公开 Issue 中披露敏感细节。
