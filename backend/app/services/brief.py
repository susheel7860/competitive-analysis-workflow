"""Short summary ("brief") of a finished report: the part a busy manager actually reads.

Built from the stored report JSON with plain code, no extra LLM call. So it costs nothing, is instant, and can
never say something the full report does not say. Every item keeps the source URLs of the report item it came from.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, select_autoescape

_TEMPLATES = Path(__file__).resolve().parent.parent / "templates"
_html = Environment(loader=FileSystemLoader(_TEMPLATES), autoescape=select_autoescape(["j2"]),
                    trim_blocks=True, lstrip_blocks=True)
_text = Environment(loader=FileSystemLoader(_TEMPLATES), autoescape=False, trim_blocks=True, lstrip_blocks=True)

_CONF = {"high": 0, "medium": 1, "low": 2}


def _top(items: list[dict], n: int) -> list[dict]:
    """Most confident first, then report order; keep statement + up to 2 source URLs."""
    ranked = sorted(enumerate(items), key=lambda p: (_CONF.get(p[1].get("confidence"), 3), p[0]))
    return [{"statement": it["statement"], "source_urls": it.get("source_urls", [])[:2]} for _, it in ranked[:n]]


def build_brief(report: dict[str, Any]) -> dict[str, Any]:
    names = {k: v["name"] for k, v in report["companies"].items()}
    own = next((a for a in report.get("strengths_weaknesses", []) if a.get("company_key") == "customer"), {})
    recs = sorted(report.get("recommendations", []), key=lambda r: r.get("priority", 99))
    quality = report.get("quality", {})
    return {
        "headline": f"{names['customer']} vs {names['competitor_1']} and {names['competitor_2']}",
        "bottom_line": report.get("executive_summary", {}).get("text", ""),
        "where_you_lead": _top(own.get("strengths", []), 3),
        "where_you_trail": _top(own.get("weaknesses", []), 3),
        "biggest_opportunities": _top(report.get("opportunities", []), 2),
        "biggest_threats": _top(report.get("threats", []), 2),
        "do_next": [{"priority": r["priority"], "title": r["title"], "impact": r["expected_impact"],
                     "effort": r["effort"]} for r in recs[:3]],
        "evidence": {"sources": quality.get("sources_used", len(report.get("sources", []))),
                     "facts": quality.get("facts_kept", len(report.get("facts", []))),
                     "not_publicly_available": quality.get("unavailable_cells", 0),
                     "generated_at": report.get("generated_at")},
    }


def render_brief_html(brief: dict[str, Any]) -> str:
    return _html.get_template("brief.html.j2").render(b=brief)


def render_brief_text(brief: dict[str, Any]) -> str:
    return _text.get_template("brief.txt.j2").render(b=brief)
