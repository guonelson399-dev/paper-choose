"""Local review, exact selection, and verification for Paper Choose."""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

from paperchoose import VERSION, execute, language, review
from paperchoose.core import read_json, require


def parser():
    app = argparse.ArgumentParser(
        description="Paper Choose · 717 原稿对照与清单执行", allow_abbrev=False
    )
    app.add_argument("--version", action="version", version=VERSION)
    group = app.add_subparsers(dest="action", required=True)

    def command(name, desc, *, out=True, case=False, plan=False, delivery=False):
        cmd = group.add_parser(name, help=desc, description=desc, allow_abbrev=False)
        if out:
            cmd.add_argument("--out", type=Path, required=True, help="输出到全新目录")
        if case:
            cmd.add_argument("--case", type=Path, required=True, help="输入底册目录")
        if plan:
            cmd.add_argument("--plan", type=Path, required=True, help="已展示清单目录")
        if delivery:
            cmd.add_argument("--delivery", type=Path, required=True, help="待核验的交付目录")
        return cmd

    cmd = command("start", "封存原稿与 717 返回稿，生成逐段对照及待核提示。省略原稿时仅作诊断")
    cmd.add_argument("--paper", required=True, help="稿件代号，例如 A")
    cmd.add_argument("--source", type=Path, help="同版作者原稿，UTF-8")
    cmd.add_argument("--draft", type=Path, required=True, help="原始 717 稿，UTF-8")
    cmd.add_argument("--notes", type=Path, help="语义依据或术语说明，UTF-8")
    cmd.add_argument("--segments", type=Path, help="包含 segments.json 与各批回执的目录")
    cmd.add_argument("--protect", type=Path, help="额外锁定范围的 JSON 列表")
    cmd.add_argument("--engine", choices=["auto", "builtin", "local"], default="auto")
    cmd.add_argument("--lang", choices=language.DIALECTS, default="en-US")

    cmd = command("plan", "检查建议和全文复核记录，生成可选择的清单", case=True)
    cmd.add_argument("--review", type=Path, required=True, help="填写完毕的首轮复核记录")

    cmd = command(
        "preview", "按已确认的清单版本和选择生成全文预览，检查组合后结果", case=True, plan=True
    )
    kind = cmd.add_mutually_exclusive_group(required=True)
    kind.add_argument("--choice", type=Path, help="离线选择页导出的 JSON")
    kind.add_argument("--select", nargs="+", help="逐个编号、P1-all、P2-all 或 none")
    cmd.add_argument("--lock", help="与 --select 同用，已展示清单的完整编号")

    cmd = command("finish", "核对每个位置和全部未选文字，交付新文件", case=True, plan=True)
    cmd.add_argument("--stage", type=Path, required=True, help="预览目录")
    kind = cmd.add_mutually_exclusive_group(required=True)
    kind.add_argument("--exact", action="store_true", help="只交付精确选择稿，保留待解决项")
    kind.add_argument("--check", type=Path, help="实际完成第二遍全文复核后的记录")

    command(
        "verify", "只读重建交付，核对清单和文件", case=True, plan=True, delivery=True, out=False
    )
    command("doctor", "以合成句试运行离线语法检查，不读取论文", out=False)

    cmd = command(
        "record",
        "为已核验的一个版本记录现有 GPTZero 报告，不发送稿件",
        case=True,
        plan=True,
        delivery=True,
    )
    cmd.add_argument("--result", type=Path, required=True, help="真实检测信息与本轮质量记录")
    cmd = command("history", "核验并比较同一篇稿件的本地检测记录")
    cmd.add_argument("--records", type=Path, nargs="+", required=True, help="各轮记录目录")
    return app


def overview(record):
    audit = record["stage"]["audit"]
    return dict(
        delivery=record["filename"],
        status=record["label"],
        key=record["key"],
        plan=record["plan"],
        output_sha256=audit["output_sha256"],
        selected=audit["selection"]["ids"],
        remaining=audit["remaining"],
        exact_spans=audit["matched"],
        unchanged=audit["unchanged_codepoints"],
        outside_changes=audit["outside_differences"],
        reverse_verified=audit["reverse_verified"],
    )


def run(a):
    if a.action == "doctor":
        from paperchoose import checks

        test = "The results shows an effect. Neither result was not significant."
        meta, flags = checks.grammar(test)
        require(any(x["code"] == "NEG.DOUBLE" for x in flags), "基础检查自测失败")
        return dict(version=VERSION, engine=meta, rules=[x["code"] for x in flags])
    if a.action == "start":
        doc = review.create_case(
            a.source,
            a.draft,
            a.paper,
            a.out,
            notes=a.notes,
            segments=a.segments,
            protections=a.protect,
            engine=a.engine,
            lang=a.lang,
        )
        return dict(
            mode=doc["mode"],
            case=doc["key"],
            engine=doc["engine"]["engine"],
            batches=len(doc["registry"]),
            units=len(doc["units"]),
            leads=len(doc["issues"]),
            differences=len(doc["contrast"]),
        )
    if a.action == "plan":
        plan = review.create_plan(a.case, a.review, a.out)
        counts = Counter(r["kind"] for r in plan["rows"])
        return dict(
            plan=plan["key"],
            counts={k: counts[k] for k in ("P1", "P2", "Q")},
            grammar=sum(r["category"] == "grammar" for r in plan["rows"]),
        )
    if a.action == "preview":
        require(
            bool(a.select) == bool(a.lock), "--select 和 --lock 需要一起提供，选择文件不再另传编号"
        )
        choice = read_json(a.choice) if a.choice else None
        st = execute.prepare(a.case, a.plan, a.out, tokens=a.select, lock=a.lock, selection=choice)
        return dict(
            stage=st["key"],
            selected=st["audit"]["selection"]["ids"],
            remaining=st["audit"]["remaining"],
            issues=len(st["issues"]),
            matched=st["audit"]["matched"],
            outside_changes=st["audit"]["outside_differences"],
        )
    if a.action == "finish":
        return overview(
            execute.finish(a.case, a.plan, a.stage, a.out, check=a.check, exact=a.exact)
        )
    if a.action == "verify":
        return overview(execute.verify(a.case, a.plan, a.delivery))
    if a.action == "record":
        from paperchoose.metrics import record

        return record(a.case, a.plan, a.delivery, a.result, a.out)
    if a.action == "history":
        from paperchoose.metrics import history

        return history(a.records, a.out)
    raise ValueError("命令无效")


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    args = parser().parse_args()
    try:
        result = run(args)
        if hasattr(args, "out"):
            result["out"] = str(args.out.resolve())
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except (
        OSError,
        ValueError,
        TypeError,
        IndexError,
        KeyError,
        OverflowError,
        RecursionError,
    ) as exc:
        print("未完成　" + str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
