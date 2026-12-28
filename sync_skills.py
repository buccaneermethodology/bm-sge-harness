#!/usr/bin/env python3
"""维护 Harness 模板的技能快照。无参数只查询，指定范围后预览，另加 --apply 才写入。"""

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent
sys.path[:0] = [str(ROOT), str(ROOT / ".sge")]
import create
from tools import latest, skills
from tools.common import load, require

METADATA = (
    ".sge/skills.lock.json",
    ".sge/THIRD_PARTY_NOTICES.md",
    ".sge/tools/skills.py",
    create.MANIFEST,
    create.HASHES,
)
BACKUP = ".git/bm-sge-sync"


def _query(pins, names, rows, version=None):
    """单项查询出错时仍报告其他结果。下载阶段只使用本轮已解析的提交。"""
    updates = {}
    with ThreadPoolExecutor(max_workers=3) as pool:
        pending = {name: pool.submit(latest._release, pins[name], version) if version else pool.submit(latest._release, pins[name]) for name in names}
        for name, request in pending.items():
            pin = pins[name]
            row = dict(name=name, repo=pin["repo"], locked=pin["tag"], commit=pin["commit"])
            rows.append(row)
            try:
                target = request.result()
            except Exception as exc:
                row.update(status="查询失败", error=str(exc) or type(exc).__name__)
                continue
            row.update(latest=target["tag"], latest_commit=target["commit"])
            if pin == target:
                row["status"] = "一致"
            else:
                row["status"] = "有新版"
                updates[name] = target
    return updates


def _clean(root):
    require((root / ".git").is_dir(), "同步需要独立的 Harness 模板 Git 仓库")
    names = create.files(root, source=True)
    require(not create.git(root, "status", "--porcelain", "--untracked-files=all"),
            "模板存在本地改动，请先保全并单独审查")
    create.verify_source(root, names, source=root)
    skills.resolve(root, offline=True)
    return create.git(root, "rev-parse", "HEAD").decode("ascii").strip(), names, _target(root)


def _snapshot(root, names):
    # 模板清单不包含校验表自身的摘要，用原始字节和模式绑定整个候选。
    return {
        n: (hashlib.sha256((root / n).read_bytes()).digest(), (root / n).stat().st_mode & 0o777)
        for n in names
    }


def _matches(root, rel, expected):
    """单独核对移动的目录或文件，保留切换期间出现的其他写入。"""
    path = root / rel
    files = {n: v for n, v in expected.items() if n == rel or n.startswith(rel + "/")}
    if path.is_symlink() or not path.exists():
        return False
    if path.is_dir():
        names = set()
        for item in path.rglob("*"):
            if item.is_symlink() or (item.is_dir() and not any(item.iterdir())):
                return False
            if not item.is_dir():
                names.add(item.relative_to(root).as_posix())
    else:
        names = {rel}
    return (names == files.keys()
            and all((root / n).is_file() and (root / n).stat().st_nlink == 1 for n in names)
            and _snapshot(root, names) == files)


def _install(root, stage, baseline, before, after, units):
    """同一文件系统按目录/文件切换。回退失败或进程中断时保留旧副本并阻止下一次写。"""
    backup = root / BACKUP
    backup.mkdir(mode=0o700)
    planned = []
    try:
        require(_clean(root) == baseline and _snapshot(root, baseline[1]) == before,
                "校验期间模板发生变化，请重新预览")
        for rel in units:
            old, new, saved = root / rel, stage / rel, backup / rel
            saved.parent.mkdir(parents=True, exist_ok=True)
            planned.append(rel)
            os.replace(old, saved)
            require(_matches(backup, rel, before) and not os.path.lexists(old),
                    f"切换期间本地内容发生变化 {rel}")
            os.replace(new, old)
        names = create.files(root, source=True)
        create.verify_hashes(root, names)
        require(_snapshot(root, names) == after, "写入后与已验证副本不一致")
    except BaseException:
        try:
            # 中断可能发生在 rename 已生效、Python 尚未返回时，按实际位置恢复。
            for rel in reversed(planned):
                if not os.path.lexists(backup / rel):
                    continue
                if os.path.lexists(root / rel):
                    require(not os.path.lexists(stage / rel) and _matches(root, rel, after),
                            f"写入期间出现本地更改 {rel}")
                    os.replace(root / rel, stage / rel)
                os.replace(backup / rel, root / rel)
            require(all(_matches(root, n, before) for n in planned), "回退后内容与原件不符")
        except BaseException as exc:
            raise RuntimeError(f"回退未完成，请保留 {BACKUP} 并核对工作区") from exc
        shutil.rmtree(backup)
        raise


def _target(root):
    st = root.stat()
    return [str(root.resolve()), st.st_dev, st.st_ino]


