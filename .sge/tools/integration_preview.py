"""只读检查显式测试路径与项目配置；绝不执行项目脚本或测试。"""
import json
import fnmatch
from pathlib import Path
import re
from typing import Optional


def _jsonc(raw):
    out, i, quoted, escaped = [], 0, False, False
    while i < len(raw):
        char = raw[i]
        if quoted:
            out.append(char)
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                quoted = False
            i += 1
            continue
        if char == '"':
            quoted = True
            out.append(char)
            i += 1
        elif raw.startswith("//", i):
            end = raw.find("\n", i)
            i = len(raw) if end < 0 else end
        elif raw.startswith("/*", i):
            end = raw.find("*/", i + 2)
            if end < 0:
                raise ValueError("unterminated_jsonc_comment")
            i = end + 2
        elif char == ",":
            look = i + 1
            while look < len(raw) and raw[look].isspace():
                look += 1
            if look < len(raw) and raw[look] in "]}":
                i += 1
            else:
                out.append(char)
                i += 1
        else:
            out.append(char)
            i += 1
    return json.loads("".join(out))


def inspect(root: Path, names: list[str], replay_commands: Optional[list[str]] = None) -> dict:
    checked = []
    findings = []
    for name in names:
        rel = Path(name)
        if rel.is_absolute() or ".." in rel.parts:
            findings.append({"path": name, "status": "blocked", "reason": "path_outside_project"})
            continue
        path = root / rel
        if path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
            findings.append({"path": name, "status": "blocked", "reason": "symlink_or_path_escape"})
            continue
        if not path.is_file():
            findings.append({"path": name, "status": "blocked", "reason": "file_missing"})
            continue
        item = {"path": name, "extension": path.suffix.lower(), "project_config": [],
                "imports": [], "execution": "not_run"}
        if path.suffix.lower() in {".ts", ".tsx", ".mts", ".cts"}:
            configs = [parent / "tsconfig.json" for parent in reversed([path.parent, *path.parent.parents])
                       if parent == root or parent.is_relative_to(root)]
            configs = [config for config in configs if config.is_file()]
            if not configs:
                findings.append({"path": name, "status": "unknown", "reason": "no_tsconfig"})
            for config in configs:
                if config.is_symlink():
                    findings.append({"path": str(config.relative_to(root)), "status": "blocked", "reason": "linked_config"})
                    continue
                if config.is_file():
                    try:
                        raw = config.read_text(encoding="utf-8")
                        data = _jsonc(raw)
                    except (OSError, ValueError, json.JSONDecodeError):
                        item["project_config"].append({"path": str(config.relative_to(root)), "status": "unreadable"})
                        continue
                    options = data.get("compilerOptions", {})
                    included = data.get("include", ["**/*"])
                    rel_to_config = path.relative_to(config.parent).as_posix()
                    included_by = [pattern for pattern in included
                                   if fnmatch.fnmatch(rel_to_config, pattern)
                                   or fnmatch.fnmatch(rel_to_config, pattern.replace("**/", ""))]
                    item["project_config"].append({"path": str(config.relative_to(root)),
                        "include": included, "allowImportingTsExtensions": options.get("allowImportingTsExtensions"),
                        "noEmit": options.get("noEmit"), "moduleResolution": options.get("moduleResolution"),
                        "extends": data.get("extends"), "test_path_in_include": bool(included_by),
                        "matching_include_patterns": included_by})
                    if data.get("extends"):
                        item.setdefault("advisories", []).append("tsconfig extends 尚未展开，继承选项为 unknown")
            text = path.read_text(encoding="utf-8", errors="strict")
            for spec in re.findall(r"(?:from\s*|import\s*)[\"'](\.[^\"']+)[\"']", text):
                target = (path.parent / spec)
                resolved = any(Path(str(target) + suffix).resolve().is_relative_to(root.resolve()) and Path(str(target) + suffix).is_file() for suffix in ("", ".ts", ".tsx", ".js", ".json"))
                item["imports"].append({"specifier": spec, "resolves_locally": resolved})
                if spec.endswith(".ts"):
                    item.setdefault("advisories", []).append("TypeScript 扩展名导入须结合当前编译器版本和项目选项核验")
                if not resolved:
                    item.setdefault("advisories", []).append("存在无法按常见相对扩展名定位的导入")
        elif path.suffix.lower() == ".js" and (root / "package.json").is_file():
            item["project_config"].append({"path": "package.json", "status": "present"})
        checked.append(item)
    package_scripts = []
    manifest = root / "package.json"
    if manifest.is_symlink():
        findings.append({"path": "package.json", "status": "blocked", "reason": "linked_manifest"})
    elif manifest.is_file():
        try:
            package_scripts = [f"npm run {name}" for name in json.loads(manifest.read_text(encoding="utf-8")).get("scripts", {})]
        except (OSError, json.JSONDecodeError, AttributeError):
            findings.append({"path": "package.json", "status": "unknown", "reason": "manifest_unreadable"})
    return {"status": "preview_only", "authority": False, "checked": checked, "findings": findings,
            "replay_commands": list(replay_commands or package_scripts),
            "validation_dimensions": {"test_execution": "not_run", "type_check": "not_run",
                                      "environment": "not_checked"},
            "tests_executed": False,
            "claim_ceiling": "只读列出测试文件、部分项目配置和相对导入；不证明类型检查、运行成功或业务验收。"}
