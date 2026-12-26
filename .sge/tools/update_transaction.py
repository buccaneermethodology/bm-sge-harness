"""用两份已核验的官方包界定 APP 更新范围，复用接入历史、备份和回滚。"""

from copy import deepcopy
import json
from pathlib import Path

from . import adoption as ad, skills, customization
from .common import require, review_mode, unique


CONFIG = ".sge/project.json"


def _file(root, name):
    item = ad._read(root, name)
    if item:
        require((root / name).stat().st_nlink == 1, f"文件有多个硬链接 {name}")
        require(not item.mode & 0o7000, f"文件有特殊权限 {name}")
    return item


def _inventory(root):
    """只按官方包列举文件。不能用本机技能解析器校验其他版本，也不信目标的模板清单。"""
    files = {}
    names = set(ad.DOCS) | {ad.LAUNCHER}
    for path in (root / ".sge").rglob("*"):
        name = path.relative_to(root).as_posix()
        require(not path.is_symlink(), f"官方包含链接 {name}")
        if not path.is_dir() and ad._allowed(name):
            names.add(name)
    for name in sorted(names):
        item = _file(root, name)
        if item:
            files[name] = item
    require({CONFIG, ad.LOCK, ".sge/sge.py", *ad.DOCS} <= files.keys(), "官方包缺少必要文件")
    return files


def _tree(root, prefix):
    path = ad._path(root, prefix)
    if not path.exists():
        return {}
    require(path.is_dir(), f"技能目录被占用 {prefix}")
    result = {}
    for p in path.rglob("*"):
        name = p.relative_to(root).as_posix()
        require(not p.is_symlink(), f"技能含链接 {name}")
        if p.is_dir():
            require(any(p.iterdir()), f"技能含额外空目录 {name}")
        else:
            result[name] = _file(root, name)
    require(result, f"技能目录为空 {prefix}")
    return result


def _prior_skills(target, prior, incoming, reasons):
    """旧版未随包分发的技能，只有原锁的完整摘要可证明其归属。"""
    pins = json.loads(prior[ad.LOCK].data, object_pairs_hook=unique)["skills"]
    roots = {
        "/".join(name.split("/")[:3]) for name in prior.keys() | incoming.keys()
        if name.startswith(ad.SKILLS + "/")
    }
    for folder in sorted(roots):
        try:
            installed = _tree(target, folder)
            expected = {n for n in prior if n.startswith(folder + "/")}
            if not expected and installed:
                name = folder.split("/")[-1]
                require(name in pins, "新技能目录已被占用，无法确认归属")
                skills._verify(target / folder, pins[name])
                prior.update(installed)
            else:
                delta = installed.keys() ^ expected
                require(not delta, "技能目录有缺失或多余文件 " + ", ".join(sorted(delta)))
        except (ValueError, OSError) as exc:
            reasons[folder] = str(exc)
    return roots


