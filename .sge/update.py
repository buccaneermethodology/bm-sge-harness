#!/usr/bin/env python3
"""从本项目或独立官方包更新 APP 中的 Harness。仅从 GitHub 获取公开数据。"""

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile

sys.dont_write_bytecode = True
SOURCE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SOURCE / ".sge"))
from tools import adoption, releases, skills, update_transaction  # noqa: E402
from tools.common import encoded, load, require, safe, unique  # noqa: E402

CONFIG = ".sge/project.json"


def version(text):
    require(isinstance(text, str) and re.fullmatch(r"(?:0|[1-9]\d*)(?:\.(?:0|[1-9]\d*)){2}", text, re.ASCII),
            "Harness 版本格式异常，请核对 .sge/project.json")
    return tuple(map(int, text.split(".")))


def _historical_skill(pin, folder):
    """只读核对创建当天发布过的中间版本。来源由旧官方包给出，不能从目标锁改写。"""
    repo, tag = pin["repo"], pin["tag"]
    require(re.fullmatch(r"buccaneermethodology/[a-z0-9-]+", repo) and
            re.fullmatch(r"v?[0-9]+\.[0-9]+\.[0-9]+", tag), "技能来源或版本异常")

    def api(path):
        return json.loads(skills.public_bytes(f"https://api.github.com/repos/{repo}/{path}", 1 << 20),
                          object_pairs_hook=unique)

    release = api("releases/tags/" + tag)
    require(release["tag_name"] == tag and release["prerelease"] is False and release["draft"] is False,
            "无法确认创建时的技能正式版")
    ref = api("git/ref/tags/" + tag)
    require(ref["ref"] == "refs/tags/" + tag, "技能标签异常")
    obj = ref["object"]
    if obj["type"] == "tag":
        require(re.fullmatch("[a-f0-9]{40}", obj["sha"]), "无效标签")
        annotated = api("git/tags/" + obj["sha"])
        require(annotated["tag"] == tag and annotated["sha"] == obj["sha"], "标签对象不符")
        obj = annotated["object"]
    require(obj["type"] == "commit" and obj["sha"] == pin["commit"]
            and re.fullmatch("[a-f0-9]{40}", pin["commit"]), "无法确认创建时的技能提交")
    folder.mkdir()
    skills._unpack(skills._download(pin), pin, folder)
    skills._verify(folder, pin)


def creator_baseline(old, new, target):
    """在临时旧包重建 create.py 当日结果，绝不按目标自报清单接管路径。"""
    original = load(old / adoption.LOCK)
    current = load(safe(target, adoption.LOCK))
    if current == original:
        return
    pins = original["skills"]
    require(current.keys() == original.keys() and current["version"] == original["version"]
            and current["skills"].keys() == pins.keys(), "本地技能锁结构与旧版不同")
    incoming = load(new / adoption.LOCK)["skills"]
    notice = (old / adoption.NOTICE).read_text(encoding="utf-8")
    for name, before in pins.items():
        local = current["skills"][name]
        if before == local:
            continue
        folder = old / adoption.SKILLS / name
        require(folder.is_dir() and not before["optional"] and name in incoming,
                f"不能确认旧版技能的归属 {name}")
        after = incoming[name]
        require(local == dict(before, **{key: local[key] for key in ("tag", "commit", "tree_sha256")})
                and before["repo"] == after["repo"] and before["path"] == after["path"],
                f"技能来源或约定改变 {name}")

        def number(pin):
            return version(pin["tag"].removeprefix("v"))

        require(number(before) < number(local) <= number(after),
                f"技能 {name} 版本不在可验证的升级区间内，拒绝降级或覆盖")
        shutil.rmtree(folder)  # 仅操作本次重新验证及解压的旧版临时副本
        if number(local) == number(after):
            require(local == after, f"技能同版本提交或摘要不符 {name}")
            shutil.copytree(new / adoption.SKILLS / name, folder)
        else:
            _historical_skill(local, folder)
        notice = notice.replace(f"## {name} " + before["tag"] + "\n",
                                f"## {name} " + local["tag"] + "\n").replace(
                                    before["commit"], local["commit"])
    tool = old / ".sge/tools/skills.py"
    code = tool.read_text(encoding="utf-8")
    trusted = skills._digest(original)
    require(code.count(trusted) == 1, "无法重建创建时的锁摘要")
    tool.write_bytes(code.replace(trusted, skills._digest(current)).encode())
    (old / adoption.LOCK).write_bytes(encoded(current))
    (old / adoption.NOTICE).write_bytes(notice.encode())


