"""Resolve official stable releases only while building a new, isolated project."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json
import io
import hashlib
import re
import shutil
import tarfile
import tempfile
from . import skills
from .common import encoded, require, safe, write


def _api(repo, suffix):
    url = f"https://api.github.com/repos/{repo}/{suffix}"
    return json.loads(skills.public_bytes(url, 2**20), object_pairs_hook=skills._unique)


def _release(pin):
    repo = pin["repo"]
    latest = _api(repo, "releases/latest")
    tag = latest["tag_name"]
    require(
        latest["draft"] is False
        and latest["prerelease"] is False
        and re.fullmatch(r"v?[0-9]+\.[0-9]+\.[0-9]+", tag),
        f"{repo}: invalid stable release",
    )
    ref = _api(repo, "git/ref/tags/" + tag)
    require(ref["ref"] == "refs/tags/" + tag, "release ref mismatch")
    obj = ref["object"]
    if obj["type"] == "tag":
        require(re.fullmatch("[0-9a-f]{40}", obj["sha"]), "invalid tag")
        annotated = _api(repo, "git/tags/" + obj["sha"])
        require(annotated["tag"] == tag and annotated["sha"] == obj["sha"], "tag mismatch")
        obj = annotated["object"]
    require(obj["type"] == "commit" and re.fullmatch("[0-9a-f]{40}", obj["sha"]), "invalid commit")
    if tag == pin["tag"]:
        require(obj["sha"] == pin["commit"], f"{repo}: published tag moved")
    return dict(pin, tag=tag, commit=obj["sha"])


def _materialize(name, old, parent, notice):
    pin = _release(old)
    path = parent / name
    path.mkdir()
    raw = skills._download(pin)
    skills._unpack(raw, pin, path)
    prefix = pin["repo"].split("/")[-1] + "-" + pin["commit"]
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as archive:
        license_file = archive.extractfile(prefix + "/LICENSE")
        license_text = license_file.read(65536).decode("utf-8").strip()
    # Do not redistribute an unreviewed license change. Normalize indentation only.
    body = notice.split("[LICENSE]", 1)[1].split("\n", 1)[1]
    require(
        license_text.startswith("MIT License") and license_text.split() == body.split(),
        f"{name}: upstream license changed",
    )
    header = (path / "SKILL.md").read_text(encoding="utf-8").split("---", 2)
    require(
        len(header) == 3
        and not header[0].strip()
        and re.findall(r"^name:[ \t]*(\S+)[ \t]*$", header[1], re.M) == [name],
        f"{name}: wrong skill identity",
    )
    if pin["commit"] == old["commit"]:
        skills._verify(path, old)
    pin["tree_sha256"] = skills.tree_hash(path)
    return pin


def refresh(stage: Path):
    """Only called on the creator's unpublished clean copy. Never update an existing product."""
    stage = stage.resolve(strict=True)
    require(not (stage / ".git").exists(), "create requires an unpublished staging directory")
    manifest = safe(stage, ".sge/template-files.json")
    inventory = set(json.loads(manifest.read_bytes()))
    lock = safe(stage, ".sge/skills.lock.json")
    original = skills._digest(json.loads(lock.read_bytes()))
    pins = skills._read_lock(stage)
    skills.resolve(stage, offline=True)
    notice_file = safe(stage, ".sge/THIRD_PARTY_NOTICES.md")
    text = notice_file.read_text(encoding="utf-8")
    parts = text.split("\n## ")
    blocks = {section.split()[0]: section for section in parts[1:]}
    with tempfile.TemporaryDirectory(dir=stage.parent) as temp:

        def prepare(name):
            try:
                return _materialize(name, pins[name], Path(temp), blocks[name])
            except Exception as e:
                raise ValueError(f"{name} 获取或核验最新正式版失败：{e}") from e

        with ThreadPoolExecutor(max_workers=2) as pool:
            updates = dict(zip(skills.CORE, pool.map(prepare, skills.CORE)))
        for name, pin in updates.items():
            old = pins[name]
            dest = safe(stage, ".sge/skills/" + name)
            shutil.rmtree(dest)
            shutil.move(str(Path(temp) / name), dest)
            prefix = ".sge/skills/" + name + "/"
            inventory = {p for p in inventory if not p.startswith(prefix)}
            inventory.update(
                p.relative_to(stage).as_posix() for p in dest.rglob("*") if p.is_file()
            )
            text = text.replace(
                f"## {name} " + old["tag"] + "\n", f"## {name} " + pin["tag"] + "\n"
            )
            text = text.replace(old["commit"], pin["commit"])
            pins[name] = pin
    data = dict(version=1, skills=pins)
    if skills._digest(data) != original:
        # Derived exclusively from the checked source lock and the four official releases.
        # The next interpreter pins the new lock. CI always executes the trusted base copy.
        tool = safe(stage, ".sge/tools/skills.py")
        code = tool.read_text(encoding="utf-8")
        require(code.count(original) == 1, "missing reviewed source pin")
        write(tool, code.replace(original, skills._digest(data)).encode())
        write(lock, encoded(data))
        write(notice_file, text.encode())
        write(manifest, encoded(sorted(inventory)))
        hashes = ".sge/template-sha256.json"
        if hashes in inventory:
            write(
                safe(stage, hashes),
                encoded(
                    {
                        n: hashlib.sha256(safe(stage, n).read_bytes()).hexdigest()
                        for n in inventory
                        if n != hashes
                    }
                ),
            )
    return {name: pin["tag"] for name, pin in updates.items()}
