"""Detectors are leads, never authorized changes. Offsets always refer to the input string."""

from __future__ import annotations

import re
from collections import Counter
from decimal import Decimal

from . import language, relations
from .core import exact, excerpt, line_col, require

# Currency with a dollar sign is not an inline TeX block.
LOCKED = re.compile(
    r"(?ms)^[ \t]{0,3}(?P<fence>\x60{3,}|~{3,})[^\r\n]*(?:\r\n?|\n).*?(?:^[ \t]{0,3}(?P=fence)[ \t]*(?=\r?$)|\Z)"
    r"|(?P<ticks>\x60+)[^\r\n]*?(?P=ticks)"
    r"|\\\(.*?\\\)|\\\[.*?\\\]|\$\$.*?\$\$"
    r"|(?<![\\$])\$(?![\s$])(?:\\.|[^$\n\r]){1,500}?(?<!\s)\$(?![\d$])"
    r"|\\begin\{(?P<env>equation\*?|align\*?|displaymath|math|gather\*?)\}.*?\\end\{(?P=env)\}"
    r"|\\(?:sqrt|frac|dfrac)\{[^{}\r\n]*\}(?:\{[^{}\r\n]*\})?"
    r"|√(?:\([^)\r\n]*\)|[0-9a-zA-Z]+)|\[\[(?:EQ|FORMULA|MATH)[^\]\r\n]*\]\]"
)
NUM = re.compile(
    r"(?<![\w.])(?:(?P<op><=|>=|≤|≥|<|>|=|≈|≠)[ \t]*)?"
    r"(?:(?P<before>[+\-−])(?=(?:HK\$|US\$|[$€£¥])))?"
    r"(?P<currency>HK\$|US\$|[$€£¥])?(?P<sign>[+\-−])?"
    r"(?P<number>(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|\.\d+)"
    r"(?:[ \t]*(?P<unit>%|percentage\s+points?\b|percent\b|bps?\b|basis\s+points?\b|"
    r"years?\b|months?\b|days?\b|hours?\b|weeks?\b|million\b|billion\b|"
    r"seeds?\b|lags?\b|trials?\b|runs?\b|quarters?\b|funds?\b|samples?\b))?",
    re.I,
)
CITATION = re.compile(
    r"\b([A-ZÀ-ÖØ-Þ][\w’'–-]+)(?: et al\.| (?:&|and) [A-Z][\w’'–-]+)?"
    r"(?:, +| +\()((?:19|20)\d{2}[a-z]?|n\.d\.(?:-[a-z])?)\b"
)
STRENGTH = re.compile(
    r"(?i)\b(may|might|could|can|must|would|should|will|possibly|necessarily|always|only|"
    r"never|not|no|neither|nor|unless|without|cannot|if|except|before|after|above|below|under|over|"
    r"significant(?:ly)?|insignificant|nonsignificant|increase[ds]?|decrease[ds]?|higher|lower|"
    r"caus(?:e[ds]?|al)|prove[ds]?|demonstrate[ds]?|suggest(?:s|ed)?|associat(?:ion|ed)|"
    r"correlat(?:ion|ed)|positive|negative|rise[sn]?|rose|fall[s]?|fell|greater|less|more|"
    r"maximum|minimum|mean|median|net|gross|equal|unequal|reject(?:ed|s)?|support(?:ed|s)?|"
    r"fail(?:ed|s)?|outperform(?:ed|s)?|underperform(?:ed|s)?|lead[s]?|led|implies|imply|"
    r"implied|depend(?:ed|s)?|either|every|all|none|few|most|sometimes|often|generally)\b"
)
RISKS = {
    "negation": r"(?:\b(?:not|no|never|neither|without|cannot|insignificant|nonsignificant)\b|n['’]t\b)",
    "condition": r"\b(?:unless|if|except|only|provided that|conditional on|subject to)\b",
    "uncertainty": r"\b(?:may|might|could|possibly|suggests?|suggested|perhaps)\b",
    "causal": r"\b(?:causes?|caused|results? in|leads? to|led to|drives?|proves?|proven|must|always)\b",
    "direction": r"\b(?:above|higher|more than|greater|exceeds?|increases?|rises?|outperform(?:ed|s)?)\b",
    "time": r"\b(?:after|following|later|subsequent|next)\b",
    "baseline": r"\b(?:compared (?:with|to)|relative to|versus|vs\.?|than|benchmark)\b",
    "significance": r"\b(?:significant(?:ly)?|insignificant|nonsignificant|non-significant)\b",
    "cost": r"\b(?:commission[- ]free|gross|pre[- ]cost|before (?:trading )?costs?|zero[- ]cost)\b",
}
RISK_PATTERNS = {k: re.compile(r, re.I) for k, r in RISKS.items()}
RULES = [
    (
        "NEG.DOUBLE",
        r"\bneither\b[^.!?;:\r\n]{0,80}?\b(?:is|was|are|were|do|does|did|has|have|had|can|could|would|should)\s+not\b(?!\s+only)",
        "logic",
        "双重否定可能颠倒结论，请与原稿核对完整谓语。",
        "block",
    ),
    (
        "NEG.NESTED",
        r"\b(?:not\s+not|cannot\s+not|not\s+insignificant|no\s+(?:statistically\s+)?(?:insignificant|nonsignificant))\b",
        "logic",
        "核对否定范围和统计结论，双重否定也可能是有意的。",
        "review",
    ),
    (
        "GRAM.AUX",
        r"\b(?:is|are|was|were|has|have|does|did|had)\s+(?:is|are|was|were|does|did)\b",
        "grammar",
        "相邻限定动词可能来自局部替换。",
        "review",
    ),
    (
        "GRAM.REPEAT",
        r"\b(the|an|to|of|from|in|on|for|that|and|or|a|with|by|but|at|is|are|as)\b[ \t]+\1\b",
        "grammar",
        "重复功能词。检查是否有必要的嵌套或引语。",
        "review",
    ),
    (
        "GRAM.PLURAL",
        r"\b(?:these|those|the|our|both)\s+(?:\w+[ -]){0,2}?(?:authors|funds|findings|results|models|methods|estimates|investors|strategies|prices|returns|agents|variables|studies|accounts|observations|participants|changes|values)\s+(?:is|was|has|does|shows|suggests|indicates|finds|reports|remains|uses|makes|earns)\b",
        "grammar",
        "复数主语与单数动词可能不一致。",
        "review",
    ),
    (
        "GRAM.SINGULAR",
        r"\b(?:the|this|a|an|each)\s+(?:\w+[ -]){0,2}?(?:author|fund|paper|method|model|study|sample|agent|variable|result|analysis|evidence|information|estimate|effect|portfolio|ratio|hypothesis|investor|account|strategy)\s+(?:are|were|have|do|show|suggest|indicate|find|report|remain|use|make|earn)\b",
        "grammar",
        "检查单数主语后的动词形式及倒装。",
        "review",
    ),
    (
        "GRAM.NUMBER",
        r"\b(?:each|a|an|this)\s+(?:results|funds|models|methods|strategies|investors|agents|companies|accounts|variables|observations|studies)\b",
        "grammar",
        "限定词与名词的单复数可能冲突。",
        "review",
    ),
    (
        "GRAM.UNCOUNTABLE",
        r"\b(?:an? (?:evidence|research|information|advice|feedback|equipment)|informations|advices|equipments)\b",
        "grammar",
        "检查不可数名词与冠词，复合定语需结合后文判断。",
        "review",
    ),
    (
        "GRAM.MODAL",
        r"\b(?:can|could|may|might|should|would|must|does|did|do)\s+(?:not\s+)?(?:is|was|are|were|has|shows|uses|affects|reduces|increases|suggests|reports|causes|indicates|leads|improves|holds|finds|remains)\b",
        "grammar",
        "情态动词或助动词后通常接原形。",
        "review",
    ),
    (
        "GRAM.ARTICLE",
        r"\b(?:an?\s+(?:the|a|an)|the\s+(?:a|an)|a\s+(?:effect|estimate|increase|observation|investor|average)|an\s+(?:study|fund|model|portfolio|result|method))\b",
        "grammar",
        "检查冠词是否重复或与读音不符。",
        "review",
    ),
    (
        "GRAM.PAIR",
        r"\b(?:between\b[^,.!?;\n]{1,55}\band\b\s+and|neither\b[^.!?;\n]{1,55}\bor\b|either\b[^.!?;\n]{1,55}\bnor\b)\b",
        "grammar",
        "核对成对连接词及平行结构。",
        "review",
    ),
    (
        "GRAM.GAP",
        r"\b(?:in|of|using|for|with|from|by|to|than|on|over|under) (?:the )?(?:Wide|Long|first|second|third|\d+-fund) panel\b",
        "grammar",
        "检查特定面板前的限定词。",
        "article",
    ),
    (
        "GRAM.SCIENCE",
        r"\b(?:with|using|of|than|over|for|against|to|in|by|under|from) (?:equal[- ]weight(?:ed)?|1/N|maximum[-–]Sharpe|whole[- ]share|proportional|minimum[- ]variance|Sharpe|softmax|moving average) (?:method|model|ledger|ratio|strategy|portfolio|layer|benchmark)\b",
        "grammar",
        "检查可数技术名词前是否缺少限定词，区分名词与复合定语。",
        "review",
    ),
    (
        "GRAM.POSSESSIVE",
        r"\b(?:recent|previous|last|following|current) (?:week|month|year)['’]s (?:returns?|estimates?|results?|prices?)\b",
        "grammar",
        "检查所属格前是否需要限定词。",
        "review",
    ),
    (
        "GRAM.MODEL_SUBJECT",
        r"(?:^|(?<=[.!?:\n])\s*|(?<=,)\s+|\b(?:although|because|while|whereas|when)\s+)(?:[A-Z][A-Z0-9–-]{1,11}|1/N|maximum[-–]Sharpe|equal[- ]weight(?:ed)?|wide|long)\s+(?:model|strategy|agent|method|estimator|panel|portfolio|sample|specification)\s+(?:is|was|has|does|can|will|may|shows|provides|estimates|predicts|uses|depends|includes|assumes|allocates)\b",
        "grammar",
        "单数模型或策略作主语，核对前面是否漏掉冠词。专名和表头需另判。",
        "review",
    ),
    (
        "GRAM.TECHNICAL_NOUN",
        r"\b(?:with|at|in|by|as|over|for|on|using|under|against|during|of|from|throughout)\s+(?:full (?:period|sample)|main sample|same (?:period|sample|method|panel|month|day)|baseline (?:model|period|method)|short time window|risk penalty|estimated covariance matrix|sample covariance matrix|rolling window|expanding window|observed (?:sample|period)|original (?:sample|study)|three-month (?:bill|Treasury) rate|ten-year Treasury yield)\b(?![ -]\w+(?:\s+(?:was|is|are|were))?\s*(?:method|model|estimate|value|observations|data|analysis)\b)",
        "grammar",
        "检查特指样本、时段或技术名词前的冠词或限定词。若后面还有中心词，按完整名词短语判断。",
        "review",
    ),
    (
        "GRAM.RATIO",
        r"\b(?:has|had|recorded|reports?|reported|showed|achieved|earned|produced|yields?)\s+(?:annualized\s+)?(?:Sharpe ratio|positive return|negative return|standard deviation|mean return|p[- ]value|confidence interval)\s+of\b",
        "grammar",
        "比率、区间等单数可数名词前可能缺冠词。",
        "review",
    ),
    (
        "GRAM.ACRONYM_ARTICLE",
        r"\b(?:a (?:ETF|ETFs|OLS|SVM|ML|LSTM|F-test|R-squared|MBA)|an (?:U\.S\.|US|UK|European|university|unique|one[- ]\w+|year[- ]\w+))(?=\W|$)",
        "grammar",
        "按实际读音检查冠词，须确认缩写的读法。",
        "review",
    ),
    (
        "GRAM.BOUNDARY",
        r"(?:\b(?:of|from|than|with|for|because|by|the|a|an|to|and|or)\s*[.?!](?=\s|$)|\b[a-z]{2,},[a-z]{2,}\b|\b[A-Za-z]{3,}\.(?=[A-Z][a-z]{2}))",
        "grammar",
        "检查断句、残缺成分或修改后粘连。",
        "review",
    ),
    (
        "LOGIC.INFER",
        r"\b(?:no|not|neither|failed to)\b[^.;!?\n]{0,95}\bsignifican\w*\b[^.;!?\n]{0,90}\b(?:same|equal|equivalent|identical|prove\w*|no effect)\b",
        "logic",
        "未达显著不能直接推断相等或没有效应。",
        "review",
    ),
    (
        "LOGIC.PVALUE",
        r"\b(?:adjusted\s+)?p\s*(?:<=|>=|<|>|≤|≥|=)\s*(?:[−-]\d*\.?\d+|(?:[2-9]\d*|1\d+)(?:\.\d+)?|1\.\d*[1-9]\d*)(?!\d|\.\d)",
        "logic",
        "检查 p 值的有效范围和录入符号。",
        "review",
    ),
    (
        "LOGIC.SCOPE",
        r"\b(?:respectively|the former|the latter|this difference|the same (?:period|group))\b",
        "logic",
        "核对多项对应关系、指代和比较基准。",
        "review",
    ),
    (
        "LOGIC.INFERENCE",
        r"\b(?:insignificant|not (?:statistically )?significant|no significant [a-z-]+|failed to reject)\b[^.?!\n]{0,65}[.?!]\s+(?:therefore|thus|so|this (?:means|proves|shows))\b[^.?!\n]{0,105}\b(?:zero|equal|same|equivalent|identical|no effect|no (?:real )?difference)\b",
        "logic",
        "相邻两句从不显著推出无效或等价。核查是否另有等效性检验或研究设计支持。",
        "review",
    ),
    (
        "LOGIC.PAIRED_P",
        r"\b(?:not\s+)?(?:statistically\s+)?significant\b[^.;?!\r\n]{0,55}\bp\s*(?:<=|>=|<|>|=|≤|≥)\s*(?:0?\.\d+|1(?:\.0+)?)(?!\d)",
        "logic",
        "对照作者写明的显著性水平、检验方向、调整方法和 p 值。不能默认固定阈值。",
        "review",
    ),
]
COMPILED = [
    (a, re.compile(b, re.I if a != "GRAM.BOUNDARY" else 0), c, d, e) for a, b, c, d, e in RULES
]


