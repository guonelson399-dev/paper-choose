"""Use artificial texts and loopback requests. No external account is involved."""

from __future__ import annotations

import base64
import http.client
import io
import json
import tempfile
import threading
import unittest
from pathlib import Path
from zipfile import ZipFile

from samples import DRAFT, SOURCE, core, fixture_review, review, sample_rows

from desktop.documents import unpack
from desktop.server import Internal
from desktop.workbench import Session


def upload(raw, name="稿件.md"):
    if isinstance(raw, str):
        raw = raw.encode("utf-8")
    return {"name": name, "data": base64.b64encode(raw).decode("ascii")}


def pair(s=SOURCE, d=DRAFT):
    return {
        "source": upload(s, "原稿.md"),
        "draft": upload(d, "717.md"),
        "hashes": [core.digest(s), core.digest(d)],
    }


def word(xml):
    data = io.BytesIO()
    with ZipFile(data, "w") as z:
        z.writestr("word/document.xml", xml)
    return upload(data.getvalue(), "文档.docx")


def doc(x):
    return word(
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
        + x
        + "</w:body></w:document>"
    )


class Inputs(unittest.TestCase):
    def test_exact_text_and_unicode(self):
        raw = core.encode("A 🦉\r\n\r\nB\u00a0字\n ", True)
        paper = unpack(upload(raw))
        self.assertEqual(paper.raw, raw)
        self.assertEqual(paper.info()["count"], len(paper.text))
        self.assertFalse(paper.word)
        self.assertEqual(core.encode(paper.text, True), raw)

    def test_reject_invalid_inputs(self):
        for f in (
            upload(""),
            upload("   \t"),
            upload(b"a\x00b"),
            upload(b"\xff"),
            upload("hello", "C:\\a.txt"),
            upload("a", "../1.txt"),
            upload("text", "1.exe"),
            upload("ABC", "unknown.docx"),
            upload("X", "ab\u202etxt.md"),
            {"name": "1.md", "data": "!!"},
            {"name": "1.md", "data": []},
            {"name": "1.md", "data": "WA==", "path": "x"},
        ):
            with self.subTest(f=f), self.assertRaises(ValueError):
                unpack(f)

    def test_word_plain_body(self):
        f = doc(
            "<w:p><w:r><w:t>First</w:t></w:r><w:r><w:t> line</w:t></w:r></w:p>"
            "<w:p><w:r><w:t>A</w:t><w:tab/><w:t>B</w:t><w:br/><w:t>扩展</w:t></w:r></w:p>"
        )
        p = unpack(f)
        self.assertEqual(p.text, "First line\n\nA\tB\n扩展")
        self.assertTrue(p.word)
        self.assertNotEqual(core.digest(p.raw), p.original_hash)

    def test_complex_word_protected(self):
        for tag in [
            "ins",
            "del",
            "fldSimple",
            "oMath",
            "numPr",
            "txbxContent",
            "drawing",
            "sym",
            "footnoteReference",
        ]:
            with self.subTest(tag=tag), self.assertRaises(ValueError):
                unpack(doc(f"<w:p><w:r><w:t>Part</w:t><w:{tag}/></w:r></w:p>"))
        with self.assertRaises(ValueError):
            unpack(word("<!DOCTYPE w><w/>"))


