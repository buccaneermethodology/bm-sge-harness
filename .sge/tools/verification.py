"""核对本地原件、文件身份和运行规则。"""
from pathlib import Path
from . import changes
from .common import digest, encoded, require, safe


def pin(value):
    return digest(encoded(value))


def tree_id(root):
    st = root.stat()
    return pin([st.st_dev, st.st_ino, root.name])


def ledger(root):
    """兼容旧调用接口。运行环境不能注入授信材料。"""
    return {}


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


def epoch(root, host=None):
    if not host:
        return pin([policy(root), policy(Path(__file__).resolve().parents[2])])
    return pin([host["repo"], host["tree"], host["anchor"], host["generation"],
                policy(root), policy(Path(__file__).resolve().parents[2])])