def locked(text, manual=()):
    found = [(m.start(), m.end()) for m in LOCKED.finditer(text)]
    for part in manual:
        require(
            isinstance(part, dict) and set(part) <= {"start", "text"} and part.get("text"),
            "保护项缺少文字",
        )
        at = exact(text, part["text"], part.get("start"), "保护项")
        found.append((at, at + len(part["text"])))
    return sorted(found)


def intersects(start, end, ranges):
    return any((a < start < b if start == end else a < end and start < b) for a, b in ranges)


def numeric_tokens(s):
    units = {
        "bps": "bp",
        "basis point": "bp",
        "basis points": "bp",
        "percent": "%",
        "percentage points": "pp",
        "percentage point": "pp",
    }
    for m in NUM.finditer(s):
        op = (m["op"] or "").replace(">=", "≥").replace("<=", "≤")
        unit = (m["unit"] or "").lower()
        unit = units.get(unit, unit.rstrip("s"))
        value = m["number"].replace(",", "")
        if len(value) > 120:
            value = value[:120] + "…"
        else:
            value = format(Decimal(value), "f")
            if "." in value:
                value = value.rstrip("0").rstrip(".")
        sign = ((m["before"] or "") + (m["sign"] or "")).replace("−", "-")
        cur = (m["currency"] or "").upper()
        yield op + cur + sign + value + unit


