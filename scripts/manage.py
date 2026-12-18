"""Build, check and install a local copy of Paper Choose. No network or account."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from paperchoose import VERSION
from paperchoose.core import digest, read_json, require, serial

NAME = "paper-choose"
MARK = ".paper-choose-managed.json"
SOURCE = Path(__file__).resolve().parents[1]
FILES = (
    "SKILL.md",
    "agents/openai.yaml",
    "references/commands.md",
    "references/grammar-logic.md",
    "references/lecture-terms.md",
    "references/list-lock.md",
    "references/output-template.md",
    "references/quality-rounds.md",
    "scripts/manage.py",
    "scripts/pc.py",
    "scripts/setup_grammar.py",
    "scripts/paperchoose/__init__.py",
    "scripts/paperchoose/checks.py",
    "scripts/paperchoose/choose.html",
    "scripts/paperchoose/core.py",
    "scripts/paperchoose/display.py",
    "scripts/paperchoose/execute.py",
    "scripts/paperchoose/language.py",
    "scripts/paperchoose/metrics.py",
    "scripts/paperchoose/patches.py",
    "scripts/paperchoose/relations.py",
    "scripts/paperchoose/review.py",
)


def payload(folder=SOURCE):
    folder = folder.resolve(strict=True)
    data = {}
    for relative in FILES:
        path = folder / relative
        require(path.is_file() and path.resolve() == path, "缺失或包含重定向的文件 " + relative)
        content = path.read_bytes()
        require(bool(content), "空文件 " + relative)
        source = content.decode("utf-8")
        if relative.endswith(".py"):
            compile(source, relative, "exec")
        data[relative] = content
    desc = data["SKILL.md"].decode()
    require(
        re.search(r"(?m)^name: paper-choose\s*$", desc) and f'version: "{VERSION}"' in desc,
        "技能名称或版本不符",
    )
    for ref in re.findall(r"\]\((references/[^)#]+\.md)", desc):
        require(ref in data, "文档引用缺失 " + ref)
    require(
        data["scripts/paperchoose/choose.html"].count(b"__PC_DATA__") == 1, "离线清单模板不完整"
    )
    return data


def manifest(data):
    return dict(
        name=NAME, version=VERSION, files={f: digest(content) for f, content in data.items()}
    )


def _tree(folder):
    files = {}
    for f in folder.rglob("*"):
        require(not f.is_symlink() and f.resolve() == f, "安装目录有重定向路径，已保留现状")
        if not f.is_file():
            continue
        name = f.relative_to(folder).as_posix()
        if name == MARK:
            continue
        if "__pycache__" in f.parts and f.suffix == ".pyc":
            continue
        files[name] = f.read_bytes()
    return files


def status(root, data=None):
    target = root.expanduser().resolve() / NAME
    data = payload() if data is None else data
    out = dict(path=str(target), available=VERSION)
    if not os.path.lexists(target):
        return dict(out, status="not_installed")
    if (
        not target.is_dir()
        or target.resolve() != target
        or target.is_symlink()
        or not (target / MARK).is_file()
    ):
        return dict(out, status="unmanaged")
    try:
        saved = read_json(target / MARK)
        require(
            isinstance(saved, dict)
            and saved.get("name") == NAME
            and isinstance(saved.get("files"), dict),
            "安装记录异常",
        )
        actual = manifest(_tree(target))
    except (OSError, ValueError):
        return dict(out, status="modified")
    out["installed"] = saved.get("version")
    if saved["files"] != actual["files"]:
        return dict(out, status="modified")
    return dict(out, status="current" if saved == manifest(data) else "different")


def archive(data, destination):
    """Write a stable release, verify every member, then publish without overwrite."""
    destination = destination.absolute()
    require(destination.suffix.lower() == ".zip", "输出路径须为新的 ZIP 文件")
    require(not os.path.lexists(destination), "目标文件已存在")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent, prefix=".pcpack-") as tmp:
        final = Path(tmp) / "build.zip"
        with ZipFile(final, "x", compression=ZIP_DEFLATED) as z:
            for name, content in sorted(data.items()):
                item = ZipInfo(NAME + "/" + name, date_time=(2020, 1, 1, 0, 0, 0))
                item.compress_type = ZIP_DEFLATED
                item.external_attr = 0o100644 << 16
                z.writestr(item, content)
        with ZipFile(final) as z:
            require(
                not z.testzip()
                and len(z.namelist()) == len(data)
                and all(z.read(NAME + "/" + n) == b for n, b in data.items()),
                "压缩包内容不一致",
            )
        # Hard link in the same directory makes publication exclusive.
        try:
            os.link(final, destination)
        except FileExistsError:
            raise
        except OSError:
            with destination.open("xb") as f:
                f.write(final.read_bytes())
    return dict(path=str(destination), files=len(data), sha256=digest(destination.read_bytes()))


def install(root, *, update=False, backup=None, folder=SOURCE):
    data = payload(folder)
    root = root.expanduser().resolve()
    target = root / NAME
    require(folder.resolve() != target, "不能从安装目录覆盖自身，请在发布副本中执行")
    root.mkdir(parents=True, exist_ok=True)
    lock = root / ".paper-choose.install.lock"
    os.close(os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
    try:
        old = status(root, data)
        if old["status"] == "current":
            return old
        if update:
            require(old["status"] == "different", "只更新本工具安装且没有本地改动的版本")
            require(
                backup and not backup.resolve().is_relative_to(target),
                "更新需要安装目录以外的新备份 ZIP 路径",
            )
        else:
            require(old["status"] == "not_installed", "已有版本或本地修改，原目录保持原样")
        with tempfile.TemporaryDirectory(dir=root, prefix=".paper-choose-stage-") as temp:
            staged = Path(temp) / NAME
            for rel, raw in data.items():
                f = staged / rel
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_bytes(raw)
            (staged / MARK).write_bytes(serial(manifest(data)))
            require(
                status(Path(temp), data)["status"] == "current" and payload(staged) == data,
                "暂存核验失败",
            )
            if update:
                saved = _tree(target)
                archive(saved, backup)
                require(
                    status(root, data) == old and _tree(target) == saved,
                    "备份期间安装目录发生变化，已停止",
                )
                # Retain a renamed copy outside the temporary directory until
                # the new install is verified, including on rollback failure.
                prior = root / (".paper-choose-prior-" + Path(temp).name)
                target.rename(prior)
            else:
                require(not os.path.lexists(target), "安装时目标已出现，未覆盖")
            swapped = False
            try:
                staged.rename(target)
                swapped = True
                result = status(root, data)
                require(result["status"] == "current", "安装后核验失败")
            except BaseException:
                if swapped and target.exists():
                    target.rename(staged)
                if update and not os.path.lexists(target):
                    prior.rename(target)
                raise
            if update:
                prior.rename(Path(temp) / "previous")
                result["backup"] = str(backup.absolute())
            return result
    finally:
        lock.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest="action", required=True)
    build = commands.add_parser("pack", help="仅打包技能运行文件")
    build.add_argument("--out", required=True, type=Path)
    default = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex")) / "skills"
    for name in ("status", "install", "update"):
        cmd = commands.add_parser(name)
        cmd.add_argument("--root", type=Path, default=default, help="技能目录的父目录")
        if name == "update":
            cmd.add_argument("--backup", type=Path, required=True)
    args = parser.parse_args()
    if args.action == "pack":
        return archive(payload(), args.out)
    if args.action == "status":
        return status(args.root)
    return install(args.root, update=args.action == "update", backup=getattr(args, "backup", None))


if __name__ == "__main__":
    try:
        print(json.dumps(main(), ensure_ascii=False, indent=2))
    except (OSError, ValueError, TypeError, SyntaxError) as exc:
        sys.exit(str(exc))
