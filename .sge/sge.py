#!/usr/bin/env python3
"""Portable BM-SGE-Harness command line. stdout is JSON except for --help."""

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

sys.dont_write_bytecode = True
SOURCE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SOURCE / ".sge"))
from tools import board, lifecycle, routing, skills, knowledge, adoption, review_cards  # noqa: E402
from tools import signing  # noqa: E402
from tools.common import call, load, safe, require, review_mode, script  # noqa: E402


def parser():
    app = argparse.ArgumentParser()
    app.add_argument(
        "--project",
        type=Path,
        default=SOURCE,
        help="inspect another checkout using this trusted toolset",
    )
    cmds = app.add_subparsers(dest="command", required=True)
    for command in ["setup", "doctor"]:
        p = cmds.add_parser(command)
        p.add_argument("--offline", action="store_true")
        p.add_argument(
            "--extra", action="append", default=[],
            help="旧版兼容参数。pdi 和 llm-artifact-evaluator 均默认随附。",
        )
    for command in ["route", "start"]:
        p = cmds.add_parser(command)
        p.add_argument("--review-target", choices=review_cards.TARGETS, action="append", default=[])
        p.add_argument("--heuristics", choices=("required", "optional"), default="optional")
        p.add_argument("--work", nargs="+", required=True)
        p.add_argument("--high", action="store_true")
        p.add_argument("--external", action="store_true")
        p.add_argument("--facts", type=Path, help="complete classification JSON facts")
        p.add_argument("--goal", required=command == "start", default="")
    p.add_argument("--track", default="BI-001")
    p.add_argument("--builder", required=True)
    p.add_argument("--accept", required=True)
    p.add_argument("--contract", help="existing machine contract directory")
    p.add_argument("--scope", action="append", default=[], help="allowed path pattern, repeatable")
    for command in ["adopt", "upgrade"]:
        p = cmds.add_parser(command)
        p.add_argument("--target", type=Path, required=True)
        group = p.add_mutually_exclusive_group()
        group.add_argument("--apply", action="store_true")
        group.add_argument("--dry-run", action="store_true")
        p.add_argument("--rollback", action="store_true")
    for command in ["resume", "note", "admit", "finish", "prepare"]:
        p = cmds.add_parser(command)
        p.add_argument("--id", required=command != "resume")
        if command == "note":
            p.add_argument("--next", required=True)
    p.add_argument("--phase", choices=["pre", "final"], default="final")
    p.add_argument("--reviewer", required=True)
    p.add_argument("--reason", help="手工模式需写理由，服务模式可选填关注点")
    p.add_argument("--kb", choices=["updated", "unchanged"])
    p.add_argument("--evidence", help="path inside this task batch")
    for label in ("entry", "input", "expected", "observed"):
        p.add_argument("--" + label, help="actual execution fact for final review")
    feedback = cmds.add_parser("feedback", help="独立复核方给出对指定原件的意见")
    feedback.set_defaults(global_skill=[])
    feedback.add_argument("--id", required=True)
    feedback.add_argument("--phase", choices=("pre", "final"), required=True)
    feedback.add_argument("--expected-sha256", required=True)
    feedback.add_argument("--decision", choices=("accept", "changes_requested", "insufficient"),
                          required=True)
    feedback.add_argument("--reason", required=True)
    c = cmds.add_parser("check")
    c.add_argument("--ci", action="store_true", help="require explicit trusted base")
    c.add_argument("--base", help="trusted Git base, defaults to HEAD")
    card = cmds.add_parser("review-card")
    card.add_argument("--id", required=True)
    card.add_argument("--role", choices=review_cards.ROLES, required=True)
    card.add_argument("--expected-sha256", required=True)
    cmds.add_parser("render").add_argument("--check", action="store_true")
    cmds.add_parser("kb-check").add_argument("--request", type=Path, required=True)
    for name in ("route", "start", "review-card", "resume", "note", "prepare", "admit", "finish", "kb-check"):
        cmds.choices[name].add_argument(
            "--global-skill",
            action="append",
            default=[],
            metavar="NAME",
            help="use only this explicitly requested skill from the trusted global directory for this task",
        )
    return app


