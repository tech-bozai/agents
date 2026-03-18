#!/usr/bin/env python3
"""Render API Markdown documents to PDF."""

from __future__ import annotations

import argparse
import html
import re
from pathlib import Path
from typing import Any

REPORTLAB_IMPORT_ERROR: ModuleNotFoundError | None = None

try:
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, StyleSheet1, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.cidfonts import UnicodeCIDFont
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import (
        ListFlowable,
        ListItem,
        Paragraph,
        Preformatted,
        SimpleDocTemplate,
        Spacer,
        Table,
        TableStyle,
    )
except ModuleNotFoundError as exc:
    if exc.name == "reportlab":
        REPORTLAB_IMPORT_ERROR = exc
    else:
        raise

TITLE_RE = re.compile(r"^(#{1,6})\s+(.*)$")
BULLET_RE = re.compile(r"^\s*-\s+(.*)$")
INLINE_CODE_RE = re.compile(r"`([^`]+)`")
LATIN_RE = re.compile(r"[A-Za-z0-9_./:{}@#%&=+\\-]+(?:\s+[A-Za-z0-9_./:{}@#%&=+\\-]+)*")

PDF_FONT_NAME = "STSong-Light"
PDF_LATIN_FONT_NAME = "Helvetica"
PDF_CODE_FONT_NAME = "Courier"
PDF_LATIN_FONT_CANDIDATES = (
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "/Library/Fonts/Arial.ttf",
    "/System/Library/Fonts/Supplemental/Verdana.ttf",
)
PDF_CODE_FONT_CANDIDATES = (
    "/System/Library/Fonts/Supplemental/Courier New.ttf",
    "/System/Library/Fonts/Supplemental/Courier New Bold.ttf",
    "/System/Library/Fonts/Monaco.ttf",
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="将 Markdown 接口文档渲染为 PDF。")
    parser.add_argument("input", help="输入 Markdown 文件路径。")
    parser.add_argument("--output", required=True, help="输出 PDF 文件路径。")
    parser.add_argument("--title", help="覆盖 PDF 文档标题。")
    return parser.parse_args()


def register_fonts() -> None:
    global PDF_FONT_NAME
    global PDF_LATIN_FONT_NAME
    global PDF_CODE_FONT_NAME

    try:
        pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
    except Exception:
        pass

    PDF_FONT_NAME = "STSong-Light"
    PDF_LATIN_FONT_NAME = "Helvetica"
    PDF_CODE_FONT_NAME = "Courier"
    for path in PDF_LATIN_FONT_CANDIDATES:
        try:
            if Path(path).exists():
                pdfmetrics.registerFont(TTFont("ApiDocLatin", path))
                PDF_LATIN_FONT_NAME = "ApiDocLatin"
                break
        except Exception:
            continue
    for path in PDF_CODE_FONT_CANDIDATES:
        try:
            if Path(path).exists():
                pdfmetrics.registerFont(TTFont("ApiDocCode", path))
                PDF_CODE_FONT_NAME = "ApiDocCode"
                break
        except Exception:
            continue


def build_styles() -> StyleSheet1:
    styles = getSampleStyleSheet()
    body_font = PDF_FONT_NAME

    styles.add(
        ParagraphStyle(
            name="ApiTitle",
            parent=styles["Title"],
            fontName=body_font,
            fontSize=18,
            leading=22,
            alignment=TA_CENTER,
            textColor=colors.HexColor("#16324F"),
            spaceAfter=6 * mm,
        )
    )
    styles.add(
        ParagraphStyle(
            name="ApiHeading1",
            parent=styles["Heading1"],
            fontName=body_font,
            fontSize=14.5,
            leading=18,
            textColor=colors.HexColor("#1F4E79"),
            spaceBefore=4.5 * mm,
            spaceAfter=2 * mm,
        )
    )
    styles.add(
        ParagraphStyle(
            name="ApiHeading2",
            parent=styles["Heading2"],
            fontName=body_font,
            fontSize=12,
            leading=15.5,
            textColor=colors.HexColor("#24557A"),
            spaceBefore=3 * mm,
            spaceAfter=1.5 * mm,
        )
    )
    styles.add(
        ParagraphStyle(
            name="ApiHeading3",
            parent=styles["Heading3"],
            fontName=body_font,
            fontSize=10.5,
            leading=13.5,
            textColor=colors.HexColor("#2D6A8F"),
            spaceBefore=2.5 * mm,
            spaceAfter=1 * mm,
        )
    )
    styles.add(
        ParagraphStyle(
            name="ApiBody",
            parent=styles["BodyText"],
            fontName=body_font,
            fontSize=9.6,
            leading=14,
            textColor=colors.HexColor("#1A1A1A"),
            spaceAfter=2 * mm,
        )
    )
    styles.add(
        ParagraphStyle(
            name="ApiBullet",
            parent=styles["BodyText"],
            fontName=body_font,
            fontSize=9.6,
            leading=14,
            leftIndent=3 * mm,
            firstLineIndent=0,
            spaceAfter=1 * mm,
        )
    )
    styles.add(
        ParagraphStyle(
            name="ApiCode",
            parent=styles["Code"],
            fontName=PDF_CODE_FONT_NAME,
            fontSize=8.6,
            leading=12.2,
            leftIndent=4 * mm,
            rightIndent=3 * mm,
            spaceBefore=1.5 * mm,
            spaceAfter=3 * mm,
            backColor=colors.HexColor("#F6F8FA"),
            borderPadding=8,
            borderRadius=None,
        )
    )
    styles.add(
        ParagraphStyle(
            name="ApiTableCell",
            parent=styles["BodyText"],
            fontName=body_font,
            fontSize=9,
            leading=12.5,
            wordWrap="CJK",
            textColor=colors.HexColor("#202124"),
        )
    )
    styles.add(
        ParagraphStyle(
            name="ApiTableHeader",
            parent=styles["BodyText"],
            fontName=body_font,
            fontSize=9.2,
            leading=12.5,
            wordWrap="CJK",
            textColor=colors.white,
        )
    )
    return styles


