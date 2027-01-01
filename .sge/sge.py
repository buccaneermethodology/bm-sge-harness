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
from tools import orchestration, journal, inventory, customization  # noqa: E402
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
    test = cmds.add_parser("testing", help="只读选择治理检查项，不作验收或授权")
    test.add_argument("--facts", nargs="+", default=["unknown"])
    test.add_argument("--case", help="展开一条用例")
    test.add_argument("--compare", action="store_true", help="从 stdin 比对独立委托、活动、登记、调用")
    test.add_argument("--receipt-out", type=Path, help="可选保存本次实际检查记录；不会改变检查结论")
    test.add_argument("--task", help="记录关联的任务编号；与 --receipt-out 同用")
    test.add_argument("--at", help="调用时点说明；与 --receipt-out 同用")
    check_receipt = cmds.add_parser("testing-receipt-check", help="复核可选调用记录的任务、期限、摘要与目录身份")
    check_receipt.add_argument("receipt", type=Path)
    check_receipt.add_argument("--task", required=True, help="调用方当前任务编号")
    check_receipt.add_argument("--max-age-seconds", type=int, default=2592000)
    process = cmds.add_parser("process-check", help="只读检查本地过程事件、Git 工作树和绑定摘要证据")
    process.add_argument("--id", help="可选任务编号，如 S-079")
    process.add_argument("--symbol", help="搜索跟踪源码中的符号")
    process.add_argument("--caller", help="搜索跟踪源码中的调用方线索")
    process.add_argument("--evidence", type=Path, help="任务目录内的版本 1 证据 JSON")
    cmds.add_parser("evaluation-example", help="输出结构评估正反例，不写入项目")
    preview = cmds.add_parser("upgrade-preview", help="只读列出旧任务升级与收尾的历史证据风险")
    preview.add_argument("--project", type=Path, default=SOURCE)
    integration = cmds.add_parser("integration-preview", help="只读检查指定测试文件与项目配置的集成风险")
    integration.add_argument("--project", type=Path, required=True)
    integration.add_argument("--path", action="append", required=True, help="相对项目根的测试路径，可重复")
    integration.add_argument("--replay-command", action="append", default=[],
                             help="调用方提供的回放 argv 文本；只记录，不执行，可重复")
    cmds.add_parser("customize", help="从标准输入读取直接用户要求，追加项目差异")
    cmds.add_parser("rules", help="显示当前规则及来源").add_argument("--work", nargs="+")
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
        p.add_argument("--domain", choices=("extract",), help="按仓库外合同映射抽取阶段")
        p.add_argument("--finding", action="store_true", help="需核查反馈并改进")
        p.add_argument("--generated-artifact", action="store_true", help="需评价模型产物")
        p.add_argument("--work", nargs="+", required=True)
        p.add_argument("--high", action="store_true")
        p.add_argument("--external", action="store_true")
        p.add_argument("--facts", type=Path, help="complete classification JSON facts")
        p.add_argument("--goal", required=command == "start", default="")
    reg = cmds.add_parser("register", help="仅登记待办，读回后停止")
    reg.add_argument("--goal", required=True)
    reg.add_argument("--source", required=True)
    reg.add_argument("--accept", required=True, action="append")
    reg.add_argument("--track", required=True)
    p.add_argument("--track")
    p.add_argument("--id", help="按已登记编号开工")
    for key in ("deliverable","boundary","depends","first"):
        reg.add_argument("--"+key, required=True)
        p.add_argument("--"+key)
    stage = cmds.add_parser("stage", help="从在册任务选择本批成员，不开工")
    stage.add_argument("--id", required=True)
    stage.add_argument("--member", required=True, action="append")
    stage.add_argument("--goal", required=True)
    stage.add_argument("--accept", required=True)
    status = cmds.add_parser("status", help="按用户明确决定调整任务状态，保留技术结果")
    status.add_argument("--state", required=True, choices=("todo","doing","paused","closed","cancelled","done"))
    cancel = cmds.add_parser("cancel")
    for key in ("id","reason","source"):
        cancel.add_argument("--"+key, required=True)
        status.add_argument("--"+key, required=True)
    trace = cmds.add_parser("trace",help="逐项核验来源、变化、观察和独立证据")
    trace.add_argument("--id",required=True)
    trace.add_argument("--owner")
    trace.add_argument("--sync",action="store_true")
    trace.add_argument("--file",type=Path)
    cmds.add_parser("recover-scope").add_argument("--transaction",required=True)
    p.add_argument("--controls", action="store_true", help="冻结本地可选任务核验条件")
    for name in ("budget","receive","audit"):
        op = cmds.add_parser(name)
        op.add_argument("--id",required=True)
        if name == "receive":
            op.add_argument("--actor",required=True)
    p.add_argument("--local-item", action="append", help="混合任务中的纯本地项，例如 R1")
    p.add_argument("--builder", required=True)
    p.add_argument("--accept", action="append", help="每个独立验收项重复一次")
    p.add_argument("--source", default="首次任务要求")
    p.add_argument("--counterexample")
    p.add_argument("--stage", help="跨任务共享的阶段名称")
    p.add_argument("--authorization", help="已有对外操作授权的来源和范围")
    p.add_argument("--target", help="获准操作的实际对象")
    p.add_argument("--from-handoff", type=Path)
    p.add_argument("--handoff-sha256")
    p.add_argument("--level", choices=journal.LEVELS, default="local")
    cmds.add_parser("strategy-check", help="核对策略完整性和项目采纳声明")
    cmds.add_parser("overview", help="按主线和阶段列出任务、决定和产物")
    scan = cmds.add_parser("inspect-import", help="只读比较上游 Git 清单与目标仓")
    scan.add_argument("--upstream", type=Path, required=True)
    scan.add_argument("--ref", default="HEAD")
    scan.add_argument("--into", required=True)
    for name in ("amend", "record", "observe", "handoff"):
        entry = cmds.add_parser(name)
        entry.add_argument("--id", required=True)
        if name == "handoff":
            continue
        entry.add_argument("--owner")
        if name == "observe":
            entry.add_argument("--evidence", required=True)
        elif name == "record":
            entry.add_argument("--item", required=True)
            entry.add_argument("--fact", action="store_true", help="本次证据明确使用 sge_fact_v1，见 JOURNAL.md")
            entry.add_argument("--github-readback",action="store_true",help="仅核实已获授权的 GitHub 分支交付结果")
            entry.add_argument("--outcome", choices=("passed", "failed", "blocked"), required=True)
            for field in ("entry", "input", "observed", "evidence"):
                entry.add_argument("--" + field, required=True)
            entry.add_argument("--before", help="修复前现象或实验对照")
            entry.add_argument("--counterexample")
        else:
            change = entry.add_mutually_exclusive_group(required=True)
            change.add_argument("--accept")
            entry.add_argument("--original", help="分拆追加时逐项附同轮完整原话，不能代替授权")
            entry.add_argument("--finding", action="store_true", help="沿用整句重判的问题核查要求")
            entry.add_argument("--generated-artifact", action="store_true", help="沿用整句重判的模型评价要求")
            change.add_argument("--defer", metavar="ITEM", help="核对延期请求，生效另走 trace --sync")
            entry.add_argument("--replaces", metavar="ITEM", help="核对替换请求，生效另走 trace --sync")
            entry.add_argument("--loss", help="被替换或延期部分的实际影响")
            entry.add_argument("--successor", help="后继任务或恢复条件")
            entry.add_argument("--decision", help="本任务内可公开核对的决定副本，替换或延期仅比对，不直接生效")
            entry.add_argument("--because", required=True)
            entry.add_argument("--source", required=True)
            entry.add_argument("--counterexample")
            entry.add_argument("--level", choices=journal.LEVELS, default="local")
            entry.add_argument("--authorization")
            entry.add_argument("--target")
            entry.add_argument("--high", action="store_true")
            entry.add_argument("--external", action="store_true")
    p.add_argument("--contract", help="existing machine contract directory")
    p.add_argument("--scope", action="append", default=[], help="allowed path pattern, repeatable")
    for command in ["adopt", "upgrade"]:
        p = cmds.add_parser(command)
        p.add_argument("--target", type=Path, required=True)
        group = p.add_mutually_exclusive_group()
        group.add_argument("--apply", action="store_true")
        group.add_argument("--dry-run", action="store_true")
        p.add_argument("--project-doc-max-bytes", type=int, default=adoption.ownership.LIMIT)
        p.add_argument("--rollback", action="store_true")
    gate = cmds.add_parser("gate", help="按当前范围和候选复核定稿、实施或验收")
    gate.add_argument("--phase", choices=["semantic","admission","acceptance"], required=True)
    gate.add_argument("--id", required=True)
    for command in ["resume", "note", "continue", "finish"]:
        p = cmds.add_parser(command)
        p.add_argument("--id", required=command != "resume")
        if command == "continue":
            p.add_argument("--manual", action="store_true", help="核实人工在办，按当前时点接续")
            p.add_argument("--actor")
            group = p.add_mutually_exclusive_group()
            group.add_argument("--preview", action="store_true")
            group.add_argument("--apply", metavar="PREVIEW_ID")
            group.add_argument("--recover", metavar="TRANSACTION")
        if command == "finish":
            p.add_argument("--history-exception", action="append", nargs=2, metavar=("旧任务","用户同意说明"),
                           default=[], help="仅凭当次用户明确同意记录历史缺证例外，不替代本项验收")
        if command == "note":
            p.add_argument("--next", required=True)
            p.add_argument("--owner")
    cmds.add_parser("reclassify", help="按受信证据纠正原号的本地清理分类").add_argument("--id", required=True)
    p.add_argument("--kb", choices=["updated", "unchanged"], help="可选，核对实际知识源变化")
    history = cmds.add_parser("verify-history", help="仅查验旧任务签名")
    history.add_argument("--id", required=True)
    history.add_argument("--phase", choices=["start", "pre", "feedback", "final"], default="final")
    c = cmds.add_parser("successor", help="比较历史、现态与分发，独立复核不代替任务检查")
    c.add_argument("--base", required=True)
    c.add_argument("--id", required=True)
    c.add_argument("--distribution", type=Path, required=True)
    c.add_argument("--receipt", type=Path)
    c = cmds.add_parser("check")
    c.add_argument("--ci", action="store_true", help="require explicit trusted base")
    c.add_argument("--base", help="trusted Git base, defaults to HEAD")
    cmds.add_parser("render").add_argument("--check", action="store_true")
    cmds.add_parser("kb-check").add_argument("--request", type=Path, required=True)
    for name in ("budget","receive","audit","trace","route", "start", "continue", "gate", "resume", "note", "record", "observe", "amend", "handoff", "finish", "reclassify", "kb-check"):
        cmds.choices[name].add_argument(
            "--global-skill",
            action="append",
            default=[],
            metavar="NAME",
            help="use only this explicitly requested skill from the trusted global directory for this task",
        )
    for name in ("route", "start", "resume"):
        cmds.choices[name].add_argument("--auxiliary-skill", action="append", default=[], metavar="NAME",
                                        help="用户指定的全局辅助技能，只核对身份，不替换内置技能")
    for field in ("used-skill", "skill-stage", "skill-purpose", "skill-effect"):
        cmds.choices["record"].add_argument("--" + field, action="append")
    return app


