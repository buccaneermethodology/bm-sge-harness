"""从策略 JSON 重建阅读页，或调用外部受信的知识增量检查器。"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile


# 只管理这两个固定身份。源文件不能指定任意写入位置。
DOCS = {
    "human_ai_development": "Strategy_Human_AI_Development.md",
    "capability_delivery": "Strategy_Capability_Delivery.md",
}


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _object(pairs):
    result = {}
    for name, value in pairs:
        _require(name not in result, f"JSON 字段重复：{name}")
        result[name] = value
    return result


def _json(raw):
    value = json.loads(raw.decode("utf-8"), object_pairs_hook=_object)
    _require(isinstance(value, dict), "需要 JSON 对象")
    return value


def _fields(obj, names, label):
    _require(
        isinstance(obj, dict) and set(obj) == set(names.split()), f"{label} 字段不符，应为 {names}"
    )


def _line(value):
    return isinstance(value, str) and bool(value.strip()) and value.splitlines() == [value]


def _lines(items):
    return isinstance(items, list) and bool(items) and all(_line(v) for v in items)


def _local(root, path):
    path = root / path
    _require(
        path.is_relative_to(root)
        and not {"..", ".git"}.intersection(path.relative_to(root).parts)
        and path.resolve() == path,
        "路径超出指定目录或经过链接、上级目录、Git 元数据目录",
    )
    return path


def _page(key, data):
    _fields(data, "doc_id doc_type title version status output_path metadata sections", key)
    _require(
        data["doc_id"] == key
        and data["doc_type"] == "strategy"
        and data["output_path"] == "docs/strategy/" + DOCS[key],
        f"{key} 文档身份或输出位置错误",
    )
    meta = data["metadata"]
    _fields(meta, "owner updated_at source_scope depends_on_docs", key)
    deps = meta["depends_on_docs"]
    _require(
        deps == ([] if key == "human_ai_development" else ["human_ai_development"]),
        f"{key} 依赖不符",
    )
    _require(
        all(
            _line(v)
            for v in (
                data["title"],
                data["version"],
                data["status"],
                meta["owner"],
                meta["updated_at"],
            )
        )
        and _lines(meta["source_scope"]),
        f"{key} 需注明标题、版本、状态、责任人、修订标记与来源",
    )
    source = f"../../data/strategy/strategy_{key}.json"
    lines = [
        "# " + data["title"],
        "",
        f"> 由 [JSON 源文件]({source}) 生成，请在源文件中修改。返回[策略目录](../../../.sge/KNOWLEDGE.md)。",
        "",
        f"- 版本 {data['version']} · {meta['updated_at']} · 状态 `{data['status']}`",
        f"- 责任人为{meta['owner']}",
        *["- " + scope for scope in meta["source_scope"]],
        *[f"- 依赖[协作约定]({DOCS[name]})" for name in deps],
    ]
    sections = data["sections"]
    _require(isinstance(sections, list) and sections, f"{key} 缺少正文")
    seen = set()
    for section in sections:
        _require(isinstance(section, dict) and _line(section.get("id")), f"{key} 缺少章节标识")
        sid = section["id"]
        diagram = key == "human_ai_development" and sid == "roles"
        _fields(section, "id heading body" + (" mermaid" if diagram else ""), sid)
        _require(
            re.fullmatch("[a-z][a-z0-9_-]*", sid)
            and sid not in seen
            and _line(section["heading"])
            and _lines(section["body"]),
            f"{key} 章节重复或内容无效：{sid}",
        )
        seen.add(sid)
        lines.extend(["", f"## {section['heading']}"])
        for paragraph in section["body"]:
            lines.extend(["", paragraph])
        if diagram:
            graph = section["mermaid"]
            _require(
                _lines(graph)
                and graph[0].startswith("flowchart ")
                and any("-->" in line for line in graph)
                and all("```" not in line for line in graph),
                "需要可编辑的 Mermaid 组织图",
            )
            lines.extend(["", "```mermaid", *graph, "```"])
    if key == "human_ai_development":
        _require("roles" in seen, "缺少协作组织图")
    return "\n".join(lines) + "\n"



REQUIRED = {
    "human_ai_development": {"roles", "selection", "sources", "scope", "change", "risk",
                             "execution", "review", "closeout", "knowledge", "adoption", "dashboard"},
    "capability_delivery": {"agreement", "risk", "work_routes", "verification", "knowledge",
                            "decision", "skill_sources", "continuation", "stage_evidence"},
}
PROJECT_FIELDS = ("source_repository", "validation_command", "review_process", "owner",
                  "exceptions", "decision_source")


def work_routes(policy):
    rows = ["同一份[任务规则](../../../.sge/routing.json)用于命令分类和下列清单。"]
    for key, row in policy["work"].items():
        skill = "，另用 `" + row["skill"] + "`" if "skill" in row else ""
        rows.append(f"- `{key}`（{row['risk']}）{row['action']}{skill}。")
    for key, row in policy["triggers"].items():
        rows.append("- " + row["when"] + "，传入 `--" + key.replace("_", "-") +
                    "` 自动追加 `" + row["work"] + "`。")
    return rows


def adoption_status(root):
    """报告项目声明的缺口。渲染、项目采纳、授权与业务验收分别表达。"""
    gaps = []
    for key, required in REQUIRED.items():
        data = _json(_local(root, f"kb/data/strategy/strategy_{key}.json").read_bytes())
        missing = required - {s["id"] for s in data["sections"]}
        gaps.extend(key + "." + k for k in sorted(missing))
    path = _local(root, "kb/data/project_adoption.json")
    local = _json(path.read_bytes()) if path.is_file() else {}
    missing = [k for k in PROJECT_FIELDS if not _line(local.get(k))
               or local[k].strip().casefold() in {"待确认", "未知", "tbd", "todo", "-", "..."}]
    return dict(rendered=True, missing_sections=gaps, missing_project_fields=missing,
                status="incomplete" if gaps or missing else "declared",
                approved=False, note="请核对项目声明的来源，工具不执行声明中的命令或授予权限。")


def render(root: Path, *, check=False) -> dict:
    """只读检查逐字节比较全部阅读页。普通模式仅替换发生变化的页。"""
    root = Path(root).resolve()
    pages = {}
    for key, name in DOCS.items():
        source = _local(root, f"kb/data/strategy/strategy_{key}.json")
        _require(source.is_file(), f"缺少策略源文件：{source.relative_to(root)}")
        data = _json(source.read_bytes())
        if key == "capability_delivery" and (root / ".sge").is_dir():
            policy = _json(_local(root, ".sge/routing.json").read_bytes())
            for section in data["sections"]:
                if section["id"] != "work_routes":
                    continue
                expected = work_routes(policy)
                if section["body"] != expected:
                    if check:
                        raise ValueError("KB-ROUTE-DRIFT 任务表与项目规则不一致")
                    section["body"] = expected
                    pages[str(source.relative_to(root))] = (json.dumps(
                        data, ensure_ascii=False, indent=2) + "\n").encode()
        pages[f"kb/docs/strategy/{name}"] = _page(key, data).encode("utf-8")
    changed = []
    for rel, content in pages.items():
        path = _local(root, rel)
        _require(not path.exists() or path.is_file(), f"阅读页路径异常：{rel}")
        if not path.exists() or path.read_bytes() != content:
            changed.append(rel)
    if check and changed:
        raise ValueError("KB-RENDER-DRIFT 阅读页缺失或与源文件不一致：" + ", ".join(changed))
    for rel in changed:
        dest = root / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=dest.parent) as folder:
            temp = Path(folder) / dest.name
            temp.write_bytes(pages[rel])
            temp.replace(dest)
    return {"status": "ok", "check": check, "files": list(pages), "changed": changed}


# 独立入口也只运行审核过的检查器与四份合同。升级时与技能锁一起复核。
_CHECKER_SHA = "a050090cfb37dc3cbfcabe0793402983c331a739210b5299614bc2700d3f4b14"
_ROLES = ("intake", "record", "review")
_SHA = r"[0-9a-f]{64}"
_COMMIT = r"(?:[0-9a-f]{40}|[0-9a-f]{64})"


def _digest(raw):
    return hashlib.sha256(raw).hexdigest()


def _checker(skill):
    contracts = skill / "references/contracts"
    files = [skill / "scripts/check_kb_delta.py"]
    files.extend(
        contracts / f"kb-delta-{role}-v1.schema.json" for role in sorted((*_ROLES, "result"))
    )
    _require(all(p.is_file() and p.resolve() == p for p in files), "缺少受信检查器或合同文件")
    digest = _digest(b"".join(hashlib.sha256(p.read_bytes()).digest() for p in files))
    _require(digest == _CHECKER_SHA, "知识增量检查器或合同与已审核版本不符")
    return files[0]


def _request(root, request):
    path = _local(root, request)
    _require(path.is_file(), "需要项目内的增量请求文件")
    raw = path.read_bytes()
    data = _json(raw)
    baseline = data.get("baseline")
    _require(
        _line(baseline) and re.fullmatch(_COMMIT, baseline),
        "需要真实 Git 基线的完整提交编号，新仓未建立基线时不能核验增量",
    )
    _fields(
        data,
        "task_key baseline candidate intake record review intake_sha256 review_sha256",
        "增量请求",
    )
    _require(all(_line(v) for v in data.values()), "增量请求字段必须为非空字符串")
    _require(re.fullmatch(f"{_COMMIT}|worktree:{_SHA}", data["candidate"]), "候选身份无效")
    _require(
        all(re.fullmatch(_SHA, data[k]) for k in ("intake_sha256", "review_sha256")),
        "需要任务范围和独立复核的 SHA-256",
    )
    # 项目不能选择信任根，外部目录只存放任务负责人提供的受信原件。
    base = Path(os.environ.get("SGE_KB_EVIDENCE", ""))
    _require(
        base.is_absolute() and base.is_dir() and not base.resolve().is_relative_to(root),
        "请将 SGE_KB_EVIDENCE 设为项目外的受信证据目录",
    )
    base = base.resolve()
    paths = {}
    for role in _ROLES:
        name = Path(data[role])
        _require(not name.is_absolute(), f"{role} 应相对于受信证据目录")
        source = _local(base, name)
        _require(source.is_file() and not source.is_relative_to(root), f"{role} 必须为外部普通文件")
        paths[role] = source
    _require(len(set(paths.values())) == 3, "三份原件不可共用同一路径")
    return path, raw, data, paths


def verify_delta(root: Path, skill: Path, request: Path) -> dict:
    """对接 KB Builder v1。仅返回核验通过的结果，核验受阻时抛出 ValueError。"""
    root, skill = Path(root).resolve(), Path(skill).resolve()
    if skill.is_relative_to(root):
        _require(skill == root / ".sge/skills/doc-system-kb-builder", "项目内知识技能路径无效")
        # _checker below independently pins the checker and all four contract files.
    path, raw, data, paths = _request(root, request)
    checker = _checker(skill)
    hashes = {role: _digest(p.read_bytes()) for role, p in paths.items()}
    identity = {k: data[k] for k in ("task_key", "baseline", "candidate")}
    # 不接受请求中的命令、脚本、仓库或任意附加参数。
    python = [sys.executable, "-I", "-B"]
    renderer = [*python, str(Path(__file__).resolve()), "render", "--check"]
    args = [*python, str(checker), "--repo", str(root)]
    for role, source in paths.items():
        args.extend(["--" + role, str(source)])
    for key in (*identity, "intake_sha256", "review_sha256"):
        args.append("--" + key.replace("_", "-") + "=" + data[key])
    try:
        result = subprocess.run(
            [*args, "--render-check", *renderer],
            cwd=root,
            capture_output=True,
            stdin=subprocess.DEVNULL,
            timeout=300,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError(f"无法完成知识增量检查：{exc}") from exc
    _checker(skill)
    _require(
        _request(root, request) == (path, raw, data, paths)
        and all(_digest(p.read_bytes()) == hashes[r] for r, p in paths.items()),
        "核验期间请求或原件发生变化",
    )
    _require(
        result.returncode in (0, 1), "知识增量检查调用失败：" + result.stderr.decode("utf-8")[:600]
    )
    proof = _json(result.stdout)
    _require(
        proof.get("schema_version") == "1.0"
        and all(proof.get(k) == v for k, v in identity.items()),
        "知识增量结果的任务或快照不匹配",
    )
    if result.returncode or proof.get("status") not in ("complete", "no_update"):
        raise ValueError(
            "知识增量核验受阻 blocked：" + json.dumps(proof.get("findings"), ensure_ascii=False)
        )
    _require(
        proof.get("findings") == []
        and all(proof.get(k + "_sha256") == v for k, v in hashes.items())
        and all(data[k + "_sha256"] == hashes[k] for k in ("intake", "review")),
        "核验结果未绑定受信原件",
    )
    check = proof.get("render_check")
    argv_hash = _digest(json.dumps(renderer, separators=(",", ":")).encode())
    _require(
        isinstance(check, dict)
        and check.get("status") == "pass"
        and check.get("exit_code") == 0
        and check.get("argv_sha256") == argv_hash,
        "缺少本项目只读渲染检查的通过证据",
    )
    intake = _json(paths["intake"].read_bytes())
    _require(
        isinstance(intake.get("kb_roots"), list) and "kb" in intake["kb_roots"],
        "受信范围未覆盖模板知识库 kb",
    )
    return proof


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="operation", required=True)
    build = sub.add_parser("render", help="按策略源文件生成或检查阅读页")
    build.add_argument("--check", action="store_true")
    delta = sub.add_parser("verify-delta", help="用受信的知识库技能检查增量")
    delta.add_argument("--skill", required=True, type=Path)
    delta.add_argument("--request", required=True, type=Path)
    args = parser.parse_args()
    try:
        root = Path.cwd()
        if args.operation == "render":
            result = render(root, check=args.check)
        else:
            result = verify_delta(root, args.skill, args.request)
    except (ValueError, OSError, RuntimeError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
