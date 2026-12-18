import random
from unittest import TestCase

from samples import DRAFT, SOURCE, Fixture, checks, core, language, patches, review, row


class Boundaries(TestCase):
    def test_strict_offsets_and_unique_substrings(self):
        for needle in ("it", "", "missing"):
            with self.assertRaises(core.ReviewError):
                core.exact("it it", needle)
        self.assertEqual(core.exact("it it", "it", 3), 3)
        with self.assertRaises(core.ReviewError):
            core.exact("aaa", "aa")
        for start in (1.0, False, -1, 4):
            with self.assertRaises(core.ReviewError):
                core.exact("abc", "", start)

    def test_units_form_a_partition_including_long_paragraphs(self):
        for s in (
            "a" * 2399 + "\r\n" + "é " * 800,
            "😀\r\n" * 3456,
            DRAFT,
            "a" * 30000,
            "hello. " * 1234 + "\r\n\r\nmore",
        ):
            spans = list(core.spans(s))
            self.assertEqual("".join(s[a:b] for a, b in spans), s)
            for a, b in spans:
                self.assertTrue(0 < b - a <= 2400)
                self.assertNotEqual(s[b - 1 : b + 1], "\r\n")

    def test_full_fidelity_on_many_independent_edits(self):
        rng = random.Random(8491)
        alphabet = list("abxy012 净値。☁😄\n\r\t%,") + ["\u0301", "\u00a0", "\u200d"]
        for _ in range(350):
            text = "α" + "".join(rng.choices(alphabet, k=rng.randint(2, 512))) + "Ω"
            ops = []
            edges = sorted(
                rng.sample(range(1, len(text)), 2 * rng.randint(1, min(15, (len(text) - 1) // 2)))
            )
            for i, (a, b) in enumerate(zip(edges[::2], edges[1::2], strict=True)):
                if rng.choice([False, False, True]):
                    b = a
                ops.append(
                    dict(
                        id=str(i),
                        start=a,
                        end=b,
                        old=text[a:b],
                        new="".join(rng.choices(alphabet, k=rng.randint(0, 15))),
                    )
                )
            out, proof = patches.render(text, ops)
            expect = text
            for p in reversed(ops):
                expect = expect[: p["start"]] + p["new"] + expect[p["end"] :]
            self.assertEqual(out, expect)
            self.assertEqual(proof["matched"], len(ops))
            self.assertEqual(
                proof["unchanged_codepoints"], len(text) - sum(len(p["old"]) for p in ops)
            )
            for bom in (True, False):
                self.assertEqual(core.text_from(core.encode(out, bom)), (out, bom))
            with self.assertRaises(core.ReviewError):
                patches.verify_spans(text, out + " ", ops)

    def test_multi_edit_atomic(self):
        text = "This funds returns little."
        item = row("P1-1", "grammar", "This", "These", "These funds return little.")
        item["edits"].append({"old": "returns", "new": "return"})
        rows = patches.compile_rows([item], text, item["evidence"], "A")
        revised, audit = patches.render(text, patches.flatten(rows, ["P1-1"]))
        self.assertEqual(revised, item["evidence"])
        self.assertEqual(audit["matched"], 2)
        self.assertEqual(patches.flatten(rows, []), [])

    def test_conflicting_items(self):
        for first, second in (("shows", "show"), ("ows", "shows"), ("shows", "shows")):
            rows = [
                row("P1-1", "meaning", first, "x", SOURCE),
                row("P1-2", "meaning", second, "b", SOURCE),
            ]
            with self.assertRaisesRegex(core.ReviewError, "重叠"):
                patches.compile_rows(rows, DRAFT, SOURCE, "A")
        for pos in (0, 5):
            item = row("P1-1", "omission", "", "A", SOURCE)
            item["edits"] = [dict(old="", start=pos, new=n) for n in "xy"]
            with self.assertRaises(core.ReviewError):
                patches.compile_rows([item], DRAFT, SOURCE, "A")

    def test_at_same_offset_insertion_precedes_replacement(self):
        ops = [
            {"id": "X", "start": 1, "end": 1, "old": "", "new": " ABC "},
            {"id": "Y", "start": 1, "end": 2, "old": "o", "new": "!"},
            {"id": "Z", "start": 2, "end": 3, "old": "?", "new": ""},
        ]
        revised, proof = patches.render("So?", ops)
        self.assertEqual(revised, "S ABC !")
        self.assertTrue(proof["reverse_verified"])

    def test_no_crlf_split(self):
        for t in ("\r", "\n"):
            item = row("P1-1", "meaning", t, "", "a")
            with self.assertRaisesRegex(core.ReviewError, "CRLF"):
                patches.compile_rows([item], "a\r\nb", "a", "A")

    def test_noop_mixed_identifiers_and_invalid_anchors(self):
        for bad in (
            row("P1-1", "grammar", "shows", "shows", SOURCE),
            row("B-P1-1", "grammar", "shows", "show", SOURCE),
            row("P2-1", "grammar", "shows", "show", SOURCE),
            row("Q-1", "question", "shows", "show", SOURCE),
            row("P1-all", "grammar", "shows", "show", SOURCE),
            row("P1-1", "grammar", "shows", "show", "missing source"),
            row("P1-1", "grammar", "shows", "TODO", SOURCE),
            row("P1-1", "grammar", "shows", "show", SOURCE, parent="Q-2"),
        ):
            with self.assertRaises(core.ReviewError):
                patches.compile_rows([bad], DRAFT, SOURCE, "A")

    def test_reject_confused_approval(self):
        rows = [dict(id="P1-01", kind="P1"), dict(id="P2-01", kind="P2"), dict(id="Q-01", kind="Q")]
        for tok in (
            [],
            ["none", "P1-01"],
            ["P1-01", "P1-01"],
            ["P1-all", "P1-01"],
            ["Q-01"],
            ["P1"],
            ["all"],
            ["P1-1"],
            [None],
            ["P1-01 ", "none"],
        ):
            with self.assertRaises(core.ReviewError):
                patches.expand(rows, tok)
        self.assertEqual(patches.expand(rows, ["P1-all", "P2-all"]), ["P1-01", "P2-01"])

    def test_code_math_manual_and_amounts(self):
        ticks = chr(96)
        examples = [
            "$x_t = 3$",
            r"\(a + b\)",
            r"\[3 x\]",
            r"\sqrt{12}",
            r"\frac{2}{3}",
            r"\begin{align}a=b\end{align}",
            ticks + "x" + ticks,
            ticks * 3 + "python\r\nrisk = 3\r\n" + ticks * 3,
            "√12",
            "[[FORMULA1]]",
            "$$a + b$$",
        ]
        for s in examples:
            with self.subTest(s=s):
                self.assertTrue(checks.locked(s))
                item = row("P1-1", "meaning", s, "WRONG", "a")
                with self.assertRaisesRegex(core.ReviewError, "公式"):
                    patches.compile_rows([item], s, "a", "A")
        self.assertEqual(checks.locked("Pay $1,000 and then $5,300. 3% at HK$12.30 and US$55."), [])
        with self.assertRaisesRegex(core.ReviewError, "作者锁定"):
            patches.compile_rows(
                [row("P1-1", "number", "21%", "12%", SOURCE)], DRAFT, SOURCE, "A", [{"text": "21%"}]
            )

    def test_nonzero_offsets_translate_java(self):
        source = "🪙重要\r\nThe papers is fine.\rNext"
        norm, bounds = language.normalized_input(source)
        i = norm.index("is fine")
        pos = len(norm[:i].encode("utf-16-le")) // 2
        hit = {
            "offset": pos,
            "length": 2,
            "message": "agreement",
            "replacements": [{"value": "are"}],
            "context": dict(text=norm, offset=pos, length=2),
            "rule": {"id": "TEST", "category": {"id": "GRAMMAR"}},
        }
        result = language.parse_matches(source, norm, bounds, {"matches": [hit]})[0]
        self.assertEqual(result["start"], source.index("is fine"))
        self.assertEqual(result["text"], "is")
        for p in (1, pos - 2, 999, -1):
            with self.assertRaises(core.ReviewError):
                language.parse_matches(source, norm, bounds, {"matches": [dict(hit, offset=p)]})


class Files(Fixture):
    def test_bad_json(self):
        file = self.root / "r.json"
        for raw in (
            '{"key":1,"key":2}',
            '{"key":"\\uD800"}',
            '{"key":NaN}',
            '{"key":1e900}',
            "???",
        ):
            file.write_bytes(raw.encode())
            with self.assertRaises(ValueError):
                core.read_json(file)

    def test_no_partial_output_on_failure(self):
        with self.assertRaises(RuntimeError):
            with core.fresh_dir(self.fd) as tmp:
                (tmp / "partial").write_text("gone", encoding="utf-8")
                raise RuntimeError("interrupted")
        self.assertFalse(self.fd.exists())
        self.assertFalse(list(self.root.glob("*.pc-lock")))
        self.assertFalse(list(self.root.glob(".pc-*")))
        with core.fresh_dir(self.fd) as tmp:
            with self.assertRaises(FileExistsError):
                with core.fresh_dir(self.fd):
                    self.fail()

    def test_manual_lock_shifts(self):
        from samples import execute, fixture_review, sample_rows

        lock = self.root / "lock.json"
        lock.write_bytes(core.serial([{"text": "in 2025", "start": DRAFT.index("in 2025")}]))
        case = review.create_case(
            self.src, self.dft, "Sample", self.cd, protections=lock, engine="builtin"
        )
        self.sfp.write_bytes(core.serial(fixture_review(case, sample_rows())))
        plan = review.create_plan(self.cd, self.sfp, self.pd)
        st = execute.prepare(self.cd, self.pd, self.sd, ["P1-all"], plan["key"])
        self.assertEqual(st["audit"]["matched"], 4)

    def receipt(self):
        table = []
        src, draft = "", ""
        for n, (a, b) in enumerate([("Alpha \n", "I\n\nII"), ("Final", "End.")], 1):
            uid = f"A{n:02}"
            src += a
            draft += ("\n\n" if n > 1 else "") + b
            table.append(
                dict(id=uid, paper="A", number=n, input=a, len=len(a), inputHash=core.digest(a))
            )
            resp = dict(
                id=uid,
                paper="A",
                number=n,
                output=b,
                editorVerified=True,
                count=len(a),
                inputHash=core.digest(a),
                outputHash=core.digest(b),
                outputLength=len(b),
            )
            (self.root / (uid + ".json")).write_bytes(core.serial(resp))
        (self.root / "segments.json").write_bytes(core.serial(table))
        return src, draft, table

    def test_segmentation_with_internal_blank_lines(self):
        a, b, _ = self.receipt()
        res = core.intake_717(self.root, "A", a, b)
        self.assertEqual(len(res), 2)
        self.assertEqual(res[0]["draft"], [0, 5])
        for x, y in ((a, b[:-1]), (a, b + " "), (a, b.replace("\n\n", "\n")), (a + "x", b)):
            with self.assertRaises(core.ReviewError):
                core.intake_717(self.root, "A", x, y)

    def test_receipt_rejects_mixed_batches(self):
        a, b, table = self.receipt()
        for rows in (table[::-1], table[:1], table + table):
            (self.root / "segments.json").write_bytes(core.serial(rows))
            with self.assertRaises(core.ReviewError):
                core.intake_717(self.root, "A", a, b)
        a, b, table = self.receipt()
        entry = self.root / "A01.json"
        response = core.read_json(entry)
        for k, v in (
            ("paper", "B"),
            ("number", 2),
            ("count", 0),
            ("id", "A02"),
            ("editorVerified", False),
            ("output", "Other"),
            ("outputHash", ""),
            ("inputHash", ""),
            ("outputLength", 4),
        ):
            entry.write_bytes(core.serial(dict(response, **{k: v})))
            with self.assertRaises(core.ReviewError):
                core.intake_717(self.root, "A", a, b)