def numbers(s):
    return Counter(numeric_tokens(s))


_FORMS = {}
for _base in (
    "cause",
    "prove",
    "demonstrate",
    "suggest",
    "increase",
    "decrease",
    "fail",
    "reject",
    "support",
    "outperform",
    "underperform",
    "depend",
):
    _FORMS[_base + "s"] = _FORMS[_base + ("d" if _base.endswith("e") else "ed")] = _base
_FORMS.update(
    {
        "rose": "rise",
        "risen": "rise",
        "rises": "rise",
        "falls": "fall",
        "fell": "fall",
        "led": "lead",
        "leads": "lead",
        "implies": "imply",
        "implied": "imply",
    }
)


def force_words(s):
    for match in STRENGTH.finditer(s):
        word = match[0].lower()
        yield _FORMS.get(word, word)


def anchors(s, *, cite_form=False):
    # Preserve order. A bag of numbers misses swapped group assignments.
    return (
        tuple(numeric_tokens(s)),
        tuple(re.findall(r"\d+", s)),
        tuple(force_words(s)),
        len(re.findall(r"n[’']t\b", s, re.I)),
        () if cite_form else tuple(m[0] for m in CITATION.finditer(s)),
        tuple(re.findall(r"[≤≥<>=≠≈±×÷−]", s)),
        tuple(re.findall(r"\b[A-Z][A-Z0-9]{1,}(?:-[A-Z0-9]+)*\b", s)),
    )


