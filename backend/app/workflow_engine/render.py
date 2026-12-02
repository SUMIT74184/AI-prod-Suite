"""
workflow_engine/render.py
=========================
Markdown to HTML for emails and PDFs. Raw HTML in the text is escaped, not
passed through, and images are dropped, so workflow output can't inject
markup or make the server fetch remote files.
"""

import html

from markdown_it import MarkdownIt

_md = MarkdownIt("commonmark", {"html": False, "linkify": False, "typographer": False}).enable("table")
_md.disable("image")


def markdown_to_html(text: str) -> str:
    return _md.render(text or "")


def text_to_html(text: str) -> str:
    return "<p>" + html.escape(text or "").replace("\n\n", "</p><p>").replace("\n", "<br>") + "</p>"
