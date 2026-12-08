from app.ai.advisor import (
    LlmScreeningAdvisor,
    NoopAiAdvisor,
    StubLlmClient,
    build_ai_advisor,
    build_minimal_payload,
)
from app.config import Settings
from app.screening.candidates import InMemoryCandidateSource
from app.screening.engine import ScreeningEngine
from app.screening.matcher import CandidateEntry, QueryInfo, Thresholds


def _entry():
    return CandidateEntry(
        1, "OFAC_SDN", "X1", "Orion Maritime Trading FZE", ["Orion Marine"], "AE",
        address="SECRET-ADDRESS", identifiers={"imo": "IMO9990001"},
    )


def test_ai_disabled_by_default():
    assert isinstance(build_ai_advisor(Settings()), NoopAiAdvisor)


def test_minimal_payload_excludes_sensitive_fields():
    q = QueryInfo("Orion Trading", ["A" * 500], "AE", address="Our Secret Office", identifiers={"tax": "123456789"})
    payload = build_minimal_payload(q, [(_entry(), 0.8)], 5)
    text = repr(payload)
    for forbidden in ("Our Secret Office", "123456789", "SECRET-ADDRESS", "IMO9990001", "address", "identifiers"):
        assert forbidden not in text
    assert payload["query"]["name"] == "Orion Trading"
    assert len(payload["query"]["aliases"][0]) == 200  # 長さ制限


class RecordingClient:
    def __init__(self, fail=False):
        self.payloads = []
        self.fail = fail

    def complete(self, system, payload):
        self.payloads.append(payload)
        if self.fail:
            raise RuntimeError("https://api.example.com?key=SECRET")
        return "ok"


def test_ai_is_advisory_and_failure_tolerant():
    th = Thresholds()
    client = RecordingClient(fail=True)
    engine = ScreeningEngine(InMemoryCandidateSource([_entry()]), th, LlmScreeningAdvisor(client))
    out = engine.screen(QueryInfo("Orion Maritime Trading", country="AE"))
    assert out.level == "HIGH"  # AI 失敗でも判定は変わらない
    assert out.matches[0].ai_summary is None
    assert client.payloads and "address" not in repr(client.payloads)


def test_stub_advisor_produces_summary_without_changing_level():
    engine = ScreeningEngine(InMemoryCandidateSource([_entry()]), Thresholds(), LlmScreeningAdvisor(StubLlmClient()))
    out = engine.screen(QueryInfo("Orion Maritime Trading"))
    assert out.level == "HIGH" and out.matches[0].ai_summary.startswith("[stub]")
    assert engine.screen(QueryInfo("Orion Maritime Trading"), use_ai=False).matches[0].ai_summary is None