def _doctor(new, target, expected):
    """从已验发行包运行自检。只把 APP 当数据读，绝不从中导入程序。"""
    result = subprocess.run(
        [sys.executable, "-I", "-B", str(new / ".sge/sge.py"), "--project", str(target),
         "doctor", "--offline"], cwd=new, capture_output=True, timeout=120,
        env={k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "PYTHON", "SGE_"))})
    require(result.returncode == 0, "离线自检失败 " +
            (result.stdout + result.stderr).decode("utf-8", "backslashreplace")[:500])
    actual = json.loads(result.stdout, object_pairs_hook=unique)
    require(actual["ready"] is True and actual["version"] == expected and
            set(actual["skills"]) == set(load(new / adoption.LOCK)["skills"]), "发行包自检结果不符")


def _app_board(new, target):
    # --project 使用受信模板合同。APP 日后会使用自己的合同，也要独立检查一次。
    dashboard = safe(target, "Dashboard")
    contract = safe(dashboard, "dashboard_governance_contract.json")
    rules = load(contract)
    for filename in rules["required_columns"]:
        safe(dashboard, filename)
    validator = new / ".sge/skills/dashboard-governance/scripts/validate_dashboard.py"
    result = subprocess.run([sys.executable, "-I", "-B", str(validator), str(dashboard),
                             "--contract", str(contract)], cwd=new, capture_output=True, timeout=60)
    require(result.returncode == 0, "APP 看板与本地合同不兼容，请核对 Dashboard 下的配置与记录")


def _installed(new, target, expected):
    require(load(safe(target, CONFIG))["version"] == expected, "写入后版本不符")
    for name in ("Update.command", adoption.LOCK, adoption.NOTICE, ".sge/tools/skills.py",
                 ".sge/sge.py", ".sge/update.py"):
        file = safe(target, name)
        require(file.is_file() and file.read_bytes() == (new / name).read_bytes(),
                f"写入后内容不符 {name}")
    require((target / "Update.command").stat().st_mode & 0o100, "升级入口不可执行")
    for name, pin in load(new / adoption.LOCK)["skills"].items():
        skills._verify(safe(target, adoption.SKILLS + "/" + name), pin)
    _doctor(new, target, expected)
    _app_board(new, target)


def _preview(report):
    print(f"计划变更 {len(report['changes'])} 个文件，保留 {len(report['preserved'])} 项。")
    for name in report["changes"]:
        print("  ", name)
    for warning in report.get("warnings", []):
        print("  提示", warning)
    for name, reason in report["reasons"].items():
        print("  冲突", name, reason)
    if not report["conflicts"]:
        print("差异检查通过。", flush=True)


