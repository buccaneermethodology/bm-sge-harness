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
BUNDLED = CORE | {"pdi", "llm-artifact-evaluator", "review-heuristics"}
REQUIRED = {
    "AGENTS.md",
    "CLAUDE.md",
    ".sge/PROJECT.md",
    ".sge/project-rules.json",
    ".sge/tools/customization.py",
    ".sge/tools/ownership.py",
    "Update.command",
    ".sge/update.py",
    ".sge/tools/releases.py",
    ".sge/tools/update_transaction.py",
    HASHES,
    MANIFEST,
    "create.py",
    ".sge/tools/latest.py",
    ".sge/sge.py",
    ".sge/skills.lock.json",
    "THIRD_PARTY_NOTICES.md",
    "Dashboard/Sessions.md",
}
REQUIRED.update(f".sge/skills/{skill}/SKILL.md" for skill in BUNDLED)
ROOT_FILES = {
    "Update.command",
    "sync_skills.py",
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
    if os.name == "posix":
        require((root / "Update.command").stat().st_mode & 0o100,
                "Update.command 缺少执行权限，请核对官方 ZIP 的解压方式")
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


def verify_source(stage, names, *, source=ROOT):
    verify_hashes(stage, names)
    if not (source / ".git").exists():
        return
    # 直接核对已复制字节，即使本机索引设置 assume-unchanged 也不跳过。
    git(source, "diff", "--cached", "--quiet", "HEAD", "--")
    tree = git(source, "ls-tree", "-rz", "HEAD")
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


def _run(stage, *args):
    # 从临时副本导入，隔离调用者的模块路径、缓存和当前工作目录。
    result = subprocess.run(
        [sys.executable, "-I", "-B", "-X", "utf8", *args],
        cwd=stage,
        env=environment(),
        stdout=subprocess.PIPE,
        timeout=180 if args[0] != "-c" else 1800,
    )
    if result.returncode:
        action = "刷新" if args[0] == "-c" else args[1]
        raise ValueError(f"{action} 失败 {result.stdout.decode('utf-8')[:1000]}")
    return json.loads(result.stdout)


def check_and_refresh(stage):
    versions = _run(
        stage,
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
        and versions.keys() == BUNDLED
        and all(isinstance(v, str) and v.strip() for v in versions.values()),
        "未取得七项技能的完整版本",
    )
    return check_stage(stage), versions


def check_stage(stage):
    """创建和维护共用真实离线自检。已安装的集合与每类任务调用的集合分别验证。"""
    names = files(stage)
    verify_hashes(stage, names)
    doctor = _run(stage, ".sge/sge.py", "doctor", "--offline")
    effective = doctor.get("effective_rules", {})
    require(effective.get("revision", "missing") is None and effective.get("authority") is False
            and not effective.get("conflicts") and "authority" in effective.get("guidance", {}),
            "模板须加载官方规则，且不能携带业务项目差异或授权")
    paths = {s: stage / ".sge/skills" / s for s in BUNDLED}
    require(
        doctor.get("ready") is True
        and doctor.get("skills") == {k: str(v) for k, v in paths.items()},
        "七项项目技能自检失败",
    )
    tracked = {"sge-governed-checkpoints", "dashboard-governance"}
    for args, expected in (
        (("repair",), CORE),
        (("repair", "pdi"), CORE | {"pdi"}),
        (("repair", "evaluation"), CORE | {"llm-artifact-evaluator"}),
        (("pdi",), tracked | {"pdi"}),
        (("evaluation",), tracked | {"llm-artifact-evaluator"}),
        (("repair", "--review-target", "behavior"), CORE | {"review-heuristics"}),
    ):
        route = _run(stage, ".sge/sge.py", "route", "--work", *args)
        require(
            route.get("register") is True
            and route.get("entries") == {k: str(paths[k] / "SKILL.md") for k in expected},
            f"{' '.join(args)} 任务分类或技能来源不符",
        )
    require(files(stage) == names, "自检改变了模板文件清单")
    verify_hashes(stage, names)
    return names


def copy_file(src, dst):
    with dst.open("xb") as out:
        out.write(src.read_bytes())
    dst.chmod(0o755 if src.stat().st_mode & 0o111 else 0o644)


SSH_OPTIONS = [
    "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
    "-o", "UpdateHostKeys=no", "-o", "ConnectTimeout=10",
]


def command(root, env, *args, timeout=30):
    try:
        return subprocess.run(
            args, cwd=root, env=env, capture_output=True, stdin=subprocess.DEVNULL,
            timeout=timeout, check=True,
        ).stdout.decode("utf-8").strip()
    except subprocess.CalledProcessError as exc:
        # Do not include response bodies, headers or credentials in exceptions.
        reason = "请检查 gh auth status、网络和权限"
        if b"already exists" in exc.stderr:
            reason = "同名仓库已存在 / repository already exists"
        elif b"without `workflow` scope" in exc.stderr:
            # Preserve the rejection line without echoing arbitrary remote output.
            rejected = re.search(
                rb"(?m)^ ! \[remote rejected\] (?:HEAD|main) -> main "
                rb"\(refusing to allow an OAuth App to create or update workflow "
                rb"`\.github/workflows/[A-Za-z0-9_.-]+\.ya?ml` without `workflow` scope\)$",
                exc.stderr.replace(b"\r\n", b"\n"),
            )
            reason = (rejected[0].decode() + "\n" if rejected else "") + (
                "GitHub 拒绝上传工作流。先用 git remote get-url origin 核对地址，在 GitHub 核对可见性。"
                "若同意扩展 CLI 账号授权，运行 gh auth refresh -h github.com -s workflow。"
                "仅在确认目标是本次新建的空仓且凭据就绪后运行 git push -u origin main。"
            )
        raise ValueError(f"{args[0]} {args[1]} 失败 ({exc.returncode})，{reason}") from exc
    except FileNotFoundError as exc:
        raise ValueError(f"找不到 {args[0]}，请先安装或改选本地") from exc
    except subprocess.TimeoutExpired as exc:
        raise ValueError(f"{args[0]} {args[1]} 超时") from exc


def preflight(root, env, visibility, ssh=False):
    reply = command(root, env, "gh", "api", "--include", "user")
    headers, _, body = reply.replace("\r\n", "\n").partition("\n\n")
    login = json.loads(body)["login"]
    require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}", login), "无法确认 GitHub 账号")
    values = re.findall(r"(?im)^x-oauth-scopes:[ \t]*(.*)$", headers)
    require(
        len(values) == 1 and re.fullmatch(r"[a-z0-9_:]+(?:, *[a-z0-9_:]+)*", values[0]),
        "无法确认 GitHub 凭据权限（部分令牌不提供权限列表）。请核对 gh auth status 或只建本地",
    )
    scopes = {s.strip() for s in values[0].split(",")}
    require(
        "repo" in scopes or (visibility == "public" and "public_repo" in scopes),
        "创建私有仓库需要 repo 权限" if visibility == "private" else "创建公开仓库需要 public_repo 或 repo 权限",
    )
    protocol = "ssh" if ssh else command(
        root, env, "gh", "config", "get", "git_protocol", "--host", "github.com"
    )
    require(protocol in ("https", "ssh"), "无法确认 GitHub Git 协议")
    if protocol == "https":
        require(
            "workflow" in scopes,
            "HTTPS 缺少 workflow 权限。可显式选择 --ssh，或同意扩大账号授权后运行 "
            "gh auth refresh -h github.com -s workflow 再试。环境令牌需单独核查",
        )
    else:
        probe = subprocess.run(
            ["ssh", *SSH_OPTIONS, "-T", "git@github.com"], cwd=root, env=env,
            capture_output=True, stdin=subprocess.DEVNULL, timeout=20,
        )
        # GitHub authenticates the key but rejects shell access with status 1.
        greeting = f"Hi {login}! You've successfully authenticated, but GitHub does not provide shell access."
        require(
            probe.returncode == 1 and greeting.encode() in (probe.stderr + probe.stdout).splitlines(),
            f"无法确认已有 SSH 密钥属于 GitHub 账号 {login}，请检查主机信任和账号",
        )
    return login, protocol


