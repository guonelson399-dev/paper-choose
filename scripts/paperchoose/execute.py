"""Preview an exact choice, audit the actual bytes, and separate selection from clearance."""

from __future__ import annotations

from pathlib import Path

from . import checks, patches
from .core import (
    canonical,
    check_key,
    digest,
    encode,
    read_json,
    require,
    schema,
    seal,
    serial,
    text_from,
    write_files,
)
from .review import check_sheet, load_plan, units, worksheet


def choose(plan, tokens=None, lock=None, selection=None):
    if selection is not None:
        require(tokens is None and lock is None, "不要混合网页选择和命令行选择")
        schema(selection, ["plan", "selected"], name="选择记录")
        tokens = selection["selected"]
        lock = selection["plan"]
        allowed = {r["id"] for r in plan["rows"] if r["kind"] != "Q"}
        require(
            tokens == ["none"]
            or (
                isinstance(tokens, list)
                and bool(tokens)
                and all(isinstance(t, str) and t in allowed for t in tokens)
            ),
            "网页选择应只含实际选中的编号或 none",
        )
    require(lock == plan["key"], "选择来自不同清单或缺少完整清单编号，请确认实际展示的版本")
    ids = patches.expand(plan["rows"], tokens)
    return dict(plan=lock, requested=tokens, ids=ids)


def make_proof(case, source, draft, plan, selection):
    expect = choose(plan, selection["requested"], selection["plan"])
    require(expect == selection, "选择记录被改变")
    ids = expect["ids"]
    ops = patches.flatten(plan["rows"], ids)
    candidate, audit = patches.render(draft, ops)
    problems = patches.breaks(draft, candidate, audit)
    require(not problems, f"组合产生新问题 {problems[:3]}，先提供补充清单")
    body = encode(candidate, case["draft_bom"])
    index = {r["id"]: r for r in plan["rows"]}
    remain = {
        kind: [uid for uid, r in index.items() if r["kind"] == kind and uid not in ids]
        for kind in ("P1", "P2", "Q")
    }
    audit.update(
        selection=selection,
        remaining=remain,
        hashes=case["hashes"],
        paper=case["paper"],
        source_key=case["key"],
        output_sha256=digest(body),
        selected_count=len(ids),
        selected_grammar=[uid for uid in ids if index[uid]["category"] == "grammar"],
        basis="717",
        compared_bytes=len(body),
        draft_bom=case["draft_bom"],
    )
    return candidate, body, audit


def prepare(case_dir, plan_dir, folder, tokens=None, lock=None, selection=None):
    from .display import audit_md

    case, source, draft, plan = load_plan(case_dir, plan_dir)
    chosen = choose(plan, tokens, lock, selection)
    text, body, audit = make_proof(case, source, draft, plan, chosen)
    # Custom locks may have moved. Translate their endpoints by the actual selected edits.
    manual = []
    for entry in case["manual"]:
        p = entry.get("start", draft.find(entry["text"]))
        shift = sum(
            len(x["after"]) - len(x["before"]) for x in audit["records"] if x["original"][1] <= p
        )
        manual.append({"start": p + shift, "text": entry["text"]})
    meta, flags = checks.grammar(
        text, source, case["engine"]["dialect"], case["engine"]["engine"], manual
    )
    require(
        meta.get("checker") == case["engine"].get("checker")
        and meta.get("build") == case["engine"].get("build"),
        "语法引擎版本变化，请重新核对",
    )
    checks.identify(flags, text, "R")
    blocks = units(text, "revised")
    # Every block, not just the changed words, must be reviewed in the exact selected combination.
    stage = seal(
        dict(
            type="stage",
            audit=audit,
            engine=meta,
            contrast=checks.contrast(source, text),
            units=blocks,
            issues=flags,
        )
    )
    files = {
        "stage.json": serial(stage),
        "preview.txt": body,
        "evidence.md": audit_md(case, plan, stage, "预览，尚未作最终复核").encode(),
        "check.template.json": serial(worksheet(stage["key"], blocks, flags, True)),
    }
    write_files(folder, files)
    return stage


