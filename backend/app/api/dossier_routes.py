"""取引先調査（需要者審査の情報整理）の API。"""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.core import ROLE_ADMIN, ROLE_OPERATOR, Principal
from app.auth.deps import require_role
from app.config import get_settings
from app.db import get_db
from app.dossier.definition import SECTIONS, public_definition
from app.dossier.model import DossierDoc, canonical_json, normalize_doc, subject_name, verification_status
from app.dossier.report import render_pdf
from app.models import ReportExport

router = APIRouter(prefix="/api/dossiers")
operator = require_role(ROLE_OPERATOR)


@router.get("/definition")
def definition(_: Principal = Depends(operator)) -> dict[str, Any]:
    """項目定義（画面・AI プロンプト・PDF 共通）。"""
    return public_definition()


@router.post("/normalize", response_model=DossierDoc)
def normalize(doc: DossierDoc, _: Principal = Depends(operator)) -> DossierDoc:
    """読み込んだ JSON を検証し、現在の項目定義に合わせて正規化して返す（保存はしない）。"""
    return normalize_doc(doc)


@router.post("/report.pdf", response_class=Response)
def report_pdf(doc: DossierDoc, p: Principal = Depends(operator), db: Session = Depends(get_db)) -> Response:
    s = get_settings()
    doc = normalize_doc(doc)
    sha = hashlib.sha256(canonical_json(doc).encode("utf-8")).hexdigest()
    now = datetime.now(UTC)
    pdf = render_pdf(doc, p.username, now, sha, s.scheduler_timezone)

    name = subject_name(doc)
    db.add(
        ReportExport(
            document_id=doc.document_id,
            subject_name=name,
            schema_version=doc.schema_version,
            content_sha256=sha,
            unverified_sections=[
                x["id"] for x in SECTIONS if x["source"] == "ai" and verification_status(doc, x["id"]) != "VERIFIED"
            ],
            screening_count=len(doc.screening),
            exported_by=p.username,
            exported_at=now,
        )
    )
    filename = f"取引先調査_{name or 'untitled'}_{now.strftime('%Y%m%d')}.pdf".replace("/", "_")
    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f"attachment; filename=\"dossier.pdf\"; filename*=UTF-8''{quote(filename)}",
            "X-Content-SHA256": sha,
        },
    )


@router.get("/exports")
def exports(
    limit: int = Query(50, ge=1, le=500), p: Principal = Depends(operator), db: Session = Depends(get_db)
) -> list[dict[str, Any]]:
    """PDF 出力記録。admin は全員分、それ以外は自分の出力分。"""
    stmt = select(ReportExport).order_by(ReportExport.id.desc()).limit(limit)
    if not p.has_role(ROLE_ADMIN):
        stmt = stmt.where(ReportExport.exported_by == p.username)
    return [
        {c.name: getattr(r, c.name) for c in ReportExport.__table__.columns} for r in db.scalars(stmt).all()
    ]