def choose_remote(root, env, visibility, ssh, interactive):
    while True:
        try:
            return preflight(root, env, visibility, ssh)
        except (ValueError, OSError, KeyError, TypeError, subprocess.TimeoutExpired) as exc:
            message = f"GitHub 预检未通过，未建仓 / Preflight failed: {exc}"
            if not interactive:
                raise ValueError(message) from exc
            print(message, file=sys.stderr)
            choice = input("1 只建本地 Local / 2 使用 SSH 复查 / 回车退出 Cancel: ").strip()
            if choice == "1":
                return None
            require(choice == "2", "已停止，未建仓")
            ssh = True


def repository(root, env, slug, visibility):
    data = json.loads(command(
        root, env, "gh", "repo", "view", slug, "--json",
        "nameWithOwner,id,visibility,isEmpty,viewerPermission",
    ))
    require(
        data["nameWithOwner"] == slug and data["visibility"] == visibility.upper()
        and isinstance(data["id"], str) and data["id"]
        and data["viewerPermission"] in {"ADMIN", "MAINTAIN", "WRITE"},
        "仓库身份、可见性或写权限不符",
    )
    return data


def publish_project(target, env, remote, visibility, initial):
    login, protocol = remote
    slug = f"{login}/{target.name}"
    page = f"https://github.com/{slug}"
    url = f"git@github.com:{slug}.git" if protocol == "ssh" else page + ".git"
    if protocol == "ssh":
        env["GIT_SSH_COMMAND"] = " ".join(["ssh", *SSH_OPTIONS])
    else:
        env.update(
            GIT_CONFIG_COUNT="1",
            GIT_CONFIG_KEY_0="credential.https://github.com.helper",
            GIT_CONFIG_VALUE_0="!gh auth git-credential",
        )

    def remote_git(*args):
        return command(target, env, "git", *args, timeout=120)

    state = "预检变化，未创建远端"
    try:
        require(preflight(target, env, visibility, protocol == "ssh") == remote, "账号或协议变化")
        require(remote_git("rev-parse", "refs/heads/main") == initial, "本地首次提交已变化")
        state = "未确认本次建仓，请先检查 GitHub，勿向已有同名仓库推送"
        command(target, env, "gh", "repo", "create", slug, "--" + visibility)
        state = "仓库已创建，未推送。请核查目标、可见性和空仓状态"
        created = repository(target, env, slug, visibility)
        require(created["isEmpty"] is True, "目标不是空仓")
        remote_git("remote", "add", "origin", url)
        for args in ((), ("--push",)):
            require(remote_git("remote", "get-url", *args, "--all", "origin") == url,
                    "origin 目标不符")
        require(not remote_git("ls-remote", "--refs", "origin"), "远端已有引用")
        require(remote_git("rev-parse", "refs/heads/main") == initial, "本地提交变化")
        state = "已建仓，推送结果未确认。请核查远端 main，勿重新建仓"
        remote_git("push", "-u", "origin", "main:refs/heads/main")
        state = "推送命令成功，远端未确认。请核查 main，勿重建或强推"
        verify_remote(target, env, slug, visibility, created["id"], initial)
    except (ValueError, KeyError, OSError, TypeError, subprocess.TimeoutExpired) as exc:
        raise ValueError(
            f"{state}。{exc}\n{page}\n本地项目已保留在 {target}，首次提交 {initial}"
        ) from exc
    print(f"远端已确认 / Verified: {page} ({visibility}) main {initial}")


