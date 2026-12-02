"""Output blocks: what a run hands back to the person who ran it."""

import asyncio
import html
import io
import re
from typing import Any, Dict, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.workflow_engine import store
from app.workflow_engine.registry import Block, BlockError, StepContext, register
from app.workflow_engine.render import markdown_to_html, text_to_html


class DisplayConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    label: str = Field(default="Result", max_length=80, title="Heading")
    value: Any = Field(default="{{trigger.text}}", title="Value", description="Usually {{steps.<id>.output.text}}",
                       json_schema_extra={"ui": "textarea", "template": True})
    format: Literal["markdown", "text", "json"] = Field(default="markdown", title="Show as")


@register
class Display(Block):
    type = "output.display"
    kind = "output"
    name = "Show result"
    description = "Show a value as the run's result"
    icon = "message-square"
    Config = DisplayConfig
    output_schema = {"type": "object", "properties": {"label": {"type": "string"}, "value": {},
                                                      "format": {"type": "string"}}}

    async def run(self, ctx: StepContext, config: DisplayConfig) -> Dict[str, Any]:
        return {"label": config.label, "value": config.value, "format": config.format}


PDF_CSS = """
body { font-family: sans-serif; font-size: 10.5pt; line-height: 1.45; color: #1a1a1a; }
h1 { font-size: 20pt; margin: 0 0 8pt 0; } h2 { font-size: 15pt; margin: 14pt 0 6pt 0; }
h3 { font-size: 12pt; margin: 12pt 0 4pt 0; } p { margin: 0 0 7pt 0; }
code, pre { font-family: monospace; font-size: 9pt; background: #f2f2f2; }
table { border-collapse: collapse; } th, td { border: 1px solid #bbb; padding: 3pt 5pt; }
.title { font-size: 22pt; font-weight: bold; margin-bottom: 12pt; }
"""
MAX_PDF_CHARS = 300_000


def render_pdf(title: str, content: str, fmt: str) -> tuple:
    """(PDF bytes, pages). PyMuPDF's Story lays out HTML across A4 pages."""
    import fitz
    body = markdown_to_html(content) if fmt == "markdown" else text_to_html(content)
    head = f'<div class="title">{html.escape(title)}</div>' if title.strip() else ""
    story = fitz.Story(html=f"<body>{head}{body}</body>", user_css=PDF_CSS)
    buf = io.BytesIO()
    writer = fitz.DocumentWriter(buf)
    page_rect = fitz.paper_rect("a4")
    where = page_rect + (50, 56, -50, -56)
    pages, more = 0, True
    while more:
        device = writer.begin_page(page_rect)
        more, _ = story.place(where)
        story.draw(device)
        writer.end_page()
        pages += 1
        if pages > 200:
            raise BlockError("The PDF would be longer than 200 pages.")
    writer.close()
    return buf.getvalue(), pages


class ExportPDFConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(default="Report", title="Title", json_schema_extra={"template": True})
    content: str = Field(default="{{trigger.text}}", title="Content",
                         description="Usually {{steps.<id>.output.text}}",
                         json_schema_extra={"ui": "textarea", "template": True})
    format: Literal["markdown", "text"] = Field(default="markdown", title="Content is")
    filename: str = Field(default="report", title="File name",
                          json_schema_extra={"template": True})


@register
class ExportPDF(Block):
    type = "output.export_pdf"
    kind = "output"
    name = "Export PDF"
    description = "Render a downloadable file"
    icon = "download"
    Config = ExportPDFConfig
    default_timeout_s = 120
    output_schema = {"type": "object", "properties": {"file_id": {"type": "string"}, "name": {"type": "string"},
                                                      "size": {"type": "integer"}, "pages": {"type": "integer"}}}

    async def run(self, ctx: StepContext, cfg: ExportPDFConfig) -> Dict[str, Any]:
        content = str(cfg.content or "")
        if not content.strip():
            raise BlockError("There's nothing to put in the PDF.")
        if len(content) > MAX_PDF_CHARS:
            raise BlockError("The content is longer than 300,000 characters.")
        try:
            data, pages = await asyncio.to_thread(render_pdf, str(cfg.title), content, cfg.format)
        except BlockError:
            raise
        except Exception as exc:
            raise BlockError(f"Couldn't make the PDF: {exc}")
        name = re.sub(r"[^A-Za-z0-9 _.-]+", "", str(cfg.filename)).strip(" .")[:80] or "report"
        if not name.lower().endswith(".pdf"):
            name += ".pdf"
        row = await asyncio.to_thread(store.save_file, ctx.workspace_id, None, name, "application/pdf", data)
        return {"file_id": str(row["id"]), "name": row["name"], "size": row["size"], "pages": pages}