def wrap_latin_runs(text: str) -> str:
    def repl(match: re.Match[str]) -> str:
        token = match.group(0)
        return f"<font name='{PDF_LATIN_FONT_NAME}'>{token}</font>"

    return LATIN_RE.sub(repl, text)


def inline_to_paragraph_text(text: str) -> str:
    parts = INLINE_CODE_RE.split(text.strip())
    rendered: list[str] = []
    for index, part in enumerate(parts):
        escaped = html.escape(part)
        if index % 2 == 1:
            rendered.append(
                f"<font name='{PDF_LATIN_FONT_NAME}' backColor='#EEF3F8'>{escaped}</font>"
            )
        else:
            rendered.append(wrap_latin_runs(escaped))
    return "".join(rendered).replace("\n", "<br/>")


def split_table_row(line: str) -> list[str]:
    text = line.strip()
    if text.startswith("|"):
        text = text[1:]
    if text.endswith("|"):
        text = text[:-1]
    return [cell.strip() for cell in text.split("|")]


def is_table_separator(line: str) -> bool:
    cells = split_table_row(line)
    return all(cell and set(cell) <= {"-", ":"} for cell in cells)


def flush_paragraph(buffer: list[str], story: list[Any], styles: StyleSheet1) -> None:
    if not buffer:
        return
    text = " ".join(part.strip() for part in buffer if part.strip())
    if text:
        story.append(Paragraph(inline_to_paragraph_text(text), styles["ApiBody"]))
    buffer.clear()


def flush_bullets(buffer: list[str], story: list[Any], styles: StyleSheet1) -> None:
    if not buffer:
        return
    items = [
        ListItem(Paragraph(inline_to_paragraph_text(item), styles["ApiBullet"]))
        for item in buffer
    ]
    story.append(
        ListFlowable(
            items,
            bulletType="bullet",
            start="circle",
            leftIndent=2 * mm,
            bulletFontName=PDF_LATIN_FONT_NAME,
            bulletFontSize=7,
            bulletColor=colors.HexColor("#1F4E79"),
        )
    )
    story.append(Spacer(1, 1 * mm))
    buffer.clear()


def compute_col_widths(rows: list[list[str]], available_width: float) -> list[float]:
    headers = rows[0] if rows else []
    weight_map = {
        "字段": 1.4,
        "字段名": 1.5,
        "参数名": 1.6,
        "位置": 1.0,
        "类型": 1.1,
        "必填": 0.9,
        "必返": 0.9,
        "请求方式": 1.2,
        "请求路径": 2.5,
        "Content-Type": 1.9,
        "鉴权方式": 1.8,
        "说明": 3.0,
        "备注": 2.2,
        "示例": 2.2,
        "约束": 2.0,
        "调用说明": 3.0,
        "触发条件": 2.4,
        "处理建议": 2.4,
        "错误码/状态码": 1.8,
        "含义": 2.0,
    }
    weights: list[float] = []
    for header in headers:
        weights.append(weight_map.get(header, 1.6))
    if not weights:
        return [available_width]
    total = sum(weights)
    return [available_width * (weight / total) for weight in weights]


