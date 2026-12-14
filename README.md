# BM-SGE-Harness

> Public preview. Automatic task selection is experimental. Cross-host validation is incomplete. Independent signers must be configured before closing governed work.

A project template for coding agents and their human collaborators. Give your agent a normal development request. It uses shared project instructions to select the appropriate skills, keep a task history, check changes against the original goal, and hand off work for independent review.

[中文快速入门](README.zh-CN.md) · [Collaboration strategy](kb/docs/strategy/Strategy_Human_AI_Development.md) · [Task history](Dashboard/README.md)

## Quick start

1. Use the repository as a template or unpack a clean archive into its own directory. If you clone, change the remote to your own product repository before pushing.
2. Inspect the template and run the commands below with Git and Python 3.10 or later. The installer verifies four public skills in a shared user cache. An unpacked template outside Git gets an empty repository. Nothing is committed or published.
3. Add product sources at the root. Check licensing and create a trusted initial commit before development. For an existing repository preview `python3 .sge/sge.py adopt --target ../product --dry-run` from a separate clean template. Use `--apply` only after inspecting conflicts.

```sh
python3 .sge/sge.py setup
python3 .sge/sge.py doctor --offline
```

Open the project in Codex or Claude Code. Try “The export sometimes drops the last row. Fix it and add regression tests.” Check [Sessions](Dashboard/Sessions.md) for the original request, evidence and next step. [Other hosts](.sge/adapters/README.md) can load the same root instructions.

## Operating limits

Project instructions guide the agent. Local and CI checks inspect observable changes. Neither can establish what the model thought, guarantee host compliance, or grant permission to deploy. Configure an independent [reviewer trust source](.sge/REVIEW.md) before closing governed work. Until then the task stays open. Existing stricter governance requirements still apply.

Run `python3 .sge/sge.py check` for uncommitted changes, or use `--base <commit>` to include committed work. Use a protected required workflow for merge enforcement. Review the [command guide](.sge/REFERENCE.md), [installation](.sge/INSTALL.md), [adoption and rollback](.sge/ADOPTION.md), and [trial protocol](.sge/trials/README.md). The detailed policy is in Chinese. Agents should follow the user's language.

The [MIT license](LICENSE) covers the original template files. Choose a license for your own product separately. [Third-party notices](THIRD_PARTY_NOTICES.md).