def grammar(text, src="", lang="en-US", engine="auto", manual=()):
    protected = locked(text, manual)
    result = []
    for code, regex, family, detail, level in COMPILED:
        for m in regex.finditer(text):
            if level == "article":
                if re.search(r"\bthe\b", m[0], re.I):
                    continue
                level_ = "review"
            else:
                level_ = level
            if code == "GRAM.POSSESSIVE" and re.search(
                r"\bthe\s*$", text[max(0, m.start() - 10) : m.start()], re.I
            ):
                continue
            if code == "GRAM.MODEL_SUBJECT":
                first = m[0].strip().split()
                if first[0].lower() in ("although", "because", "while", "whereas", "when"):
                    first = first[1:]
                if first[0].lower() in {
                    "the",
                    "this",
                    "that",
                    "each",
                    "any",
                    "our",
                    "its",
                    "their",
                    "my",
                    "his",
                    "her",
                    "which",
                    "every",
                    "another",
                    "one",
                    "no",
                    "what",
                    "your",
                }:
                    continue
            if not intersects(*m.span(), protected):
                result.append(
                    dict(
                        code=code,
                        family=family,
                        start=m.start(),
                        end=m.end(),
                        text=m[0],
                        detail=detail,
                        choices=[],
                        level=level_,
                    )
                )
    meta, suggestions = language.lint(text, lang, engine)
    spell = {}
    for hit in suggestions:
        if intersects(hit["start"], hit["end"], protected):
            continue
        if "MORFOLOGIK" in hit["code"] or "SPELL" in hit["code"]:
            spelling = hit["text"]
            if spelling and re.search(r"(?<!\w)" + re.escape(spelling) + r"(?!\w)", src):
                # Still visible in the separate vocabulary check, never auto-correct proper names.
                spell[spelling] = spell.get(spelling, 0) + 1
                continue
        if hit["code"] == "LT.ENGLISH_WORD_REPEAT_BEGINNING_RULE":
            continue
        result.append(hit)
    # Show approximate source evidence, including potential changes to formulas
    # or locked clauses as read-only leads. Never mechanically restore them.
    result.extend(relations.compare(src, text, numeric_tokens))
    meta["shared_vocabulary"] = spell
    return meta, sorted(result, key=lambda x: (x["start"], x["end"], x["code"]))


