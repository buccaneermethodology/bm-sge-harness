# BM-SGE-Harness · v0.13.0

Local evidence now works without attestation services. User decisions set task status. Technical acceptance stays local to the task. The executing agent handles dependencies and impact.

[Project rules](.sge/PROJECT.md) · [Adoption and Git ownership](.sge/ADOPTION.md) · [Update and rollback](.sge/UPDATE.md)

**v0.10.2.** [GitHub branch verification and local criteria](.sge/JOURNAL.md). **Since v0.10.1.** [Historical compatibility and task-specific exceptions](.sge/COMPATIBILITY.md). **Since v0.10.0.** Review substantive text judgments even without code changes. Follow evidence and retries in the [closeout](.sge/JOURNAL.md). **Since v0.9.0.** Use [read-only governance testing](.sge/TESTING.md) before a claim. **Since v0.8.0.** Check [each requirement](.sge/SCOPE.md) against the original request and attachments. Record separate evidence for actions that can fail independently. Review [manual handoffs and upgrades](.sge/COMPATIBILITY.md) before resuming older work. A passing local check cannot clear unresolved failures elsewhere. Agents still need to read every source and verify who can authorize changes. See the [review requirements](.sge/REVIEW.md).

**Upgrading from v0.12.1, v0.12.0, v0.11.0, v0.10.2, v0.10.1, v0.9.0, v0.8.0, v0.7.0, v0.6.0 or v0.5.0?** Unpack the verified v0.13.0 ZIP outside the project. From the new package run `python3 -I -B .sge/update.py --target "../my-app" --dry-run`. The updater preserves your dashboard, project rules and strategies by default. To update both unmodified strategy templates, include `--with-strategies` in the preview and the first update. Review the changes before removing `--dry-run`. Then run `python3 .sge/sge.py rules` and `python3 .sge/sge.py strategy-check`.

A project template for people working with coding agents. Ask for a fix in plain language. The agent should select the relevant skills, reproduce the problem and leave evidence for the next contributor.

[中文快速入门](README.zh-CN.md) · [Team roles](kb/docs/strategy/Strategy_Human_AI_Development.md) · [Delivery policy](kb/docs/strategy/Strategy_Capability_Delivery.md) · [Task history](Dashboard/Sessions.md)

