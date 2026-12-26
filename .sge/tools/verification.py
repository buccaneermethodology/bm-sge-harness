"""受信调用者提供仓外固定材料。候选目录只作为数据读取。"""
import os
from pathlib import Path
from . import changes
from .common import digest, encoded, load, require, safe


def pin(value):
    return digest(encoded(value))


def tree_id(root):
    st = root.stat()
    return pin([st.st_dev, st.st_ino, root.name])


def ledger(root):
    # 只有宿主可配置该环境。CI 必须清空候选提供的变量。
    path = Path(os.environ.get("SGE_COMPAT_LEDGER", ""))
    require(path.is_absolute() and path.resolve() == path and path.is_file()
            and path.stat().st_nlink == 1 and root not in path.parents
            and Path(__file__).resolve().parents[2] not in path.parents, "trusted_ledger_required")
    data = load(path)
    require(data.get("version") == 1 and data["tree"] == tree_id(root)
            and data["repo"].strip() and data["generation"].strip()
            and changes.revision(root, data["anchor"]) == data["anchor"], "wrong_repository")
    changes.git(root, "merge-base", "--is-ancestor", data["anchor"], "HEAD")
    require(not changes.git(root, "replace", "-l"), "replacement_objects")
    return data


def independent(proof, participants):
    require(proof["independent"] is True and proof["origin"].strip()
            and proof["actor"].strip() and proof["actor"].strip().casefold() not in
            {name.strip().casefold() for name in participants}, "independent_origin_unverified")


def inventory(folder, skip=()):
    result = {}
    require(folder.is_dir() and not folder.is_symlink(), "missing_directory")
    for p in sorted(folder.rglob("*")):
        name = p.relative_to(folder)
        if name.parts[0] in skip:
            continue
        require(not p.is_symlink(), "unsafe_link: "+str(name))
        if p.is_dir():
            continue
        require(p.is_file() and p.stat().st_nlink == 1, "unsafe_file: "+str(name))
        result[str(name)] = changes.identity(folder, str(name))
    return result


def policy(root):
    names = [".sge/project.json", ".sge/routing.json", ".sge/skills.lock.json",
             ".sge/project-rules.json", "BM-SGE.project.md", "AGENTS.md", "AGENTS.override.md",
             ".sge/sge.py", ".sge-adoption/HEAD", ".sge-adoption/generation",
             "Dashboard/dashboard_governance_contract.json"]
    data = {name: changes.identity(root, name) for name in names}
    for directory in (".sge/tools", ".sge/adapters", ".sge/skills", "kb/data/strategy"):
        folder = safe(root, directory)
        if folder.exists():
            data[directory] = inventory(folder, ("__pycache__",))
    return pin(data)


def epoch(root, host):
    return pin([host["repo"], host["tree"], host["anchor"], host["generation"],
                policy(root), policy(Path(__file__).resolve().parents[2])])