def _identity(head, rows, before, after):
    # 删除项在目标目录已不存在，也必须核实预览时的完整起始字节和权限。
    def files(snapshot):
        return [(n, data.hex(), mode) for n, (data, mode) in sorted(snapshot.items())]

    payload = [head, sorted(rows, key=lambda r: r["name"]), files(before), files(after)]
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def _prepare(root, baseline, before, updates, apply, report, expected):
    with tempfile.TemporaryDirectory(prefix=".sge-sync-", dir=root.parent) as tmp:
        stage = Path(tmp).resolve()
        for name in baseline[1]:
            (stage / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(root / name, stage / name)
        create.verify_source(stage, create.files(stage), source=root)
        latest.refresh(stage, releases=updates)
        names = create.files(stage)
        create.verify_hashes(stage, names)
        pins = load(stage / METADATA[0])["skills"]
        for row in report["skills"]:
            if row["name"] in updates:
                row["tree_sha256"] = pins[row["name"]]["tree_sha256"]
        # 临时写入器使用私有模式，落地时保持原文件模式，新文件使用模板普通文件模式。
        for name in names:
            (stage / name).chmod(before[name][1] if name in before else 0o644)
        after = _snapshot(stage, names)
        changed = sorted(n for n in before.keys() | names if before.get(n) != after.get(n))
        folders = [f".sge/skills/{n}" for n in updates]
        require(all(n in METADATA or any(n.startswith(d + "/") for d in folders) for n in changed),
                "超出所选技能和模板元数据范围")
        report.update(files=changed, validation="已核对归档、技能名称、许可、锁定内容和模板清单")
        report["preview"] = _identity([baseline[0], baseline[2]], report["skills"], before, after)
        if not apply:
            return
        # 仅显式应用才运行已核验来源的候选技能。不得以新锁自动批准新的知识检查器。
        require(report["preview"] == expected, "与已审预览不一致，停止应用")
        create.check_stage(stage)
        require(_snapshot(stage, names) == after, "兼容性检查改变了候选内容")
        report["validation"] += "，离线自检和修复、问题改进、评估、用户行为审查路由通过"
        units = [d for d in folders if any(n.startswith(d + "/") for n in changed)]
        units.extend(n for n in METADATA if n in changed)
        _install(root, stage, baseline, before, after, units)
        report["applied"] = True
        try:
            shutil.rmtree(root / BACKUP)
        except OSError as exc:
            raise RuntimeError(f"模板已更新，请核对未清理的备份 {BACKUP}") from exc


def run(root, selection=(), *, apply=False, version=None, expected=None):
    report = dict(mode="应用" if apply else "预览" if selection else "查版",
                  skills=[], files=[], applied=False)
    try:
        require(selection or not apply, "应用时必须明确选择技能或 --all")
        require(version is None or len(selection or ()) == 1, "--version 只能选择单项技能")
        require(bool(expected) == bool(apply), "应用时必须提供已审预览 --expect，预览时勿传")
        pins = skills._read_lock(root)
        names = tuple(selection or skills.BUNDLED)
        require(len(set(names)) == len(names) and set(names) <= pins.keys(), "技能未知或重复")
        if selection:
            require(not os.path.lexists(root / BACKUP), f"已有同步记录，请先核对 {BACKUP}")
            baseline = _clean(root)
            before = _snapshot(root, baseline[1])
        updates = _query(pins, names, report["skills"], version)
        require(not any("error" in row for row in report["skills"]), "有查询失败，本批停止")
        if selection and updates:
            _prepare(root, baseline, before, updates, apply, report, expected)
        elif apply:
            raise ValueError("未发现可应用的更新，请重新预览")
    except Exception as exc:
        report["error"] = str(exc) or type(exc).__name__
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--skill", choices=skills.BUNDLED, action="append", help="可重复指定技能")
    group.add_argument("--all", action="store_true", help="选择全部七项")
    parser.add_argument("--version", help="单项指定上游正式标签，如 v1.5.0")
    parser.add_argument("--expect", help="已审预览摘要，应用前逐件核对")
    parser.add_argument("--apply", action="store_true", help="通过兼容性检查后写入所选更新")
    parser.add_argument("--json", action="store_true", help="以 JSON 输出完整提交号和变更清单")
    args = parser.parse_args(argv)
    report = run(ROOT, skills.BUNDLED if args.all else args.skill, apply=args.apply, version=args.version, expected=args.expect)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f"Harness 技能{report['mode']}  |  本地锁定 → 上游正式版")
        for row in report["skills"]:
            print(f"{row['name']}  {row['locked']} ({row['commit'][:10]}) → "
                  f"{row.get('latest', '未知')} ({row.get('latest_commit', '-')[:10]})"
                  f"  {row['status']}  {row.get('error', '')}".rstrip())
        for name in report["files"]:
            print(f"  {name}")
        if "preview" in report:
            print("预览摘要", report["preview"])
        if "validation" in report:
            print(report["validation"])
        if "error" in report:
            print(f"未完成。{report['error']}")
        elif report["applied"]:
            print("已更新本地模板。请复核差异、运行回归并提交后再用创建器。")
        else:
            print("未写入模板。")
    return int("error" in report)


if __name__ == "__main__":
    sys.exit(main())