[v0.13.0 ZIP (seven bundled skills)](https://github.com/buccaneermethodology/bm-sge-harness/releases/download/v0.13.0/bm-sge-harness-v0.13.0.zip) · [Use this template](https://github.com/buccaneermethodology/bm-sge-harness/generate)

**Follow a task across sessions.** Each acceptance item links to its source, owner and evidence. A short task fits on one page. Multi-round work links goals, execution history and closeout. The closeout page summarizes each original requirement and shows recorded specialist trigger conditions and reasons; missing source observations remain unknown. `resume` lists open items first. Use [the command guide](.sge/JOURNAL.md) for scope changes, import checks and risk changes. New tasks require an explicit `record` before completion. See [upgrade options](.sge/UPDATE.md) to include unmodified strategy templates.

**No signing setup.** [Dashboard workflow](.sge/DASHBOARD.md) · `register` → `todo` → `start --id` → `record` → `finish`. Run `continue` for open legacy tasks. [Historical signatures](.sge/REVIEW.md) can be checked separately.

## Where should the product source live?

Decide **which Git repository should track product changes**. For a new product, use your usual layout, such as `src/`, in the new project. If you already maintain a product repository, you can usually skip project creation and adopt Harness there.

| Starting point | Where to put the source | What to check |
| --- | --- | --- |
| You created a Harness project for an experiment | Import a snapshot into a regular folder such as `my-app/product/`. | One repository tracks code, tests and task evidence. Keep the upstream repository and plan how to sync later changes. |
| The product has its own history and build process | Leave the code in place. [Preview adoption](.sge/ADOPTION.md#先预览再写入) from a separate template directory. | Keep the product's history and build entry points. Review agent instructions and workflow conflicts before applying changes. |
| Product and governance history must stay separate | Use sibling repositories such as `product/` and `governance/`. | Checks in one repository cannot see changes in the other. Link both revisions, the changes and the test evidence for review. |

**Avoid cloning a repository inside the project.** A nested checkout can block task registration or resumption. Ignoring that checkout hides its source changes from the parent. See [layouts, import checks and cross-repository review (中文)](.sge/ADOPTION.md#产品源码放在哪里).

## Create or update a project

**Update Harness inside your app** by double-clicking `Update.command` in the app root on macOS. It checks the official stable release, shows the changes, backs up managed files, updates and verifies them. Conflicts stop the update. An up-to-date project stays untouched. For preview versions without the launcher, run `python3 -I -B .sge/update.py --target "../my app"` once from a separate, verified stable package. See the [update guide](.sge/UPDATE.md).

**Latest stable skills at creation time** — use the current seven-skill source tree or its matching archive. Open `Create.command` on macOS or `Create.cmd` on Windows, or use the terminal below. Choose local, private or public. GitHub creation requires an authenticated GitHub CLI.

**Start directly on GitHub** — the template link uses the snapshots in the current remote commit. Check for `pdi`, `llm-artifact-evaluator` and `review-heuristics` if you need all seven.

## If macOS blocks the downloaded launcher

If Apple cannot verify `Create.command` or `Update.command`, confirm the ZIP came from the official release above, compare its SHA-256 checksum and inspect the scripts. Stop if the source is unknown, the file is damaged or macOS reports malware. Once you trust the files, choose the matching task below.

**To update an existing app**, run `python3 -I -B .sge/update.py` in its root directory. For preview versions, follow the [first migration steps](.sge/UPDATE.md).

**To create a project**, use either option below to start `Create.command`.

- **Open in Finder.** Dismiss the alert. In System Settings → Privacy & Security, find the blocked `Create.command` under Security. Click **Open Anyway** and confirm. If the button is missing, try opening the file again and check immediately. [Apple instructions](https://support.apple.com/guide/mac-help/mh40616/mac)
- **Open in Terminal.** For the release ZIP extracted in Downloads, paste this line and press Return. Enter a project name and choose visibility. The default is local only.

```sh
cd "$HOME/Downloads/bm-sge-harness" && /bin/sh ./Create.command
```

Adjust the folder name if necessary (for example, `bm-sge-harness-main`). The new project will be next to the template. Move the whole template first if you prefer another location. Leave macOS security protections enabled. If local creation already succeeded, skip creation and see the push instructions below.

## Create your first project

Install Git and Python 3.10 or later and connect to the internet. In the extracted template, replace `my-app` with a new name and **choose one command**. Anyone can read a public repository.

```sh
python3 create.py                      # Interactive
python3 create.py my-app               # Local only (default)
python3 create.py my-app --private     # Private
python3 create.py my-app --public      # Public
```

```mermaid
flowchart TD
    A{Where?} -->|Local only| C[Fetch and verify seven skills]
    A -->|Private or public| B{Account, scopes and protocol OK?}
    B -->|Yes| C
    B -->|No| X[Nothing created yet. See options below]
    C -->|OK| D[Create the first local commit]
    C -->|Failed| Z[Stop and check the error]
    D -->|Local only| L[Local project ready]
    D -->|GitHub| E{Same account and protocol?}
    E -->|Yes| F[Create the repository once]
    F -->|Created| G{Right owner, name, visibility and empty repo?}
    G -->|Yes| H[Push main once]
    H -->|Command succeeded| I{Same repository and full commit SHA?}
    I -->|Yes| J[Upload verified]
    E -->|No| K[Keep local files and check the stage below]
    F -->|Failed or unknown| K
    G -->|No or unknown| K
    H -->|Error| K
    I -->|No or unknown| K
```

**Local only** skips GitHub CLI (`gh`). It still downloads the latest stable releases of all seven skills, checks compatibility and pins commits and digests. Failure stops creation without a downgrade. The project appears next to the template. Existing folders are never overwritten. Run `cd ../my-app` to enter it.

**For GitHub**, both interactive and command-line creation check the GitHub.com login in `gh`, token scopes and Git protocol before fetching skills or creating a project. Check the account with `gh auth status`. Private repositories need `repo`. Public ones also accept `public_repo`. Unclear scopes stop the check, including with some fine-grained tokens.

- The creator follows the `gh` setting `git_protocol` by default. HTTPS also needs `workflow` to upload workflows.
- Already use trusted SSH? Try `python3 create.py my-app --private --ssh` (or replace `--private` with `--public`). SSH must authenticate as the same account. The repository creation API still needs the scopes above.
- **If interactive preflight fails**, choose `1` for local only, `2` to check again over SSH, or Return to exit. Non-interactive commands exit with a nonzero status and no project created. GitHub can still reject a request after preflight.

**Prefer the bundled versions?** Clone a repository made with GitHub’s **Use this template**, or use the complete ZIP directly as your project, including the hidden `.sge/` directory. Each uses its own bundled snapshots. The v0.13.0 ZIP includes all seven skills. Skip the creator and skill installation. For a ZIP without Git history, unpack outside any other repository and run `python3 .sge/sge.py setup --offline` to initialize Git.

## If creation or upload stops

The creator never automatically retries writes, deletes your project or expands permissions. Check where it stopped.

| Last stage | What to do |
| --- | --- |
| Exited during preflight | No project was created. Correct the login, scopes or protocol and start again, or choose local only. |
| Local commit saved, second check failed | No remote created. Keep the commit, check the account and protocol and do not rerun the creator. |
| Local commit saved, repository creation uncertain or name taken | Keep the project. Check the owner, name, visibility and history on GitHub. The repository may be new or pre-existing. Do not recreate it or push based on its name alone. |
| Push failed | Check the commit first. Only consider a manual push if you confirm this run created the empty repository and the URL, visibility and credentials are correct. |
| Verification after push failed | The upload may have succeeded. Check the repository and commit again later without writing. If they differ or remain unknown, stop and do not push again. |

**How to check main.** In the new project, check both URLs with `git remote get-url origin` and `git remote get-url --push origin`. Stop if missing or wrong. Run `git rev-parse main` for the full local commit ID (SHA). On GitHub, open the intended owner’s repository, check visibility, select `main`, click the latest commit’s short ID and copy the full SHA from its page. Confirm success only if the repository is correct and the full SHA matches the first local commit. If you have since made more commits, use the original SHA printed in the creator’s error message.

**Missing `workflow` over HTTPS?** Older versions may report ``without `workflow` scope``. If you use GitHub CLI OAuth and agree to grant workflow write access, run this command and confirm in the browser. This affects other repositories accessible to that credential. Local-only projects need no such permission.

```sh
gh auth refresh -h github.com -s workflow
```

Check environment tokens and other credential managers separately. Never share tokens. **Only after a failed push and the empty-repository checks above**, confirm Git uses the updated credential and `git log -1 main` shows the original commit. Run `git push -u origin main` in the new project and verify the full SHA again. Keep the workflows and never force push.

## Try a task

From the new project root, check the environment and preview how a repair would be handled. Neither command registers a task.

```sh
python3 .sge/sge.py doctor --offline
python3 .sge/sge.py route --work repair
```

Look for `ready: true` and `git_root: true`. Review the files, licenses and project settings. Verify the initial commit before comparing changes. Create one yourself if using a ZIP directly. Open the project in your development tool and confirm it reads [AGENTS.md](AGENTS.md). Try “Exporting two rows drops the last one. Fix it and add a regression test.” Look in [Sessions](Dashboard/Sessions.md) for the goal, evidence and next step.

- **Skills stay with the project.** The CLI uses `.sge/skills/<name>/` by default. A global update cannot silently switch projects. Only on explicit user request, add a repeatable `--global-skill NAME` to `route` or `start` for that task. The agent repeats the authorized flags on follow-up commands. A task record alone cannot authorize local code. Missing or changed sources block use. See [skill selection and recovery](.sge/INSTALL.md).
- **Existing project?** From a separate clean template, preview `python3 .sge/sge.py adopt --target ../product --dry-run`. Use `upgrade` from a clean newer template for a managed project. Review [conflicts and rollback](.sge/ADOPTION.md) before applying changes.
- **Publication requires permission.** A completed task only reflects the recorded scope and evidence. Check authorization before external actions.

## What verification covers

Run `python3 .sge/sge.py check` for working tree changes or add `--base <commit>` for committed work. CI checks the candidate with trusted baseline tools and skills only. Configure merge protection separately. Automatic selection is experimental. Host instruction loading and native skill discovery vary. Cross-host validation is incomplete. Observable checks cannot establish compliance with every instruction or business correctness.

[Host adapters](.sge/adapters/README.md) · [Commands](.sge/REFERENCE.md) · [Knowledge](.sge/KNOWLEDGE.md) · [Trials](.sge/trials/README.md) · [Template license](LICENSE) · [Third-party notices](THIRD_PARTY_NOTICES.md)

Detailed guides are in Chinese. Choose your product license separately.

## Maintaining the seven bundled skills

This source tree includes `pdi`, `llm-artifact-evaluator` and `review-heuristics` by default. Use `--review-target behavior`, `state` or `result` to select optional counterexample methods. See the [guide](.sge/REFERENCE.md#审查启发式). The earlier v0.2.1 ZIP bundles four. GitHub templates reflect the commit on GitHub. Repairs use the original four governance skills. Work types `pdi` and `evaluation` each select the corresponding specialist. Existing `--extra` arguments and `optional_skills` lists remain compatible. On upgrade, matching former add-ons are retained and missing ones are added. Resolve incomplete or modified copies before applying. See [migration and rollback](.sge/ADOPTION.md).

Run these commands in a clean, independent Harness template checkout.

```sh
python3 -I -B sync_skills.py --json
python3 -I -B sync_skills.py --skill pdi --skill llm-artifact-evaluator
python3 -I -B sync_skills.py --skill pdi --skill llm-artifact-evaluator --apply --expect "$PREVIEW"
```

The first command queries all seven official releases and reports individual failures. Select skills with repeated `--skill` or use `--all` for a staged preview. Only `--apply` writes to the template. Set PREVIEW to the reviewed digest. Use --skill NAME --version TAG on both invocations to pin one release. Application checks the complete staged snapshot and starting commit against the digest before running candidate code in a temporary directory, so review upstream changes and use a trusted environment. License changes and changes to the independently pinned knowledge checker or its four contracts block refresh. Any selected failure stops the batch. Inspect `.git/bm-sge-sync` for backups if recovery is interrupted. Review, test and commit the resulting template before running the creator. Existing projects and global installations are independent. See the [Chinese maintenance guide](README.zh-CN.md#维护者如何检查和同步技能).

### Safe template regression tests

On a trusted new distribution run `python3 -I -B .sge/offline_checks.py`. The [workflow](.github/workflows/template-tests.yml) checks offline skills and repair routing, then runs named integrity, simulated historical verification, authority and intent checks. The test process rejects network and subprocess calls. Avoid discovery or dispatch on old revisions which can generate keys and sign records. Verify real history [separately](.sge/REVIEW.md). Integration and upgrade tests are separate.
