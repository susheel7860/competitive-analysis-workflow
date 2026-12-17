"""Render the report JSON into HTML and Markdown (deterministic templates - the LLM never writes HTML)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, select_autoescape

from ..report_schema import DIMENSIONS

_env = Environment(
    loader=FileSystemLoader(Path(__file__).resolve().parent.parent / "templates"),
    autoescape=select_autoescape(enabled_extensions=("html", "j2"), default_for_string=True),
    trim_blocks=True,
    lstrip_blocks=True,
)
_md_env = Environment(
    loader=FileSystemLoader(Path(__file__).resolve().parent.parent / "templates"),
    autoescape=False, trim_blocks=True, lstrip_blocks=True,
)


def _context(report: dict[str, Any]) -> dict[str, Any]:
    src_num: dict[str, int] = {}
    for s in report.get("sources", []):
        src_num.setdefault(s["url"], len(src_num) + 1)
    sources_by_id = {s["id"]: s for s in report.get("sources", [])}
    facts = {f["id"]: f for f in report.get("facts", [])}
    fact_urls = {fid: list(dict.fromkeys(sources_by_id[s]["url"] for s in f["source_ids"] if s in sources_by_id))
                 for fid, f in facts.items()}
    return {"r": report, "keys": ["customer", "competitor_1", "competitor_2"], "src_num": src_num,
            "facts": facts, "fact_urls": fact_urls, "labels": dict(DIMENSIONS)}


def render_html(report: dict[str, Any]) -> str:
    return _env.get_template("report.html.j2").render(**_context(report))


def render_markdown(report: dict[str, Any]) -> str:
    return _md_env.get_template("report.md.j2").render(**_context(report))
