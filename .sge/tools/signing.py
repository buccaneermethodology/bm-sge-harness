"""只连接宿主为当前角色提供的专用 OpenSSH 代理，不发现私人密钥或执行配置命令。"""

import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

from .common import load, require, review_mode

CONFIG = "SGE_SIGNING_CONFIG"
CONFIG_PATH = os.environ.get(CONFIG)
MODE = "ssh-agent-v1"
ROSTERS = {"builder": "SGE_BUILDERS", "reviewer": "SGE_REVIEWERS"}


def isolate():
    # 宿主只把服务入口交给本进程。Git、技能和其他工具无需知道服务地址。
    if CONFIG_PATH is not None:
        for name in (CONFIG, "SSH_AUTH_SOCK", "SSH_AGENT_PID"):
            os.environ.pop(name, None)


def roster(root, name):
    value = os.environ.get(name, "")
    trusted = Path(value).resolve()
    require(
        value and trusted.is_file() and not trusted.is_relative_to(root),
        f"untrusted_reviewers: set {name} to an owner-managed allowed_signers outside project",
    )
    return trusted


def verify_bytes(root, data, sig, principal, name):
    trusted = roster(root, name)
    require(sig.is_file() and not sig.is_symlink(), f"pending_signature: {sig.stem}")
    res = subprocess.run(
        ["ssh-keygen", "-Y", "verify", "-f", str(trusted), "-I", principal,
         "-n", "bm-sge", "-s", str(sig)],
        input=data, capture_output=True, timeout=15,
    )
    require(res.returncode == 0, "untrusted_review_signature")
    # 姓名可有别名，比较 OpenSSH 验证后的密钥指纹。
    key = re.search(rb"SHA256:[A-Za-z0-9+/=]+", res.stdout + res.stderr)
    require(key, "unknown_signer_identity")
    return key.group()


def verify(root, path, reviewer, role="SGE_REVIEWERS"):
    return verify_bytes(root, path.read_bytes(), path.with_suffix(".json.sig"), reviewer, role)


def _outside(root, value):
    path = Path(value)
    require(path.is_absolute() and path == path.resolve() and not path.is_relative_to(root),
            "service_path_must_be_external")
    return path


def _agent(socket, *args, data=b""):
    # 不继承登录会话的代理、交互提示程序或其他身份。
    env = {"SSH_AUTH_SOCK": str(socket), "SSH_ASKPASS_REQUIRE": "never", "PATH": os.defpath}
    try:
        res = subprocess.run(args, input=data, capture_output=True, timeout=15,
                             cwd=socket.parent, env=env)
    except (OSError, subprocess.TimeoutExpired):
        raise ValueError("signing_service_unavailable") from None
    require(res.returncode == 0, "signing_service_unavailable")
    return res.stdout


def service(root, source, role=None, principal=None):
    require(CONFIG_PATH is not None, "signing_service_required")
    require(not os.getenv("CI") and not os.getenv("GITHUB_ACTIONS"), "ci_signing_forbidden")
    require(os.name == "posix" and sys.flags.isolated
            and not (source.is_relative_to(root) or root.is_relative_to(source)),
            "trusted_external_tool_required")
    config = _outside(root, CONFIG_PATH)
    require(config.is_file() and config.stat().st_nlink == 1
            and config.stat().st_uid == os.getuid() and not config.stat().st_mode & 0o077,
            "private_service_config_required")
    info = load(config)
    require(set(info) == {"role", "principal", "project", "agent_socket"}
            and info["role"] in ROSTERS and re.fullmatch(r"[\w.@+-]+", info["principal"]),
            "invalid_service_config")
    require(info["project"] == str(root), "service_project_mismatch")
    if role:
        require((info["role"], info["principal"]) == (role, principal), "service_role_mismatch")
    socket = _outside(root, info["agent_socket"])
    require(socket.is_socket() and socket.stat().st_uid == os.getuid()
            and socket.parent.stat().st_uid == os.getuid()
            and not socket.parent.stat().st_mode & 0o077, "private_agent_required")
    keys = _agent(socket, "ssh-add", "-L").splitlines()
    require(len(keys) == 1 and keys[0].startswith(b"ssh-ed25519 "), "one_service_key_required")
    kind, key = keys[0].split()[:2]
    for side, name in ROSTERS.items():
        trusted = roster(root, name)
        require(_outside(root, os.environ[name]) == trusted and trusted.stat().st_nlink == 1
                and not trusted.stat().st_mode & 0o022, "unsafe_service_roster")
        lines = [s.split() for s in trusted.read_bytes().splitlines()
                 if s.strip() and not s.lstrip().startswith(b"#")]
        if side == info["role"]:
            who = info["principal"].encode()
            require(any(s[:3] == [who, kind, key]
                        or s[:4] == [who, b'namespaces="bm-sge"', kind, key] for s in lines),
                    "untrusted_service_identity")
        else:
            require(not any(key in s for s in lines), "self_review_key_alias")
    return info, socket, kind + b" " + key + b"\n"


def status(root, source, config):
    mode = review_mode(config)
    if CONFIG_PATH is None:
        return {"mode": mode, "identity_loaded": False}
    require(mode == "service", "service_mode_not_selected")
    require((source / ".sge/project.json").read_bytes() == (root / ".sge/project.json").read_bytes(),
            "trusted_config_mismatch")
    info, _, _ = service(root, source)
    return {"mode": mode, "role": info["role"], "identity_loaded": True}


def sign(root, source, role, principal, data, builder=None):
    _, socket, public = service(root, source, role, principal)
    with tempfile.TemporaryDirectory(dir=socket.parent) as folder:
        pub = Path(folder) / "signer.pub"
        pub.write_bytes(public)
        signature = _agent(socket, "ssh-keygen", "-Y", "sign", "-f", str(pub),
                           "-n", "bm-sge", data=data)
        sig = Path(folder) / "record.sig"
        sig.write_bytes(signature)
        key = verify_bytes(root, data, sig, principal, ROSTERS[role])
        require(key != builder, "self_review_key_alias")
        return signature


def publish(path, data):
    """在同一目录内完整写入后独占发布，绝不覆盖已有意见或签名。"""
    with tempfile.NamedTemporaryFile(dir=path.parent) as temp:
        temp.write(data)
        temp.flush()
        os.link(temp.name, path)