def main(args):
    # 不连接旧签署服务，也不把服务身份传给工具。
    if os.environ.pop("SGE_SIGNING_CONFIG", None) is not None:
        os.environ.pop("SSH_AUTH_SOCK", None)
        os.environ.pop("SSH_AGENT_PID", None)
    cmd = args.command
    project = args.project.resolve()
    require(project.is_dir(), "missing_project")
    if cmd == "process-check":
        from tools import process_check
        return process_check.inspect(project, args.id, args.symbol, args.caller, args.evidence)
    if cmd in ("adopt", "upgrade"):
        result = adoption.adopt(
            SOURCE,
            args.target,
            apply=args.apply,
            upgrade=cmd == "upgrade" and not args.rollback,
            rollback=args.rollback,
            doc_limit=args.project_doc_max_bytes,
        )
        if cmd == "upgrade" and not args.rollback and not args.apply:
            from tools import upgrade_preview
            try:
                result["history_preview"] = upgrade_preview.inspect(args.target.resolve(), SOURCE)
            except (ValueError, OSError, TypeError, KeyError, AttributeError, IndexError, subprocess.SubprocessError):
                result["history_preview"] = {"status": "unknown", "authority": False,
                                             "reason": "无法核实历史，请另行核查后再决定是否升级"}
        return result
    if cmd == "render":
        return knowledge.render(project, check=args.check)
    if cmd == "strategy-check":
        knowledge.render(project, check=True)
        return knowledge.adoption_status(project)
    config = load(SOURCE / ".sge/project.json")
    target = load(safe(project, ".sge/project.json"))
    mode = review_mode(target)
    review_mode(config)
    require(
        config["protocol"] == "proportional"
        and target["protocol"] == "proportional",
        "strict_protocol_requires_its_own_admission",
    )
    if cmd in ("check","continue","finish","record","gate","resume","overview","start"):
        require(not safe(project, ".sge-adoption/lock").exists(), "installation_incomplete")
    if cmd == "customize":
        from tools.common import unique
        require(project == SOURCE and os.environ.get("CI", "").lower() != "true",
                "定制只能在受信本地项目内操作")
        return customization.capture(project, json.load(sys.stdin, object_pairs_hook=unique))
    view = customization.runtime(SOURCE, project, config, args)
    config = dict(config, **view["machine"])
    if cmd == "testing":
        from tools import governance_testing
        if args.receipt_out:
            import re as receipt_pattern
            require(args.at and args.task and receipt_pattern.fullmatch(r"S-[0-9]{3,}", args.task),
                    "receipt_requires_task_and_timepoint")
            folder = project / "Dashboard" / "Artifacts" / ("Goal-" + args.task)
            dest = args.receipt_out
            require(folder.is_dir() and folder.resolve() == folder and dest.parent == folder.relative_to(project)
                    and dest.suffix == ".json" and dest.name.startswith("testing-")
                    and not (project / dest).is_symlink(), "receipt_requires_task_directory")
            args.receipt_out = project / dest
        answer = governance_testing.plan(SOURCE, args, view)
        if args.task:
            import re
            require(re.fullmatch(r"S-[0-9]{3,}", args.task), "invalid_task_id")
            task_dir = board.batch(project, args.task)
            start = safe(task_dir, "start.json")
            if start.is_file():
                rec = load(start)
                selected = rec.get("route", {}).get("auxiliary_skills")
                if selected:
                    state = journal.read(task_dir, rec)
                    answer["auxiliary"] = skills.usage_hint(selected, [
                        e["auxiliary_use"] for e in state["events"] if "auxiliary_use" in e])
        if args.receipt_out:
            answer["receipt"]["path"] = str(dest)
        return answer
    if cmd == "testing-receipt-check":
        from tools import governance_testing
        return governance_testing.check_receipt(args.receipt, SOURCE, args.task, args.max_age_seconds)
    if cmd == "upgrade-preview":
        from tools import upgrade_preview
        return upgrade_preview.inspect(args.project.resolve(), SOURCE)
    if cmd == "integration-preview":
        from tools import integration_preview
        return integration_preview.inspect(args.project.resolve(), args.path, args.replay_command)
    if cmd == "rules":
        return view
    from tools import manual_continuation as manual, scope_transaction as tx
    if cmd == "recover-scope":
        with board.locked(project):
            require(not manual.pending(project),"manual_recovery_required")
            require(not safe(project,".sge-adoption/lock").exists(),"installation_incomplete")
            return tx.recover(project,args.transaction)
    require(not tx.pending(project),"scope_recovery_required")
    if cmd == "continue":
        require(args.manual == bool(args.preview or args.apply or args.recover), "manual_mode_required")
        if args.recover:
            with board.locked(project):
                return manual.recover(project,args)
    require(not manual.pending(project), "manual_recovery_required")
    reading = cmd in ("check","overview","resume","gate","handoff") or getattr(args,"preview",False)
    if reading:
        require(not safe(project,"Dashboard/.session-lock").exists(), "registry_busy")
        table = safe(project,"Dashboard/Sessions.md")
        table_bytes = table.read_bytes()
    if cmd in ("register","start","stage","cancel","status","continue","trace","record","observe","amend","note","finish","reclassify") and not getattr(args,"preview",False):
        with board.locked(project):
            require(not tx.pending(project),"scope_recovery_required")
            require(not manual.pending(project), "manual_recovery_required")
            require(not safe(project, ".sge-adoption/lock").exists(), "installation_incomplete")
            require(customization.runtime(SOURCE,project,load(SOURCE/".sge/project.json"),args) == view, "rules_changed")
            result = dispatch(args, project, config, mode)
    else:
        result = dispatch(args, project, config, mode)
    if reading:
        require(table.read_bytes() == table_bytes and not safe(project,"Dashboard/.session-lock").exists()
                and not tx.pending(project) and not manual.pending(project), "registry_changed")
    if cmd in ("budget","receive","audit","trace","register","cancel","status","stage","route", "start", "resume", "gate", "continue", "finish", "record", "observe", "amend", "note",
               "overview", "handoff", "check", "setup", "doctor", "reclassify"):
        result["effective_rules"] = customization.scoped(view, getattr(args, "task_work", None) or result.get("route", result).get("work"))
    if cmd == "resume" and result.get("current") == "user_decision":
        # 用户已停止执行时，不重新生成继续工作或复验的提示。
        return result
    if cmd in ("route", "register", "start", "resume", "amend", "trace", "record", "finish"):
        from tools import scope
        result["intent_check"] = scope.guidance(cmd, args, result)
    if cmd in ("start", "resume", "gate", "record", "amend", "note", "handoff", "finish"):
        from tools import process_check
        sid = result.get("id") or getattr(args, "id", None)
        if sid:
            result["process_check_hint"] = process_check.checkpoint(
                project, sid, cmd, getattr(args, "outcome", None))
            if result["process_check_hint"].get("warning") and isinstance(result.get("next"), str):
                result["next"] = result["process_check_hint"]["warning"] + " 登记流程提示：" + result["next"]
    if cmd in ("start", "resume", "gate"):
        from tools import governance_testing
        facts = ["tracked"] + {"start": [], "resume": ["resume"], "gate": ["claim"]}[cmd]
        try:
            plan = governance_testing.plan(SOURCE, argparse.Namespace(
                facts=facts, compare=False, case=None, receipt_out=None), view)
            result["testing_hint"] = dict(task=result.get("id"), at=cmd, facts=facts,
                authority=False, visibility="unknown", selected=sorted(plan["selected"]),
                catalog_sha256=plan["catalog_sha256"],
                next="选例不证明遵守。需留证时使用 testing --facts " + " ".join(facts) +
                     " --task <当前编号> --at " + cmd + " --receipt-out Dashboard/Artifacts/Goal-<当前编号>/testing-<时点>.json，验收前用 testing-receipt-check 复核。")
            if result.get("auxiliary_skills"):
                result["testing_hint"]["auxiliary"] = skills.usage_hint(
                    result["auxiliary_skills"], result.get("auxiliary_uses", []))
            if cmd == "gate":
                result["testing_hint"]["integration"] = "新增测试须用 integration-preview 核对路径、配置、导入和回放命令，另核实际运行与类型检查。"
        except (ValueError, OSError, KeyError, TypeError, AttributeError, IndexError):
            result["testing_hint"] = dict(status="unknown", authority=False)
    return result


