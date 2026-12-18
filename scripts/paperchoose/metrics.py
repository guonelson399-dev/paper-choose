"""Archive observations from a real report. No network access and no editing API."""

from __future__ import annotations

import re
from datetime import datetime
from decimal import Decimal
from itertools import pairwise
from pathlib import Path

from .core import (
    check_key,
    nonempty,
    read_json,
    require,
    schema,
    seal,
    serial,
    write_files,
)
from .display import literal
from .execute import verify

LIMIT = Decimal("30")
METRICS = {"document_probability": "文档分类概率", "flagged_text_share": "被标记文本占比"}
QUALITY = {
    "grammar": "语法复核",
    "fidelity": "原意与引文",
    "argument": "论证与证据",
    "change": "本轮实际改进与遗留问题",
}
FIELDS = [
    "file_sha256",
    "method",
    "model",
    "scope",
    "metric",
    "label",
    "value",
    "measured_at",
    "quality",
]


def _readable(value, name):
    nonempty(value, name)
    require(
        value == value.strip()
        and len(value) <= 1500
        and not re.search(
            r"(?i)\b(?:bearer|authorization|cookie|api[-_ ]?key|password|access_token)\b|"
            r"[\x00-\x08\x0b-\x1f]|[a-zA-Z0-9_-]{48,}",
            value,
        ),
        f"{name} 请只填写简短报告信息，勿记录密钥或会话信息",
    )
    return value


def _time(s):
    _readable(s, "检测时间")
    t = datetime.fromisoformat(s[:-1] + "+00:00" if s.endswith("Z") else s)
    require(t.utcoffset() is not None and "T" in s, "检测时间需要日期、时分和时区")
    return t


def measure(data):
    schema(data, FIELDS, name="检测信息")
    require(
        isinstance(data["file_sha256"], str) and re.fullmatch("[a-f0-9]{64}", data["file_sha256"]),
        "请记录实际送检文件的完整 SHA-256",
    )
    require(data["method"] in ("web", "api"), "请注明来自网页或 API")
    require(
        isinstance(data["metric"], str) and data["metric"] in METRICS,
        "无法区分文档分类概率与标记占比，请核对原报告",
    )
    for key in ("scope", "label", "model"):
        _readable(data[key], key)
    _time(data["measured_at"])
    s = data["value"]
    require(
        isinstance(s, str) and re.fullmatch(r"(?:0|[1-9]\d{0,2})(?:\.\d{1,10})?%", s),
        "请使用带百分号的原始百分数。不得把 0 到 1 的小数直接当作百分数",
    )
    percent = Decimal(s[:-1])
    require(percent <= 100, "百分数须在 0% 至 100% 以内")
    schema(data["quality"], QUALITY.keys(), name="本轮质量评价")
    for key, title in QUALITY.items():
        _readable(data["quality"][key], title)
    return percent


def record(case_dir, plan_dir, delivery, result, folder):
    verified = verify(case_dir, plan_dir, delivery)
    audit = verified["stage"]["audit"]
    data = read_json(result)
    percent = measure(data)
    require(
        data["file_sha256"] == audit["output_sha256"],
        "检测报告与交付正文不是同一文件。仅记录实际完整送检的那个版本",
    )
    doc = seal(
        dict(
            type="observation",
            provider="GPTZero",
            paper=audit["paper"],
            source=audit["hashes"]["source.txt"],
            draft=audit["hashes"]["717.txt"],
            delivery=verified["key"],
            changes=audit["selection"]["ids"],
            unresolved=audit["remaining"],
            status=verified["label"],
            result=data,
            limit="30%",
            within_preference=percent <= LIMIT,
        )
    )
    write_files(folder, {"observation.json": serial(doc), "report.md": report([doc])})
    return dict(key=doc["key"], within_preference=doc["within_preference"], status=doc["status"])


def _load(path):
    doc = check_key(read_json(Path(path) / "observation.json"), "检测记录")
    require(
        doc["type"] == "observation" and doc["provider"] == "GPTZero" and doc["limit"] == "30%",
        "检测记录类型或偏好不一致",
    )
    require(doc["within_preference"] is (measure(doc["result"]) <= LIMIT), "检测记录与百分比矛盾")
    return doc


def _basis(doc):
    data = doc["result"]
    return tuple(data[k] for k in ("scope", "metric", "method", "label", "model"))


def _comparable(a, b):
    if _basis(a) != _basis(b):
        return False
    return a["result"]["model"].casefold() not in {
        "unknown",
        "unspecified",
        "未显示",
        "未提供",
        "不详",
        "未知",
    }


def report(records):
    intro = [
        "# GPTZero 逐轮记录",
        "",
        "按原报告人工登记。仅校验所登记的文件版本，未独立验证第三方报告或实际上传内容。",
        "",
        "30% 是作者的个人上限，含 30%。不同指标、模型、范围或渠道分开解释。"
        "百分比不能判定作者身份、学术质量或是否抄袭。先读质量记录，再看数值。",
        "",
    ]
    prev = None
    for i, doc in enumerate(records, 1):
        d = doc["result"]
        intro.extend(
            [f"## 第 {i} 次　{doc['paper']}", "", "交付状态", "", literal(doc["status"]), ""]
        )
        for k, desc in QUALITY.items():
            intro.extend([desc, "", literal(d["quality"][k]), ""])
        intro.extend(
            [
                "已执行",
                "",
                literal(doc["changes"]),
                "",
                "未执行",
                "",
                literal(doc["unresolved"]),
                "",
                "文件 SHA-256",
                "",
                literal(d["file_sha256"]),
                "",
                "检测时间、渠道、模型及范围",
                "",
                literal([d[k] for k in ("measured_at", "method", "model", "scope")]),
                "",
                "原始指标名",
                "",
                literal(d["label"]),
                "",
                f"{METRICS[d['metric']]}　{d['value']}　"
                + ("在个人上限内" if doc["within_preference"] else "高于个人上限"),
                "",
            ]
        )
        if prev:
            if _comparable(prev, doc):
                delta = measure(d) - measure(prev["result"])
                intro.extend([f"与上次相差 {delta:+f} 个百分点。", ""])
            else:
                intro.extend(["两次检测的口径不一致或模型未注明，不计算变化。", ""])
        prev = doc
    return "\n".join(intro)


def history(paths, folder):
    require(paths, "没有提供检测记录")
    docs = sorted((_load(p) for p in paths), key=lambda x: _time(x["result"]["measured_at"]))
    require(len({(x["paper"], x["source"]) for x in docs}) == 1, "跨论文或不同原稿的记录请分开比较")
    require(len({x["key"] for x in docs}) == len(docs), "包含重复记录")
    series = seal(dict(type="history", keys=[d["key"] for d in docs]))
    write_files(folder, {"history.md": report(docs), "index.json": serial(series)})
    return dict(
        key=series["key"],
        observations=len(docs),
        comparable_pairs=sum(_comparable(x, y) for x, y in pairwise(docs)),
    )
