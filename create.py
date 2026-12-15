#!/usr/bin/env python3
"""从独立的干净模板创建同级项目。仅显式选择 GitHub 时才建远端并推送。"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent
MANIFEST = ".sge/template-files.json"
HASHES = ".sge/template-sha256.json"
CORE = {
    "sge-governed-checkpoints",
    "dashboard-governance",
    "contract-first-delivery",
    "doc-system-kb-builder",
}
REQUIRED = {
    HASHES,
    MANIFEST,
    "create.py",
    ".sge/tools/latest.py",
    ".sge/sge.py",
    ".sge/skills.lock.json",
    "THIRD_PARTY_NOTICES.md",
    "Dashboard/Sessions.md",
}
REQUIRED.update(f".sge/skills/{skill}/SKILL.md" for skill in CORE)
ROOT_FILES = {
    "create.py",
    "Create.command",
    "Create.cmd",
    ".gitignore",
    ".gitattributes",
    "LICENSE",
    "README.md",
    "README.zh-CN.md",
    "AGENTS.md",
    "CLAUDE.md",
    "THIRD_PARTY_NOTICES.md",
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def environment():
    # 不继承仓库定位、额外配置、身份、跟踪输出、模板目录或全局技能选择。
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.upper().startswith(("GIT_", "SGE_", "PYTHON", "GH_REPO", "GH_HOST"))
    }
    env.update(
        GIT_CONFIG_NOSYSTEM="1",
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_ATTR_NOSYSTEM="1",
        GIT_TERMINAL_PROMPT="0",
        GIT_NO_REPLACE_OBJECTS="1",
        GIT_OPTIONAL_LOCKS="0",
        GH_PROMPT_DISABLED="1",
        GH_HOST="github.com",
    )
    return env


def git(root, *args, data=None):
    return subprocess.run(
        ["git", "-c", "core.hooksPath=" + os.devnull, "-c", "core.fsmonitor=false", *args],
        cwd=root,
        env=environment(),
        input=data,
        check=True,
        stdout=subprocess.PIPE,
    ).stdout


def files(root, source=False):
    """从实际目录枚举再与清单精确比较，绝不按未验证的 JSON 路径读取文件。"""
    found = set()

    def walk(folder):
        for p in folder.iterdir():
            name = p.relative_to(root).as_posix()
            info = p.lstat()
            require(
                not p.is_symlink()
                and not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT,
                f"拒绝链接 {name}",
            )
            if source and name == ".git":
                require(stat.S_ISDIR(info.st_mode), "请使用独立模板，不能使用链接工作树")
                continue
            if source and p.name == ".DS_Store" and stat.S_ISREG(info.st_mode):
                continue
            require(
                p.name.lower()
                not in {
                    ".git",
                    ".env",
                    "__pycache__",
                    ".pytest_cache",
                    ".ds_store",
                    ".sge-adoption",
                }
                and not p.name.endswith((".pyc", ".pyo", ".tmp", "~"))
                and not re.search(r"[\\:\x00-\x1f]", p.name),
                f"非模板路径 {name}",
            )
            if stat.S_ISDIR(info.st_mode):
                walk(p)
            else:
                require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, f"非独立文件 {name}")
                require(
                    name in ROOT_FILES
                    or name.startswith((".sge/", ".github/workflows/", "Dashboard/", "kb/")),
                    f"非模板文件 {name}",
                )
                found.add(name)

    walk(root)
    require(REQUIRED <= found, "模板不完整，请重新下载完整模板")
    names = json.loads((root / MANIFEST).read_bytes())
    require(
        isinstance(names, list)
        and all(isinstance(n, str) for n in names)
        and len(names) == len(found)
        and set(names) == found,
        "目录与模板文件清单不符",
    )
    board = (root / "Dashboard/Sessions.md").read_text(encoding="utf-8")
    require(not re.search(r"(?m)^\s*\|\s*S-\d+", board), "已有项目任务，请使用新模板")
    return found


def verify_hashes(stage, names):
    expected = json.loads((stage / HASHES).read_bytes())
    require(
        expected
        == {n: hashlib.sha256((stage / n).read_bytes()).hexdigest() for n in names - {HASHES}},
        "模板文件内容有修改",
    )


def verify_source(stage, names):
    verify_hashes(stage, names)
    if not (ROOT / ".git").exists():
        return
    # 直接核对已复制字节，即使本机索引设置 assume-unchanged 也不跳过。
    git(ROOT, "diff", "--cached", "--quiet", "HEAD", "--")
    tree = git(ROOT, "ls-tree", "-rz", "HEAD")
    tracked = {}
    for row in tree.rstrip(b"\0").split(b"\0"):
        meta, path = row.split(b"\t", 1)
        mode, kind, oid = meta.split()
        require(kind == b"blob" and mode in (b"100644", b"100755"), "模板含链接或子模块")
        tracked[path.decode()] = oid
    require(tracked.keys() == names, "模板清单与 Git 提交不符")
    for name, oid in tracked.items():
        raw = (stage / name).read_bytes()
        digest = hashlib.sha1 if len(oid) == 40 else hashlib.sha256
        actual = digest(b"blob %d\0" % len(raw) + raw).hexdigest()
        require(actual == oid.decode(), f"模板存在本地修改 {name}")


def check_and_refresh(stage):
    # 从临时副本导入，隔离调用者的模块路径、缓存和当前工作目录。
    def run(*args):
        result = subprocess.run(
            [sys.executable, "-I", "-B", "-X", "utf8", *args],
            cwd=stage,
            env=environment(),
            stdout=subprocess.PIPE,
        )
        if result.returncode:
            action = "刷新" if args[0] == "-c" else args[1]
            raise ValueError(f"{action} 失败 {result.stdout.decode('utf-8')[:1000]}")
        return json.loads(result.stdout)

    versions = run(
        "-c",
        """