def dispatch(args, project, config, mode):
    cmd = args.command
    if cmd in ("setup", "doctor"):
        from tools import integrity
        tool_identity = integrity.readiness(SOURCE)
        target_identity = integrity.target(SOURCE,project) if project != SOURCE else tool_identity
    shared = skills.resolve(
        SOURCE,
        install=cmd == "setup",
        allow_missing_review=cmd not in ("setup", "doctor"),
        offline=getattr(args, "offline", True),
        extras=config["optional_skills"] + getattr(args, "extra", []),
    )
    overrides = getattr(args, "global_skill", [])
    automatic, additions = skills.direct_skills(args.goal) if cmd in ("route", "start") else ([], [])
    inferred = [name for name in automatic if name not in overrides]
    overrides.extend(inferred)
    require(review_cards.NAME not in overrides, "review_requires_project_lock")
    if overrides:
        require(
            project == SOURCE and os.getenv("CI", "").lower() != "true",
            "global_override_requires_local_task",
        )
    shared, identities = skills.select(SOURCE, shared, overrides)
    if inferred:
        pins = skills._read_lock(SOURCE)
        for name in inferred:
            require(identities[name]["tree_sha256"] == pins[name]["tree_sha256"],
                    "全局技能与项目锁版本不同，请核实后显式指定 --global-skill " + name)
    requested_aux = getattr(args, "auxiliary_skill", [])
    requested_aux.extend(name for name in additions if name not in requested_aux)
    if cmd == "record":
        for field in ("used_skill", "skill_stage", "skill_purpose", "skill_effect"):
            values = getattr(args, field)
            if values:
                require(len(values) == 1, "每条记录只能声明一次辅助技能及其使用信息")
                setattr(args, field, values[0])
    used = getattr(args, "used_skill", None)
    if cmd == "record":
        if used is not None or any(v is not None for v in (args.skill_stage,args.skill_purpose,args.skill_effect)):
            require(used and args.skill_stage and args.skill_purpose, "请同时指明辅助技能、阶段和用途")
            requested_aux = [used]
    if requested_aux:
        require(project == SOURCE and os.getenv("CI", "").lower() != "true",
                "auxiliary_requires_local_task")
        args.auxiliary = skills.auxiliary_identities(SOURCE, requested_aux)

    if cmd == "evaluation-example":
        from tools import portability
        portability.verify(SOURCE, "install")
        return dict(files=portability.example(), may_publish=False)
    if cmd == "successor":
        from tools import successor
        return successor.inspect(project, SOURCE, shared, args)
    if cmd == "verify-history":
        from tools.reviews import verify_history
        return verify_history(project, board.batch(project, args.id), args.id, args.phase)
    if cmd == "inspect-import":
        return inventory.compare(project, args.upstream.resolve(), args.ref, args.into, config)
    if cmd in ("register","stage","cancel","status"):
        return board.manage(project,shared,SOURCE,args)
    if cmd == "overview":
        return lifecycle.overview(project, SOURCE, shared, config)
    if cmd == "kb-check":
        require(not overrides or overrides == [routing.KB], "unexpected_global_skill")
        return knowledge.verify_delta(project, shared[routing.KB], args.request.resolve())
    if cmd in ("setup", "doctor"):
        from tools import portability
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
            ready=True, tool_identity=tool_identity, target_tool_identity=target_identity,
            diagnostic_scope="target_and_source" if project != SOURCE else "local",
            portability=portability.verify(SOURCE,"install"),
            strategy=knowledge.adoption_status(project),
            version=config["version"],
            skills={k: str(v) for k, v in shared.items()},
            protocol=config["protocol"],
            classifier=classifier["classification"],
            git_root=(project / ".git").exists(),
            review_mode=mode,
            signatures_required=False,
            note="按任务证据收尾。旧签名仅供 verify-history 按需查验。",
        )
    if cmd in ("route", "start"):
        if cmd=="start" and not args.accept:
            if args.id:
                original=load(safe(board.batch(project,args.id),"registration.json"))
                args.accept=original["criteria"]
            else:
                args.accept=[args.goal]
        args.handoff_packet = journal.handoff_input(args) if cmd == "start" else None
        inherited = (args.handoff_packet or {}).get("pending", {})
        result = routing.route(
            project,
            SOURCE,
            shared,
            args.work,
            args.goal,
            args.high or getattr(args, "level", "") in ("index", "commit", "remote"),
            args.external or getattr(args, "level", "") == "remote",
            load(args.facts) if args.facts else None,
            [key for key in ("finding", "generated_artifact") if getattr(args, key)],
            getattr(args, "accept", ()),
            inherited=[item["expected"] for item in inherited.values()],
        )
        if args.domain:
            from tools import portability
            require(result["register"], "tracked_extraction_required")
            result["extraction"] = portability.extraction(project, args.goal)
        if getattr(args, "contract", None):
            result["bound"] = True
            if routing.CONTRACT not in result["skills"]:
                result["skills"].append(routing.CONTRACT)
        require(cmd != "start" or not result["intake"]["facts"]["register_only"], "register_only")
        review_cards.choose(project, SOURCE, shared, result, args)
        require(set(overrides) <= set(result["skills"]), "unused_global_skill")
        result["skill_sources"] = {name: identities[name] for name in result["skills"]}
        if requested_aux:
            result["auxiliary_skills"] = args.auxiliary
        if automatic or additions:
            result["goal_skill_selection"] = dict(global_skills=automatic, auxiliary=additions)
        result["clauses"] = orchestration.clauses(result, shared)
        if cmd == "route":
            return dict(result, entries=routing.entries(result, shared))
        result["source_snapshot"] = identities
        return lifecycle.start(project, shared, SOURCE, args, result)
    if cmd in ("check", "finish"):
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
    from tools import fact_review
    result = lifecycle.active(project, SOURCE, shared, config, args, identities)
    return fact_review.present(result, getattr(args, "fact_review", None))


