"""Synthetic fixtures for tests. No paper, credential, service or browser required."""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path
from unittest import TestCase

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import manage as manage
from paperchoose import checks as checks
from paperchoose import core, execute, review
from paperchoose import language as language
from paperchoose import metrics as metrics
from paperchoose import patches as patches
from paperchoose import relations as relations

SOURCE = (
    "The results show that Fund X earned 12% in 2025.\r\n\r\n"
    "Risk may fall after trading costs. Neither difference was significant.\r\n"
    "The sample included London. The second group was larger.\r\n"
)
DRAFT = (
    "The results shows that Fund X earned 21% in 2025.\r\n\r\n"
    "Risk will fall after trading costs. This difference was not significant.\r\n"
    "The sample included london. The other group was larger.\r\n"
)


def row(uid, cat, old, new, source, reason="Synthetic fixture with exact input evidence.", **extra):
    op = {"old": old}
    if new is not None:
        op["new"] = new
    return dict(id=uid, category=cat, reason=reason, evidence=source, edits=[op], **extra)


def sample_rows():
    return [
        row(
            "P1-001",
            "grammar",
            "shows",
            "show",
            "The results show",
            "复数主语 results 后接动词原形。",
        ),
        row("P1-002", "number", "21%", "12%", "earned 12% in 2025", "基金收益数字转写错误。"),
        row("P1-003", "strength", "will", "may", "Risk may fall", "原稿只陈述可能性。"),
        row(
            "P1-004",
            "logic",
            "This difference was not significant",
            "Neither difference was significant",
            "Neither difference was significant.",
            "否定范围包括两项差异，主语与谓语需联动。",
        ),
        row(
            "P2-001", "capitalization", "london", "London", "included London", "地名首字母应大写。"
        ),
        row(
            "Q-001",
            "question",
            "other group",
            None,
            "second group",
            "前文提到多个比较组。此处第二组具体指哪一组？",
        ),
    ]


def fixture_review(case, rows):
    # Only for this artificial fixture. Refuse unclassified findings.
    from paperchoose.core import digest

    assert case["hashes"]["717.txt"] in {digest(core.encode(DRAFT, b)) for b in (True, False)}
    sheet = review.worksheet(case["key"], case["units"], case["issues"])
    sheet["reviewer"] = "Synthetic review fixture"
    sheet["units"] = {k: "checked" for k in sheet["units"]}
    sheet["checks"] = {
        "grammar": "检查四句中主谓一致和时态。results 为复数，shows 需更正。",
        "meaning": "核对 12%、2025、可能性及两项差异的否定范围。",
        "cross_section": "结果和样本中的术语一致。分组含义见本轮清单。",
        "minimality": "仅替换所列词语。否定范围需要主谓联动。",
    }
    sheet["items"] = rows
    for flag in case["issues"]:
        t = flag["text"]
        if "21%" in t:
            n = 1
        elif "will" in t:
            n = 2
        elif "difference" in t:
            n = 3
        elif "shows" in t:
            n = 0
        elif "london" in t:
            n = 4
        else:
            raise AssertionError(flag)
        sheet["findings"][flag["id"]] = {"decision": rows[n]["id"], "reason": rows[n]["reason"]}
    return sheet


def signoff(stage):
    assert not stage["issues"], stage["issues"]
    sheet = review.worksheet(stage["key"], stage["units"], stage["issues"], True)
    sheet["reviewer"] = "Synthetic validation fixture"
    sheet["units"] = {k: "checked" for k in sheet["units"]}
    sheet["checks"] = {
        "grammar": "复数 results 后接 show，neither difference 后接 was。",
        "meaning": "确认 12%、may 和两项差异均不显著。",
        "in_context": "修改后主语与否定辖域相符，前后无残缺的标点或接缝。",
        "cross_section": "时间和金额与原稿一致。分组已获澄清。",
        "exact_spans": "核对输出文件中每个选区及前后空白，未选片段一致。",
    }
    return sheet


class Fixture(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "模拟 短文"
        self.root.mkdir()
        self.src = self.root / "source.txt"
        self.dft = self.root / "717.md"
        self.src.write_bytes(SOURCE.encode())
        self.dft.write_bytes(core.encode(DRAFT, True))
        self.cd = self.root / "c"
        self.pd = self.root / "p"
        self.sd = self.root / "s"
        self.fd = self.root / "f"
        self.sfp = self.root / "sheet.json"
        self.chk = self.root / "check.json"

    def submit(self, with_q=True):
        self.case = review.create_case(self.src, self.dft, "Sample", self.cd, engine="builtin")
        rows = sample_rows()
        if not with_q:
            rows[-1] = row(
                "P1-005",
                "reference",
                "other group",
                "second group",
                "second group",
                parent="Q-001",
                answer="作者确认此处为第二组。",
            )
        self.sheet = fixture_review(self.case, rows)
        self.sfp.write_bytes(core.serial(self.sheet))
        self.plan = review.create_plan(self.cd, self.sfp, self.pd)
        return self.plan

    def preview(self, *tokens):
        self.stage = execute.prepare(self.cd, self.pd, self.sd, list(tokens), self.plan["key"])
        return self.stage

    def deliver(self):
        self.submit(False)
        self.preview("P1-all", "P2-all")
        self.chk.write_bytes(core.serial(signoff(self.stage)))
        return execute.finish(self.cd, self.pd, self.sd, self.fd, check=self.chk)
