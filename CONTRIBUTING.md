# Contributing · 参与贡献

Open an issue or a focused pull request in English or Chinese. Explain the expected sync direction and include a regression test for behavior changes. Use local Git repositories and simulated API responses in tests. Keep real hostnames, credentials and private project data out of examples and logs.

欢迎用中文或英文提交 Issue 和 PR。请说明预期的同步方向，行为变更请附回归测试。测试使用本地 Git 仓库和模拟 API，示例和日志请移除真实主机名、凭据及私有项目数据。

## Local checks · 本地检查

Run from the repository root with Python 3.11+ and Git. No live service credentials are needed.

在仓库根目录执行以下命令，需要 Python 3.11+ 和 Git，无需真实服务凭据。

```bash
python3 -m venv .venv
.venv/bin/python -m pip install pytest ruff
.venv/bin/ruff check .
.venv/bin/python -m pytest -q
```

For sensitive reports, see [Security · 安全说明](SECURITY.md).