def inspect_bytes(case, source, draft, plan, stage, body):
    check_key(stage, "预览")
    require(stage["type"] == "stage", "预览类型错误")
    audit = stage["audit"]
    tx, expected, proof = make_proof(case, source, draft, plan, audit["selection"])
    require(canonical(audit) == canonical(proof), "执行记录与清单不符")
    actual, bom = text_from(body)
    require(bom == case["draft_bom"], "文件开头的 BOM 已改变")
    ops = patches.flatten(plan["rows"], audit["selection"]["ids"])
    patches.verify_spans(draft, actual, ops)
    require(body == expected and actual == tx, "输出文件与选中修改不一致")
    require(stage["units"] == units(tx, "revised"), "复核范围不完整")
    for field in ("engine", "dialect", "local_grammar", "checker", "build"):
        require(stage["engine"].get(field) == case["engine"].get(field), "复核引擎与清单不一致")
    require(stage["contrast"] == checks.contrast(source, tx), "对照结果与选中正文不符")
    for i, f in enumerate(stage["issues"], 1):
        a, b = f["start"], f["end"]
        require(
            f["id"] == f"R{i:04}"
            and type(a) is int
            and type(b) is int
            and 0 <= a <= b <= len(tx)
            and tx[a:b] == f["text"],
            "复核提示与选中正文不一致",
        )
    if stage["engine"]["local_grammar"]:
        require(stage["engine"]["checked"] == digest(tx), "语法复核的文件版本不符")
    return True


def post_review(stage, sheet):
    require(
        not stage["audit"]["remaining"]["P1"],
        "还有未选的 P1。可导出精确选择稿，但不能标作已全部纠错",
    )
    require(not stage["audit"]["remaining"]["Q"], "尚有待确认的 Q。先澄清或导出精确选择稿")
    check_sheet(sheet, stage["key"], stage["units"], stage["issues"], [], True)


def _deliverables(case, plan, stage, sheet):
    from .display import audit_md

    if sheet is not None:
        post_review(stage, sheet)
    label = "已复核" if sheet is not None else "精确选择稿，未作全文定稿确认"
    filename = (
        case["paper"] + ("_reviewed" if sheet is not None else "_selected") + case["extension"]
    )
    rec = seal(
        dict(
            type="delivery",
            stage=stage,
            signoff=sheet,
            filename=filename,
            label=label,
            plan=plan["key"],
        )
    )
    return filename, {
        "receipt.json": serial(rec),
        "evidence.md": audit_md(case, plan, stage, label).encode(),
    }


def finish(case_dir, plan_dir, staged, folder, *, check=None, exact=False):
    require((check is not None) != bool(exact), "请在完整复核与精确选择稿之间选择一种")
    case, source, draft, plan = load_plan(case_dir, plan_dir)
    staged = Path(staged)
    stage = read_json(staged / "stage.json")
    body = (staged / "preview.txt").read_bytes()
    inspect_bytes(case, source, draft, plan, stage, body)
    sheet = None
    if not exact:
        sheet = read_json(check)
        require(isinstance(sheet, dict), "缺少复核记录")
    name, reports = _deliverables(case, plan, stage, sheet)
    write_files(folder, {**reports, name: body})
    return verify(case_dir, plan_dir, folder)


def verify(case_dir, plan_dir, folder):
    case, source, draft, plan = load_plan(case_dir, plan_dir)
    folder = Path(folder)
    record = check_key(read_json(folder / "receipt.json"), "执行证据")
    stage = record["stage"]
    name, reports = _deliverables(case, plan, stage, record["signoff"])
    for f, data in reports.items():
        require((folder / f).read_bytes() == data, "交付记录与原始清单不匹配 " + f)
    inspect_bytes(case, source, draft, plan, stage, (folder / name).read_bytes())
    return record
