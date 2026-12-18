"""The author sees exactly the JSON-bound spans, without a remote application."""

from __future__ import annotations

import json
from pathlib import Path

from .core import canonical, serial


def literal(value):
    # Indent a JSON literal instead of letting manuscript Markdown/HTML execute.
    return "    " + json.dumps(value, ensure_ascii=False)


def plan_md(plan):
    rows = plan["rows"]
    counts = {kind: sum(r["kind"] == kind for r in rows) for kind in ("P1", "P2", "Q")}
    categories = {
        "grammar": "语法",
        "meaning": "原意",
        "cross_section": "跨段与跨节",
        "minimality": "修改范围",
    }
    coverage = []
    for key, title in categories.items():
        coverage.extend([f"### {title}", "", literal(plan["review"]["checks"][key]), ""])
    intro = [
        "# Paper Choose · " + plan["paper"],
        "",
        "下列内容均为建议，默认不采用。确认的语法错误已归入 P1。",
        "",
        f"**P1 共 {counts['P1']} 项**，其中纯语法 {sum(r['category'] == 'grammar' for r in rows)} 项。"
        f" P2 共 {counts['P2']} 项，Q 共 {counts['Q']} 项。",
        "",
        "清单编号",
        "",
        literal(plan["key"]),
        "",
        "P1-all 只采用本页所有 P1。P2-all 只采用本页所有 P2。"
        "也可回复具体编号或 apply none。Q 仅供澄清，不会成为替换。",
        "",
        "引文使用 JSON 字符串展示。转义符保留换行和空白，两个连续双引号表示空字符串。"
        "行列从 1 开始，字符偏移从 0 开始，右端不计入。",
        "",
        "## 复核范围",
        "",
        *coverage,
        "本地检查",
        "",
        literal(plan["engine"].get("checker", "基础规则 · 未运行 LanguageTool")),
        "",
    ]
    for group, label in (
        ("P1", "确定的语法与实质错误"),
        ("P2", "技术性修正"),
        ("Q", "需要作者澄清"),
    ):
        batch = [r for r in rows if r["kind"] == group]
        intro.extend([f"## {group}　{label}（{len(batch)}）", ""])
        if not batch:
            intro.extend(["无", ""])
        for row in batch:
            e = row["evidence"]
            intro.extend(
                [
                    f"### {row['id']}　{row['category']}",
                    "",
                    "问题与依据",
                    "",
                    literal(row["reason"]),
                    "",
                    f"原稿第 {e['line'][0]} 行第 {e['line'][1]} 列",
                    "",
                    literal(e["text"]),
                    "",
                ]
            )
            if "answer" in row:
                intro.extend(
                    ["作者对 " + row["parent"] + " 的澄清", "", literal(row["answer"]), ""]
                )
            for p in row["edits"]:
                pos = f"第 {p['line'][0]} 行第 {p['line'][1]} 列　[{p['start']}, {p['end']})"
                intro.extend(["717 " + pos, "", literal(p["old"]), ""])
                if group != "Q":
                    intro.extend(["最小替换", "", literal(p["new"]), ""])
                else:
                    intro.extend(["待作者确认，无可执行替换。", ""])
                intro.extend(["左右上下文", "", literal([p["left"], p["right"]]), ""])
    intro.extend(["## 输入版本", "", "各文件的 SHA-256", ""])
    for key, title in (
        ("source.txt", "作者原稿"),
        ("717.txt", "717 返回稿"),
        ("notes.txt", "术语与说明快照"),
    ):
        intro.extend([title, "", literal(plan["hashes"][key]), ""])
    return "\n".join(intro)


def plan_files(plan):
    # Script data uses JSON strings and textContent. Escape the HTML parser's sentinel.
    visible = {
        field: plan[field] for field in ("key", "paper", "rows", "version", "engine", "hashes")
    }
    visible["checks"] = plan["review"]["checks"]
    data = (
        canonical(visible).replace("<", r"\u003c").replace(">", r"\u003e").replace("&", r"\u0026")
    )
    template = Path(__file__).with_name("choose.html").read_text(encoding="utf-8")
    return {
        "plan.json": serial(plan),
        "list.md": plan_md(plan).encode(),
        "choose.html": template.replace("__PC_DATA__", data).encode(),
    }


def audit_md(case, plan, stage, label):
    proof = stage["audit"]
    selection = proof["selection"]
    rows = {r["id"]: r for r in plan["rows"]}
    lines = [
        f"# {case['paper']}　{label}",
        "",
        "## 选择与核验",
        "",
        "基准为原始 717 返回稿。来源稿仅用于核对意思。",
        "",
        "输入文件",
        "",
        literal(case["names"]),
        "",
        "输入文件的 SHA-256",
        "",
        literal(case["hashes"]),
        "",
        "清单编号",
        "",
        literal(selection["plan"]),
        "",
        "作者选择",
        "",
        literal(selection["requested"]),
        "",
        f"已执行 {len(selection['ids'])} 项，精确匹配 {proof['matched']} 处。",
        "",
        literal(selection["ids"]),
        "",
        "其中归为纯语法的 P1",
        "",
        literal(proof["selected_grammar"]),
        "",
    ]
    for kind, ids in proof["remaining"].items():
        lines.extend([f"未执行 {kind} 共 {len(ids)} 项", "", literal(ids), ""])
    lines.extend(
        [
            f"未改部分逐字核验 {proof['unchanged_codepoints']} 个字符，包括标点、空格及换行。"
            f"清单外差异 {proof['outside_differences']}。已核对文件开头标记并反向还原 717 全文。",
            "",
            "输出正文 SHA-256",
            "",
            literal(proof["output_sha256"]),
            "",
            f"复核范围为 {len(stage['units'])} 段，自动提示 {len(stage['issues'])} 条。"
            "精确匹配仅证明执行范围。定稿复核另见交付记录。",
            "",
            "## 每处改动",
            "",
            "原位置、输出位置均为从 0 开始的字符区间，不含右端。字符串使用 JSON 转义。",
            "",
        ]
    )
    for i, op in enumerate(proof["records"], 1):
        row = rows[op["id"]]
        lines.extend(
            [
                f"### {i}　{op['id']}　{'匹配' if op['matched'] else '不匹配'}",
                "",
                f"原位置 {op['original']}　输出位置 {op['revised']}",
                "",
                "替换前",
                "",
                literal(op["before"]),
                "",
                "替换后",
                "",
                literal(op["after"]),
                "",
                "依据与说明",
                "",
                literal(row["reason"]),
                "",
                literal(row["evidence"]["text"]),
                "",
            ]
        )
    return "\n".join(lines)
