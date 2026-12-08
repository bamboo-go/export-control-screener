"""取引先調査（需要者審査）の項目定義。画面・AI プロンプト・JSON 検証・PDF のすべてがこの定義を使う。

社内規程（CP）や審査票の書式に合わせて項目を変える場合は、このファイルだけを編集する。
項目を削除・改名すると古い JSON の該当値は読み込み時に捨てられるため、互換性が必要なら
SCHEMA_VERSION を上げて app/dossier/model.py に変換処理を足すこと。

source:
  ai        : 公開情報。生成AI・公的サイトで調べ、人が一次情報で確認したことを記録する
  internal  : 社内情報。生成AIに入力してはいけない
field type:
  text / textarea / select(options) / table(columns) / checklist(items, CHECK_ANSWERS)
"""

from __future__ import annotations

from typing import Any

SCHEMA_VERSION = 1

CHECK_ANSWERS = ["非該当", "該当", "未確認"]

RESEARCH_LINKS = {
    "houjin": {"label": "法人番号公表サイト", "url": "https://www.houjin-bangou.nta.go.jp/", "note": "国税庁。日本法人の正式名称・所在地"},
    "gbiz": {"label": "gBizINFO", "url": "https://info.gbiz.go.jp/", "note": "経済産業省。日本法人の基本情報"},
    "opencorp": {"label": "OpenCorporates", "url": "https://opencorporates.com/", "note": "各国の法人登記情報"},
    "edinet": {"label": "EDINET", "url": "https://disclosure2.edinet-fsa.go.jp/", "note": "有価証券報告書（沿革・大株主・役員）"},
    "edgar": {"label": "SEC EDGAR", "url": "https://www.sec.gov/edgar/search/", "note": "米国の開示書類"},
    "ukch": {"label": "UK Companies House", "url": "https://find-and-update.company-information.service.gov.uk/", "note": "英国法人の役員・実質的支配者"},
}


def _links(*keys: str) -> list[dict[str, str]]:
    return [RESEARCH_LINKS[k] for k in keys]


