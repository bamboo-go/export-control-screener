from pathlib import Path

import httpx
import pytest

from app.config import Settings
from app.ingestion.fetchers.base import FetchError, ListEntryData, parse_csv, parse_json
from app.ingestion.registry import build_registry, fetcher_for_file
from app.notify.notifier import (
    CompositeNotifier,
    EmailStubNotifier,
    LogNotifier,
    NotificationEvent,
    WebhookNotifier,
    build_notifier,
)
from app.sanitize import mask_secrets, safe_error_message

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


def test_all_fixture_sources_parse():
    reg = build_registry(Settings(fixtures_dir=str(FIXTURES)))
    assert set(reg) == {"BIS_EL", "OFAC_SDN", "EU", "METI"}
    for f in reg.values():
        entries = f.fetch()
        assert entries
        for e in entries:
            e.validate()
    bis = {e.source_entry_id: e for e in reg["BIS_EL"].fetch()}
    assert bis["BIS-SAMPLE-0001"].aliases == ["Example Dynamics Technology", "ExDyn Tech"]
    assert bis["BIS-SAMPLE-0001"].identifiers == {"registration_no": "91440300SAMPLE0001"}
    assert bis["BIS-SAMPLE-0001"].raw_payload["federal_register_notice"] == "SAMPLE FR 0001"


def test_broken_and_missing_sources_fail_safely():
    with pytest.raises(FetchError):
        fetcher_for_file("METI", FIXTURES / "lists/updates/broken.csv").fetch()
    with pytest.raises(FetchError) as ei:
        fetcher_for_file("METI", Path("/secret/dir/none.csv")).fetch()
    assert "/secret/dir" not in str(ei.value)
    with pytest.raises(FetchError):
        parse_json("{not json")
    with pytest.raises(FetchError):
        ListEntryData("", "x").validate()
    with pytest.raises(FetchError):
        parse_csv("id,name\n1,\n")[0].validate()


def test_content_hash_changes_with_content():
    a = ListEntryData("1", "Foo", ["Bar"])
    b = ListEntryData("1", "Foo", ["Baz"])
    assert a.content_hash() != b.content_hash()


def _event():
    return NotificationEvent("INGESTION_FAILED", "t", "s", {"run_id": 1})


def test_webhook_success_and_failure_do_not_leak_url():
    seen = []

    def handler(req):
        seen.append(req)
        return httpx.Response(200)

    ok = WebhookNotifier("https://hooks.example.com/T0K3N", client=httpx.Client(transport=httpx.MockTransport(handler)))
    assert ok.notify(_event())[0].success and seen[0].method == "POST"

    def boom(req):
        raise httpx.ConnectError("failed to connect to https://hooks.example.com/T0K3N")

    ng = WebhookNotifier("https://hooks.example.com/T0K3N", client=httpx.Client(transport=httpx.MockTransport(boom)))
    r = ng.notify(_event())[0]
    assert not r.success and "T0K3N" not in (r.error or "")

    e500 = WebhookNotifier("https://x/T0K3N", client=httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500))))
    assert e500.notify(_event())[0].error == "HTTP 500"


def test_composite_isolates_failures():
    class Broken:
        channel = "broken"

        def notify(self, event):
            raise RuntimeError("x")

    results = CompositeNotifier([Broken(), LogNotifier(), EmailStubNotifier(None)]).notify(_event())
    assert [r.success for r in results] == [False, True, False]


def test_build_notifier_selection():
    n = build_notifier(Settings(notifiers="log,webhook,email", notify_webhook_url="https://h/x", notify_email_to="a@b"))
    assert [x.channel for x in n.notifiers] == ["log", "webhook", "email"]
    # webhook URL 未設定ならスキップし、最低でも log は残る
    assert [x.channel for x in build_notifier(Settings(notifiers="webhook")).notifiers] == ["log"]


def test_mask_secrets():
    s = mask_secrets("connect postgresql://u:pw@db/x failed password=abc Bearer eyJabc.def")
    assert "pw@" not in s and "abc" not in s.replace("<redacted>", "") and "eyJ" not in s
    assert safe_error_message(FetchError("plain")) == "plain"