class Workbench(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.shared = self.base / "handoff"
        self.app = Session(self.base, handoff=self.shared, engine="builtin")

    def begin(self, s=SOURCE, d=DRAFT):
        return self.app.handle("review", pair(s, d))

    def handoff(self):
        plan = self.begin()
        msg = self.app.handoff_context(plan["key"])
        shared = Path(msg["folder"])
        case, _, _ = review.load_case(shared / "case")
        self.assertIn(str(shared), msg["message"])
        self.assertNotIn(SOURCE, msg["message"])
        sheet = fixture_review(case, sample_rows())
        file = shared / "review.json"
        file.write_bytes(core.serial(sheet))
        result = review.create_plan(shared / "case", file, shared / "plan")
        return plan, result, shared

    def test_previews_and_identical_cases(self):
        self.assertEqual(
            self.app.handle("inspect", {"file": upload(SOURCE)})["hash"], core.digest(SOURCE)
        )
        for d in [SOURCE, " ".join(SOURCE.split())]:
            with self.assertRaisesRegex(ValueError, "相同"):
                self.begin(SOURCE, d)
        fields = pair()
        fields["hashes"].reverse()
        with self.assertRaisesRegex(ValueError, "不一致"):
            self.app.handle("review", fields)
        self.assertFalse(self.shared.exists())

    def test_machine_plan_is_never_a_full_review(self):
        view = self.begin()
        self.assertEqual(view["type"], "local-screen")
        self.assertEqual(view["engine"], "内置规则")
        self.assertEqual(view["reviewer"], "")
        self.assertEqual(view["checks"], {})
        self.assertFalse(self.shared.exists())
        self.assertEqual([r["category"] for r in view["rows"][:2]], ["grammar", "number"])
        self.assertIn("question", {r["category"] for r in view["rows"]})
        self.assertFalse((self.app.active / "review.json").exists())

    def test_exact_export_crlf_bom(self):
        d = core.encode(DRAFT, True)
        view = self.begin(SOURCE, d)
        out = self.app.export(view["key"], ["P1-001"])
        self.assertEqual(base64.b64decode(out["body"]), d.replace(b"shows", b"show"))
        rec = json.loads(base64.b64decode(out["receipt"]))
        self.assertEqual(rec["audit"]["outside_differences"], 0)
        self.assertTrue(rec["audit"]["reverse_verified"])
        self.assertEqual((self.app.active / "717.txt").read_bytes(), d)
        self.assertEqual((self.app.active / "source.txt").read_bytes(), SOURCE.encode())

    def test_reject_question_unknown_blank_and_duplicate(self):
        v = self.begin()
        for picked in [
            [],
            ["none"],
            ["Q-001"],
            ["P1-all"],
            ["P1-001", "P1-001"],
            ["P1-055"],
            "P1-001",
        ]:
            with self.subTest(picked=picked), self.assertRaises(ValueError):
                self.app.export(v["key"], picked)
        with self.assertRaises(ValueError):
            self.app.export("0" * 64, ["P1-001"])

    def test_postcheck_records_but_never_applies_unselected_grammar(self):
        v = self.begin()
        only_number = [r["id"] for r in v["rows"] if r["category"] == "number"]
        out = self.app.export(v["key"], only_number)
        self.assertIn(b"The results shows", base64.b64decode(out["body"]))
        self.assertTrue(any("shows" in r["text"] for r in out["remaining"]))
        proof = json.loads(base64.b64decode(out["receipt"]))
        self.assertEqual(proof["second_screen"]["issues"][0]["id"], "R0001")
        self.assertEqual(proof["audit"]["outside_differences"], 0)

    def test_session_reset_removes_only_private_copy(self):
        v = self.begin()
        t = Path(self.app.handoff_context(v["key"])["folder"])
        old = self.app.active
        self.assertTrue(old.is_dir())
        self.app.reset()
        self.assertFalse(old.exists())
        self.assertTrue((t / "case" / "717.txt").exists())
        with self.assertRaises(ValueError):
            self.app.export(v["key"], ["P1-001"])

    def test_pair_change_rejects_old_plan(self):
        v = self.begin()
        old = self.app.active
        self.begin(SOURCE, DRAFT + " Another sentence.")
        self.assertFalse(old.exists())
        with self.assertRaises(ValueError):
            self.app.export(v["key"], ["P1-001"])

    def test_tampering_fails_closed(self):
        v = self.begin()
        (self.app.active / "717.txt").write_bytes(b"changed")
        with self.assertRaises(ValueError):
            self.app.export(v["key"], ["P1-001"])

    def test_handoff_return_and_reselect(self):
        old, full, folder = self.handoff()
        self.assertEqual(self.app.sync(old["key"])["next"], full["key"])
        with self.assertRaises(ValueError):
            self.app.use_plan(old["key"], "not-the-same")
        new = self.app.use_plan(old["key"], full["key"])
        self.assertEqual(new["type"], "plan")
        self.assertEqual(len(new["rows"]), 6)
        with self.assertRaises(ValueError):
            self.app.export(old["key"], ["P1-001"])
        out = self.app.export(new["key"], ["P1-001", "P1-002", "P1-003", "P1-004"])
        self.assertEqual(
            base64.b64decode(out["body"]).decode(),
            SOURCE.replace("London", "london").replace("second group", "other group"),
        )
        self.assertEqual(out["outside"], 0)
        self.assertTrue((folder / "plan" / "choose.html").is_file())

    def test_reopen_matching_pair_only(self):
        _, full, shared = self.handoff()
        self.app.reset()
        v = self.begin()
        self.assertEqual(self.app.shared, shared)
        self.assertTrue(v["shared"])
        self.assertEqual(self.app.sync(v["key"])["next"], full["key"])
        self.assertFalse(self.begin(SOURCE, DRAFT + "\n")["shared"])

    def test_unfinished_and_modified_review(self):
        v = self.begin()
        self.app.handoff_context(v["key"])
        self.assertEqual(self.app.sync(v["key"]), {"ready": False})
        self.app.reset()
        _, _, folder = self.handoff()
        (folder / "plan" / "list.md").write_bytes(b"substituted")
        with self.assertRaises(ValueError):
            self.app.sync(v["key"])

    def test_prepositional_object_is_not_the_subject(self):
        for sentence in (
            "One of the funds was closed.",
            "The return of the funds was high.",
            "If this model were correct, the results would hold.",
        ):
            with self.subTest(sentence=sentence):
                v = self.begin(sentence + " Original version.", sentence + " Reworded version.")
                self.assertFalse(any(r["kind"] == "P1" for r in v["rows"]))

    def test_sentence_initial_plural_and_shared_true_error(self):
        for a, b in [
            ("Results were consistent.", "Results was consistent."),
            ("The results shows a decline.", "The results shows a decline."),
        ]:
            v = self.begin(a + " The last line.", b + " The final line.")
            self.assertIn("grammar", [r["category"] for r in v["rows"] if r["kind"] == "P1"])

    def test_swapped_amounts_are_atomic(self):
        a = "Fund A earned 3%, while Fund B earned 5%."
        b = "Fund A earned 5%, while Fund B earned 3%."
        v = self.begin(a, b)
        changes = [r for r in v["rows"] if r["kind"] == "P1"]
        self.assertEqual(len(changes), 1)
        self.assertEqual(len(changes[0]["edits"]), 2)
        out = self.app.export(v["key"], [changes[0]["id"]])
        self.assertEqual(base64.b64decode(out["body"]).decode(), a)

    def test_ambiguous_values_do_not_create_replacements(self):
        v = self.begin("The rate was 12%. The rate was 11%.", "The rate was 21%.")
        self.assertEqual([r["kind"] for r in v["rows"]], ["Q"])

    def test_no_reassignment_when_subjects_change(self):
        v = self.begin(
            "Fund A earned 15%, while Fund B earned 18%.",
            "Fund B earned 15%, while Fund A earned 18%.",
        )
        self.assertFalse(any(r["kind"] != "Q" for r in v["rows"]))

    def test_protected_code_has_no_edits(self):
        v = self.begin("The rate was \x6012%\x60.", "The rate was \x6021%\x60.")
        self.assertFalse(any(r["kind"] != "Q" for r in v["rows"]))

    def test_multiple_grammatical_forms(self):
        for a, b in [
            ("It is an ETF.", "It is a ETF."),
            ("The model shows results.", "The model show results."),
            ("In the Long panel, costs fell.", "In Long panel, costs fell."),
            ("The results show the trend.", "The results shows the trend."),
            ("The models can reduce costs.", "The models can reduces costs."),
            ("The strategy had a Sharpe ratio of 0.73.", "The strategy had Sharpe ratio of 0.73."),
            ("The method used the sample.", "The method used the the sample."),
        ]:
            with self.subTest(sentence=b):
                v = self.begin(a, b)
                picks = [r["id"] for r in v["rows"] if r["category"] == "grammar"]
                self.assertTrue(picks, v)
                self.assertEqual(
                    base64.b64decode(self.app.export(v["key"], picks)["body"]).decode(), a
                )

    def test_no_automatic_edit_for_wording(self):
        v = self.begin("The study involved 12 funds.", "The study included 12 funds.")
        self.assertFalse(any(r["kind"] != "Q" for r in v["rows"]))

    def test_double_negative_unit_and_direction(self):
        a = "Neither difference was significant. Costs were 10 basis points. Income was higher than expenses."
        b = "Neither difference was not significant. Costs were 10%. Income was lower than expenses."
        v = self.begin(a, b)
        picked = [r["id"] for r in v["rows"] if r["kind"] == "P1"]
        self.assertEqual(len(picked), 3)
        self.assertEqual(base64.b64decode(self.app.export(v["key"], picked)["body"]).decode(), a)


class Loopback(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.server = Internal(Session(cls.tmp.name, engine="builtin"))
        cls.t = threading.Thread(target=cls.server.serve_forever, args=(0.08,), daemon=True)
        cls.t.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.t.join(4)
        cls.tmp.cleanup()

    def request(self, path, body=None, **extra):
        server = self.server
        c = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
        headers = {
            "Origin": server.origin,
            "X-Paper-Session": server.token,
            "Content-Type": "application/json",
            **extra,
        }
        try:
            c.request(
                "GET" if body is None else "POST",
                path,
                None if body is None else json.dumps(body),
                headers,
            )
            r = c.getresponse()
            return r.status, r.read(), dict(r.getheaders())
        finally:
            c.close()

    def test_loopback_and_assets_only(self):
        for path in ["/", "/app.js", "/app.css", "/icon.svg"]:
            s, raw, h = self.request(path)
            self.assertTrue(raw and s == 200)
            self.assertIn("connect-src 'self'", h["Content-Security-Policy"])
            self.assertNotIn(self.server.token.encode(), raw)
            self.assertEqual(h["Cache-Control"], "no-store")
        self.assertEqual(self.request("/case/717.txt")[0], 404)

    def test_reject_other_origins_and_sessions(self):
        for params in [
            {"Origin": "https://example.invalid"},
            {"X-Paper-Session": "invalid"},
            {"Host": "other.invalid"},
        ]:
            self.assertEqual(self.request("/resume", {}, **params)[0], 403)

    def test_round_trip_and_reset(self):
        status, raw, _ = self.request("/review", pair())
        self.assertEqual(status, 200)
        view = json.loads(raw)
        resumed = json.loads(self.request("/resume", {})[1])
        self.assertEqual(
            [v["file"] for v in resumed["imports"]], [pair()["source"], pair()["draft"]]
        )
        self.assertEqual(view["key"], resumed["key"])
        status, raw, _ = self.request("/export", {"selected": ["P1-001"], "plan": view["key"]})
        self.assertEqual(status, 200)
        self.assertEqual(
            base64.b64decode(json.loads(raw)["body"]), DRAFT.replace("shows", "show").encode()
        )
        self.assertEqual(self.request("/reset", {})[0], 200)
        self.assertEqual(json.loads(self.request("/resume", {})[1]), {})