def verify_remote(root, env, slug, visibility, repo_id, initial):
    current = repository(root, env, slug, visibility)
    require(current["id"] == repo_id and current["isEmpty"] is False, "远端仓库身份变化或仍为空")
    expected = (f"https://github.com/{slug}.git", f"git@github.com:{slug}.git")
    origin = command(root, env, "git", "remote", "get-url", "--all", "origin")
    require(origin in expected, "回读目标与已建仓库不符")
    ref = command(root, env, "git", "ls-remote", "--exit-code", origin, "refs/heads/main")
    require(ref == f"{initial}\trefs/heads/main", "远端 main 与本地首次提交不一致")


def create(name, visibility, ssh=False, interactive=False):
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
    env = environment()
    remote = choose_remote(ROOT, env, visibility, ssh, interactive) if visibility else None
    if remote:
        print(f"GitHub 预检通过 / Preflight: {remote[0]}/{name} ({visibility}, {remote[1]})")
    with tempfile.TemporaryDirectory(dir=target.parent, prefix=".sge-create-") as temp:
        stage = Path(temp).resolve()
        for n in names:
            (stage / n).parent.mkdir(parents=True, exist_ok=True)
            copy_file(ROOT / n, stage / n)
        verify_source(stage, names)
        print("正在查询七项技能的最新正式版本并检查兼容性…", flush=True)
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
        initial = git(stage, "rev-parse", "HEAD").decode().strip()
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
    if remote:
        print("正在复查身份、创建 GitHub 仓库并核对首次推送…", flush=True)
        publish_project(target, env, remote, visibility, initial)


def main():
    app = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    app.add_argument("name", nargs="?", metavar="NAME")
    group = app.add_mutually_exclusive_group()
    for option, help_text in (("private", "创建并推送私有仓库"), ("public", "创建并推送公开仓库")):
        group.add_argument(
            "--" + option, action="store_const", dest="visibility", const=option, help=help_text
        )
    app.add_argument("--ssh", action="store_true", help="本次推送使用已配置的同账号 SSH")
    args = app.parse_args()
    interactive = args.name is None
    if args.ssh and not args.visibility:
        app.error("--ssh 需配合 --private 或 --public")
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
    create(args.name, args.visibility, args.ssh, interactive)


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
