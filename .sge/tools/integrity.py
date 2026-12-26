"""以随包发布的固定清单或安装事务原件验工具。不会从待验文件生成预期。"""
import os
from .common import digest, encoded, load, require, safe

LIST = ".sge/template-files.json"
HASH = ".sge/template-sha256.json"
CORE = ".sge/sge.py"
PORT = ".sge/tools/portability.py"


def template(root, *, complete=True):
    names, expected = load(safe(root, LIST)), load(safe(root, HASH))
    pin = digest((root/HASH).read_bytes())
    require(os.getenv("SGE_TEMPLATE_SHA256",pin) == pin, "template_target_mismatch")
    require(isinstance(names,list) and len(names)==len(set(names))
            and isinstance(expected,dict) and set(names)==set(expected)|{HASH}
            and HASH not in expected and {LIST,CORE,PORT} <= set(expected), "template_inventory")
    for name, identity in expected.items():
        if not complete and not (name.startswith(".sge/tools/") or name in (CORE,LIST)):
            continue
        path=safe(root,name)
        require(path.is_file() and digest(path.read_bytes())==identity, "template_drift: "+name)
    # 未列入清单的模块也不得混进安装目标。
    if complete:
        for top in (".sge","Dashboard"):
            for path in safe(root,top).rglob("*"):
                rel=path.relative_to(root)
                if "__pycache__" in rel.parts or path.name==".DS_Store":
                    continue
                require(not path.is_symlink() and (path.is_dir() or rel.as_posix() in names),
                        "unexpected_template_file: "+rel.as_posix())
    return pin


def tools(base):
    return {n:h for n,h in base.items() if n.startswith(".sge/tools/") or n==CORE}


def installed(root, base):
    selected=tools(base)
    for name, expected in selected.items():
        path=safe(root,name)
        require(path.is_file() and digest(path.read_bytes())==expected, "installed_tool_drift: "+name)
    return digest(encoded(selected))


def readiness(root):
    from . import adoption as ad
    head=ad._read(root,ad.STORE+"/HEAD")
    if head:
        revision = head.data.decode("ascii")
        if (root/ad.STORE/"lock").exists():
            prepared = ad._read(root,ad.STORE+"/lock/prepared")
            require(prepared, "installation_in_progress")
            transaction = ad._history(root,prepared.data.decode("ascii"))
            require(transaction["previous"] == revision, "wrong_installation_parent")
        else:
            transaction = ad._history(root,revision)
        base = transaction["base"]
        require({CORE,PORT} <= set(base),"missing_installed_baseline")
        return installed(root,base)
    return template(root,complete=False)


def target(source, project):
    """只读目标字节。以受信工具的受管部分为准，不从目标导入代码。"""
    from . import adoption as ad
    if (source / HASH).exists():
        template(source, complete=False)
        base = load(safe(source, HASH))
    else:
        head = ad._read(source, ad.STORE + "/HEAD")
        require(head, "missing_source_baseline")
        base = ad._history(source, head.data.decode("ascii"))["base"]
    expected = {k:v for k,v in tools(base).items() if ad._allowed(k)}
    require({CORE, PORT} <= set(expected), "missing_source_tools")
    identity = installed(project, expected)
    require(digest(safe(project,ad.LOCK).read_bytes()) == base[ad.LOCK], "target_skill_lock_drift")
    from . import skills
    skills.resolve(project, offline=True)
    return identity
