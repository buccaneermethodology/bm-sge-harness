# BM-SGE-Harness · v0.2.0 preview

A project template for people working with coding agents. Ask for a fix in plain language. The agent should select the relevant skills, reproduce the problem and leave evidence for an independent reviewer and the next contributor.

[中文快速入门](README.zh-CN.md) · [Team roles](kb/docs/strategy/Strategy_Human_AI_Development.md) · [Delivery policy](kb/docs/strategy/Strategy_Capability_Delivery.md) · [Task history](Dashboard/Sessions.md)

[Download ZIP](https://github.com/buccaneermethodology/bm-sge-harness/releases/download/v0.2.0/bm-sge-harness-v0.2.0.zip) · [Use this template](https://github.com/buccaneermethodology/bm-sge-harness/generate)

**Latest stable skills at creation time** — unpack and review the ZIP. Open `Create.command` on macOS or `Create.cmd` on Windows, or use the terminal below. Choose local, private or public. GitHub creation requires an authenticated GitHub CLI.

**Start directly on GitHub** — use the template link for four bundled snapshots, ready without a separate skill installation.

## Create your first project

Install Git and Python 3.10 or later. Download a trusted template ZIP, extract it into its own directory and open a terminal there. Review the scripts, then run one command.

```sh
python3 create.py my-app
```

Replace `my-app` with a new name. By default this creates a local Git repository with an initial commit alongside the template. Enter it with `cd ../my-app`. Existing directories are never overwritten. Run **`python3 create.py`** without arguments to choose the name and destination interactively.

Even local creation needs network access. The creator queries GitHub for the latest stable release of each of the four official skills at creation time, checks compatibility and pins commits and tree digests. If lookup, download or verification fails, creation stops without falling back to older snapshots.

For a GitHub repository, confirm permission to create and upload the project. Check the authorized GitHub CLI account with `gh auth status`, then choose **one** of these commands. The second makes the repository public.

```sh
python3 create.py my-app --private
python3 create.py my-app --public
```

**Prefer the bundled versions?** Clone a repository made with GitHub’s **Use this template**, or use the complete ZIP directly as your project, including the hidden `.sge/` directory. Both include four fixed official skill snapshots. Skip the creator and skill installation. For a ZIP without Git history, unpack outside any other repository and run `python3 .sge/sge.py setup --offline` to initialize Git.

## Try a task

From the new project root, check the environment and preview how a repair would be handled. Neither command registers a task.

```sh
python3 .sge/sge.py doctor --offline
python3 .sge/sge.py route --work repair
```

Look for `ready: true` and `git_root: true`. Review the files, licenses and project settings. Verify the initial commit before comparing changes. Create one yourself if using a ZIP directly. Open the project in your development tool and confirm it reads [AGENTS.md](AGENTS.md). Try “Exporting two rows drops the last one. Fix it and add a regression test.” Look in [Sessions](Dashboard/Sessions.md) for the goal, evidence and next step.

- **Skills stay with the project.** The CLI uses `.sge/skills/<name>/` by default. A global update cannot silently switch projects. Only on explicit user request, add a repeatable `--global-skill NAME` to `route` or `start` for that task. The agent repeats the authorized flags on follow-up commands. A task record alone cannot authorize local code. Missing or changed sources block use. See [skill selection and recovery](.sge/INSTALL.md).
- **Existing project?** From a separate clean template, preview `python3 .sge/sge.py adopt --target ../product --dry-run`. Use `upgrade` from a clean newer template for a managed project. Review [conflicts and rollback](.sge/ADOPTION.md) before applying changes.
- **Independent review matters.** Configure [trusted signers](.sge/REVIEW.md) before closing governed tasks. Deployment, publishing and sharing data each require appropriate permission.

## Preview limits

Run `python3 .sge/sge.py check` for working tree changes or add `--base <commit>` for committed work. CI checks the candidate with trusted baseline tools and skills only. Configure merge protection separately. Automatic selection is experimental. Host instruction loading and native skill discovery vary. Cross-host validation is incomplete. Observable checks cannot establish compliance with every instruction or business correctness.

[Host adapters](.sge/adapters/README.md) · [Commands](.sge/REFERENCE.md) · [Knowledge](.sge/KNOWLEDGE.md) · [Trials](.sge/trials/README.md) · [Template license](LICENSE) · [Third-party notices](THIRD_PARTY_NOTICES.md)

Detailed guides are in Chinese. Choose your product license separately.
