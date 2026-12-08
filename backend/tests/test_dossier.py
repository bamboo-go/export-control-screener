from datetime import UTC, datetime

import pytest

from app.dossier.definition import SECTIONS
from app.dossier.model import (
    DossierDoc,
    canonical_json,
    normalize_doc,
    section_hash,
    verification_status,
)
from app.dossier.report import render_html

# フロントエンド（src/dossier/dossier.test.ts）と同じテストベクタ。両者のハッシュが一致することを保証する
HASH_VECTOR = {"b": "日本語 & \"quote\"", "a": [{"_id": "r1", "name": "Alpha"}], "c": {"y": "", "x": "非該当"}}
HASH_EXPECTED = "a5417a398e8dbeceb7bbfd41455ac18a04541a4e482132f027603875d5b908bc"


def test_definition_invariants():
    ids = [s["id"] for s in SECTIONS]
    assert len(ids) == len(set(ids))
    for s in SECTIONS:
        labels = [f["label"] for f in s["fields"]]
        assert len(labels) == len(set(labels)), s["id"]
        # AI 回答の読み取り（「項目名: 値」形式）のため、ラベルにコロンを含めない
        assert not any(":" in x or "：" in x for x in labels), s["id"]
        if s["source"] == "ai":
            assert sum(1 for f in s["fields"] if f["type"] == "table") <= 1, s["id"]
            assert s.get("ai_instruction"), s["id"]


def test_section_hash_matches_frontend_vector():
    assert section_hash(HASH_VECTOR) == HASH_EXPECTED


def _doc(**sections):
    return DossierDoc.model_validate({"created_by": "alice", "received": {"name": "Exampel Dynamics"}, "sections": sections})


def test_normalize_keeps_only_defined_fields_and_types():
    doc = normalize_doc(
        _doc(
            basic={"values": {"official_name": "  Example Dynamics Co., Ltd.  ", "unknown": "x", "country": 123}},
            ownership={"values": {"owners": [{"name": "Alpha", "share": "60%", "evil": "x"}, {"name": ""}, "bad"]}},
            transaction={"values": {"end_user_type": "でたらめ"}, "verification": {"by": "x", "at": "2026-01-01T00:00:00Z", "hash": "h"}},
            concerns={"values": {"checks": {"payment": "該当", "route": "maybe"}}},
            nosuch={"values": {"a": 1}},
        )
    )
    b = doc.sections["basic"].values
    assert b["official_name"] == "Example Dynamics Co., Ltd." and b["country"] == "123" and "unknown" not in b
    owners = doc.sections["ownership"].values["owners"]
    assert len(owners) == 1 and owners[0]["name"] == "Alpha" and "evil" not in owners[0] and owners[0]["_id"]
    assert doc.sections["transaction"].values["end_user_type"] == ""
    assert doc.sections["transaction"].verification is None  # 社内情報には確認チェックを持たせない
    checks = doc.sections["concerns"].values["checks"]
    assert checks["payment"] == "該当" and checks["route"] == ""
    assert "nosuch" not in doc.sections and set(doc.sections) == {s["id"] for s in SECTIONS}


def test_verification_status_detects_changes():
    doc = normalize_doc(_doc(basic={"values": {"official_name": "Foo"}}))
    values = doc.sections["basic"].values
    doc.sections["basic"].verification = {"by": "alice", "at": datetime.now(UTC), "hash": section_hash(values)}
    doc = DossierDoc.model_validate(doc.model_dump())
    assert verification_status(doc, "basic") == "VERIFIED"
    doc.sections["basic"].values["official_name"] = "Bar"
    assert verification_status(doc, "basic") == "CHANGED"
    assert verification_status(doc, "business") == "UNVERIFIED"


def test_future_schema_version_rejected():
    with pytest.raises(ValueError):
        DossierDoc.model_validate({"schema_version": 999})


def test_render_html_escapes_and_summarizes():
    doc = normalize_doc(
        _doc(
            basic={"values": {"official_name": "<script>x</script> & Co \"Q\""}},
            concerns={"values": {"checks": {"payment": "該当"}}},
        )
    )
    html = render_html(doc, "bob", datetime.now(UTC), "abc123", "Asia/Tokyo")
    assert "<script>x</script>" not in html and "&lt;script&gt;" in html
    assert 'content: "scriptx/script & Co \\"Q\\""' in html  # CSS 側は < > を除去し " をエスケープ
    assert "該当 1 件" in html and "未実施" in html and "abc123" in html
    assert "審査結論" in html


def test_canonical_json_is_stable():
    doc = normalize_doc(_doc(basic={"values": {"official_name": "Foo"}}))
    assert canonical_json(doc) == canonical_json(DossierDoc.model_validate_json(doc.model_dump_json()))


def test_render_pdf_produces_pdf():
    pytest.importorskip("weasyprint")
    from app.dossier.report import render_pdf

    doc = normalize_doc(_doc(basic={"values": {"official_name": "示例动力有限公司"}}))
    pdf = render_pdf(doc, "bob", datetime.now(UTC), "abc", "Asia/Tokyo")
    assert pdf.startswith(b"%PDF") and len(pdf) > 5000