def main(args):
    signing.isolate()
    cmd = args.command
    project = args.project.resolve()
    require(project.is_dir(), "missing_project")
    if cmd in ("adopt", "upgrade"):
        return adoption.adopt(
            SOURCE,
            args.target,
            apply=args.apply,
            upgrade=cmd == "upgrade" and not args.rollback,
            rollback=args.rollback,
        )
    if cmd == "render":
        return knowledge.render(project, check=args.check)
    config = load(SOURCE / ".sge/project.json")
    target = load(safe(project, ".sge/project.json"))
    mode = review_mode(target)
    baseline = review_mode(config)
    require(
        config["protocol"] == "proportional"
        and target["protocol"] == "proportional",
        "strict_protocol_requires_its_own_admission",
    )
    if cmd == "start":
        require(mode == baseline, "trusted_review_mode_mismatch")
        require(mode == "service" or signing.CONFIG_PATH is None, "service_mode_not_selected")
    shared = skills.resolve(
        SOURCE,
        install=cmd == "setup",
        allow_missing_review=cmd in ("route", "start", "review-card", "resume", "note", "prepare",
                                     "admit", "finish", "feedback", "check"),
        offline=getattr(args, "offline", True),
        extras=config["optional_skills"] + getattr(args, "extra", []),
    )
    overrides = getattr(args, "global_skill", [])
    require(review_cards.NAME not in overrides, "review_requires_project_lock")
    if overrides:
        require(
            project == SOURCE and os.getenv("CI", "").lower() != "true",
            "global_override_requires_local_task",
        )
    shared, identities = skills.select(SOURCE, shared, overrides)
    if cmd == "kb-check":
        require(not overrides or overrides == [routing.KB], "unexpected_global_skill")
        return knowledge.verify_delta(project, shared[routing.KB], args.request.resolve())
    if cmd in ("setup", "doctor"):
        require(shutil.which("git"), "missing_git")
        board.read(project, shared, SOURCE)
        knowledge.render(project, check=True)
        classifier = routing.route(project, SOURCE, shared, ["consult"])
        script(
            project,
            shared[routing.CONTRACT] / "scripts/validate_contract_package.py",
            shared[routing.CONTRACT] / "examples/minimal-contract",
        )
        knowledge._checker(shared[routing.KB])
        review_cards.verify_package(SOURCE, shared[review_cards.NAME],
                                    skills._read_lock(SOURCE)[review_cards.NAME])
        # 评估器导入同目录的模块。保留已锁定的脚本目录，忽略环境路径和用户站点。
        evaluator = skills.script_path(
            shared, routing.SPECIALISTS["evaluation"], "evaluate_artifacts.py"
        )
        help_text = call([sys.executable, "-E", "-s", "-B", str(evaluator), "--help"], project)
        require(b"--case" in help_text and b"--candidate" in help_text, "unsupported_evaluator")
        if cmd == "setup" and project == SOURCE and not (project / ".git").exists():
            require(
                not any((p / ".git").exists() for p in project.parents),
                "nested_checkout: use adopt from a separate trusted template",
            )
            subprocess.run(["git", "init", "-q", "--template="], cwd=project, check=True)
        return dict(
            ready=True,
            version=config["version"],
            skills={k: str(v) for k, v in shared.items()},
            protocol=config["protocol"],
            classifier=classifier["classification"],
            git_root=(project / ".git").exists(),
            signing=signing.status(project, SOURCE, target),
            review_tools=bool(
                shutil.which("ssh-keygen")
                and os.getenv("SGE_REVIEWERS")
                and os.getenv("SGE_BUILDERS")
            ),
            note="Review trust, owner permissions and business results are separate checks.",
        )
    if cmd in ("route", "start"):
        result = routing.route(
            project,
            SOURCE,
            shared,
            args.work,
            args.goal,
            args.high,
            args.external,
            load(args.facts) if args.facts else None,
        )
        review_cards.choose(project, SOURCE, shared, result, args)
        require(set(overrides) <= set(result["skills"]), "unused_global_skill")
        result["skill_sources"] = {name: identities[name] for name in result["skills"]}
        if cmd == "route":
            return dict(result, entries=routing.entries(result, shared))
        return lifecycle.start(project, shared, SOURCE, args, result, mode)
    if cmd in ("check", "finish", "prepare", "feedback"):
        knowledge.render(project, check=True)
    if cmd == "check":
        return lifecycle.check(
            project,
            SOURCE,
            shared,
            config,
            args.base,
            args.ci or os.getenv("CI", "").lower() == "true",
        )
    return lifecycle.active(project, SOURCE, shared, config, args, identities)


if __name__ == "__main__":
    try:
        result = main(parser().parse_args())
        print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
        sys.exit(1 if result.get("conflicts") else 0)
    except (
        ValueError,
        OSError,
        KeyError,
        TypeError,
        IndexError,
        AttributeError,
        subprocess.SubprocessError,
    ) as exc:
        print(json.dumps({"status": "blocked", "error": str(exc)}, ensure_ascii=False))
        sys.exit(1)
