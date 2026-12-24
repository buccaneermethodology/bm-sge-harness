"""旧版手工与服务签名的只读验证。不加载密钥，不接入签署代理。"""
import os
from pathlib import Path
import re
import subprocess

from .common import require

MODE = "ssh-agent-v1"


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
