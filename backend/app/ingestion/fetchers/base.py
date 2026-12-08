"""リスト取得（Fetcher）の基底クラス。

新しいフィード（実データ）を追加する手順:
  1. `ListFetcher` を継承し `fetch()` で `ListEntryData` のリストを返す
  2. `app/ingestion/registry.py` の `build_registry()` に登録する
"""

from __future__ import annotations

import abc
import csv
import hashlib
import io
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx


class FetchError(Exception):
    """取得・パースの失敗。メッセージは利用者に表示され得るため URL やシークレットを含めないこと。"""


@dataclass
class ListEntryData:
    source_entry_id: str
    primary_name: str
    aliases: list[str] = field(default_factory=list)
    country: str | None = None
    address: str | None = None
    identifiers: dict[str, Any] = field(default_factory=dict)
    raw_payload: dict[str, Any] = field(default_factory=dict)

    def content_hash(self) -> str:
        body = json.dumps(
            [self.primary_name, self.aliases, self.country, self.address, self.identifiers, self.raw_payload],
            ensure_ascii=False,
            sort_keys=True,
            default=str,
        )
        return hashlib.sha256(body.encode()).hexdigest()

    def validate(self) -> None:
        if not str(self.source_entry_id or "").strip():
            raise FetchError("entry without source_entry_id")
        if not str(self.primary_name or "").strip():
            raise FetchError(f"entry {self.source_entry_id} has empty primary_name")


class ListFetcher(abc.ABC):
    list_source: str

    @abc.abstractmethod
    def fetch(self) -> list[ListEntryData]: ...

    def describe(self) -> str:
        return self.__class__.__name__


def _split_aliases(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        return [str(v).strip() for v in value if str(v).strip()]
    return [a.strip() for a in str(value).split("|") if a.strip()]


def _parse_identifiers(value: Any) -> dict[str, Any]:
    """CSV の "type=value;type2=value2" または dict を受け付ける。"""
    if not value:
        return {}
    if isinstance(value, dict):
        return value
    out: dict[str, Any] = {}
    for part in str(value).split(";"):
        if "=" in part:
            k, v = part.split("=", 1)
            if k.strip() and v.strip():
                out[k.strip()] = v.strip()
    return out


@dataclass
class CsvColumnMap:
    id: str = "id"
    name: str = "name"
    aliases: str = "aliases"
    country: str = "country"
    address: str = "address"
    identifiers: str = "identifiers"


def parse_csv(text: str, columns: CsvColumnMap | None = None) -> list[ListEntryData]:
    cm = columns or CsvColumnMap()
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames or cm.id not in reader.fieldnames or cm.name not in reader.fieldnames:
        raise FetchError("CSV header does not contain required columns")
    entries = []
    for row in reader:
        entries.append(
            ListEntryData(
                source_entry_id=(row.get(cm.id) or "").strip(),
                primary_name=(row.get(cm.name) or "").strip(),
                aliases=_split_aliases(row.get(cm.aliases)),
                country=(row.get(cm.country) or "").strip() or None,
                address=(row.get(cm.address) or "").strip() or None,
                identifiers=_parse_identifiers(row.get(cm.identifiers)),
                raw_payload=dict(row),
            )
        )
    return entries


def parse_json(text: str) -> list[ListEntryData]:
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise FetchError(f"invalid JSON at line {exc.lineno}") from None
    items = data.get("entries") if isinstance(data, dict) else data
    if not isinstance(items, list):
        raise FetchError("JSON must be a list or an object with 'entries'")
    entries = []
    for item in items:
        if not isinstance(item, dict):
            raise FetchError("JSON entry must be an object")
        entries.append(
            ListEntryData(
                source_entry_id=str(item.get("id") or "").strip(),
                primary_name=str(item.get("name") or "").strip(),
                aliases=_split_aliases(item.get("aliases")),
                country=item.get("country") or None,
                address=item.get("address") or None,
                identifiers=_parse_identifiers(item.get("identifiers")),
                raw_payload=item,
            )
        )
    return entries


def _read_file(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        raise FetchError(f"source file not found: {path.name}") from None
    except OSError as exc:
        raise FetchError(f"cannot read source file {path.name}: {type(exc).__name__}") from None


class CsvFileFetcher(ListFetcher):
    """ローカル CSV（モック/フィクスチャ）。"""

    def __init__(self, list_source: str, path: Path, columns: CsvColumnMap | None = None):
        self.list_source = list_source
        self.path = Path(path)
        self.columns = columns

    def fetch(self) -> list[ListEntryData]:
        return parse_csv(_read_file(self.path), self.columns)

    def describe(self) -> str:
        return f"CSV file: {self.path.name}"


class JsonFileFetcher(ListFetcher):
    """ローカル JSON（モック/フィクスチャ）。"""

    def __init__(self, list_source: str, path: Path):
        self.list_source = list_source
        self.path = Path(path)

    def fetch(self) -> list[ListEntryData]:
        return parse_json(_read_file(self.path))

    def describe(self) -> str:
        return f"JSON file: {self.path.name}"


class HttpCsvFetcher(ListFetcher):
    """HTTP で CSV を取得する実フィード用 Fetcher の雛形。

    例: 米国 Consolidated Screening List の CSV 等。列名が異なる場合は `CsvColumnMap` で対応付ける。
    URL はトークンを含み得るため describe()/エラーメッセージには出さない。
    """

    def __init__(self, list_source: str, url: str, columns: CsvColumnMap | None = None, timeout: float = 60.0):
        self.list_source = list_source
        self._url = url
        self.columns = columns
        self.timeout = timeout

    def fetch(self) -> list[ListEntryData]:
        try:
            resp = httpx.get(self._url, timeout=self.timeout, follow_redirects=True)
            resp.raise_for_status()
        except httpx.HTTPStatusError as exc:
            raise FetchError(f"remote feed returned HTTP {exc.response.status_code}") from None
        except httpx.HTTPError as exc:
            raise FetchError(f"remote feed request failed: {type(exc).__name__}") from None
        return parse_csv(resp.text, self.columns)

    def describe(self) -> str:
        return "HTTP CSV feed"