def contrast(source, draft):
    if not source:
        return []
    ledgers = [
        ("VALUE", numbers),
        ("CITE", lambda s: Counter(m[0] for m in CITATION.finditer(s))),
        ("FORMULA", lambda s: Counter(m[0] for m in LOCKED.finditer(s))),
        ("STRUCTURE", lambda s: Counter(re.findall(r"(?m)^#{1,6}[ \t]+[^\r\n]+", s))),
        ("ACRONYM", lambda s: Counter(re.findall(r"\b[A-Z]{2,}(?:-[A-Z]+)*\b", s))),
    ]
    differences = []
    for label, scan in ledgers:
        before, after = scan(source), scan(draft)
        if before != after:
            differences.append(
                dict(code=label, missing=dict(before - after), extra=dict(after - before))
            )
    for key, regex in RISK_PATTERNS.items():
        a, b = len(regex.findall(source)), len(regex.findall(draft))
        if a != b:
            differences.append(dict(code=key, source_count=a, draft_count=b))
    return differences


def identify(result, text, prefix="F"):
    for i, rec in enumerate(result, 1):
        rec.update(
            id=f"{prefix}{i:04}",
            line=line_col(text, rec["start"]),
            **excerpt(text, rec["start"], rec["end"], 65),
        )
    return result