def _config(old, current, new):
    def parse(file):
        data = json.loads(file.data, object_pairs_hook=unique)
        require(isinstance(data, dict) and data.get("protocol") == "proportional",
                "治理协议不兼容，请人工核对")
        review_mode(data)
        return data

    before, local, after = map(parse, (old, current, new))
    require(local.get("version") == before["version"], "本地版本与核验过的旧包不符")
    for key in ("product_paths", "knowledge_required_paths", "high_risk_paths", "optional_skills"):
        values = local.get(key, [])
        require(isinstance(values, list) and all(isinstance(v, str) and v.strip() for v in values),
                f"本地配置 {key} 应为字符串列表")
    require(set(local.get("optional_skills", [])) <= set(skills.EXTRAS), "存在不兼容的旧版选装配置")
    merged = after.copy()
    for key in local.keys() | before.keys():
        require(key in local, f"本地缺少配置 {key}")
        if key in before:
            require(type(local[key]) is type(before[key]), f"本地配置类型改变 {key}")
            if local[key] == before[key]:
                continue
        if key in customization.PATHS and key in after and before.get(key) != after[key]:
            require(set(before.get(key, [])) <= set(local[key]),
                    f"本地删除了原有约束 {key}，请保留官方要求并仅追加路径")
            extra = [v for v in local[key] if v not in before.get(key, [])]
            merged[key] = list(dict.fromkeys(after[key] + extra))
            continue
        unchanged = before.get(key) == after.get(key) and (key in before) == (key in after)
        converged = key in after and local[key] == after[key] and type(local[key]) is type(after[key])
        require(unchanged or converged, f"本地和新版同时改动配置 {key}，自动覆盖可能改变检查范围。"
                + (f"旧版 {before.get(key)}，项目 {local[key]}，新版 {after.get(key)}。"
                   if key == "product_paths" else "")
                + "请保留当前版本，或经用户决定后备份并将该项对齐旧版或新版，记录理由后重试")
        merged[key] = local[key]
    if merged == after and local == before:
        return new.data
    return (json.dumps(merged, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode()


def _baseline(name, file):
    if name in ad.DOCS:
        block = ad._split(file.data)[1]
        require(block, "官方包缺少受管段")
        return ad._hash(block)
    return ad._hash(file.data)


def _plan(target, prior, incoming, history, reasons):
    # 保留既有接入记录中其他范围的摘要，但它们绝不能提供本次写权限。
    base = history["base"].copy()
    for name, digest in history["base"].items():
        if name in ad.FIXED - ad.DOCS:
            continue
        if name not in prior or digest != _baseline(name, prior[name]):
            reasons[name] = "接入基线与核验过的官方旧版不符，请核对原接入记录"
    changes, kept, snapshot = {}, [], {}
    for name in sorted(prior.keys() | incoming.keys()):
        old, new = prior.get(name), incoming.get(name)
        try:
            current = snapshot[name] = _file(target, name)
            if old is None:
                require(not current or (name == ad.LAUNCHER and current == new),
                        "新增路径已被占用，无法确认归属")
                desired = new
            else:
                require(current, "旧版受管文件缺失，请先核对或恢复")
                require(bool(current.mode & 0o111) == bool(old.mode & 0o111),
                        "本地文件执行权限与原版不符")
                data = new.data if new else None
                if name in ad.DOCS:
                    left, block, right = ad._split(current.data)
                    require(block and block == ad._split(old.data)[1], "本地受管段与原版不同")
                    require(not ad.FULL.search((left + b"\n" + right).decode()),
                            "受管段外可能已有更严格的治理要求")
                    data = left + ad._split(new.data)[1] + right
                    if left or right.strip():
                        kept.append(name)
                elif name == CONFIG:
                    data = _config(old, current, new)
                    if current.data != old.data:
                        kept.append(name)
                else:
                    require(current.data == old.data, "本地内容与官方旧版不同，请保留并核对定制")
                desired = ad.File(data, current.mode) if new else None
            if new:
                base[name] = _baseline(name, new)
            else:
                base.pop(name, None)
            if current != desired:
                changes[name] = (current, desired)
        except (ValueError, OSError) as exc:
            reasons[name] = str(exc)
    return changes, kept, snapshot, base


def upgrade(old: Path, new: Path, target: Path, *, apply, preview, check, with_strategies=False,
            doc_limit=ad.ownership.LIMIT):
    old, new, target = map(ad._root, (old, new, target))
    require(type(apply) is bool, "apply 必须为布尔值")
    for a, b in ((old, new), (old, target), (new, target)):
        require(not (a.is_relative_to(b) or b.is_relative_to(a)), "新旧包与 APP 须分别存放")
    ad._check_store(target)
    store = ad._path(target, ad.STORE)
    require(not ad._path(store, "lock").exists(), "接入目录已锁定，请核对其他写入或中断记录")
    head = _file(target, ad.STORE + "/HEAD")
    require(head or not store.exists(), "缺少接入历史指针，请保留备份并核对")
    previous = ad._history(target, head.data.decode("ascii") if head else "")
    prior, incoming = _inventory(old), _inventory(new)
    if with_strategies:
        # 仅在显式选择时，将两份策略和对应阅读页作为一个整体纳入三方比对与回滚。
        for name in ad.FIXED:
            if name.startswith("kb/"):
                before, after = _file(old, name), _file(new, name)
                require(before and after, "缺少原版或新版策略 " + name)
                prior[name], incoming[name] = before, after
    require(ad.LAUNCHER in incoming and incoming[ad.LAUNCHER].mode & 0o100,
            "新版升级入口缺失或不可执行")
    reasons = {}
    roots = _prior_skills(target, prior, incoming, reasons)
    changes, kept, before, base = _plan(target, prior, incoming, previous, reasons)
    warnings, verify_rules, view = customization.preflight(target, changes, reasons, old)
    if view:
        kept.append(customization.FILE)
    verify_owner = ad.boundary(target, before, changes, reasons, warnings, doc_limit)
    report = dict(warnings=warnings, effective_rules=view, changes=sorted(changes), preserved=kept, conflicts=sorted(reasons),
                  reasons=reasons, applied=False, backup=None)
    preview(deepcopy(report))
    if not apply or reasons or not changes:
        return report

    from . import portability, integrity
    entries = {f"{ad.SKILLS}/{name}/SKILL.md" for name in skills.BUNDLED}
    full = entries <= incoming.keys()
    package = {integrity.PORT, ".sge/tools/integrity.py", ".sge/tools/adoption.py"}
    source_id = integrity.template(new) if (full or package.intersection(incoming)
                                           or (new/integrity.HASH).exists()) else None
    require(full or ".sge/tools/portability.py" not in incoming, "升级包缺少必需能力")
    source_pins = portability.pins(prior[ad.LOCK].data) if entries <= prior.keys() else None
    destination_pins = portability.pins(incoming[ad.LOCK].data) if full else None

    def validate(expected):
        verify_rules(False)
        for name, item in expected.items():
            require(_file(target, name) == item, f"更新期间文件变化 {name}")
        for folder in roots:
            names = {n for n, item in expected.items() if item and n.startswith(folder + "/")}
            require(_tree(target, folder).keys() == names, f"更新期间技能目录变化 {folder}")

    def verify(installed):
        verify_owner(installed)
        if source_id:
            require(integrity.template(new) == source_id, "升级来源已变")
        if previous["id"]:
            ad._history(target, previous["id"])
        if not installed:
            validate(before)
            return
        after = before | {n: item for n, (_, item) in changes.items()}
        validate(after)
        if destination_pins:
            report["portability"] = portability.verify(
                target,"upgrade" if source_pins else "install",source_pins,destination_pins)
            report["portability"]["tool_changed"] = integrity.tools(before) != integrity.tools(after)
            report["portability"]["changed"] |= report["portability"]["tool_changed"]
            report["template_sha256"] = source_id
        else:
            report["portability"] = dict(status="legacy",complete=False,may_publish=False)
        require(check() is not False, "离线自检失败")
        validate(after)
        verify_rules(True)
        verify_owner(True)

    # 直接解压没有历史时也必须以原包为准，才能清理旧版退役技能的空目录。
    verify_owner(False)
    validate(before)
    previous["base"] = {n: _baseline(n, f) for n, f in prior.items()}
    revision = ad._commit(target, head, previous, base, changes, False, verify=verify)
    report.update(applied=True, backup=f"{ad.STORE}/{revision}")
    return report
