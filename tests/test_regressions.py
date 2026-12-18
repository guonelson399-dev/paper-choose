"""Cases found by hands-on use of the offline review flow."""

import json
from unittest import TestCase
from unittest.mock import patch

from samples import (
    DRAFT,
    SOURCE,
    Fixture,
    checks,
    core,
    execute,
    language,
    patches,
    relations,
    review,
    row,
)


class SignalRegressions(TestCase):
    def test_fee_order_and_value_can_change_simultaneously(self):
        a = "At a fee of 10 basis points, the first fund retained 14% and the second retained 9%."
        b = "At a fee of 10%, the first fund retained 9% and the second retained 14%."
        hit = relations.compare(a, b, checks.numeric_tokens)[0]
        for tag in ("数值、符号或单位", "数字与组别顺序"):
            self.assertIn(tag, hit["detail"])

    def test_hedge_after_suggest_and_extent(self):
        a = "The results suggest that fees may explain part of the gap."
        b = "The results suggests that fees explain the entire gap."
        hit = relations.compare(a, b, checks.numeric_tokens)[0]
        self.assertIn("可能性", hit["detail"])
        self.assertIn("范围与份额", hit["detail"])

    def test_referent_now_assigned(self):
        a = "The editor told the student that she would check the figures."
        b = "The editor told the student that the student would check the figures."
        self.assertIn("代词", relations.compare(a, b, checks.numeric_tokens)[0]["detail"])

    def test_technical_article_rules(self):
        for sentence, code in [
            ("HAR model is used to predict volatility.", "GRAM.MODEL_SUBJECT"),
            ("While PPO agent was trained, costs were fixed.", "GRAM.MODEL_SUBJECT"),
            ("I bought a ETF.", "GRAM.ACRONYM_ARTICLE"),
            ("We measured sales over full period.", "GRAM.TECHNICAL_NOUN"),
            ("The fund had Sharpe ratio of 0.7.", "GRAM.RATIO"),
            ("The estimate was significant (p = .041).", "LOGIC.PAIRED_P"),
            ("The effect was not significant. Thus the groups were equal.", "LOGIC.INFERENCE"),
        ]:
            with self.subTest(sentence=sentence):
                self.assertIn(
                    code, [f["code"] for f in checks.grammar(sentence, engine="builtin")[1]]
                )
        for sentence in (
            "Our model is specified.",
            "We used an ETF.",
            "The fund had a Sharpe ratio of 0.7.",
            "The previous year's returns fell.",
            "We measured sales over the full period.",
        ):
            self.assertFalse(checks.grammar(sentence, engine="builtin")[1])

    def test_protected_text_stays_out_of_grammar_rules(self):
        s = "The models is sufficient."
        self.assertTrue(checks.grammar(s, engine="builtin")[1])
        self.assertFalse(checks.grammar(s, engine="builtin", manual=[{"text": s}])[1])

    def test_language_exceptions_are_visible_and_no_fallback(self):
        with patch.object(language, "binaries", return_value=("not-a-java", "no-file")):
            with patch.object(language.subprocess, "run", side_effect=OSError("no process")):
                with self.assertRaisesRegex(core.ReviewError, "未完成"):
                    language.lint("A short document.", mode="auto")

    def test_externally_selected_dialect_and_provider(self):
        raw = {
            "language": {"code": "en-GB"},
            "matches": [],
            "software": {"version": "6.6", "buildDate": "2025-03"},
        }
        text = "These are short sentences.\r\nThis is London."
        with patch.object(language, "binaries", return_value=("offline-java", "lt.jar")):
            with patch.object(language.subprocess, "run") as launch:
                launch.return_value.returncode = 0
                launch.return_value.stdout = json.dumps(raw).encode()
                meta, issues = language.lint(text, lang="en-GB", mode="local")
                self.assertFalse(issues)
                self.assertEqual(meta["checked"], core.digest(text))
                self.assertIn("en-GB", launch.call_args.args[0])
                self.assertNotIn(text, " ".join(launch.call_args.args[0]))
                self.assertEqual(
                    launch.call_args.kwargs["input"], text.replace("\r\n", "\n").encode()
                )
                with self.assertRaisesRegex(core.ReviewError, "错误语种"):
                    language.lint(text, lang="en-US", mode="local")
                raw["warnings"] = {"incompleteResults": True}
                launch.return_value.stdout = json.dumps(raw).encode()
                with self.assertRaisesRegex(core.ReviewError, "不完整"):
                    language.lint(text, lang="en-GB", mode="auto")

    def test_acronym_case_needs_source(self):
        s = "Investors chose an etf."
        a = "Investors chose an ETF."
        self.assertTrue(
            patches.compile_rows([row("P2-1", "capitalization", "etf", "ETF", a)], s, a, "P")
        )
        with self.assertRaises(core.ReviewError):
            patches.compile_rows([row("P2-1", "capitalization", "etf", "ETF", s)], s, s, "P")

    def test_unambiguous_numeric_ids(self):
        items = [
            row("A-P1-001", "grammar", "shows", "show", SOURCE),
            row("P1-1", "number", "21%", "12%", SOURCE),
        ]
        with self.assertRaisesRegex(core.ReviewError, "易混淆"):
            patches.compile_rows(items, DRAFT, SOURCE, "A")

    def test_semantic_academic_notation_cannot_slip_through(self):
        for old, new in ((">", "<"), ("≥", "≤"), ("×", "÷")):
            text = f"Let x {old} y."
            with self.assertRaises(core.ReviewError):
                patches.compile_rows([row("P1-1", "grammar", old, new, text)], text, text, "A")

    def test_readable_context_for_regular_and_long_sentences(self):
        txt = "Read this. We assess U.S. stocks with a price of 3.14. Check once."
        item = row("P1-1", "meaning", "stocks", "bonds", txt)
        op = patches.compile_rows([item], txt, txt, "X")[0]["edits"][0]
        self.assertEqual(
            op["left"] + op["old"] + op["right"], "We assess U.S. stocks with a price of 3.14."
        )
        long = "prefix " * 100 + "stocks" + " suffix" * 100 + "."
        op = patches.compile_rows([item], long, txt, "X")[0]["edits"][0]
        self.assertTrue(op["cut_left"] and op["cut_right"])
        self.assertIn(op["left"] + op["old"] + op["right"], long)

    def test_coverage_includes_batch_separators(self):
        text = "A\n\nB\n\nC"
        registry = [{"name": "1", "draft": [0, 1]}, {"name": "2", "draft": [3, 7]}]
        units = review.units(text, "draft", registry)
        self.assertEqual("".join(text[u["start"] : u["end"]] for u in units), text)
        with self.assertRaises(core.ReviewError):
            review.units("AXXB\n\nC", "draft", registry)

    def test_no_naive_split_on_source_references(self):
        s = "Long et al. (2021) cited 5.5%. Lee came next."
        self.assertEqual(
            [v for i, v in relations.sentences(s)],
            ["Long et al. (2021) cited 5.5%.", "Lee came next."],
        )

    def test_numeric_ledger_never_rounds(self):
        self.assertNotEqual(checks.numbers("-0.040001%"), checks.numbers("-0.040000%"))
        self.assertNotEqual(checks.numbers("3 years"), checks.numbers("3 months"))
        self.assertNotEqual(checks.numbers("HK$500"), checks.numbers("US$500"))


