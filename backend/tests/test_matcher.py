import json
from pathlib import Path

import pytest

from app.ingestion.registry import build_registry
from app.config import Settings
from app.screening.candidates import InMemoryCandidateSource
from app.screening.engine import ScreeningEngine
from app.screening.matcher import (
    CandidateEntry,
    QueryInfo,
    Thresholds,
    name_similarity,
    rank_candidates,
    score_entry,
    trigram_similarity,
)
from app.screening.normalize import normalize_name

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
TH = Thresholds(high=0.85, medium=0.60)


def _fixture_candidates():
    settings = Settings(fixtures_dir=str(FIXTURES))
    out, i = [], 1
    for code, fetcher in build_registry(settings).items():
        for d in fetcher.fetch():
            out.append(CandidateEntry(i, code, d.source_entry_id, d.primary_name, d.aliases, d.country, d.address,
                                      d.identifiers))
            i += 1
    return out


def test_trigram_similarity_matches_pg_trgm_semantics():
    assert trigram_similarity("word", "word") == 1.0
    # pg_trgm: similarity('word','two words') = 0.36363637
    assert trigram_similarity("word", "two words") == pytest.approx(0.363636, abs=1e-4)
    assert trigram_similarity("", "abc") == 0.0


def test_exact_after_normalization():
    s, t = name_similarity(normalize_name("EXAMPLE DYNAMICS LIMITED"), normalize_name("Example Dynamics Co., Ltd."))
    assert (s, t) == (1.0, "EXACT")


def test_partial_and_short_partial_guard():
    s, t = name_similarity(normalize_name("Volkov Industrial"), normalize_name("Volkov Industrial Group JSC"))
    assert t == "PARTIAL" and 0.85 < s < 0.95
    # 4 文字未満の包含は部分一致として扱わない
    s2, t2 = name_similarity(normalize_name("ABC"), normalize_name("ABC Global Trading"))
    assert t2 != "PARTIAL"


def test_country_adjustment_and_identifier():
    e = CandidateEntry(1, "EU", "x", "Crimson Harbor Shipping Ltd", country="HK", identifiers={"lei": "5493001SAMPLE0LEI12"})
    r = score_entry(QueryInfo("Totally Different Name", identifiers={"lei": "5493001sample0lei12"}), e, TH)
    assert r.match_type == "IDENTIFIER" and r.level == "HIGH"
    same = score_entry(QueryInfo("Crimson Harbour Shipping", country="HK"), e, TH)
    diff = score_entry(QueryInfo("Crimson Harbour Shipping", country="JP"), e, TH)
    assert (same.country_adjustment, diff.country_adjustment) == (0.05, -0.05)
    assert same.name_score == diff.name_score and same.score > diff.score
    assert same.score <= 1.0


@pytest.mark.parametrize(
    "counterparty_name,expected_level",
    [
        ("EXAMPLE DYNAMICS LIMITED", "HIGH"),
        ("Orion Trading", "MEDIUM"),
        ("Kestrel Petro-Chem Co.", "HIGH"),
        ("東西サンプル電子", "HIGH"),
        ("ｻﾝﾌﾟﾙ精密工業（株）", "HIGH"),
        ("Bluefin Avionic", "HIGH"),
        ("Sakura Maritime Holdings", "HIGH"),  # 識別子一致
        ("GreenLeaf Logistics", "NONE"),  # v1 リストでは非該当
        ("Acme Toys Japan 株式会社", "NONE"),
        ("Northwind Trading", "NONE"),
    ],
)
def test_sample_counterparties_against_fixture_lists(counterparty_name, expected_level):
    cps = {c["name"]: c for c in json.loads((FIXTURES / "counterparties.json").read_text())}
    c = cps[counterparty_name]
    engine = ScreeningEngine(InMemoryCandidateSource(_fixture_candidates()), TH)
    q = QueryInfo(c["name"], c["aliases"], c["country"], c["address"], c["identifiers"])
    outcome = engine.screen(q)
    assert outcome.level == expected_level, [m.to_dict() for m in outcome.matches]


def test_rank_is_sorted_and_respects_min_score():
    cands = _fixture_candidates()
    hits = rank_candidates(QueryInfo("Orion Maritime"), cands, TH, min_score=0.3)
    assert hits and all(a.score >= b.score for a, b in zip(hits, hits[1:]))
    assert all(h.score >= 0.3 for h in hits)
    assert hits[0].entry.primary_name.startswith("Orion")
