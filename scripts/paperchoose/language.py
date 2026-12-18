"""Use LanguageTool entirely offline, via stdin, without starting an HTTP listener."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

from .core import ReviewError, digest, require

CACHE = Path.home() / ".cache" / "paper-choose"
DIALECTS = ("en-US", "en-GB", "en-CA", "en-AU", "en-NZ", "en-ZA")
SKIP = {
    "STYLE",
    "REDUNDANCY",
    "TYPOGRAPHY",
    "NONSTANDARD_PHRASES",
    "WIKIPEDIA",
    "CREATIVE_WRITING",
    "BRITISH_AMERICAN",
}


def binaries():
    jre = CACHE / "jdk-17.0.21.1+2-jre/bin/java.exe"
    java = os.environ.get("PAPER_CHOOSE_JAVA") or (
        str(jre) if jre.is_file() else shutil.which("java")
    )
    jar = Path(
        os.environ.get(
            "PAPER_CHOOSE_LT_JAR", CACHE / "LanguageTool-6.6/languagetool-commandline.jar"
        )
    )
    if java and jar.is_file():
        return str(java), str(jar.resolve())
    return None


def _utf16_positions(text):
    # Java offsets refer to UTF-16 code units, not Unicode code points.
    pos = [0]
    for i, ch in enumerate(text):
        if ord(ch) > 65535:
            pos.append(None)
        pos.append(i + 1)
    return pos


def parse_matches(original, normalized, boundaries, raw):
    pos = _utf16_positions(normalized)
    found = []
    for hit in raw["matches"]:
        a, length = hit["offset"], hit["length"]
        rule = hit["rule"]
        group = rule["category"]["id"]
        if group in SKIP:
            continue
        require(
            type(a) is int
            and type(length) is int
            and 0 <= a <= a + length < len(pos)
            and pos[a] is not None
            and pos[a + length] is not None,
            "语法引擎返回了无效位置",
        )
        start, end = boundaries[pos[a]], boundaries[pos[a + length]]
        context = hit["context"]
        c = context["text"].encode("utf-16-le")
        piece = c[2 * context["offset"] : 2 * (context["offset"] + context["length"])].decode(
            "utf-16-le"
        )
        needle = normalized[pos[a] : pos[a + length]]
        require(
            re.sub(r"\s", " ", piece) == re.sub(r"\s", " ", needle),
            "语法引擎位置与原句不符。请检查换行或编码，不能自动套用建议",
        )
        found.append(
            dict(
                code="LT." + rule["id"],
                start=start,
                end=end,
                text=original[start:end],
                detail=hit["message"],
                choices=[r["value"] for r in hit["replacements"][:4]],
                family="grammar" if group == "GRAMMAR" else "usage",
                level="review",
            )
        )
    return found


def normalized_input(text):
    # A reversible mapping for CRLF/CR. No transformation reaches the manuscript.
    norm = []
    offset = [0]
    for unit in re.finditer(r"\r\n?|\n|[^\r\n]", text):
        norm.append("\n" if unit.group().startswith("\r") else unit.group())
        offset.append(unit.end())
    return "".join(norm), offset


def lint(text, lang="en-US", mode="auto"):
    require(lang in DIALECTS, "不支持的英文地区")
    require(mode in ("auto", "builtin", "local"), "无效语法引擎")
    exe = binaries()
    if mode == "builtin" or (mode == "auto" and not exe):
        return {"engine": "builtin", "dialect": lang, "local_grammar": False}, []
    require(exe, "找不到本地 LanguageTool，请运行 scripts/setup_grammar.py 或显式使用基础检查")
    java, jar = exe
    command = [
        java,
        "-Xmx1024m",
        "-Dfile.encoding=UTF-8",
        "-jar",
        jar,
        "-l",
        lang,
        "-c",
        "utf-8",
        "--json",
        "-",
    ]
    norm, offsets = normalized_input(text)
    env = {
        k: v
        for k, v in os.environ.items()
        if k.upper() not in {"JAVA_TOOL_OPTIONS", "_JAVA_OPTIONS", "JDK_JAVA_OPTIONS", "CLASSPATH"}
    }
    try:
        done = subprocess.run(
            command,
            cwd=str(Path(jar).parent),
            input=norm.encode("utf-8"),
            capture_output=True,
            timeout=240,
            env=env,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        require(done.returncode == 0, "本地语法引擎失败，没有跳过异常，请检查 Java 版本及本地安装")
        result = json.loads(done.stdout)
        require(not result.get("warnings", {}).get("incompleteResults"), "本地语法检查结果不完整")
        require(result["language"]["code"] == lang, "语法引擎使用了错误语种")
        found = parse_matches(text, norm, offsets, result)
        meta = {
            "engine": "local",
            "dialect": lang,
            "local_grammar": True,
            "checker": "LanguageTool " + result["software"]["version"],
            "build": result["software"].get("buildDate"),
            "checked": digest(text),
        }
        return meta, found
    except (
        OSError,
        subprocess.SubprocessError,
        UnicodeError,
        json.JSONDecodeError,
        KeyError,
        TypeError,
    ) as exc:
        raise ReviewError(f"本地语法引擎未完成，不能宣称已检查。{type(exc).__name__}") from exc
