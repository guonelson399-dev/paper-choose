"""Compile choices against a single frozen draft. No global search-and-replace."""

from __future__ import annotations

import re
from itertools import pairwise

from . import checks
from .core import exact, line_col, nonempty, require, schema
from .relations import sentences

KINDS = {
    "P1": {
        "grammar",
        "meaning",
        "number",
        "logic",
        "omission",
        "term",
        "attribution",
        "citation",
        "reference",
        "strength",
    },
    "P2": {"capitalization", "name_form", "hyphen", "citation_form", "technical"},
    "Q": {"question"},
}
# Supplemental rows are ordinary P1/P2 rows on a freshly reviewed list.
ID = re.compile(
    r"(?:(?P<paper>[A-Za-z0-9][A-Za-z0-9_-]{0,39})-)?(?P<kind>P1|P2|Q)-(?P<serial>[0-9]{1,8})"
)
GRAMMAR = re.compile(
    r"(?i)语法|主谓|冠词|时态|可数|单复数|限定词|双重否定|grammar|agreement|double negation"
)


def _form(s, category):
    if category == "capitalization":
        return s.casefold()
    if category == "hyphen":
        return re.sub(r"[\-‑– ]", "", s)
    if category == "citation_form":
        s = re.sub(r"\band\b", "&", s, flags=re.I)
        return re.sub(r"[\s.,()&]", "", s)
    return None


def _context(draft, start, end, regions, limit=420):
    """Display intact sentences where possible. Keep the editable span verbatim."""
    head, tail = start, end
    for a, b in regions:
        if a > max(end, start):
            break
        if a <= start < b:
            head = a
        if a < end <= b or (start == end == a):
            tail = b
    if start == end and head == start == tail:
        # Standalone insertions and between-sentence whitespace.
        head = max((a for a, b in regions if b <= start), default=0)
        tail = next((b for a, b in regions if a >= end), len(draft))
    first, last = max(head, start - limit), min(tail, end + limit)
    if first > head:
        jump = draft.find(" ", first, start)
        if jump >= 0:
            first = jump + 1
    if last < tail:
        jump = draft.rfind(" ", end, last)
        if jump >= 0:
            last = jump
    return dict(
        left=draft[first:start], right=draft[end:last], cut_left=first > head, cut_right=last < tail
    )


def _windows(draft, edits, regions):
    """Combine nearby edits into a single read-only paragraph excerpt for each pane."""
    windows = []
    for edit in sorted(edits, key=lambda e: e["start"]):
        first = edit["start"] - len(edit["left"])
        last = edit["end"] + len(edit["right"])
        # Include adjacent sentences from the same paragraph up to a reading window.
        for a, b in reversed(regions):
            if b > first:
                continue
            if (
                last - a > 520
                or draft[b:first].strip()
                or "\n" in draft[b:first]
                or "\r" in draft[b:first]
            ):
                break
            first = a
        for a, b in regions:
            if a < last:
                continue
            if (
                b - first > 820
                or draft[last:a].strip()
                or "\n" in draft[last:a]
                or "\r" in draft[last:a]
            ):
                break
            last = b
        if windows and windows[-1][1] >= first:
            windows[-1][0] = min(windows[-1][0], first)
            windows[-1][1] = max(windows[-1][1], last)
        else:
            windows.append([first, last])
    return [dict(start=a, end=b, text=draft[a:b]) for a, b in windows]


def _guard_technical(uid, category, draft, start, end, new, quote):
    old = draft[start:end]
    require(not re.search(r"[\r\n]", old + new), f"{uid} 语法或技术修改不能夹带换段")
    # Compare neighboring words too. Changing just a minus sign, a suffix or
    # a comparator must not bypass inspection of the affected complete token.
    left, right = draft[max(0, start - 140) : start], draft[end : end + 140]
    cite = category == "citation_form"
    before = checks.anchors(left + old + right, cite_form=cite)
    after = checks.anchors(left + new + right, cite_form=cite)
    require(_form(old, category) == _form(new, category), f"{uid} 超过了所标注的技术性修改范围")
    if category == "capitalization" and new in quote:
        # Reinstating an evidenced acronym (etf -> ETF) changes the acronym ledger.
        before, after = before[:-1], after[:-1]
    require(before == after, f"{uid} 改动数字、引文、缩写、条件或结论。核实后归入实质 P1 或 Q")
    if category in ("technical", "name_form"):
        require(
            old.strip()
            and new.strip()
            and new.strip() in quote
            and max(len(old.split()), len(new.split())) <= 8,
            f"{uid} 专名或术语形式应给出有原文依据的局部修正",
        )


