"""Only explicit current-session inputs and selections reach the review engine."""

from __future__ import annotations

import base64
import datetime
import secrets
import shutil
import tempfile
from pathlib import Path

from paperchoose import checks, execute, review
from paperchoose.core import (
    canonical,
    check_key,
    digest,
    fresh_dir,
    read_json,
    require,
    same_wording,
    schema,
    serial,
)

from .documents import unpack
from .screen import comparison_table, make_screen


def default_handoff():
    return Path.home() / "Documents" / "Codex" / "PaperChoose"


def encode_bytes(raw):
    return base64.b64encode(raw).decode("ascii")


def compare(source, draft, folder, engine="auto"):
    require(
        not same_wording(source.text, draft.text), "两稿内容相同或仅空白不同，请检查 717 返回稿。"
    )
    with tempfile.TemporaryDirectory(prefix="pc-input-", dir=folder.parent) as d:
        # Browser file names are display labels only.
        src = Path(d) / (
            "original.md" if source.name.lower().endswith((".md", ".markdown")) else "original.txt"
        )
        other = Path(d) / (
            "717.md" if draft.name.lower().endswith((".md", ".markdown")) else "717.txt"
        )
        src.write_bytes(source.raw)
        other.write_bytes(draft.raw)
        case = review.create_case(src, other, "Paper", folder, engine=engine)
    return case, make_screen(case, source.text, draft.text)


def label_info(source, draft):
    return {
        k: {
            "name": d.name,
            "original_sha256": d.original_hash,
            "text_sha256": digest(d.raw),
            "word_conversion": d.word,
        }
        for k, d in [("source", source), ("draft", draft)]
    }


