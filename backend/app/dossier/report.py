"""取引先調査レポートの PDF 生成（HTML テンプレート → WeasyPrint）。"""

from __future__ import annotations

from collections import Counter
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from jinja2 import Environment, FileSystemLoader, select_autoescape
from markupsafe import Markup

from app.dossier.definition import SECTIONS
from app.dossier.model import DossierDoc, subject_name, verification_status

_env = Environment(
    loader=FileSystemLoader(Path(__file__).parent / "templates"),
    autoescape=select_autoescape(["html"]),
    trim_blocks=True,
    lstrip_blocks=True,
)


def css_str(v: object) -> Markup:
    """CSS の content: "..." に埋め込む文字列。<style> 内は HTML エスケープが効かないため CSS 用に処理する。"""
    s = str(v or "").replace("\\", "\\\\").replace('"', '\\"').replace("<", "").replace(">", "")
    return Markup(" ".join(s.split()))


_env.filters["css_str"] = css_str

STATUS_LABEL = {"VERIFIED": "確認済", "CHANGED": "未確認（確認後に変更あり）", "UNVERIFIED": "未確認"}


def _fmt(tz: ZoneInfo):
    def f(v: datetime | str | None) -> str:
        if not v:
            return "-"
        if isinstance(v, str):
            try:
                v = datetime.fromisoformat(v)
            except ValueError:
                return v
        return v.astimezone(tz).strftime("%Y-%m-%d %H:%M")

    return f


def render_html(doc: DossierDoc, exported_by: str, exported_at: datetime, content_sha256: str, tz_name: str) -> str:
    tz = ZoneInfo(tz_name)
    statuses = {s["id"]: verification_status(doc, s["id"]) for s in SECTIONS if s["source"] == "ai"}
    concerns = doc.sections.get("concerns")
    checks = (concerns.values.get("checks") if concerns else None) or {}
    summary = {
        "unverified": [s["title"] for s in SECTIONS if statuses.get(s["id"], "VERIFIED") != "VERIFIED"],
        "concern_hits": sum(1 for v in checks.values() if v == "該当"),
        "concern_unknown": sum(1 for v in checks.values() if v in ("", "未確認")),
        "screening_levels": Counter(e.level for e in doc.screening),
    }
    return _env.get_template("report.html").render(
        doc=doc,
        sections=SECTIONS,
        statuses=statuses,
        status_label=STATUS_LABEL,
        subject=subject_name(doc) or "（名称未入力）",
        exported_by=exported_by,
        exported_at=exported_at,
        sha256=content_sha256,
        summary=summary,
        fmt=_fmt(tz),
        tz_name=tz_name,
    )


def render_pdf(doc: DossierDoc, exported_by: str, exported_at: datetime, content_sha256: str, tz_name: str) -> bytes:
    from weasyprint import HTML  # 重い依存なので遅延 import

    html = render_html(doc, exported_by, exported_at, content_sha256, tz_name)
    return HTML(string=html, base_url=str(Path(__file__).parent / "templates")).write_pdf()
