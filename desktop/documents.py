"""Read only explicitly supplied bytes. No user file path is opened by the browser API."""

from __future__ import annotations

import base64
import io
import re
from dataclasses import dataclass
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile

from paperchoose.core import ReviewError, digest, require, schema, text_from

MAX_UPLOAD = 12 * 1024 * 1024
MAX_CHARS = 250_000
NAMESPACES = (
    "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}",
    "{http://purl.oclc.org/ooxml/wordprocessingml/main}",
)


@dataclass(frozen=True)
class Manuscript:
    name: str
    raw: bytes
    text: str
    original_hash: str
    word: bool

    def info(self):
        return {
            "name": self.name,
            "count": len(self.text),
            "words": len(re.findall(r"\S+", self.text)),
            "sample": self.text[:480],
            "end": self.text[-150:] if len(self.text) > 630 else self.text[480:],
            "hash": self.original_hash,
            "word": self.word,
        }


def word_text(raw):
    """Map supported, final Word body text to an explicit plain-text derivative."""
    try:
        with ZipFile(io.BytesIO(raw)) as z:
            entries = [f for f in z.infolist() if f.filename == "word/document.xml"]
            require(len(entries) == 1, "这份文件没有唯一的 Word 正文，请另存为 TXT 或 MD。")
            doc = entries[0]
            require(
                doc.file_size <= 24 * 1024 * 1024 and not doc.flag_bits & 1,
                "Word 正文过大或有密码，请导出纯文本。",
            )
            xml = z.read(doc)
        # Restrict the encoding before parsing and reject DTDs, custom entities and binary markup.
        xml = xml.decode("utf-8-sig", "strict")
        require(
            "\x00" not in xml and not re.search(r"<!\s*(?:DOCTYPE|ENTITY)", xml, re.IGNORECASE),
            "Word 文件包含不支持的声明，请导出纯文本。",
        )
        root = ET.fromstring(xml)
    except (
        BadZipFile,
        KeyError,
        OSError,
        RuntimeError,
        LookupError,
        ValueError,
        ET.ParseError,
        EOFError,
    ) as e:
        if isinstance(e, ReviewError):
            raise
        raise ReviewError("无法读取这份 DOCX，请确认文件完整、未加密，或转为 TXT。") from e
    ns = next((n for n in NAMESPACES if root.tag == n + "document"), None)
    require(ns, "未识别 Word 正文格式，请使用 MD 或 TXT。")
    body = root.find(ns + "body")
    require(body is not None, "Word 中找不到正文。")
    forbidden = {
        "del",
        "ins",
        "moveFrom",
        "moveTo",
        "txbxContent",
        "fldSimple",
        "instrText",
        "vanish",
        "webHidden",
        "altChunk",
        "numPr",
        "footnoteReference",
        "endnoteReference",
    }
    pars = []
    for element in body.iter():
        tag = element.tag.rsplit("}", 1)[-1]
        require(
            tag not in forbidden
            and tag not in {"oMath", "oMathPara", "AlternateContent", "drawing", "object", "pict"},
            "这份 Word 含修订、自动编号、域、图文或公式，无法完整转成纯文本。请导入核对过的 MD 或 TXT。",
        )
        if tag != "p" or element.tag != ns + "p":
            continue
        line = []
        for t in element.iter():
            if t.tag == ns + "t":
                line.append(t.text or "")
            elif t.tag == ns + "tab":
                line.append("\t")
            elif t.tag in {ns + "br", ns + "cr"}:
                line.append("\n")
            elif t.tag == ns + "noBreakHyphen":
                line.append("\u2011")
            elif t.tag == ns + "softHyphen":
                line.append("\u00ad")
            elif t.tag == ns + "sym":
                raise ReviewError("Word 符号无法可靠转为纯文本，请使用核对过的 TXT 或 MD。")
        pars.append("".join(line))
    return "\n\n".join(pars)


def unpack(file):
    schema(file, ("name", "data"), name="导入文件")
    name = file["name"]
    require(
        isinstance(name, str)
        and 0 < len(name) <= 255
        and not re.search(r"[\x00-\x1F/\\:\u202A-\u202E\u2066-\u2069]", name),
        "请检查文件名，只选本机稿件。",
    )
    ext = Path(name).suffix.lower()
    require(ext in (".md", ".markdown", ".txt", ".docx"), "请导入 MD、TXT 或 DOCX 文件。")
    encoded = file["data"]
    require(
        isinstance(encoded, str) and len(encoded) <= 4 * (MAX_UPLOAD // 3 + 1),
        "每份文件最多 12 MB。",
    )
    try:
        raw = base64.b64decode(encoded, validate=True)
    except (ValueError, UnicodeError) as e:
        raise ReviewError("文件读取不完整，请重新导入。") from e
    require(len(raw) <= MAX_UPLOAD, "每份文件最多 12 MB。")
    orig = digest(raw)
    if ext == ".docx":
        raw = word_text(raw).encode("utf-8")
    try:
        text = text_from(raw)[0]
    except UnicodeDecodeError as e:
        raise ReviewError("无法读取编码，请另存为 UTF-8 的 MD 或 TXT 文件。") from e
    except ReviewError as e:
        raise ReviewError("稿件为空或包含非文本字符，请重新选择。") from e
    require(len(text) <= MAX_CHARS, "单份正文最多 25 万字符，请按同一章节配对导入。")
    require(
        not re.search(r"[\x01-\x08\x0b\x0c\x0e-\x1f]", text), "文件含有非文本字符，请重新选择。"
    )
    return Manuscript(name, raw, text, orig, ext == ".docx")