import json, sys
from pathlib import Path
stage = Path.cwd()
sys.path.insert(0, str(stage / ".sge"))
from tools.latest import refresh
try:
    print(json.dumps(refresh(stage)))
except (ValueError, OSError, KeyError) as exc:
    print(str(exc))
    sys.exit(1)
""",
    )
    require(
        isinstance(versions, dict)
        and versions.keys() == CORE
        and all(isinstance(v, str) and v.strip() for v in versions.values()),
        "未取得四项技能的完整版本",
    )
    names = files(stage)
    doctor = run(".sge/sge.py", "doctor", "--offline")
    route = run(".sge/sge.py", "route", "--work", "repair")
    require(
        doctor.get("ready") is True and route.get("register") is True, "技能自检或修复任务分类失败"
    )
    for skill in CORE:
        folder = stage / ".sge/skills" / skill
        require(
            Path(doctor["skills"][skill]) == folder
            and Path(route["entries"][skill]) == folder / "SKILL.md",
            f"未使用项目内技能 {skill}",
        )
    require(files(stage) == names, "自检改变了模板文件清单")
    verify_hashes(stage, names)
    return names, versions


def copy_file(src, dst):
    with dst.open("xb") as out:
        out.write(src.read_bytes())
    dst.chmod(0o755 if src.stat().st_mode & 0o111 else 0o644)


def create(name, visibility):
    require(
        re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,99}", name)
        and not name.lower().endswith((".git", "."))
        and not Path(name).is_reserved(),
        "请使用单个项目名，首字符为英文字母、数字或下划线，可含点和短横线",
    )
    target = ROOT.parent / name
    require(not os.path.lexists(target), f"同名路径已存在，拒绝覆盖 {target}")
    require(
        not any(os.path.lexists(p / ".git") for p in target.parents),
        "请把模板移到其他仓库之外再运行",
    )
    names = files(ROOT, source=True)
    with tempfile.TemporaryDirectory(dir=target.parent, prefix=".sge-create-") as temp:
        stage = Path(temp).resolve()
        for n in names:
            (stage / n).parent.mkdir(parents=True, exist_ok=True)
            copy_file(ROOT / n, stage / n)
        verify_source(stage, names)
        print("正在查询四项技能的最新正式版本并检查兼容性…", flush=True)
        names, versions = check_and_refresh(stage)
        git(stage, "init", "-q", "--template=", "-b", "main")
        git(
            stage,
            "--literal-pathspecs",
            "add",
            "-f",
            "--pathspec-from-file=-",
            "--pathspec-file-nul",
            data=b"\0".join(n.encode() for n in names),
        )
        git(
            stage,
            "-c",
            "user.name=BM-SGE",
            "-c",
            "user.email=template@example.invalid",
            "commit",
            "-qm",
            "Initialize project from BM-SGE template",
        )
        require(
            set(
                git(stage, "ls-tree", "-rz", "--name-only", "HEAD")
                .decode()
                .rstrip("\0")
                .split("\0")
            )
            == names,
            "提交文件与模板清单不符",
        )
        # mkdir 独占目标，避免 POSIX rename 替换同时出现的空目录。
        target.mkdir(mode=0o700)
        for src in sorted(stage.rglob("*")):
            rel = src.relative_to(stage)
            dst = target / rel
            if src.is_dir():
                dst.mkdir()
            else:
                require(rel.parts[0] == ".git" or rel.as_posix() in names, "发现清单外文件")
                copy_file(src, dst)
    print(f"已创建本地项目 {target}", flush=True)
    print("  ".join(f"{k} {v}" for k, v in sorted(versions.items())))
    if visibility:
        # 单次 create，由 GitHub 判定重名。失败后绝不另行添加远端或尝试 push。
        env = environment()
        env.update(
            GIT_CONFIG_COUNT="1",
            GIT_CONFIG_KEY_0="credential.https://github.com.helper",
            GIT_CONFIG_VALUE_0="!gh auth git-credential",
        )
        try:
            subprocess.run(
                [
                    "gh",
                    "repo",
                    "create",
                    name,
                    "--" + visibility,
                    "--source=.",
                    "--remote=origin",
                    "--push",
                ],
                cwd=target,
                env=env,
                check=True,
            )
        except (OSError, subprocess.CalledProcessError) as exc:
            raise ValueError(f"GitHub 操作失败，本地项目已保留在 {target}，请检查远端状态") from exc


def main():
    app = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    app.add_argument("name", nargs="?", metavar="NAME")
    group = app.add_mutually_exclusive_group()
    for option, help_text in (("private", "创建并推送私有仓库"), ("public", "创建并推送公开仓库")):
        group.add_argument(
            "--" + option, action="store_const", dest="visibility", const=option, help=help_text
        )
    args = app.parse_args()
    if args.name is None:
        if args.visibility:
            app.error("指定远端时请同时填写项目名")
        args.name = input("新项目名称 / Project name: ").strip()
        choice = input("1 仅本地 Local [默认] / 2 私有 Private / 3 公开 Public: ").strip().lower()
        modes = {
            "": None,
            "1": None,
            "local": None,
            "2": "private",
            "private": "private",
            "3": "public",
            "public": "public",
        }
        require(choice in modes, "请选择 1、2 或 3")
        args.visibility = modes[choice]
    create(args.name, args.visibility)


if __name__ == "__main__":
    try:
        main()
    except (
        ValueError,
        OSError,
        KeyError,
        TypeError,
        AttributeError,
        EOFError,
        subprocess.SubprocessError,
    ) as error:
        sys.exit(f"创建未完成 / Creation failed: {error}")