class Session:
    def __init__(self, root, *, handoff=None, engine="auto"):
        self.root = Path(root)
        self.handoff = Path(handoff) if handoff else default_handoff()
        self.engine = engine
        self.active = None
        self.shared = None
        self.meta = {}
        self.plan = None
        self.imports = []

    def start(self, source, draft):
        with tempfile.TemporaryDirectory(dir=self.root, prefix="pc-pair-") as tmp:
            _case, screen = compare(source, draft, Path(tmp) / "case", self.engine)
            key = secrets.token_hex(12)
            target = self.root / key
            (Path(tmp) / "case").rename(target)
        old = self.active
        self.active = target
        self.meta = label_info(source, draft)
        self.imports = []
        self.plan = screen
        self.shared = self.locate_handoff()
        if old:
            self._remove(old)
        return self.view()

    def pair_tag(self):
        return digest(canonical([self.plan["case_key"], self.meta]))[:20]

    def locate_handoff(self):
        """Reopen only explicit handoffs for the same byte-for-byte pair."""
        if not self.handoff.is_dir():
            return None
        for p in sorted(self.handoff.glob("*-" + self.pair_tag()), reverse=True):
            try:
                if p.resolve() != p.absolute() or not p.is_dir():
                    continue
                if (p / "inputs.json").resolve().parent != p or read_json(
                    p / "inputs.json"
                ) != self.meta:
                    continue
                if (p / "case").resolve().parent != p:
                    continue
                stored, _, _ = review.load_case(p / "case")
                if stored["key"] == self.plan["case_key"]:
                    return p
            except (ValueError, OSError, KeyError, TypeError):
                continue
        return None

    def _remove(self, path):
        # Only a private, freshly generated case folder owned by this process.
        require(
            path.resolve().parent == self.root.resolve()
            and path.name.isalnum()
            and len(path.name) == 24
            and not path.is_symlink(),
            "无法验证临时目录。",
        )
        shutil.rmtree(path)

    def reset(self):
        if self.active:
            self._remove(self.active)
        self.active = self.plan = self.shared = None
        self.meta = {}
        self.imports = []
        return {"ok": True}

    def require_plan(self, key):
        require(
            self.active and self.plan and self.plan["key"] == key,
            "当前清单已更换，请重新核对所选稿件和版本。",
        )
        check_key(self.plan, "当前清单")

    def view(self):
        p = self.plan
        case, _, _ = review.load_case(self.active)
        return {
            "key": p["key"],
            "type": p["type"],
            "rows": p["rows"],
            "engine": case["engine"].get("checker", "内置规则"),
            "unpaired": p.get("unpaired", []),
            "contrast": comparison_table(case["contrast"]),
            "labels": self.meta,
            "shared": bool(self.shared),
            "checks": p.get("review", {}).get("checks", {}),
            "reviewer": p.get("review", {}).get("reviewer", ""),
        }

    def handoff_context(self, key):
        self.require_plan(key)
        if self.shared is None:
            stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
            target = self.handoff / (stamp + "-" + secrets.token_hex(3) + "-" + self.pair_tag())
            with fresh_dir(target) as tmp:
                shutil.copytree(self.active, tmp / "case")
                (tmp / "inputs.json").write_bytes(serial(self.meta))
                case, _, _ = review.load_case(tmp / "case")
                require(case["key"] == self.plan["case_key"], "输入副本核验失败。")
            self.shared = target
        msg = (
            "请用 $paper-choose 逐句复核这对已导入的原稿和 717 改写稿。"
            f"任务目录为 {self.shared} 。请复用 case 文件夹内的原始底册，inputs.json 记录文件名和正文来源。"
            "请实际阅读全文并核查每条线索，确定的语法和实质错误全部列入首轮 P1，另列 P2 和 Q。"
            "将完成的复核表另存为 review.json，运行 plan 输出到任务目录下的 plan 文件夹，以便页面读取。"
            "只列清单，未经选择不改正文，不上传其他网站。"
        )
        return {"message": msg, "folder": str(self.shared), "case": self.plan["case_key"]}

    def sync(self, key):
        self.require_plan(key)
        require(self.shared, "请先创建当前对话的复核任务。")
        directory = self.shared / "plan"
        if not (directory / "plan.json").is_file():
            return {"ready": False}
        require(
            directory.resolve().parent == self.shared.resolve()
            and not directory.is_symlink()
            and all(
                (directory / f).resolve().parent == directory.resolve()
                for f in ("plan.json", "list.md", "choose.html")
            ),
            "清单目录或文件位置异常。",
        )
        # Reconstruct from our own immutable pair, never trust another session's bytes.
        _, _, _, plan = review.load_plan(self.active, directory)
        return {"ready": True, "next": plan["key"], "items": len(plan["rows"])}

    def use_plan(self, key, next_key):
        status = self.sync(key)
        require(status["ready"] and status["next"] == next_key, "复核清单已经变化，请重新确认。")
        *_, plan = review.load_plan(self.active, self.shared / "plan")
        require(plan["key"] == next_key, "复核清单已经变化，请重新确认。")
        self.plan = plan
        return self.view()

    def export(self, key, ids):
        self.require_plan(key)
        case, s, d = review.load_case(self.active)
        plan = self.plan
        require(case["key"] == plan["case_key"], "清单和导入稿不匹配。")
        request = {"plan": key, "selected": ids}
        chosen = execute.choose(plan, selection=request)
        require(chosen["ids"], "请先选择需要采用的修改。")
        if plan["type"] == "plan":
            # Re-use the verified skill workflow. Do not claim a second full read.
            with tempfile.TemporaryDirectory(dir=self.root, prefix="pc-output-") as out:
                target = Path(out)
                stage = target / "stage"
                directory = self.shared / "plan"
                execute.prepare(self.active, directory, stage, selection=request)
                execute.finish(self.active, directory, stage, target / "selected", exact=True)
                record = execute.verify(self.active, directory, target / "selected")
                body = (target / "selected" / record["filename"]).read_bytes()
                audit = record["stage"]["audit"]
                remaining = record["stage"]["issues"]
                receipt = {
                    "scope": "已按 Codex 清单精确选择，未进行选后全文复读",
                    "inputs": self.meta,
                    "record": record,
                    "selection": request,
                }
        else:
            revised, body, audit = execute.make_proof(case, s, d, plan, chosen)
            engine = case["engine"]
            meta, remaining = checks.grammar(revised, s, engine["dialect"], engine["engine"])
            require(
                all(
                    meta.get(k) == engine.get(k)
                    for k in ("engine", "dialect", "local_grammar", "checker", "build")
                ),
                "检查器在本轮发生变化，请重新复核后再导出。",
            )
            checks.identify(remaining, revised, "R")
            receipt = {
                "scope": "本机初核选择稿，未经 Codex 全文复核",
                "inputs": self.meta,
                "selection": request,
                "screen": plan,
                "audit": audit,
                "second_screen": {"engine": meta, "issues": remaining},
            }
        require(
            audit["outside_differences"] == 0
            and audit["reverse_verified"]
            and digest(body) == audit["output_sha256"],
            "导出核验失败。",
        )
        return {
            "name": "717_选择稿" + case["extension"],
            "body": encode_bytes(body),
            "receipt": encode_bytes(serial(receipt)),
            "matched": audit["matched"],
            "unchanged": audit["unchanged_codepoints"],
            "outside": audit["outside_differences"],
            "remaining": [
                {"line": r["line"][0], "detail": r["detail"], "text": r["text"]} for r in remaining
            ],
            "key": key,
        }

    def handle(self, action, request):
        if action == "inspect":
            schema(request, ["file"])
            return unpack(request["file"]).info()
        if action == "review":
            schema(request, ["source", "draft", "hashes"])
            a, b = unpack(request["source"]), unpack(request["draft"])
            require(
                request["hashes"] == [a.original_hash, b.original_hash],
                "预览和实际导入文件不一致，请重新选择。",
            )
            result = self.start(a, b)
            # The live tab may refresh. Original uploads remain in process memory only,
            # never in browser storage, a task archive or a remote service.
            self.imports = [
                {"info": item.info(), "file": request[role]}
                for item, role in [(a, "source"), (b, "draft")]
            ]
            return result
        if action == "reset":
            schema(request, [])
            return self.reset()
        if action in ("handoff", "sync", "adopt", "export"):
            extra = {"adopt": ["next"], "export": ["selected"]}.get(action, [])
            schema(request, ["plan", *extra])
            k = request["plan"]
            if action == "handoff":
                return self.handoff_context(k)
            if action == "sync":
                return self.sync(k)
            if action == "adopt":
                return self.use_plan(k, request["next"])
            return self.export(k, request["selected"])
        raise ValueError("操作不可用。")