def compile_rows(items, draft, source, paper, protect=()):
    require(isinstance(items, list), "items 应是列表")
    spans, result, names = [], [], set()
    locks = checks.locked(draft, protect)
    regions = [(i, i + len(s)) for i, s in sentences(draft)]
    for row in items:
        schema(row, ["id", "category", "reason", "evidence", "edits"], ["parent", "answer"], "建议")
        uid = nonempty(row["id"], "编号")
        key = ID.fullmatch(uid)
        require(key and (not key["paper"] or key["paper"] == paper), f"编号或稿件错误 {uid}")
        kind = key["kind"]
        ident = (kind, int(key["serial"]))
        require(ident not in names, "重复或易混淆的编号 " + uid)
        names.add(ident)
        category = row["category"]
        require(
            isinstance(category, str) and category in KINDS[kind],
            f"{uid} 类型错误。确定语法错误必须列为 P1",
        )
        reason = nonempty(row["reason"], uid + " 理由")
        require(
            kind != "P2" or not GRAMMAR.search(reason), f"{uid} 含语法问题，应归入 P1 或待确认 Q"
        )
        evidence = row["evidence"]
        if isinstance(evidence, str):
            evidence = {"text": evidence}
        schema(evidence, ["text"], ["start"], uid + " 原稿引文")
        quote = nonempty(evidence["text"], "原稿引文")
        src_pos = exact(source, quote, evidence.get("start"), uid + " 原稿引文")
        src_info = dict(start=src_pos, text=quote, line=line_col(source, src_pos))
        details = {}
        if "parent" in row or "answer" in row:
            parent = nonempty(row.get("parent"), "问题编号")
            match = ID.fullmatch(parent)
            require(
                match
                and match["kind"] == "Q"
                and kind != "Q"
                and (not match["paper"] or match["paper"] == paper),
                "补充项的 Q 来源不正确",
            )
            details.update(parent=parent, answer=nonempty(row.get("answer"), "作者澄清"))
        ops = row["edits"]
        require(isinstance(ops, list) and ops, uid + " 缺少定位")
        patches = []
        for op in ops:
            expected = ["old"] if kind == "Q" else ["old", "new"]
            schema(op, expected, ["start"], uid + " 定位")
            old = op["old"]
            start = exact(draft, old, op.get("start"), uid)
            end = start + len(old)
            patch = dict(
                start=start,
                end=end,
                old=old,
                line=line_col(draft, start),
                **_context(draft, start, end, regions),
            )
            if kind == "Q":
                require(old, f"{uid} 待确认处需要原文锚点")
            else:
                new = op["new"]
                require(
                    isinstance(new, str)
                    and old != new
                    and "\x00" not in new
                    and "\ufeff" not in new
                    and new.strip() not in ("待作者确认", "待确认", "TODO"),
                    f"{uid} 无有效替换",
                )
                require(
                    not checks.intersects(start, end, locks), f"{uid} 触及公式、代码或作者锁定文字"
                )
                for at in (start, end):
                    require(
                        not (0 < at < len(draft) and draft[at - 1 : at + 1] == "\r\n"),
                        f"{uid} 切断了 CRLF",
                    )
                if category == "grammar" or kind == "P2":
                    _guard_technical(uid, category, draft, start, end, new, quote)
                patch["new"] = new
                spans.append((start, end, uid))
            patches.append(patch)
        result.append(
            dict(
                id=uid,
                kind=kind,
                category=category,
                reason=reason,
                evidence=src_info,
                edits=patches,
                windows=_windows(draft, patches, regions),
                **details,
            )
        )
    for item in result:
        if "parent" in item:
            require(
                ("Q", int(ID.fullmatch(item["parent"])["serial"])) not in names,
                f"{item['parent']} 不能同时标记为待澄清及已解决",
            )
    spans.sort()
    for (a, b, u), (c, d, v) in pairwise(spans):
        require(b <= c and not (a == b == c == d), f"{u} 和 {v} 重叠或在同点插入，请合并为一项")
    return result


def expand(rows, tokens):
    require(
        type(tokens) is list and tokens and all(isinstance(tok, str) for tok in tokens),
        "请提供已明确授权的编号或 apply none",
    )
    if tokens in (["none"], ["apply none"], ["apply", "none"]):
        return []
    require(len(tokens) == len(set(tokens)), "重复选择")
    enabled = {r["id"] for r in rows if r["kind"] != "Q"}
    selected = set()
    for tok in tokens:
        if tok in ("P1-all", "P2-all"):
            ids = {r["id"] for r in rows if r["kind"] == tok[:2]}
        else:
            require(tok in enabled, f"未知或不可执行的编号 {tok}。Q 只用于提问")
            ids = {tok}
        require(not (ids & selected), "选择中有重复编号或重叠的范围")
        selected.update(ids)
    return [r["id"] for r in rows if r["id"] in selected]


