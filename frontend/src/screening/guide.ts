// STEP 1・2 の案内文・参照先・生成AI用プロンプト。
// 参照先サイトは例示。社内で利用が認められたサイト・契約データベースに合わせて書き換えること。
import type { Company, Received } from "./state";

export interface GuideLink {
  label: string;
  url: string;
  note: string;
}

export const STEP1 = {
  title: "正式名称を確認",
  lead: "表記ゆれや旧社名による見落としを防ぐため、照合に使う名称を確定します。",
  details: [
    "受け取った社名・国・住所を入力し、下のプロンプトをお使いの生成AIに貼り付けて実行します（Web検索が使えるモード推奨）。",
    "AIの回答は、公式サイトや法人登記などの一次情報で必ず裏付けを取ってください。",
    "正式名称が分かっている場合は、AIを使わずに直接入力して構いません。",
  ],
  links: [
    { label: "法人番号公表サイト", url: "https://www.houjin-bangou.nta.go.jp/", note: "国税庁。日本法人の正式名称・所在地・英語表記" },
    { label: "gBizINFO", url: "https://info.gbiz.go.jp/", note: "経済産業省。日本法人の基本情報" },
    { label: "OpenCorporates", url: "https://opencorporates.com/", note: "各国の法人登記情報" },
  ] as GuideLink[],
};

export const STEP2 = {
  title: "支配関係・株主構成を確認",
  lead: "取引先が非該当でも、親会社や主要株主が懸念事業者のことがあります。",
  details: [
    "下のプロンプトをお使いの生成AIで実行するか、企業情報データベース・各国の開示サイトで調べます。",
    "懸念事業者が合計 50% 以上を保有する会社は、リストに載っていなくても規制対象となる場合があります（米国 OFAC の 50% ルール等）。持株比率も記録してください。",
    "社内で契約している企業情報データベースがあれば、そちらを優先してください。",
  ],
  links: [
    { label: "EDINET", url: "https://disclosure2.edinet-fsa.go.jp/", note: "日本の有価証券報告書（大株主の状況）" },
    { label: "SEC EDGAR", url: "https://www.sec.gov/edgar/search/", note: "米国の開示書類" },
    { label: "UK Companies House", url: "https://find-and-update.company-information.service.gov.uk/", note: "英国法人の実質的支配者（PSC）" },
    { label: "OpenCorporates", url: "https://opencorporates.com/", note: "各国の法人登記・役員情報" },
  ] as GuideLink[],
};

export const AI_CAUTION = "生成AIには社名・国・住所などの公開情報だけを入力し、取引条件や社内情報は入力しないでください。";

const v = (s: string, placeholder: string) => s.trim() || placeholder;

export function buildCompanyPrompt(r: Received): string {
  return `あなたは輸出管理の取引審査を支援するリサーチャーです。
次の企業の正式名称を調べてください。

- 受け取った社名: ${v(r.name, "（社名）")}
- 国: ${v(r.country, "不明")}
- 住所: ${v(r.address, "不明")}

条件:
- 公式サイトや法人登記などの一次情報で確認し、根拠のURLを示す
- 該当しそうな企業が複数ある場合は、すべて挙げて違いを説明する
- 分からない項目は「不明」と書き、推測で埋めない

最後に、次の形式だけでまとめてください。
正式名称:
英語表記:
別名: （略称・旧社名・現地語表記を ; で区切る）
国:
住所:
根拠URL:`;
}

export function buildOwnersPrompt(c: Company, r: Received): string {
  const name = c.officialName.trim() || c.englishName.trim() || r.name.trim();
  const en = c.englishName.trim() && c.englishName.trim() !== name ? `（${c.englishName.trim()}）` : "";
  return `あなたは輸出管理の取引審査を支援するリサーチャーです。
次の企業の支配関係と株主構成を調べてください。

- 企業: ${v(name, "（正式名称）")}${en}
- 国: ${v(c.country || r.country, "不明")}
- 住所: ${v(c.address || r.address, "不明")}

条件:
- 対象は、親会社・最終親会社・持株比率 5% 以上の株主・実質的支配者
- 登記、有価証券報告書、企業データベースなどの出典と、いつ時点の情報かを示す
- 分からない場合は「不明」と書き、推測で埋めない

最後に、1社（1人）につき1行で、次の形式だけでまとめてください。
名称 | 国 | 持株比率 | 関係（親会社 / 最終親会社 / 主要株主 / 実質的支配者）`;
}
