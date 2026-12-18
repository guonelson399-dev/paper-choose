"""Conservative, inspectable sentence pairs for the reviewer's second reading.

Alignment is approximate. Neither a match nor its absence decides an edit.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict

END = re.compile(r"""[\r\n]+|[.!?。！？](?:["”’])?(?=\s|$)""")
ABBR = re.compile(
    r"(?i)(?:\b(?:et al|fig|eq|no|dr|mr|ms|mrs|prof|cf|vs|pp|e\.g|i\.e)|(?:\b[a-z]\.)+[a-z])\.$"
)
TOKEN = re.compile(r"(?<!\w)(?:\d+/[a-z]+|[a-z][\w'’\-]*|\d+(?:\.\d+)?%?)(?!\w)", re.I)
DROP = set(
    """a an the its their this that these those my i we it there is be was are were
has have had do does did or and for to of than been by on at in as which with from where
would should must can cannot may could might never not no neither only if both either nor
when although however higher lower more less greater fewer before after above below
outperformed underperformed cause causes caused led leads proved proves""".split()
)
FACTS = {
    "否定范围": r"(?<!\w)(?:not(?! only)|no(?! less| more)|without|never|neither|cannot|fail(?:s|ed)? to|insignificant|nonsignificant)\b|n[’']t\b",
    "可能性": r"\b(?:may|could|might|possibly|potentially|appears? to)\b",
    "推断措辞": r"\b(?:suggest(?:s|ed)?|seems?|appears?|is consistent with|was consistent with)\b",
    "范围与份额": r"\b(?:entire|all|always|every|whole|fully|completely|solely)\b",
    "因果断言": r"\b(?:caus(?:e[ds]?|al)|leads? to|led to|drives?|drove|results? in|prove[sd]?)\b",
    "适用条件": r"\b(?:only|unless|if|except|provided that|conditional on|subject to)\b",
}
OPPOSED = {
    "比较方向": (
        r"higher|more|greater|above|exceed(?:ed|s)?|outperform(?:ed|s)?|increas(?:e[ds]?|ing)|rose|rise[sn]?",
        r"lower|less|fewer|below|underperform(?:ed|s)?|decreas(?:e[ds]?|ing)|fell|falls?",
    ),
    "正负号": ("positive|positively", "negative|negatively"),
    "时间顺序": ("before|prior to|earlier", "after|subsequent|later"),
    "成本口径": ("gross|pre[- ]cost|before costs?", "net|post[- ]cost|after costs?"),
    "统计判断": ("reject(?:s|ed)?|unsupported", "accept(?:ed|s)?|support(?:ed|s)?"),
    "逻辑连接": ("and", "or"),
}
PREDICATE = re.compile(
    r"\b(?:outperform(?:ed|s)?|underperform(?:ed|s)?|exceed(?:ed|s)?|"
    r"surpass(?:ed|es)?|paid|received|charged?|caus(?:es?|ed)|"
    r"higher than|lower than|greater than|less than|more than|"
    r"leads? to|led to|affect(?:s|ed)?|treated|predicted|supervised)\b",
    re.I,
)
PRONOUN = re.compile(r"\b(?:he|she|him|her|his|hers|they|them|their|theirs)\b", re.I)
LOW = {name: re.compile(exp, re.I) for name, exp in FACTS.items()}
FLIPS = {
    name: [re.compile(r"\b(?:" + pattern + r")\b", re.I) for pattern in pair]
    for name, pair in OPPOSED.items()
}


def sentences(text):
    start = 0
    for m in END.finditer(text):
        if m[0] == "." and ABBR.search(text[max(start, m.start() - 12) : m.end()]):
            continue
        chunk = text[start : m.end()]
        if chunk.strip():
            yield start + len(chunk) - len(chunk.lstrip()), chunk.strip()
        start = m.end()
    if text[start:].strip():
        yield start + len(text[start:]) - len(text[start:].lstrip()), text[start:].strip()


def _words(text):
    words = []
    for m in TOKEN.finditer(text):
        word = m[0].casefold()
        if word in DROP and not (m[0].isupper() and len(m[0]) <= 3):
            continue
        form = re.fullmatch(
            r"(affect|report|predict|earn|reject|support|suggest)(?:ed|s)?|(decline|observe|increase|decrease|reduce)(?:d|s)?",
            word,
        )
        if form:
            word = form[1] or form[2]
        words.append(word)
    return tuple(words)


def _reversed(a, b):
    p, q = PREDICATE.search(a), PREDICATE.search(b)
    if not (p and q):
        return False
    la, ra = set(_words(a[: p.start()])), set(_words(a[p.end() :]))
    lb, rb = set(_words(b[: q.start()])), set(_words(b[q.end() :]))
    return bool((la - ra) & (rb - lb) and (ra - la) & (lb - rb))


def risks(a, b, numeric_tokens):
    if a.casefold() == b.casefold():
        return []
    labels = []
    left, right = tuple(numeric_tokens(a)), tuple(numeric_tokens(b))
    if left != right:
        counts_a, counts_b = Counter(left), Counter(right)
        if counts_a != counts_b:
            labels.append("数值、符号或单位")
        # One changed unit can coexist with pairs of swapped amounts.
        stable = {t for t in counts_a.keys() & counts_b.keys() if counts_a[t] == counts_b[t]}
        if [t for t in left if t in stable] != [t for t in right if t in stable]:
            labels.append("数字与组别顺序")
    elif len(set(left)) >= 2:
        words_a, words_b = _words(a), _words(b)
        if words_a != words_b and Counter(words_a) == Counter(words_b):
            labels.append("数值归属")
    if _reversed(a, b):
        labels.append("主客体或比较基准对调")
    if len(PRONOUN.findall(a)) != len(PRONOUN.findall(b)):
        labels.append("代词指向与人物归属")
    for label, expr in LOW.items():
        if len(expr.findall(a)) != len(expr.findall(b)):
            labels.append(label)
    for label, pair in FLIPS.items():
        before = tuple(bool(rx.search(a)) for rx in pair)
        after = tuple(bool(rx.search(b)) for rx in pair)
        if before in ((True, False), (False, True)) and before == after[::-1]:
            labels.append(label)
    return labels


def compare(source, draft, numeric_tokens):
    """Pair by lexical overlap, preferring rare anchors and nearby sentences on ties."""
    if not source or source == draft:
        return []
    src = [(i, t, set(_words(t))) for i, t in sentences(source)]
    index = defaultdict(list)
    for n, (_, _, words) in enumerate(src):
        for word in words:
            index[word].append(n)
    pairs = []
    for pos, text in sentences(draft):
        words = set(_words(text))
        if len(words) < 2:
            continue
        candidates = set()
        for word in sorted(words, key=lambda w: (len(index[w]), w)):
            if len(index[word]) <= 150:
                candidates.update(index[word])
            if len(candidates) >= 300:
                break
        if not candidates:
            continue

        def rank(n, current=words, location=pos):
            offset, _, tokens = src[n]
            count = len(current & tokens)
            return (
                2 * count / (len(current) + len(tokens)),
                count,
                -abs(offset / len(source) - location / len(draft)),
                -n,
            )

        n = max(candidates, key=rank)
        score, common, _, _ = rank(n)
        # Two surviving anchors from a three-word claim often indicate the
        # exact contrast we need to inspect (e.g. a different seed count).
        if score < 0.58 or common < 2 or (common == 2 and score < 0.66):
            continue
        at, a, _ = src[n]
        changes = risks(a, text, numeric_tokens)
        if not changes:
            continue
        pairs.append(
            dict(
                code="PAIR.CLAIM",
                family="logic",
                start=pos,
                end=pos + len(text),
                text=text,
                level="review",
                choices=[],
                source_start=at,
                source_text=a,
                detail="核对可能对应的两句，重点检查"
                + "、".join(changes)
                + "。配对须结合上下文确认。",
            )
        )
    return pairs