def flatten(rows, ids):
    wanted = set(ids)
    require(len(ids) == len(wanted), "选择重复")
    require(wanted <= {r["id"] for r in rows if r["kind"] != "Q"}, "选择与清单不匹配")
    return sorted(
        (dict(p, id=r["id"]) for r in rows if r["id"] in wanted for p in r["edits"]),
        key=lambda a: (a["start"], a["end"]),
    )


def verify_spans(draft, candidate, ops):
    """Compare actual selected strings and every complement, then reverse-reconstruct bytes."""
    cursor = target = 0
    covered = equal = 0
    records = []
    for op in ops:
        a, b = op["start"], op["end"]
        require(
            type(a) is int
            and type(b) is int
            and cursor <= a <= b <= len(draft)
            and draft[a:b] == op["old"],
            "原位置不匹配 " + op["id"],
        )
        pos = target + (a - cursor)
        require(
            candidate[target:pos] == draft[cursor:a], "出现清单外变化，位置在 " + op["id"] + " 之前"
        )
        stop = pos + len(op["new"])
        require(candidate[pos:stop] == op["new"], "替换不匹配 " + op["id"])
        records.append(
            dict(
                id=op["id"],
                before=op["old"],
                after=op["new"],
                original=[a, b],
                revised=[pos, stop],
                matched=True,
            )
        )
        equal += a - cursor
        covered += b - a
        target, cursor = stop, b
    require(draft[cursor:] == candidate[target:], "清单外文字或末尾空白不一致")
    equal += len(draft) - cursor
    require(covered + equal == len(draft), "复核范围有缺口")
    reverse = []
    tail = len(candidate)
    for r in reversed(records):
        i, j = r["revised"]
        reverse.extend((candidate[j:tail], r["before"]))
        tail = i
    reverse.append(candidate[:tail])
    require("".join(reversed(reverse)) == draft, "不能从选区对照还原 717")
    return dict(
        records=records,
        matched=len(records),
        unchanged_codepoints=equal,
        outside_differences=0,
        reverse_verified=True,
    )


def render(draft, ops):
    cursor = 0
    segments = []
    for patch in ops:
        require(cursor <= patch["start"], f"冲突修改 {patch['id']}")
        segments.extend((draft[cursor : patch["start"]], patch["new"]))
        cursor = patch["end"]
    segments.append(draft[cursor:])
    target = "".join(segments)
    nonempty(target, "修改稿")
    return target, verify_spans(draft, target, ops)


_JOIN_SUFFIXES = {"s", "es", "d", "ed", "er", "ers", "ing", "ly", "e", "ies", "est"}


def _glued(draft, candidate, op):
    """Find a lost separator without rejecting normal inflections or punctuation."""
    a, b = op["original"]
    c, d = op["revised"]

    def stuck(t, i):
        return 0 < i < len(t) and t[i - 1 : i + 1].isascii() and t[i - 1 : i + 1].isalpha()

    for old, new in ((a, c), (b, d)):
        if not stuck(candidate, new) or stuck(draft, old):
            continue
        if (
            a == b
            and new == c
            and not stuck(candidate, d)
            and op["after"].lower() in _JOIN_SUFFIXES
        ):
            continue
        if c == d and re.fullmatch(r"[-‑–]", op["before"]):
            continue
        yield new


def breaks(draft, candidate, proof):
    """New cross-boundary regressions are blockers. Compare at mapped offsets."""
    rules = [(code, r) for code, r, _, _, level in checks.COMPILED if level == "block"]
    for code, rx in (
        ("GRAM.DET", r"\b(?:the the|the an|an the|a the|an an)\b"),
        (
            "GRAM.FINITE",
            r"\b(?:the|these|those|both) (?:results|estimates|funds|investors|models|methods|agents|observations|portfolios|findings) (?:is|was|has|does|shows|suggests|reports|uses|earns|seems)\b",
        ),
        (
            "GRAM.AUXILIARY",
            r"\b(?:could|must|should|would|might|did|does) (?:not )?(?:is|was|are|were|has|shows|increases|indicates|reports|improves|causes)\b",
        ),
    ):
        rules.append((code, re.compile(rx, re.I)))
    locks = checks.locked(draft)
    records = proof["records"]
    previous = set()
    for code, rx in rules:
        for m in rx.finditer(draft):
            if checks.intersects(*m.span(), locks):
                continue
            shift = sum(
                len(op["after"]) - len(op["before"])
                for op in records
                if op["original"][1] <= m.start()
            )
            previous.add((code, m.start() + shift, m[0].casefold()))
    locks = checks.locked(candidate)
    problems = []
    for code, rx in rules:
        for m in rx.finditer(candidate):
            if checks.intersects(*m.span(), locks):
                continue
            if (code, m.start(), m[0].casefold()) not in previous:
                problems.append((code, m.start(), m[0]))
    for row in records:
        problems.extend(("JOIN", end, row["id"]) for end in set(_glued(draft, candidate, row)))
    return problems
