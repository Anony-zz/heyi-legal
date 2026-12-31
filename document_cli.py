"""Shared offline creation and format checks. No case registration or model calls."""

from pathlib import Path
import argparse, sys, re
from document_check import verify
from legal_word import save_new


def main():
    cli = argparse.ArgumentParser(
        description="新建 Word 排版或只读检查。请勿用于重排模板或原稿。"
    )
    cmd = cli.add_subparsers(dest="op", required=True)
    new = cmd.add_parser("new")
    new.add_argument("source", type=Path)
    new.add_argument("folder", type=Path)
    new.add_argument("name")
    new.add_argument("--heading-pt", choices=(12, 14), type=int, default=14)
    new.add_argument(
        "--orientation", choices=["auto", "portrait", "landscape"], default="auto"
    )
    cmd.add_parser("check").add_argument("file", type=Path)
    a = cli.parse_args()
    if a.op == "new":
        if not a.folder.is_dir() or not a.name.strip():
            raise ValueError("请指定已存在的输出目录和文书名称")
        text = a.source.read_text(encoding="utf-8-sig")
        path = save_new(
            a.folder,
            re.sub(r"(?i)\.docx$", "", a.name),
            text,
            "docx",
            a.orientation,
            a.heading_pt,
        )
        print(path)
    else:
        if not re.fullmatch(
            r"\d{4}年\d{2}月\d{2}日(?:\d{2}时\d{2}分\d{2}秒\d*)? [^_]+\.docx",
            a.file.name,
        ):
            raise ValueError("请仅使用日期和文书名称，不加下划线")
        print(verify(a.file.read_bytes()))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError) as exc:
        sys.exit(str(exc))
