"""リストソースと Fetcher の対応表。

PoC ではすべてローカルのサンプルデータ（架空の事業者）を使う。実フィードへ切り替える場合は
ここで `HttpCsvFetcher` や独自 Fetcher に差し替える（例は README 参照）。
"""

from __future__ import annotations

from pathlib import Path

from app.config import Settings
from app.ingestion.fetchers.base import CsvFileFetcher, JsonFileFetcher, ListFetcher


def build_registry(settings: Settings) -> dict[str, ListFetcher]:
    base = Path(settings.fixtures_dir) / "lists"
    return {
        "BIS_EL": CsvFileFetcher("BIS_EL", base / "bis_el.csv"),
        "OFAC_SDN": JsonFileFetcher("OFAC_SDN", base / "ofac_sdn.json"),
        "EU": JsonFileFetcher("EU", base / "eu_consolidated.json"),
        "METI": CsvFileFetcher("METI", base / "meti_end_user.csv"),
    }


def fetcher_for_file(list_source: str, path: Path) -> ListFetcher:
    """CLI から任意ファイルで取込む場合に使う（API からは使わない: パストラバーサル防止）。"""
    if path.suffix.lower() == ".json":
        return JsonFileFetcher(list_source, path)
    return CsvFileFetcher(list_source, path)