if __name__ == "__main__":
    args = None
    try:
        args = parser().parse_args()
        result = main(args)
        print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
        if args.command == "check":
            partial = bool(args.base)
            current_only = bool(result.get("historical_not_reverified")) and not partial
            valid = (result.get("status") == ("range_verified" if partial else "current_verified" if current_only else "verified")
                     and result.get("global_verified") is (not partial and not current_only) and not result.get("blockers"))
        elif args.command == "handoff":
            valid = "packet" in result and result.get("status") != "blocked"
        elif args.command == "overview":
            valid = result.get("status") == "readback_only" and not result.get("errors")
        elif args.command in ("finish","resume"):
            valid = result.get("status") == ("done" if args.command=="finish" else "readback_only") or (
                args.command == "resume" and ("open_tasks" in result or result.get("legacy")))
        else:
            valid = not result.get("conflicts") and result.get("status") != "pending_independent_review"
        sys.exit(0 if valid else 1)
    except (
        ValueError,
        OSError,
        KeyError,
        TypeError,
        IndexError,
        AttributeError,
        subprocess.SubprocessError,
    ) as exc:
        extra = {"current_scope": args.current_scope} if hasattr(args, "current_scope") else {}
        if args and args.command == "handoff":
            # 读回冲突、污染和其他较早失败不得回显未确认的详情。
            extra = {}
        print(json.dumps({"status": "blocked", "error": str(exc), **extra, "global_verified":False,
                          "may_publish":False}, ensure_ascii=False))
        sys.exit(1)