def run(target, *, apply=True, with_strategies=False, doc_limit=adoption.ownership.LIMIT):
    target = adoption._root(target)
    require(target == SOURCE or not (target.is_relative_to(SOURCE) or SOURCE.is_relative_to(target)),
            "首次迁移请使用与 APP 分开的官方包")
    def check_idle():
        require(not adoption._path(target, adoption.STORE + "/lock").exists(),
                "正在写入或有中断记录，请先核对 .sge-adoption/lock 和备份")

    check_idle()
    adoption.ownership.repository(target, [CONFIG, adoption.LOCK, ".sge/tools/skills.py"])
    config = safe(target, CONFIG)
    require(config.is_file(), "缺少 Harness 版本基线，请从独立可信模板预览 adopt，不会自动接管")
    before = load(config)
    current = before["version"]
    here = version(current)
    require(before["protocol"] == "proportional", "项目治理协议不兼容，请先人工审查")
    print(f"APP 目录 {target}\n当前 Harness v{current}，正在检查官方稳定版…", flush=True)
    latest = releases.latest()
    check_idle()
    require(load(config) == before, "检查期间项目配置有变化，请重新运行")
    if version(latest) <= here:
        adoption._check_store(target)
        head = adoption._read(target, adoption.STORE + "/HEAD")
        baseline = adoption._history(target, head.data.decode("ascii") if head else "")["base"]
        warnings, conflicts = [], {}
        names = set(update_transaction._inventory(SOURCE)) | baseline.keys()
        if not head and target != SOURCE and load(SOURCE / CONFIG)["version"] == current:
            baseline = {n: adoption._hash(adoption._split((SOURCE / n).read_bytes())[1])
                        for n in adoption.DOCS}
        adoption.boundary(target, names, {}, conflicts, warnings, doc_limit, installed=True,
                          baseline=baseline)
        more, _, _ = adoption.customization.preflight(target, {}, conflicts)
        warnings.extend(more)
        for message in warnings:
            print("提示", message)
        require(not conflicts, "入口冲突，未改动项目。" + str(conflicts))
        from tools import integrity
        integrity.readiness(target)
        if target != SOURCE and load(SOURCE / CONFIG)["version"] == current:
            integrity.target(SOURCE, target)
        print(f"已是最新版本或本地更新（官方稳定版 v{latest}），项目未改动。")
        return
    print(f"发现 v{latest}，正在下载并验证新旧发行包…", flush=True)
    temp = Path(tempfile.gettempdir()).resolve()
    require(not temp.is_relative_to(target), "请将系统临时目录设在项目以外")
    with tempfile.TemporaryDirectory(dir=temp, prefix="bm-sge-update-") as directory:
        work = Path(directory)
        old = releases.fetch(current, work / "before")
        new = releases.fetch(latest, work / "after")
        require(load(old / CONFIG)["version"] == current and load(new / CONFIG)["version"] == latest,
                "发行包版本与目标不符")
        _doctor(new, new, latest)
        _app_board(new, target)
        require(load(config) == before, "下载期间项目配置有变化，请重新运行")
        creator_baseline(old, new, target)
        report = update_transaction.upgrade(
            old, new, target, apply=apply, preview=_preview,
            check=lambda: _installed(new, target, latest), with_strategies=with_strategies,
            doc_limit=doc_limit)
        require(not report["conflicts"], "已停止，未应用更新。请先保留定制，核对冲突路径与官方旧版。")
        if not apply:
            print("仅预览，项目未改动。")
            return
        require(report["applied"] and report["backup"], "未完成升级，请检查接入记录")
        print(f"升级成功 v{current} → v{latest}，离线自检通过。\n备份 {report['backup']}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", default=SOURCE, type=Path, help="没有启动器的旧 APP 根目录")
    parser.add_argument("--dry-run", action="store_true", help="只检查并预览，不应用")
    parser.add_argument("--with-strategies", action="store_true",
                        help="同步未经本地修改的官方策略 JSON 和对应阅读页")
    parser.add_argument("--project-doc-max-bytes", type=int, default=adoption.ownership.LIMIT)
    args = parser.parse_args()
    try:
        run(args.target, apply=not args.dry_run, with_strategies=args.with_strategies,
            doc_limit=args.project_doc_max_bytes)
    except (ValueError, OSError, KeyError, TypeError, AttributeError, RuntimeError, tarfile.TarError,
            subprocess.SubprocessError) as exc:
        print(f"升级停止。{exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