def flush_table(buffer: list[str], story: list[Any], styles: StyleSheet1) -> None:
    if not buffer:
        return
    rows = [split_table_row(line) for line in buffer]
    buffer.clear()
    if len(rows) < 2 or is_table_separator("| " + " | ".join(rows[1]) + " |"):
        separator_index = 1
    else:
        separator_index = None

    if separator_index is not None:
        data_rows = [rows[0]] + rows[separator_index + 1 :]
    else:
        data_rows = rows

    col_count = max(len(row) for row in data_rows)
    normalized: list[list[Any]] = []
    for row_index, row in enumerate(data_rows):
        padded = row + [""] * (col_count - len(row))
        style_name = "ApiTableHeader" if row_index == 0 else "ApiTableCell"
        normalized.append(
            [Paragraph(inline_to_paragraph_text(cell or "-"), styles[style_name]) for cell in padded]
        )

    available_width = A4[0] - 32 * mm
    col_widths = compute_col_widths(data_rows, available_width)
    if len(col_widths) < col_count:
        col_widths.extend([available_width / col_count] * (col_count - len(col_widths)))
    table = Table(normalized, colWidths=col_widths[:col_count], repeatRows=1, hAlign="LEFT")
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#2B6D8A")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#C9D3DD")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("BACKGROUND", (0, 1), (-1, -1), colors.HexColor("#FBFCFE")),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F7FAFC")]),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    story.append(table)
    story.append(Spacer(1, 3 * mm))


def flush_code(buffer: list[str], story: list[Any], styles: StyleSheet1) -> None:
    if not buffer:
        return
    story.append(Preformatted("\n".join(buffer), styles["ApiCode"]))
    story.append(Spacer(1, 2 * mm))
    buffer.clear()


def parse_markdown(markdown: str, styles: StyleSheet1) -> list[Any]:
    story: list[Any] = []
    paragraph_buffer: list[str] = []
    bullet_buffer: list[str] = []
    table_buffer: list[str] = []
    code_buffer: list[str] = []
    in_code = False

    for raw_line in markdown.splitlines():
        line = raw_line.rstrip("\n")

        if in_code:
            if line.strip().startswith("```"):
                flush_code(code_buffer, story, styles)
                in_code = False
            else:
                code_buffer.append(line)
            continue

        if line.strip().startswith("```"):
            flush_paragraph(paragraph_buffer, story, styles)
            flush_bullets(bullet_buffer, story, styles)
            flush_table(table_buffer, story, styles)
            in_code = True
            continue

        heading_match = TITLE_RE.match(line)
        if heading_match:
            flush_paragraph(paragraph_buffer, story, styles)
            flush_bullets(bullet_buffer, story, styles)
            flush_table(table_buffer, story, styles)
            level = len(heading_match.group(1))
            text = inline_to_paragraph_text(heading_match.group(2))
            if level == 1:
                story.append(Paragraph(text, styles["ApiTitle"]))
            elif level == 2:
                story.append(Paragraph(text, styles["ApiHeading1"]))
            elif level == 3:
                story.append(Paragraph(text, styles["ApiHeading2"]))
            else:
                story.append(Paragraph(text, styles["ApiHeading3"]))
            continue

        if line.strip().startswith("|"):
            flush_paragraph(paragraph_buffer, story, styles)
            flush_bullets(bullet_buffer, story, styles)
            table_buffer.append(line)
            continue
        if table_buffer:
            flush_table(table_buffer, story, styles)

        bullet_match = BULLET_RE.match(line)
        if bullet_match:
            flush_paragraph(paragraph_buffer, story, styles)
            bullet_buffer.append(bullet_match.group(1))
            continue
        if bullet_buffer and not line.strip():
            flush_bullets(bullet_buffer, story, styles)
            continue

        if not line.strip():
            flush_paragraph(paragraph_buffer, story, styles)
            flush_bullets(bullet_buffer, story, styles)
            continue

        paragraph_buffer.append(line)

    if in_code:
        flush_code(code_buffer, story, styles)
    flush_table(table_buffer, story, styles)
    flush_bullets(bullet_buffer, story, styles)
    flush_paragraph(paragraph_buffer, story, styles)
    return story


def add_page_number(canvas: Any, doc: Any) -> None:
    canvas.saveState()
    canvas.setFont("Helvetica", 8)
    canvas.setFillColor(colors.HexColor("#6B7280"))
    canvas.drawRightString(A4[0] - 16 * mm, 9 * mm, f"Page {doc.page}")
    canvas.restoreState()


def render_pdf(markdown_path: Path, output_path: Path, title_override: str | None) -> None:
    register_fonts()
    styles = build_styles()
    markdown = markdown_path.read_text(encoding="utf-8")
    story = parse_markdown(markdown, styles)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    doc = SimpleDocTemplate(
        str(output_path),
        pagesize=A4,
        leftMargin=16 * mm,
        rightMargin=16 * mm,
        topMargin=12 * mm,
        bottomMargin=12 * mm,
        title=title_override or markdown_path.stem,
        author="api-doc-drafter",
        pageCompression=0,
    )
    doc.build(story, onFirstPage=add_page_number, onLaterPages=add_page_number)


def main() -> None:
    if REPORTLAB_IMPORT_ERROR is not None:
        raise SystemExit(
            "缺少 Python 依赖 reportlab。\n"
            "请先安装后再生成 PDF：\n"
            "python3 -m pip install reportlab\n"
            "或\n"
            "uv pip install reportlab"
        )
    args = parse_args()
    render_pdf(Path(args.input), Path(args.output), args.title)


if __name__ == "__main__":
    main()