SECTIONS: list[dict[str, Any]] = [
    {
        "id": "basic",
        "title": "基本情報",
        "source": "ai",
        "lead": "照合と審査の土台になる、企業の正式な情報です。",
        "ai_instruction": "正式名称（現地語表記・英語表記）、略称・旧社名、登記番号、所在地、設立年、代表者、規模、業種",
        "links": _links("houjin", "gbiz", "opencorp"),
        "fields": [
            {"id": "official_name", "label": "正式名称", "type": "text", "required": True},
            {"id": "english_name", "label": "英語表記", "type": "text"},
            {"id": "aliases", "label": "別名・旧称", "type": "text", "hint": "略称・旧社名・現地語表記を ; で区切る"},
            {"id": "registration_no", "label": "法人番号・登記番号", "type": "text"},
            {"id": "country", "label": "国", "type": "text"},
            {"id": "head_office", "label": "本社所在地", "type": "text"},
            {"id": "sites", "label": "事業所・工場", "type": "textarea"},
            {"id": "established", "label": "設立年", "type": "text"},
            {"id": "representative", "label": "代表者", "type": "text"},
            {"id": "capital", "label": "資本金", "type": "text"},
            {"id": "employees", "label": "従業員数", "type": "text"},
            {"id": "website", "label": "Webサイト", "type": "text"},
            {"id": "industry", "label": "業種", "type": "text"},
        ],
    },
    {
        "id": "business",
        "title": "事業概要",
        "source": "ai",
        "lead": "製品や取引先が、今回の取引内容と見合っているかを判断する材料です。",
        "ai_instruction": "主要事業、主要製品・サービス、主な販売先・業界、売上規模、軍・政府機関との取引や関係",
        "links": _links("edinet", "edgar", "opencorp"),
        "fields": [
            {"id": "main_business", "label": "主要事業", "type": "textarea"},
            {"id": "products", "label": "主要製品・サービス", "type": "textarea"},
            {"id": "customers", "label": "主な販売先・業界", "type": "textarea"},
            {"id": "revenue", "label": "売上規模", "type": "text"},
            {"id": "military_government", "label": "軍・政府機関との関係", "type": "textarea"},
        ],
    },
    {
        "id": "history",
        "title": "沿革",
        "source": "ai",
        "lead": "商号変更・合併・所在地変更は、旧社名でリストに載っている可能性につながります。",
        "ai_instruction": "設立、商号変更、合併・買収・分社化、本社移転などの主な出来事",
        "links": _links("edinet", "opencorp"),
        "fields": [
            {
                "id": "events",
                "label": "沿革",
                "type": "table",
                "columns": [{"id": "year", "label": "年月"}, {"id": "event", "label": "出来事"}],
            },
        ],
    },
    {
        "id": "ownership",
        "title": "資本・支配関係",
        "source": "ai",
        "lead": "懸念事業者が合計 50% 以上を保有する会社は、リストに載っていなくても規制対象となる場合があります（米国 OFAC の 50% ルール等）。",
        "ai_instruction": "親会社・最終親会社・持株比率 5% 以上の株主・実質的支配者（いつ時点の情報かも示す）、国有企業かどうか、主な子会社・関連会社",
        "links": _links("edinet", "edgar", "ukch", "opencorp"),
        "fields": [
            {
                "id": "owners",
                "label": "親会社・主要株主",
                "type": "table",
                "columns": [
                    {"id": "name", "label": "名称"},
                    {"id": "country", "label": "国"},
                    {"id": "share", "label": "持株比率"},
                    {"id": "relation", "label": "関係"},
                ],
            },
            {"id": "state_owned", "label": "国有企業・政府出資", "type": "text"},
            {"id": "subsidiaries", "label": "主な子会社・関連会社", "type": "textarea"},
        ],
    },
    {
        "id": "officers",
        "title": "役員",
        "source": "ai",
        "lead": "代表者・主要役員も、制裁対象の個人でないかをリストで照合します。",
        "ai_instruction": "代表者・取締役など主要な役員の氏名、役職、国籍",
        "links": _links("edinet", "ukch", "opencorp"),
        "fields": [
            {
                "id": "people",
                "label": "役員",
                "type": "table",
                "columns": [{"id": "name", "label": "氏名"}, {"id": "title", "label": "役職"}, {"id": "nationality", "label": "国籍"}],
            },
        ],
    },
    {
        "id": "transaction",
        "title": "取引内容",
        "source": "internal",
        "lead": "社内の情報です。生成AIには入力しないでください。",
        "fields": [
            {"id": "goods", "label": "品目・型番", "type": "textarea"},
            {"id": "classification", "label": "該非判定の結果", "type": "text"},
            {"id": "end_use", "label": "用途（最終用途）", "type": "textarea"},
            {"id": "end_user_type", "label": "需要者の区分", "type": "select", "options": ["最終需要者", "中間業者（商社・代理店等）", "不明"]},
            {"id": "end_user", "label": "最終需要者（中間業者の場合）", "type": "text"},
            {"id": "destination", "label": "仕向地", "type": "text"},
            {"id": "route", "label": "輸送経路・経由地", "type": "text"},
            {"id": "quantity_value", "label": "数量・金額", "type": "text"},
            {"id": "background", "label": "取引の経緯", "type": "textarea"},
        ],
    },
    {
        "id": "concerns",
        "title": "懸念のチェック",
        "source": "internal",
        "lead": "取引で懸念の兆候がないかを確認します。項目は例示のため、社内規程に合わせて調整してください。",
        "fields": [
            {
                "id": "checks",
                "label": "チェック項目",
                "type": "checklist",
                "items": [
                    {"id": "foreign_user_list", "label": "外国ユーザーリストに掲載されている"},
                    {"id": "wmd_military", "label": "大量破壊兵器や軍事用途への関与が疑われる"},
                    {"id": "vague_use", "label": "用途や最終需要者の説明を拒む、または説明が曖昧"},
                    {"id": "mismatch", "label": "製品の性能・数量が、需要者の事業内容に見合わない"},
                    {"id": "no_support", "label": "通常必要な据付・保守・訓練を不要とする"},
                    {"id": "payment", "label": "支払条件が不自然（相場より高額、現金一括など）"},
                    {"id": "route", "label": "仕向地・輸送経路が不自然"},
                    {"id": "reexport", "label": "再輸出・転売の可能性がある"},
                ],
            },
            {"id": "notes", "label": "補足", "type": "textarea"},
        ],
    },
]

SECTION_BY_ID = {s["id"]: s for s in SECTIONS}

LIMITS = {"text": 500, "textarea": 5000, "cell": 500, "rows": 200, "sources": 5000}


def public_definition() -> dict[str, Any]:
    return {"schema_version": SCHEMA_VERSION, "check_answers": CHECK_ANSWERS, "sections": SECTIONS}
