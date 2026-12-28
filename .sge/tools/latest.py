"""在无 Git 的临时副本中构建创建器或维护者选定的官方技能快照。"""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json
import io
import hashlib
import re
import shutil
import tarfile
import tempfile
from . import knowledge, skills
from .common import encoded, load, require, safe, write


def _api(repo, suffix):
    url = f"https://api.github.com/repos/{repo}/{suffix}"
    return json.loads(skills.public_bytes(url, 2**20), object_pairs_hook=skills._unique)


def _release(pin, requested=None):
    repo = pin["repo"]
    if requested is not None:
        require(re.fullmatch(r"v?[0-9]+[.][0-9]+[.][0-9]+", requested), "invalid release tag")
    latest = _api(repo, "releases/tags/" + requested if requested else "releases/latest")
    require(requested is None or requested == latest["tag_name"], "wrong release tag")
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
    else:
        require(_version(tag) > _version(pin["tag"]), f"{repo}: 拒绝回退或等价标签 {tag}")
    return dict(pin, tag=tag, commit=obj["sha"])


def _version(tag):
    return tuple(map(int, tag.removeprefix("v").split(".")))


def _review_identity(path, tag):
    """预览只读包内声明，不导入候选代码。应用时再经实际审查路由复验。"""
    identity = load(path / "identity.json")
    expected = {
        "name": skills.REVIEW,
        "contract_version": "v1",
        "version": tag.removeprefix("v"),
        "entry": f"{skills.REVIEW}/SKILL.md",
    }
    require(
        isinstance(identity, dict) and all(identity.get(k) == v for k, v in expected.items()),
        "审查启发式的名称、约定、版本或入口不符",
    )
    tree = identity.get("tree_digest")
    require(
        isinstance(tree, dict)
        and tree.get("algorithm") == "sha256-sorted-json-rows-v1"
        and tree.get("root") == f"{skills.REVIEW}/",
        "审查启发式目录摘要约定不符",
    )


def _materialize(name, old, parent, notice, release=None):
    pin = _release(old) if release is None else dict(release)
    require(pin == dict(old, tag=pin["tag"], commit=pin["commit"]), "上游来源发生变化")
    path = parent / name
    path.mkdir()
    raw = skills._download(pin)
    skills._unpack(raw, pin, path)
    prefix = pin["repo"].split("/")[-1] + "-" + pin["commit"]
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as archive:
        entry = archive.getmember(prefix + "/LICENSE")
        require(entry.isreg() and entry.size <= 65536, f"{name}: 非法许可文件")
        license_text = archive.extractfile(entry).read().decode("utf-8").strip()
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
    # 接入工具拒绝执行位，Git 也不会保存空目录。不能悄悄修改上游字节或权限。
    for item in path.rglob("*"):
        require(
            any(item.iterdir()) if item.is_dir() else not item.stat().st_mode & 0o111,
            f"{name}: 不兼容的空目录或执行位 {item.relative_to(path)}",
        )
    if name == "doc-system-kb-builder":
        knowledge._checker(path)
    if name == skills.REVIEW:
        _review_identity(path, pin["tag"])
    pin["tree_sha256"] = skills.tree_hash(path)
    return pin


def refresh(stage: Path, *, releases=None):
    """创建时解析全部正式版。维护时复用本轮查到的具体提交，避免二次查询换版。"""
    stage = stage.resolve(strict=True)
    require(not (stage / ".git").exists(), "必须先建立独立的临时副本")
    names = skills.BUNDLED if releases is None else tuple(releases)
    require(names and set(names) <= set(skills.BUNDLED), "需要指定受管技能")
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
    require(len(parts) == len(blocks) + 1 and blocks.keys() == pins.keys(), "许可声明不完整")
    for name, pin in pins.items():
        link = f"https://github.com/{pin['repo']}/blob/{pin['commit']}/LICENSE"
        require(
            blocks[name].startswith(f"{name} {pin['tag']}\n\n[LICENSE]({link})\n"),
            f"{name}: 许可来源与锁不符",
        )
    with tempfile.TemporaryDirectory(dir=stage.parent) as temp:

        def prepare(name):
            try:
                args = name, pins[name], Path(temp), blocks[name]
                if releases is None:
                    return _materialize(*args)
                return _materialize(*args, release=releases[name])
            except Exception as e:
                raise ValueError(f"{name} 获取或核验最新正式版失败：{e}") from e

        with ThreadPoolExecutor(max_workers=2) as pool:
            updates = dict(zip(names, pool.map(prepare, names)))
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
            blocks[name] = blocks[name].replace(old["tag"], pin["tag"], 1).replace(
                old["commit"], pin["commit"], 1
            )
            pins[name] = pin
    data = dict(version=1, skills=pins)
    if skills._digest(data) != original:
        # The caller resolves official releases using the checked source lock.
        # The next interpreter pins the new lock. CI always executes the trusted base copy.
        tool = safe(stage, ".sge/tools/skills.py")
        code = tool.read_text(encoding="utf-8")
        require(code.count(original) == 1, "missing reviewed source pin")
        write(tool, code.replace(original, skills._digest(data)).encode())
        write(lock, encoded(data))
        write(notice_file, "\n## ".join([parts[0], *blocks.values()]).encode())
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
