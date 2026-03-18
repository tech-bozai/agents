#!/usr/bin/env python3
"""Generate selected API doc artifacts from OpenAPI/Swagger input."""

from __future__ import annotations

import argparse
import shlex
import subprocess
import sys
from pathlib import Path


def normalize_formats(value: str) -> tuple[bool, bool]:
    raw = value.strip().lower()
    if raw == "both":
        return True, True

    aliases = {
        "md": "md",
        "markdown": "md",
        "pdf": "pdf",
    }
    requested = set()
    for item in raw.split(","):
        token = item.strip()
        if not token:
            continue
        if token not in aliases:
            raise argparse.ArgumentTypeError(
                "格式必须是 md、pdf、both、md,pdf 或 markdown,pdf。"
            )
        requested.add(aliases[token])
    if not requested or ",".join(sorted(requested)) not in {"md", "pdf", "md,pdf"}:
        raise argparse.ArgumentTypeError(
            "格式必须是 md、pdf、both、md,pdf 或 markdown,pdf。"
        )
    return ("md" in requested, "pdf" in requested)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="从 OpenAPI/Swagger 输入按指定格式生成接口文档。"
    )
    parser.add_argument("input", help="输入文件路径；支持 JSON 或 YAML。")
    parser.add_argument("--path", help="目标接口路径，例如 /users/{id}")
    parser.add_argument("--method", help="目标请求方式，例如 get/post")
    parser.add_argument(
        "--formats",
        default="md",
        type=normalize_formats,
        metavar="FORMATS",
        help="输出格式：md、pdf、both、md,pdf。默认 md。",
    )
    parser.add_argument(
        "--output-prefix",
        required=True,
        help="输出前缀，例如 output/api-doc，将按所选格式生成对应文件。",
    )
    parser.add_argument("--title", help="覆盖 PDF 标题。")
    return parser.parse_args()


def run_step(command: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(command, check=False, capture_output=True, text=True)


def emit_process_output(result: subprocess.CompletedProcess[str]) -> None:
    if result.stdout:
        sys.stdout.write(result.stdout)
    if result.stderr:
        sys.stderr.write(result.stderr)


def format_selection_to_arg(generate_md: bool, generate_pdf: bool) -> str:
    if generate_md and generate_pdf:
        return "both"
    if generate_pdf:
        return "pdf"
    return "md"


def build_retry_command(script_path: Path, args: argparse.Namespace) -> str:
    command = [
        "python3",
        str(script_path),
        args.input,
        "--output-prefix",
        args.output_prefix,
        "--formats",
        format_selection_to_arg(*args.formats),
    ]
    if args.path:
        command.extend(["--path", args.path])
    if args.method:
        command.extend(["--method", args.method])
    if args.title:
        command.extend(["--title", args.title])
    return shlex.join(command)


def handle_pdf_failure(
    *,
    result: subprocess.CompletedProcess[str],
    markdown_output: Path,
    script_path: Path,
    args: argparse.Namespace,
) -> None:
    combined_output = "\n".join(part for part in (result.stdout, result.stderr) if part).strip()
    if "缺少 Python 依赖 reportlab" in combined_output:
        message = (
            f"已生成 Markdown：{markdown_output}\n"
            "PDF 未生成，原因是缺少 Python 依赖 reportlab。\n"
            "请先安装：\n"
            "python3 -m pip install reportlab\n"
            "或\n"
            "uv pip install reportlab\n\n"
            "安装后重试：\n"
            f"{build_retry_command(script_path, args)}\n"
        )
        raise SystemExit(message)

    emit_process_output(result)
    raise SystemExit(result.returncode)


def main() -> None:
    args = parse_args()
    base_dir = Path(__file__).resolve().parent
    output_prefix = Path(args.output_prefix)
    output_prefix.parent.mkdir(parents=True, exist_ok=True)
    generate_md, generate_pdf = args.formats

    if not generate_md and not generate_pdf:
        raise SystemExit("至少需要选择一种输出格式。")

    markdown_output = output_prefix.with_suffix(".md")
    pdf_output = output_prefix.with_suffix(".pdf")
    transient_markdown = False
    if generate_pdf and not generate_md:
        markdown_output = output_prefix.parent / f"{output_prefix.name}.source.md"
        transient_markdown = True

    md_command = [
        sys.executable,
        str(base_dir / "openapi_to_markdown.py"),
        args.input,
        "--output",
        str(markdown_output),
    ]
    if args.path:
        md_command.extend(["--path", args.path])
    if args.method:
        md_command.extend(["--method", args.method])
    md_result = run_step(md_command)
    if md_result.returncode != 0:
        emit_process_output(md_result)
        raise SystemExit(md_result.returncode)
    emit_process_output(md_result)

    outputs: list[Path] = []
    if generate_md:
        outputs.append(markdown_output)

    if generate_pdf:
        pdf_command = [
            sys.executable,
            str(base_dir / "markdown_to_pdf.py"),
            str(markdown_output),
            "--output",
            str(pdf_output),
        ]
        if args.title:
            pdf_command.extend(["--title", args.title])
        pdf_result = run_step(pdf_command)
        if pdf_result.returncode != 0:
            handle_pdf_failure(
                result=pdf_result,
                markdown_output=markdown_output,
                script_path=base_dir / "openapi_to_artifacts.py",
                args=args,
            )
        emit_process_output(pdf_result)
        outputs.append(pdf_output)

    if transient_markdown and markdown_output.exists():
        markdown_output.unlink()

    for item in outputs:
        print(item)


if __name__ == "__main__":
    main()