class ArtifactRegressions(Fixture):
    def test_html_does_not_interpret_manuscript_markup(self):
        self.submit()
        self.sheet["items"][0]["reason"] = (
            "原句里有 </script><img src='never-load'> & <script> tags."
        )
        plan = review.compile_plan(self.case, SOURCE, DRAFT, self.sheet)
        from paperchoose.display import plan_files

        html = plan_files(plan)["choose.html"].decode()
        self.assertNotIn("<img src='never-load'>", html)
        self.assertIn(r"\u003c/script\u003e", html)
        self.assertNotIn("innerHTML", html)
        self.assertIn("connect-src 'none'", html)
        self.assertEqual(html.count("</script>"), 2)

    def test_batch_choices_have_no_implicit_web_expansion(self):
        plan = self.submit()
        for choice in (["P1-all"], ["P2-all"], ["apply none"], ["none", "P1-002"], [{}]):
            with self.assertRaises(core.ReviewError):
                execute.choose(plan, selection={"plan": plan["key"], "selected": choice})

    def test_unselected_and_unsigned_remain_different_states(self):
        self.submit(False)
        stage = self.preview("P1-all", "P2-all")
        record = execute.finish(self.cd, self.pd, self.sd, self.fd, exact=True)
        self.assertIsNone(record["signoff"])
        self.assertTrue(record["filename"].endswith("_selected.md"))
        self.assertEqual(stage["audit"]["remaining"]["P1"], [])

    def test_whitespace_only_change_not_proof_of_processing(self):
        self.src.write_bytes(b"Sample\n\ntext.")
        self.dft.write_bytes(b"  Sample text.   ")
        case = review.create_case(self.src, self.dft, "X", self.cd, engine="builtin")
        self.assertIn("SAME", [i["id"] for i in case["issues"]])

    def test_missing_evidence_incomplete_seal(self):
        self.submit()
        self.preview("P1-all")
        stage = core.read_json(self.sd / "stage.json")
        stage["audit"]["selected_count"] = 22
        (self.sd / "stage.json").write_bytes(core.serial(stage))
        with self.assertRaisesRegex(core.ReviewError, "已改变"):
            execute.finish(self.cd, self.pd, self.sd, self.fd, exact=True)
