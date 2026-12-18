"""A machine screen. Never simulate completion of a human or Codex review sheet."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from difflib import SequenceMatcher

from paperchoose import checks, patches, relations, review
from paperchoose.core import ReviewError, seal

FORMS = {
    "is": "are",
    "was": "were",
    "has": "have",
    "does": "do",
    "shows": "show",
    "suggests": "suggest",
    "indicates": "indicate",
    "finds": "find",
    "reports": "report",
    "remains": "remain",
    "uses": "use",
    "makes": "make",
    "earns": "earn",
    "reduces": "reduce",
    "increases": "increase",
    "leads": "lead",
    "improves": "improve",
    "affects": "affect",
    "holds": "hold",
    "causes": "cause",
}
SUBJECTS = {
    "GRAM.PLURAL": FORMS,
    "GRAM.SINGULAR": {v: k for k, v in FORMS.items()},
    "GRAM.MODAL": {**FORMS, "is": "be", "was": "be", "are": "be", "were": "be"},
}
REVERSE = {
    "higher": "lower",
    "more": "less",
    "greater": "lower",
    "above": "below",
    "positive": "negative",
    "before": "after",
    "increased": "decreased",
    "significant": "insignificant",
    "outperformed": "underperformed",
    "gross": "net",
    "rose": "fell",
    "increase": "decrease",
    "increases": "decreases",
    "higher than": "lower than",
}
REVERSE_PAIRS = {(a, b) for a, b in REVERSE.items()} | {(b, a) for a, b in REVERSE.items()}
WORD = re.compile(r"(?:[^\W\d_]+(?:['’][^\W\d_]+)*)|(?:\d+(?:\.\d+)?)|[^\s]", re.UNICODE)
SIMPLE_NOUN = re.compile(
    r"^(?:the|this|a|an|each|both|those|these|our) [a-z]+ [a-z]+$", re.IGNORECASE
)
GROUPS = {
    "VALUE": "数值或单位",
    "CITE": "文内引文",
    "FORMULA": "公式或代码",
    "STRUCTURE": "标题",
    "ACRONYM": "缩写",
    "negation": "否定",
    "condition": "条件",
    "uncertainty": "不确定性",
    "causal": "因果关系",
    "direction": "比较方向",
    "time": "时间顺序",
    "baseline": "比较基准",
    "significance": "统计显著性",
    "cost": "成本口径",
}


def _atoms(text):
    """Keep each numerical value together with its currency, sign and unit."""
    cursor = 0
    for n in checks.NUM.finditer(text):
        for m in WORD.finditer(text, cursor, n.start()):
            yield (m[0], m.start(), m.end(), False)
        yield (n[0], n.start(), n.end(), True)
        cursor = n.end()
    for m in WORD.finditer(text, cursor):
        yield (m[0], m.start(), m.end(), False)


def _lex(text):
    return set(re.findall(r"[^\W\d_]+", text.casefold())) - {
        "a",
        "the",
        "that",
        "an",
        "to",
        "and",
        "for",
        "of",
        "in",
        "at",
        "on",
    }


class Pairs:
    def __init__(self, source):
        self.index = defaultdict(list)
        self.src = []
        self.length = len(source)
        for i, text in relations.sentences(source):
            words = _lex(text)
            for w in sorted(words):
                self.index[w].append(len(self.src))
            self.src.append((i, text, words))

    def find(self, start, text, length):
        ws = _lex(text)
        cand = set()
        for w in sorted(ws, key=lambda k: (len(self.index.get(k, ())), k)):
            if len(self.index[w]) <= 150:
                cand.update(self.index[w])
            if len(cand) >= 160:
                break
        if not cand:
            return None

        def rank(k):
            offset, _, t = self.src[k]
            common = len(t & ws)
            return (
                2 * common / (len(t) + len(ws)),
                common,
                -abs(offset / self.length - start / length),
                -k,
            )

        ranking = sorted((rank(k) for k in cand), reverse=True)
        score, common, _, back = ranking[0]
        if score < 0.5 or common < 1:
            return None
        i, match, _ = self.src[-back]
        unique = all(self.src[-r[-1]][1] == match for r in ranking[1:] if r[:2] == (score, common))
        return (i, match, unique)


def _suggest_grammar(hit, draft):
    code = hit["code"]
    a, b = hit["start"], hit["end"]
    old = draft[a:b]
    if code in SUBJECTS:
        word = old.split()[-1]
        form = SUBJECTS[code].get(word)
        if form:
            # A local snippet like "the funds was" can belong to "one of the funds
            # was". A shared source error is safe to propose only for an actual
            # sentence-initial, simple subject, never a prepositional complement.
            prefix = draft[:a].rstrip(" \t")
            sure = (not prefix or prefix.endswith((".", "!", "?", "\n", "\r"))) and (
                SIMPLE_NOUN.fullmatch(old) or hit.get("bare")
            )
            # "The study results show" and inverted questions need the full sentence.
            yield (
                b - len(word),
                b,
                form,
                bool(sure),
                (
                    "助动词后应接动词原形。"
                    if code == "GRAM.MODAL"
                    else "主语是复数，谓语应使用复数形式。"
                    if code == "GRAM.PLURAL"
                    else "主语是单数，谓语应使用单数形式。"
                ),
            )
    elif code == "GRAM.REPEAT":
        parts = old.split()
        if parts[0].lower() not in {"that", "as"} and not old[0].isupper():
            yield a + len(parts[0]), b, "", False, "相同的功能词连续出现，原稿只使用一次。"
    elif code in ("GRAM.ARTICLE", "GRAM.ACRONYM_ARTICLE"):
        first, rest = old.split(None, 1)
        if first.lower() in ("a", "an") and rest.lower() not in ("a", "an", "the"):
            new = "an" if first.lower() == "a" else "a"
            yield (
                a,
                a + len(first),
                new.capitalize() if first.istitle() else new,
                False,
                "按下一个词的读音调整冠词。",
            )
    elif code.startswith("LT.") and hit.get("choices"):
        for alt in hit["choices"]:
            if old and alt and len(old) <= 55 and len(alt) <= 55 and old != alt:
                yield a, b, alt, False, "本机语法检查提示此处有误，原稿的对应文字支持此改法。"


def _bare_subject(text, offset):
    matched = re.match(
        r"^(?:Results|Funds|Findings|Estimates|Investors|Returns|Portfolios|Participants|Prices|"
        r"Observations|Methods|Variables|Models|Strategies) (?:is|was|has|does|shows|suggests|"
        r"indicates|finds|reports|remains|uses|makes|earns)\b",
        text,
    )
    if matched:
        return {
            "code": "GRAM.PLURAL",
            "start": offset,
            "end": offset + matched.end(),
            "bare": True,
            "text": matched[0],
            "detail": "核对句首复数主语与谓语的数。",
        }
    return None


def _candidate_changes(sent, orig, offset, flags, exact_pair, draft):
    """Only evidence-backed changes from near-identical surroundings are executable."""
    if not exact_pair or len(sent) > 2200 or len(orig) > 2200:
        return []
    before = list(_atoms(sent))
    after = list(_atoms(orig))
    if not before or not after or max(len(before), len(after)) > 450:
        return []

    def keys(seq):
        return [z[0].casefold() for z in seq]

    matcher = SequenceMatcher(None, keys(before), keys(after), autojunk=False)
    ops = matcher.get_opcodes() if matcher.ratio() >= 0.6 else []
    changes = []
    for tag, a, b, i, j in ops:
        if tag == "equal":
            for old, new in zip(before[a:b], after[i:j], strict=True):
                if old[0] == new[0] or not old[0].isalpha() or len(old[0]) < 2:
                    continue
                # Lowercased proper name or acronym with the same spelling and an LT cue.
                st = offset + old[1]
                if (new[0].isupper() or (new[0].istitle() and old[1] > 0)) and any(
                    f["code"].startswith("LT.") and f["start"] == st and new[0] in f["choices"]
                    for f in flags
                ):
                    changes.append(
                        (
                            st,
                            offset + old[2],
                            new[0],
                            "P2",
                            "capitalization",
                            "恢复原稿中的专名大小写。",
                        )
                    )
            continue
        if b == a + 1 and j == i + 1:
            old, st, ed, num = before[a]
            new, _, _, isnum = after[i]
            if (
                num
                and isnum
                and list(checks.numeric_tokens(old)) != list(checks.numeric_tokens(new))
            ):
                changes.append(
                    (
                        offset + st,
                        offset + ed,
                        new,
                        "P1",
                        "number",
                        "同一处的数值、符号或单位与原稿不同，按原稿恢复。",
                    )
                )
            elif (old.lower(), new.lower()) in REVERSE_PAIRS:
                changes.append(
                    (
                        offset + st,
                        offset + ed,
                        new,
                        "P1",
                        "meaning",
                        "同一表述的比较方向、时间或判断与原稿相反。",
                    )
                )
        if (
            tag == "delete"
            and b == a + 1
            and before[a][0] == "not"
            and a + 1 < len(before)
            and (
                any(f["code"] == "NEG.DOUBLE" for f in flags)
                or sent.startswith(("Neither ", "No "))
            )
        ):
            st, ed = before[a][1], before[a + 1][1]
            if sent[st:ed] == "not ":
                changes.append(
                    (
                        offset + st,
                        offset + ed,
                        "",
                        "P1",
                        "logic",
                        "原稿已有否定词，改写后多出的 not 改变了判断。",
                    )
                )
    # Resolve duplicate LanguageTool and built-in leads to the same exact span.
    for f in flags:
        for a, b, new, sure, why in _suggest_grammar(f, draft):
            if (
                a < offset
                or b > offset + len(sent)
                or a == b
                or draft[a:b] == new
                or draft[a:b].casefold() == new.casefold()
            ):
                continue
            left = sent[: a - offset].split()[-2:]
            right = sent[b - offset :].split()[:2]
            around = " ".join((*left, new, *right)).replace("  ", " ").strip()
            matched = bool(around) and around in " ".join(orig.split())
            identical = sent[: a - offset] + new + sent[b - offset :] == orig
            if not (matched or identical or sure and sent == orig):
                continue
            if f["code"].startswith("LT.") and not (
                f["family"] == "grammar"
                or re.search("SPELL|MORFOLOGIK|ARTICLE|AGREEMENT|REPEATED", f["code"])
            ):
                continue
            if not any(x < b and a < y for x, y, *_ in changes):
                changes.append((a, b, new, "P1", "grammar", why))
            break
        if f["code"] in {
            "GRAM.GAP",
            "GRAM.TECHNICAL_NOUN",
            "GRAM.RATIO",
            "GRAM.SCIENCE",
            "GRAM.MODEL_SUBJECT",
        }:
            article = _article(f, orig, draft, offset)
            if article:
                pos, word = article
                if not any(a <= pos <= b for a, b, *_ in changes):
                    changes.append(
                        (
                            pos,
                            pos,
                            word,
                            "P1",
                            "grammar",
                            "这个单数名词短语缺少限定词。依据原稿的指称和此句的用法补入冠词。",
                        )
                    )
    # No independent repair of numbers or directions in a sentence with other lexical
    # changes. This avoids restoring a value to a different group after a reordering.
    changes.sort()
    candidate = sent
    for a, b, new, *_ in reversed(changes):
        candidate = candidate[: a - offset] + new + candidate[b - offset :]
    if candidate != orig:
        changes = [c for c in changes if c[4] in ("grammar", "capitalization")]
    return changes


def _article(f, orig, draft, offset):
    """Limit insertions to noun phrases, never a modifier preceding a noun."""
    text = f["text"]
    pos = f["start"]
    tail = draft[f["end"] : f["end"] + 60]
    if f["code"] == "GRAM.MODEL_SUBJECT":
        phrase = re.search(
            r"(?:\b(?:Long|Wide) panel|\b(?:HAR|two-input|larger|smaller) model|\b1/N (?:portfolio|method|strategy))\b",
            text,
        )
        if not phrase:
            return None
        target = phrase[0]
        pos += phrase.start()
    else:
        lead = re.match(r"\S+\s+", text)
        if not lead:
            return None
        target = text[lead.end() :]
        pos += lead.end()
        if f["code"] == "GRAM.RATIO":
            if re.match(r"\s+[−+\-\d.]", tail):
                return pos, "an " if target.startswith("annualized ") else "a "
            return None
        if not re.match(
            r"(?:$|[.,;:()?!]|\s+(?:and|or|as|after|in|with|at|was|is|to|on|for|of|from|than|by|during|when|without)\b|\s*\()",
            tail,
            re.IGNORECASE,
        ):
            return None
    if not re.fullmatch(
        r"(?:Long|Wide|[0-9]+-fund) panel|(?:full|same) period|main sample|(?:rolling|expanding) window|(?:HAR|larger|smaller|two-input) model|(?:maximum[-–]Sharpe|equal[- ]weight(?:ed)?|1/N) (?:method|strategy|portfolio)|Sharpe ratio",
        target,
    ):
        return None
    articles = {
        m[1].lower()
        for m in re.finditer(
            r"\b(the|an|a) " + re.escape(target) + r"\b(?![-–])", orig, re.IGNORECASE
        )
    }
    if len(articles) != 1:
        return None
    word = articles.pop()
    if pos == offset:
        if target[0].islower():
            return None
        word = word.title()
    return pos, word + " "


def _citations(text):
    return [m[0] for m in checks.CITATION.finditer(text)]


def make_screen(case, source, draft):
    """Build an explicitly limited machine plan. No reviewed attestations are created."""
    pairs = Pairs(source)
    counters = Counter()
    rows = []
    extra = []
    flags = case["issues"]
    p = 0
    protected = case["protected"]

    def add(kind, category, why, where, original, start, old, new=None):
        if kind != "Q" and checks.intersects(start, start + len(old), protected):
            return False
        num = counters[kind] + 1
        d = {
            "id": f"{kind}-{num:03}",
            "category": category,
            "reason": why,
            "evidence": {"text": original, "start": where},
            "edits": [{"old": old, "start": start, **({"new": new} if kind != "Q" else {})}],
        }
        if kind != "Q":
            try:
                # A shorter local context is validated here. Full-text guards run again below.
                if category in {"grammar", "capitalization"}:
                    patches._guard_technical(
                        d["id"], category, draft, start, start + len(old), new, original
                    )
            except ReviewError:
                return False
        rows.append(d)
        counters[kind] = num
        return True

    seen = set()
    for start, text in relations.sentences(draft):
        end = start + len(text)
        while p < len(flags) and flags[p]["end"] <= start and flags[p]["start"] < start:
            p += 1
        hits = []
        while p < len(flags) and flags[p]["start"] < end:
            hits.append(flags[p])
            seen.add(flags[p]["id"])
            p += 1
        extra_subject = _bare_subject(text, start)
        if extra_subject:
            extra_subject["line"] = [draft.count("\n", 0, start) + 1, 1]
            hits.append(extra_subject)
        pair = pairs.find(start, text, len(draft))
        if not hits and (not pair or text == pair[1]):
            continue
        if not pair:
            for f in hits:
                extra.append({"where": f["line"][0], "text": f["text"], "detail": f["detail"]})
            continue
        at, original, unique = pair
        risks = relations.risks(original, text, checks.numeric_tokens)
        if _citations(text) != _citations(original):
            risks.append("文内引文")
        if not hits and not risks:
            continue
        edits = _candidate_changes(text, original, start, hits, unique, draft)
        accepted = []
        linked = [(a, b, new) for a, b, new, _, category, _ in edits if category == "number"]
        group_numbers = len(linked) > 1 and Counter(draft[a:b] for a, b, _ in linked) == Counter(
            new for _, _, new in linked
        )
        for a, b, new, kind, category, why in edits:
            if category == "number" and group_numbers:
                if (a, b, new) != linked[0] or any(
                    checks.intersects(u, v, protected) for u, v, _ in linked
                ):
                    continue
                if add(
                    kind,
                    category,
                    "同句内多组数值的归属对调，须一并恢复。",
                    at,
                    original,
                    a,
                    draft[a:b],
                    new,
                ):
                    rows[-1]["edits"] = [
                        {"old": draft[u:v], "start": u, "new": z} for u, v, z in linked
                    ]
                    accepted.extend(linked)
                continue
            if add(kind, category, why, at, original, a, draft[a:b], new):
                accepted.append((a, b, new))
        restored = text
        for a, b, new in sorted(accepted, reverse=True):
            restored = restored[: a - start] + new + restored[b - start :]
        reasons = []
        if not unique:
            reasons.append("原稿中有多个相似句子，需先确定对应关系。")
        for f in hits:
            if f["code"] == "PAIR.CLAIM":
                continue
            covered = any(
                (f["start"] <= a < f["end"] if a == b else a < f["end"] and f["start"] < b)
                for a, b, _ in accepted
            )
            if not covered:
                reasons.append(f["detail"])
        if restored != original and risks:
            reasons.append("核对两句中的" + "、".join(risks) + "。")
        elif restored != original and any(f["code"] == "PAIR.CLAIM" for f in hits):
            reasons.append("不同的配对方式指向不同原句，需结合前后文核对。")
        if reasons:
            add("Q", "question", " ".join(dict.fromkeys(reasons)), at, original, start, text)
    for f in flags:
        if f["id"] not in seen:
            extra.append({"where": f["line"][0], "text": f["text"], "detail": f["detail"]})
    ordered = sorted(rows, key=lambda r: (r["id"].split("-")[0], r["edits"][0]["start"]))
    compiled = patches.compile_rows(ordered, draft, source, case["paper"], case["manual"])
    preflight = review.preflight(draft, compiled)
    return seal(
        {
            "type": "local-screen",
            "case_key": case["key"],
            "paper": case["paper"],
            "hashes": case["hashes"],
            "engine": case["engine"],
            "preflight": preflight,
            "rows": compiled,
            "unpaired": extra,
            "contrast": case["contrast"],
        }
    )


def comparison_table(contrast):
    data = []
    for change in contrast:

        def values(key, change=change):
            return (
                "、".join(f"{k} ×{v}" if v > 1 else k for k, v in change.get(key, {}).items())
                or "—"
            )

        if "source_count" in change:
            a, b = [str(change[k]) + " 处" for k in ("source_count", "draft_count")]
        else:
            a, b = values("missing"), values("extra")
        data.append({"label": GROUPS.get(change["code"], change["code"]), "before": a, "after": b})
    return data
