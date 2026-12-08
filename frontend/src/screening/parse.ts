// 生成AIの回答（指定フォーマット）を入力欄に取り込むためのパーサ。
// AI の出力は揺れるため、厳密に解釈できた項目だけを反映し、残りは利用者が手で直す前提。
import type { Company, Owner } from "./state";

const UNKNOWN = /^(不明|なし|該当なし|n\/a|unknown|-|ー|―)$/i;
const clean = (v: string) => {
  const s = v.trim().replace(/^[「『"]|[」』"]$/g, "").trim();
  return UNKNOWN.test(s) ? "" : s;
};

const STEP1_KEYS: Record<string, keyof Company> = {
  正式名称: "officialName",
  英語表記: "englishName",
  別名: "aliases",
  国: "country",
  所在国: "country",
  住所: "address",
  根拠url: "sourceUrl",
  根拠: "sourceUrl",
};

/** "正式名称: ○○" 形式の行を読み取る。同じ項目が複数あれば最後（まとめ欄）を採用。 */
export function parseCompanyAnswer(text: string): Partial<Company> {
  const out: Partial<Company> = {};
  for (const raw of text.split(/\r?\n/)) {
    const line = raw.replace(/^[\s>*\-・•]+/, "").replace(/\*\*/g, "");
    const m = line.match(/^([^:：]{1,10})[:：]\s*(.*)$/);
    if (!m) continue;
    const key = STEP1_KEYS[m[1].trim().toLowerCase()];
    if (!key) continue;
    let v = clean(m[2]);
    if (key === "aliases") v = v.split(/[;；、,]/).map(clean).filter(Boolean).join("; ");
    out[key] = v;
  }
  return out;
}

/** "名称 | 国 | 持株比率 | 関係" 形式（Markdown 表も可）の行を読み取る。 */
export function parseOwnersAnswer(text: string): Omit<Owner, "id">[] {
  const out: Omit<Owner, "id">[] = [];
  for (const raw of text.split(/\r?\n/)) {
    const line = raw.replace(/｜/g, "|").trim();
    if (!line.includes("|")) continue;
    let cells = line.split("|").map((c) => c.trim());
    if (cells[0] === "") cells = cells.slice(1);
    if (cells[cells.length - 1] === "") cells = cells.slice(0, -1);
    if (cells.length < 2 || cells.every((c) => /^:?-{2,}:?$/.test(c))) continue; // 区切り行
    const name = clean(cells[0].replace(/^(\d+[.)．]|[-・•])\s*/, "").replace(/\*\*/g, ""));
    if (!name || name === "名称") continue; // 見出し行
    out.push({ name, country: clean(cells[1] ?? ""), share: clean(cells[2] ?? ""), relation: clean(cells[3] ?? "") });
  }
  return out;
}
