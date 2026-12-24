"""Small I/O primitives. Paths stored in records are always project relative."""

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def require(condition, message):
    if not condition:
        raise ValueError(message)


def review_mode(config):
    # 旧配置可以原样保留，不再选择签署逻辑。
    require(config.get("review_mode", "evidence") in ("manual", "service", "evidence"),
            "invalid_review_mode: use evidence or omit review_mode")
    return "evidence"


def encoded(value):
    return (json.dumps(value, sort_keys=True, ensure_ascii=False, indent=2) + "\n").encode()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def unique(items):
    data = {}
    for name, val in items:
        require(name not in data, "duplicate_json_key")
        data[name] = val
    return data


def load(path):
    require(path.is_file() and not path.is_symlink(), f"missing_or_link: {path.name}")
    return json.loads(path.read_bytes(), object_pairs_hook=unique)


def write(path, data):
    require(not path.is_symlink(), "unsafe_output")
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        f.write(data)
    os.replace(f.name, path)


def safe(base, name):
    rel = Path(name)
    require(rel.parts and not rel.is_absolute() and ".." not in rel.parts, "unsafe_path")
    p = base / rel
    require(p.resolve() == p, f"unsafe_link: {name}")
    return p


def call(args, root, data=b""):
    res = subprocess.run(args, cwd=root, input=data, capture_output=True, timeout=120)
    require(
        not res.returncode, f"{Path(args[0]).name}: " + (res.stderr + res.stdout).decode()[:1400]
    )
    return res.stdout


def script(root, path, *args, data=b""):
    return call([sys.executable, "-I", "-B", str(path), *args], root, data)
