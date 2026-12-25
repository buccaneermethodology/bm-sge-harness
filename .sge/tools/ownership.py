"""受管文件必须属于同一个工作树。只读 Git 元数据，不刷新索引。"""
import os
from pathlib import Path
import subprocess

from .common import require

LIMIT = 32 * 1024
HELP = "请从产品 Git 根目录接入，将模板放在仓外。跨仓内容请分仓管理，不要移动或删除 .git。"


def git(root, *args, allow=(0,)):
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    env.update(GIT_NO_REPLACE_OBJECTS="1", GIT_OPTIONAL_LOCKS="0", GIT_NO_LAZY_FETCH="1",
               GIT_TERMINAL_PROMPT="0")
    p = subprocess.run(["git", "--no-optional-locks", "-c", "core.fsmonitor=false",
                        "-c", "core.hooksPath=" + os.devnull, *args], cwd=root, env=env,
                       capture_output=True, timeout=30)
    require(p.returncode in allow, "无法核实 Git 归属或索引。" + HELP)
    return p.stdout


def repository(root, names, *, creating=()):
    """只考察会访问的路径及其上级，不递归搜索 product 等无关业务仓。"""
    paths = {Path(name) for name in names} | {Path(".sge-adoption"), Path("BM-SGE.project.md")}
    parents = {p for path in paths for p in path.parents if p.parts}
    boundary = paths | parents
    require(not any(part.casefold() == ".git" for p in paths for part in p.parts),
            "受管路径不得进入 Git 元数据目录。" + HELP)
    additions = {Path(n) for n in creating}
    for rel in parents | {Path(".sge-adoption")}:
        folder = root / rel
        require(not folder.is_symlink() and not os.path.lexists(folder / ".git")
                and not ((folder / "HEAD").is_file() and (folder / "objects").is_dir()),
                f"受管路径 {rel} 跨越链接或嵌套仓库。" + HELP)
    marker = root / ".git"
    require(not marker.is_symlink() and ".git" not in (s.casefold() for s in root.parts),
            "不能在 Git 元数据目录或链接内接入。" + HELP)
    for folder in (root, *root.parents):
        if os.path.lexists(folder / ".git"):
            require(folder == root, "目标只是其他工作树的子目录。" + HELP)
            break
        require(not ((folder / "HEAD").is_file() and (folder / "objects").is_dir()),
                "目标位于裸仓库内。" + HELP)
    links = set()
    modules = root / ".gitmodules"
    if os.path.lexists(modules):
        require(modules.is_file() and not modules.is_symlink(), "无法确认 .gitmodules 归属。" + HELP)
        entries = git(root, "config", "--no-includes", "-z", "--file", ".gitmodules",
                      "--get-regexp", r"^submodule\..*\.path$", allow=(0, 1))
        for row in entries.split(b"\0"):
            if row:
                rel = Path(os.fsdecode(row.split(b"\n", 1)[1]))
                require(rel.parts and not rel.is_absolute() and ".." not in rel.parts,
                        "子模块路径不明确。" + HELP)
                links.add(rel)
    identity = None
    if os.path.lexists(marker):
        require(marker.is_dir() or marker.is_file(), "Git 根标记异常。" + HELP)
        top = git(root, "rev-parse", "--show-toplevel").removesuffix(b"\n")
        require(Path(os.fsdecode(top)).resolve() == root, "工作树根与目标不一致。" + HELP)
        gitdir = git(root, "rev-parse", "--absolute-git-dir").removesuffix(b"\n")
        if marker.is_file():
            entries = git(root, "worktree", "list", "--porcelain", "-z").split(b"\0")
            require(b"worktree " + os.fsencode(root) in entries, "工作树指针未获 Git 确认。" + HELP)
        head = git(root, "rev-parse", "--verify", "--quiet", "HEAD", allow=(0, 1))
        index = git(root, "ls-files", "--stage", "-z")
        identity = (gitdir, head, index)
        for row in index.split(b"\0"):
            if not row:
                continue
            meta, name = row.split(b"\t", 1)
            path = Path(os.fsdecode(name))
            require(path not in additions, f"{path} 已在索引中但工作文件缺失，请先确认删除或稀疏检出状态")
            if meta.startswith(b"160000 "):
                links.add(path)
            require(path not in boundary or meta.endswith(b" 0"), f"{path} 索引仍有冲突，请先处理合并")
        if head:
            tree = git(root, "ls-tree", "-rz", "HEAD")
            tracked = {Path(os.fsdecode(row.split(b"\t", 1)[1])) for row in tree.split(b"\0") if row}
            require(not additions & tracked, "待创建路径在 HEAD 中仍存在，请先核对暂存删除或稀疏检出状态")
            links.update(Path(os.fsdecode(row.split(b"\t", 1)[1]))
                         for row in tree.split(b"\0") if row.startswith(b"160000 "))
    for path in links:
        require(path not in boundary and Path(".sge-adoption") not in path.parents,
                f"受管路径与子模块 {path} 重叠。" + HELP)
    return identity
