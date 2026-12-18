from unittest import TestCase
from unittest.mock import patch

from samples import (
    DRAFT,
    SOURCE,
    checks,
    core,
    language,
    patches,
    relations,
    review,
    row,
)


def apply(text, old, new):
    i = text.index(old)
    out, audit = patches.render(text, [dict(id="T", start=i, end=i + len(old), old=old, new=new)])
    return patches.breaks(text, out, audit)


class ReviewQuality(TestCase):
    def test_double_negative_at_join_is_rejected(self):
        blocked = apply(
            "This difference was not significant.", "This difference", "Neither difference"
        )
        self.assertEqual(blocked[0][0], "NEG.DOUBLE")
        self.assertFalse(
            apply(
                "This difference was not significant.",
                "This difference was not significant",
                "Neither difference was significant",
            )
        )
        bad = row(
            "P1-2",
            "logic",
            "This difference",
            "Neither difference",
            "Neither difference was significant.",
        )
        with self.assertRaisesRegex(core.ReviewError, "NEG.DOUBLE"):
            review.preflight(DRAFT, patches.compile_rows([bad], DRAFT, SOURCE, "A"))

    def test_preexisting_and_moved_error_are_not_confused(self):
        bad = "Neither difference was not significant."
        other = "This difference was not significant."
        t = bad + " " + other
        self.assertFalse(apply("X " + t, "X", "Paragraph"))
        first = "Neither difference was significant."
        second = bad
        ops = [
            dict(id="a", start=0, end=len(bad), old=bad, new=first),
            dict(id="b", start=len(bad) + 1, end=len(t), old=other, new=second),
        ]
        out, proof = patches.render(t, ops)
        self.assertIn("NEG.DOUBLE", [x[0] for x in patches.breaks(t, out, proof)])

    def test_word_join_guards(self):
        self.assertTrue(apply("We found results.", " found ", ""))
        self.assertTrue(apply("We found results.", " ", ""))
        self.assertTrue(apply("We found results.", "found ", "found"))
        self.assertFalse(apply("We found results.", "found", "reported"))
        self.assertFalse(apply("This is a low-cost fund.", "-", ""))
        for ending in ("s", "es", "ed", "ing"):
            ops = [dict(id="insert", start=4, end=4, old="", new=ending)]
            new, audit = patches.render("test.", ops)
            self.assertFalse(patches.breaks("test.", new, audit))

    def test_prevent_new_grammar_errors(self):
        for text, old, new, code in (
            ("The results show a gain.", "show", "shows", "GRAM.FINITE"),
            ("The results show a gain.", "results", "the results", "GRAM.DET"),
            ("Returns could improve.", "improve", "improves", "GRAM.AUXILIARY"),
        ):
            self.assertIn(code, [r[0] for r in apply(text, old, new)])

    def test_confirmed_grammar_cannot_be_moved_to_p2(self):
        for code in ("grammar", "capitalization", "name_form", "technical"):
            item = row("P2-01", code, "shows", "show", SOURCE, "修复主谓一致")
            with self.assertRaises(core.ReviewError):
                patches.compile_rows([item], DRAFT, SOURCE, "A")

    def test_no_form_change_disguised_as_capitalization(self):
        for category in ("capitalization", "hyphen", "citation_form"):
            bad = row("P2-001", category, "Risk", "Uncertainty", SOURCE)
            with self.assertRaises(core.ReviewError):
                patches.compile_rows([bad], DRAFT, SOURCE, "A")

    def test_grammar_claim_lock_even_for_partial_tokens(self):
        for text, old, new in (
            ("Yield was −1.2%.", "−", ""),
            ("p < .05.", "<", ">"),
            ("Sales will grow.", "will", "may"),
            ("Sales cannot grow.", "not", ""),
            ("Earnings were 3% and 9%.", "3% and 9%", "9% and 3%"),
            ("A result of 0.25 is below .5.", "below", "above"),
            ("Fees of 10 bps.", "bps", "%"),
            ("We report USD net gains.", "net", "gross"),
            ("A trial with 42 seeds.", "4", "1"),
            ("Cash was $1,000.", "$", "£"),
            ("A study (Wu, 2021).", "Wu", "Li"),
            ("H3 passed.", "3", "4"),
            ("We underperformed.", "under", "out"),
            ("The results did not fall.", " not", ""),
            ("Could the price rise?", "Could", "Must"),
        ):
            with self.subTest(old=old):
                with self.assertRaises(core.ReviewError):
                    patches.compile_rows([row("P1-1", "grammar", old, new, text)], text, text, "A")

    def test_inflection_not_claim_strength(self):
        for old, new in (
            ("suggests", "suggest"),
            ("increases", "increase"),
            ("leads", "lead"),
            ("show", "shows"),
            ("reports", "report"),
            ("rejects", "reject"),
        ):
            txt = "The results " + old + " a difference."
            self.assertTrue(
                patches.compile_rows([row("P1-2", "grammar", old, new, txt)], txt, txt, "A")
            )

    def test_claim_risks_with_same_count_or_identifiers(self):
        for before, after, why in (
            ("Fund X outperformed Fund Y.", "Fund Y outperformed Fund X.", "主客体"),
            ("T outperformed 1/N.", "1/N outperformed T.", "主客体"),
            ("A paid B.", "B paid A.", "主客体"),
            ("A paid B 5%.", "B paid A 5%.", "主客体"),
            (
                "We used 11 items in A and 24 in B.",
                "We used 24 items in A and 11 in B.",
                "数字与组别",
            ),
            (
                "The rates for Alpha and Beta were 1% and 3%.",
                "The rates for Beta and Alpha were 1% and 3%.",
                "数值归属",
            ),
            (
                "High fees were associated with lower returns.",
                "High fees caused lower returns.",
                "因果断言",
            ),
            ("The policy could reduce costs.", "The policy will reduce costs.", "可能性"),
            ("Fund sales rose before March.", "Fund sales rose after March.", "时间顺序"),
            ("Net returns fell in May.", "Gross returns fell in May.", "成本口径"),
            ("The policy did not affect returns.", "The policy affected returns.", "否定范围"),
            ("The gap was higher in April.", "The gap was lower in April.", "比较方向"),
            ("Only stable prices matter.", "Stable prices matter.", "适用条件"),
            ("The trial had 3 seeds.", "The trial had 2 seeds.", "数值、符号或单位"),
        ):
            with self.subTest(before=before):
                matches = relations.compare(before, after, checks.numeric_tokens)
                self.assertTrue(matches)
                self.assertIn(why, matches[0]["detail"])
                self.assertEqual(matches[0]["source_text"], before)
                self.assertEqual(matches[0]["text"], after)

    def test_equal_hedges_and_equivalent_numeric_formats(self):
        self.assertFalse(
            relations.compare("Fees may fall.", "Fees might fall.", checks.numeric_tokens)
        )
        self.assertEqual(
            checks.numbers("0.300 percent and 12 basis points, $1,000."),
            checks.numbers(".30% and 12 bps, $1000.00."),
        )
        self.assertEqual(checks.numbers("−$1.5"), checks.numbers("$-1.5"))
        self.assertNotEqual(checks.numbers("45%"), checks.numbers("45 percentage points"))
        self.assertNotEqual(checks.numbers("5.00%"), checks.numbers("-5.00%"))

    def test_grammar_and_logic_signals(self):
        for txt, expected in (
            ("The results shows it.", "GRAM.PLURAL"),
            ("The paper show the findings.", "GRAM.SINGULAR"),
            ("We used an study.", "GRAM.ARTICLE"),
            ("There is an evidence.", "GRAM.UNCOUNTABLE"),
            ("A results follows.", "GRAM.NUMBER"),
            ("We can uses it.", "GRAM.MODAL"),
            ("I can see the the issue.", "GRAM.REPEAT"),
            ("In Wide panel, it rose.", "GRAM.GAP"),
            ("Neither A or B came.", "GRAM.PAIR"),
            ("There was no significant difference, proving they were equal.", "LOGIC.INFER"),
            ("We obtained p = -0.1.", "LOGIC.PVALUE"),
            ("p < 1.2.", "LOGIC.PVALUE"),
            ("p = 12.", "LOGIC.PVALUE"),
            ("The former performed better.", "LOGIC.SCOPE"),
        ):
            with self.subTest(txt=txt):
                issues = checks.grammar(txt, engine="builtin")[1]
                self.assertIn(expected, [x["code"] for x in issues])
                self.assertTrue(all(x["text"] == txt[x["start"] : x["end"]] for x in issues))
        for text in (
            "p < .05.",
            "p = 1.0.",
            "Returns in the Wide panel were higher.",
            "We know that investors disagree.",
            "The results show it.",
        ):
            self.assertFalse(checks.grammar(text, engine="builtin")[1])

    def test_shared_names_not_auto_replaced_or_suppressed_entirely(self):
        name = "Pseudonymus"
        hit = dict(
            code="LT.MORFOLOGIK_RULE_EN_US",
            start=0,
            end=len(name),
            text=name,
            detail="typo",
            family="usage",
            level="review",
            choices=["Pseudonyms"],
        )
        with patch.object(language, "lint", return_value=({"engine": "mock"}, [hit])):
            meta, flags = checks.grammar(name, name)
            self.assertEqual(meta["shared_vocabulary"], {name: 1})
            self.assertFalse(flags)
            self.assertEqual(checks.grammar(name, "Surname")[1][0]["text"], name)

    def test_missing_provider_consistent(self):
        with patch.object(language, "binaries", return_value=None):
            self.assertFalse(language.lint("Some text.")[0]["local_grammar"])
            with self.assertRaises(core.ReviewError):
                language.lint("Some text.", mode="local")
            with self.assertRaises(core.ReviewError):
                language.lint("Some text.", mode="network")
