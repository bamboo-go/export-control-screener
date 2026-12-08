"""取引先調査ドキュメント（JSON）の検証・正規化。

JSON は作業の再開用で、利用者が書き換えられる。証跡には PDF と report_exports（ハッシュ値）を使う。
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field, field_validator

from app.dossier.definition import CHECK_ANSWERS, LIMITS, SCHEMA_VERSION, SECTION_BY_ID, SECTIONS


class Received(BaseModel):
    name: str = Field("", max_length=300)
    country: str = Field("", max_length=64)
    address: str = Field("", max_length=500)


class Verification(BaseModel):
    """AIで収集した情報を人が一次情報で確認した記録。hash は確認時点のセクション値。"""

    by: str = Field(max_length=255)
    at: datetime
    hash: str = Field(max_length=64)


class SectionData(BaseModel):
    values: dict[str, Any] = Field(default_factory=dict)
    sources: str = ""
    verification: Verification | None = None


class ScreeningCandidate(BaseModel):
    list_source: str = Field(max_length=32)
    source_entry_id: str = Field(max_length=128)
    primary_name: str = Field(max_length=500)
    country: str | None = Field(None, max_length=64)
    match_type: str = Field("", max_length=16)
    score: float
    level: str = Field(max_length=16)


class ScreeningEntry(BaseModel):
    target_id: str = Field(max_length=64)
    kind: str = Field(max_length=32)
    name: str = Field(max_length=300)
    aliases: list[str] = Field(default_factory=list, max_length=30)
    country: str = Field("", max_length=64)
    level: str = Field(max_length=16)
    top_score: float
    log_id: int | None = None
    screened_at: datetime
    screened_by: str = Field("", max_length=255)
    candidates: list[ScreeningCandidate] = Field(default_factory=list, max_length=20)
    lists_as_of: dict[str, str | None] = Field(default_factory=dict)


class DossierDoc(BaseModel):
    schema_version: int = SCHEMA_VERSION
    document_id: str = Field(default_factory=lambda: str(uuid.uuid4()), max_length=64)
    created_at: datetime | None = None
    created_by: str = Field("", max_length=255)
    updated_at: datetime | None = None
    received: Received = Field(default_factory=Received)
    sections: dict[str, SectionData] = Field(default_factory=dict)
    screening: list[ScreeningEntry] = Field(default_factory=list, max_length=100)

    @field_validator("schema_version")
    @classmethod
    def _version(cls, v: int) -> int:
        if v > SCHEMA_VERSION:
            raise ValueError(f"unsupported schema_version {v} (this system supports up to {SCHEMA_VERSION})")
        return v


def _clip(v: Any, limit: int) -> str:
    return ("" if v is None else str(v)).strip()[:limit]


def normalize_values(section_id: str, values: dict[str, Any]) -> dict[str, Any]:
    """定義にある項目だけを残し、型と長さを揃える。"""
    section = SECTION_BY_ID[section_id]
    out: dict[str, Any] = {}
    for f in section["fields"]:
        raw = values.get(f["id"])
        t = f["type"]
        if t in ("text", "select"):
            v = _clip(raw, LIMITS["text"])
            if t == "select" and v and v not in f["options"]:
                v = ""
            out[f["id"]] = v
        elif t == "textarea":
            out[f["id"]] = _clip(raw, LIMITS["textarea"])
        elif t == "table":
            rows = []
            for r in (raw if isinstance(raw, list) else [])[: LIMITS["rows"]]:
                if not isinstance(r, dict):
                    continue
                row = {c["id"]: _clip(r.get(c["id"]), LIMITS["cell"]) for c in f["columns"]}
                if any(row.values()):
                    row["_id"] = _clip(r.get("_id"), 32) or uuid.uuid4().hex[:8]
                    rows.append(row)
            out[f["id"]] = rows
        elif t == "checklist":
            src = raw if isinstance(raw, dict) else {}
            out[f["id"]] = {
                i["id"]: (src.get(i["id"]) if src.get(i["id"]) in CHECK_ANSWERS else "") for i in f["items"]
            }
    return out


def section_hash(values: dict[str, Any]) -> str:
    """確認時点の値のハッシュ。フロントエンド（dossier/hash.ts）と同じ正規化 JSON を使う。"""
    canon = json.dumps(values, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canon.encode("utf-8")).hexdigest()


def normalize_doc(doc: DossierDoc) -> DossierDoc:
    sections: dict[str, SectionData] = {}
    for s in SECTIONS:
        data = doc.sections.get(s["id"]) or SectionData()
        values = normalize_values(s["id"], data.values)
        verification = data.verification if s["source"] == "ai" else None
        sections[s["id"]] = SectionData(
            values=values, sources=_clip(data.sources, LIMITS["sources"]), verification=verification
        )
    return doc.model_copy(update={"sections": sections})


def verification_status(doc: DossierDoc, section_id: str) -> str:
    """VERIFIED / CHANGED（確認後に内容が変わった）/ UNVERIFIED"""
    data = doc.sections.get(section_id)
    if not data or not data.verification:
        return "UNVERIFIED"
    return "VERIFIED" if data.verification.hash == section_hash(data.values) else "CHANGED"


def canonical_json(doc: DossierDoc) -> str:
    return json.dumps(doc.model_dump(mode="json"), ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def subject_name(doc: DossierDoc) -> str:
    b = doc.sections.get("basic")
    v = b.values if b else {}
    return (v.get("official_name") or v.get("english_name") or doc.received.name or "").strip()
