"""Lossless text, strict records and append-only output directories."""

from __future__ import annotations

import codecs
import hashlib
import json
import os
import re
import tempfile
from contextlib import contextmanager
from pathlib import Path

from . import VERSION


class ReviewError(ValueError):
    """The job cannot be performed with the evidence supplied."""


def require(ok, msg):
    if not ok:
        raise ReviewError(msg)


def digest(x):
    if isinstance(x, str):
        x = x.encode("utf-8")
    return hashlib.sha256(x).hexdigest()


def canonical(x):
    return json.dumps(x, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def serial(x):
    return (json.dumps(x, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")


def _objects(pairs):
    rec = {}
    for key, value in pairs:
        require(key not in rec, "JSON 键重复 " + key)
        rec[key] = value
    return rec


def _bad_float(value):
    raise ReviewError("无效数字 " + value)


def read_json(path):
    raw = Path(path).read_bytes().decode("utf-8-sig")
    value = json.loads(raw, object_pairs_hook=_objects, parse_constant=_bad_float)
    canonical(value).encode("utf-8", "strict")
    return value


def schema(obj, keys, optional=(), name="记录"):
    require(isinstance(obj, dict), f"{name} 应为对象")
    missing = set(keys) - obj.keys()
    unexpected = obj.keys() - set(keys) - set(optional)
    require(
        not missing and not unexpected,
        f"{name} 字段不符，缺少 {sorted(missing)}，多出 {sorted(unexpected)}",
    )


def nonempty(x, field="文字"):
    require(isinstance(x, str) and x.strip() and "\x00" not in x, f"{field} 未填写")
    return x


def same_wording(source, draft):
    """Whitespace-only layout changes are not evidence that rewriting ran."""
    return source.split() == draft.split()


def text_from(raw):
    # Keep CRLF, lone CR, non-breaking spaces, byte order mark and Unicode composition.
    s = raw.decode("utf-8-sig", "strict")
    nonempty(s, "UTF-8 正文")
    return s, raw.startswith(codecs.BOM_UTF8)


def encode(s, bom):
    return (codecs.BOM_UTF8 if bom else b"") + s.encode("utf-8")


def seal(doc):
    require("key" not in doc, "重复编号")
    result = {"version": VERSION, **doc}
    require(result["version"] == VERSION, "版本不兼容")
    result["key"] = digest(canonical(result))
    return result


def check_key(obj, what):
    require(isinstance(obj, dict) and obj.get("version") == VERSION, f"{what} 版本已失效")
    core = {k: v for k, v in obj.items() if k != "key"}
    require(obj.get("key") == digest(canonical(core)), f"{what} 已改变，请重新核对")
    return obj


@contextmanager
def fresh_dir(name):
    """Prepare all outputs off-path. Exclusive creation prevents accidental replacement."""
    dst = Path(name).absolute()
    require(not os.path.lexists(dst), f"目标已存在，保留原件。请另选目录 {dst}")
    dst.parent.mkdir(parents=True, exist_ok=True)
    lock = dst.with_name("." + dst.name + ".pc-lock")
    fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    os.close(fd)
    try:
        with tempfile.TemporaryDirectory(prefix=".pc-", dir=dst.parent) as d:
            workspace = Path(d) / "files"
            workspace.mkdir(mode=0o700)
            yield workspace
            require(not os.path.lexists(dst), "另一个操作已写入目标")
            workspace.rename(dst)
    finally:
        lock.unlink(missing_ok=True)


def write_files(folder, files):
    with fresh_dir(folder) as tmp:
        for name, body in files.items():
            require(Path(name).name == name, "文件名异常")
            (tmp / name).write_bytes(body if isinstance(body, bytes) else body.encode("utf-8"))


def spans(text):
    """Contiguous, gapless review units. A long paragraph is split without altering text."""
    i = 0
    while i < len(text):
        stop = min(i + 2400, len(text))
        if stop < len(text):
            ends = [
                i + m.end()
                for m in re.finditer(
                    r'(?:\r\n|\n|\r)(?:[ \t]*(?:\r\n|\n|\r))|[.!?。！？](?:[”’"]?\s+)', text[i:stop]
                )
            ]
            stop = max((p for p in ends if p - i > 500), default=stop)
            if text[stop - 1 : stop + 1] == "\r\n":
                stop -= 1
        yield [i, stop]
        i = stop


def exact(text, value, start=None, field="引文"):
    require(isinstance(value, str), f"{field} 类型错误")
    if start is None:
        pos = text.find(value)
        require(
            value and pos != -1 and text.find(value, pos + 1) == -1,
            f"{field} 未找到或不唯一。请提供准确的 start",
        )
        start = pos
    require(
        type(start) is int and 0 <= start <= len(text) and text.startswith(value, start),
        f"{field} 与指定位置不一致",
    )
    return start


def line_col(s, index):
    prefix = s[:index]
    return [
        1 + len(re.findall(r"\r\n|\r|\n", prefix)),
        index - max(prefix.rfind("\r"), prefix.rfind("\n")),
    ]


def excerpt(s, start, end, n=90):
    return {"left": s[max(0, start - n) : start], "right": s[end : end + n]}


def safe_paper(paper):
    require(
        isinstance(paper, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,39}", paper),
        "文稿代号只能使用英文字母、数字、下划线和短横线",
    )
    return paper


def intake_717(folder, paper, source, draft):
    """Check the saved 717 export without splitting on blank lines within a response."""
    root = Path(folder)
    safe_paper(paper)
    doc = read_json(root / "segments.json")
    require(type(doc) is list and all(isinstance(r, dict) for r in doc), "717 分段清单缺失")
    rows = [r for r in doc if r.get("paper") == paper]
    require(rows, f"未找到稿件 {paper} 的批次")
    seen = set()
    s_at = d_at = 0
    registry = []
    for n, row in enumerate(rows, 1):
        name = safe_paper(row.get("id"))
        require(
            name not in seen and type(row.get("number")) is int and n == row["number"],
            f"717 批次缺失、乱序或重复 {name}",
        )
        seen.add(name)
        path = root / (name + ".json")
        require(path.resolve().parent == root.resolve(), "批次文件必须在本次目录内")
        rsp = read_json(path)
        require(
            isinstance(rsp, dict)
            and all(rsp.get(k) == row[k] for k in ("id", "paper", "number"))
            and type(rsp["number"]) is int
            and rsp.get("editorVerified") is True,
            f"717 回执身份异常 {name}",
        )
        src = nonempty(row.get("input"), f"{name} 输入")
        out = nonempty(rsp.get("output"), f"{name} 输出")
        require(
            digest(src) == row.get("inputHash") == rsp.get("inputHash")
            and digest(out) == rsp.get("outputHash"),
            f"717 输入或输出内容变化 {name}",
        )

        def valid_length(n, value):
            # Captures may have been made in Python (code points) or in
            # JavaScript (UTF-16 units). Content hashes and stitching still apply.
            return type(n) is int and n in (len(value), len(value.encode("utf-16-le")) // 2)

        require(
            valid_length(row.get("len"), src)
            and valid_length(rsp.get("count"), src)
            and valid_length(rsp.get("outputLength"), out),
            f"717 字符数与回执不符 {name}",
        )
        require(
            source.startswith(src, s_at) and draft.startswith(out, d_at),
            f"{name} 与原稿或网页稿不符",
        )
        s_end, d_end = s_at + len(src), d_at + len(out)
        registry.append(
            dict(
                name=name,
                source=[s_at, s_end],
                draft=[d_at, d_end],
                same=same_wording(src, out),
                response_hash=digest(out),
            )
        )
        s_at, d_at = s_end, d_end
        if n < len(rows):
            require(draft.startswith("\n\n", d_at), f"{name} 之后的分隔符与原导出约定不符")
            d_at += 2
    require(s_at == len(source) and d_at == len(draft), "717 返回未覆盖全文或存在额外段落")
    return registry
