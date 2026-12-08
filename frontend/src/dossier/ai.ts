// 生成AI用プロンプトの組み立てと、AIの回答（指定フォーマット）の読み取り。
// プロンプトには社名・国・住所などの公開情報だけを入れる。社内情報（取引内容など）は入れない。
import { rowId, sectionOf, str, subjectName } from "./state";
import type { DossierDoc, FieldDef, FieldValue, Row, SectionDef } from "./types";

export const AI_CAUTION = "生成AIには社名・国・住所などの公開情報だけを入力し、取引内容や社内情報は入力しないでください。";

const or = (s: string, d: string) => s.trim() || d;

export function promptTarget(section: SectionDef, doc: DossierDoc) {
  const b = sectionOf(doc, "basic").values;
  const r = doc.received;
  if (section.id === "basic") return { name: r.name.trim(), country: r.country, address: r.address, english: "" };
  const name = subjectName(doc);
  const en = str(b.english_name).trim();
  return {
    name,
    country: str(b.country) || r.country,
    address: str(b.head_office) || r.address,
    english: en && en !== name ? en : "",
  };
}

/** AI に返してもらう JSON の雛形（キーは画面の項目名） */
export function answerTemplate(section: SectionDef): Record<string, unknown> {
  const o: Record<string, unknown> = {};
  for (const f of section.fields) {
    if (f.type === "table") o[f.label] = [Object.fromEntries(f.columns.map((c) => [c.label, ""]))];
    else if (f.type !== "checklist") o[f.label] = "";
  }
  o["出典"] = ["https://..."];
  return o;
}

export function buildPrompt(section: SectionDef, doc: DossierDoc): string {
  const t = promptTarget(section, doc);
  const subjectLine = section.id === "basic" ? `- 受け取った社名: ${or(t.name, "（社名）")}` : `- 企業: ${or(t.name, "（正式名称）")}${t.english ? `（${t.english}）` : ""}`;
  return [
    `あなたは輸出管理の取引審査を支援するリサーチャーです。`,
    `次の企業について「${section.title}」を調べてください。`,
    ``,
    subjectLine,
    `- 国: ${or(t.country, "不明")}`,
    `- 住所: ${or(t.address, "不明")}`,
    ``,
    `調べる内容: ${section.ai_instruction ?? section.title}`,
    ``,
    `条件:`,
    `- 公式サイト、法人登記、開示書類などの一次情報で確認し、出典のURLを示す`,
    `- いつ時点の情報かが分かる場合は、値の中に書く（例: 「〇〇（2025年3月末現在）」）`,
    `- 分からない項目は空文字 "" にし、推測で埋めない`,
    ``,
    `最後に、次の形のJSONだけをコードブロックで出力してください。キー名は変えないでください。`,
    ...(section.id === "basic"
      ? [`該当しそうな企業が複数ある場合は、{"候補": [ {…}, {…} ]} の形で企業ごとに分けてください。`]
      : []),
    "```json",
    JSON.stringify(answerTemplate(section), null, 2),
    "```",
  ].join("\n");
}

const UNKNOWN = /^(不明|なし|該当なし|n\/a|unknown|null|none|-|ー|―)$/i;
const clean = (v: string) => {
  const s = v
    .trim()
    .replace(/^\*\*|\*\*$/g, "")
    .replace(/^[「『"]|[」』"]$/g, "")
    .trim();
  return UNKNOWN.test(s) ? "" : s;
};
const normKey = (s: string) => s.replace(/\*\*/g, "").replace(/[\s　]/g, "").replace(/[（(].*?[）)]/g, "");
const isSourceKey = (k: string) => ["出典", "情報源", "根拠URL", "sources", "source"].includes(normKey(k));

export interface ParsedAnswer {
  values: Record<string, FieldValue>;
  sources?: string;
  count: number;
  /** 基本情報で、AI が複数の企業を候補として返したとき */
  candidates?: ParsedAnswer[];
}

const finish = (values: Record<string, FieldValue>, sources?: string): ParsedAnswer => ({
  values,
  sources,
  count: Object.keys(values).length + (sources ? 1 : 0),
});

// ---- JSON 形式 -----------------------------------------------------------------
function extractJson(text: string): unknown {
  const fenced = text.match(/```(?:json)?\s*([\s\S]*?)```/i);
  let body = fenced ? fenced[1] : "";
  if (!body) {
    const a = text.indexOf("{");
    const b = text.lastIndexOf("}");
    if (a < 0 || b <= a) return undefined;
    body = text.slice(a, b + 1);
  }
  body = body
    .replace(/[“”＂]/g, '"')
    .replace(/,\s*([}\]])/g, "$1") // 末尾の余分なカンマ
    .trim();
  try {
    return JSON.parse(body);
  } catch {
    return undefined;
  }
}

const scalar = (v: unknown): string => {
  if (v === null || v === undefined) return "";
  if (Array.isArray(v)) return v.map(scalar).filter(Boolean).join("; ");
  if (typeof v === "object") return Object.values(v as object).map(scalar).filter(Boolean).join(" / ");
  return clean(String(v));
};

function fromObject(section: SectionDef, obj: Record<string, unknown>): ParsedAnswer {
  const byKey = new Map<string, FieldDef>();
  for (const f of section.fields) {
    byKey.set(normKey(f.label), f);
    byKey.set(f.id, f);
  }
  const values: Record<string, FieldValue> = {};
  let sources: string | undefined;
  for (const [k, v] of Object.entries(obj)) {
    if (isSourceKey(k)) {
      const s = scalar(v).replace(/; /g, " ; ");
      if (s) sources = s;
      continue;
    }
    const f = byKey.get(normKey(k)) ?? byKey.get(k);
    if (!f || f.type === "checklist") continue;
    if (f.type === "table") {
      if (!Array.isArray(v)) continue;
      const colBy = new Map<string, string>();
      for (const c of f.columns) {
        colBy.set(normKey(c.label), c.id);
        colBy.set(c.id, c.id);
      }
      const out: Row[] = [];
      for (const item of v) {
        const row = { _id: rowId() } as Row;
        for (const c of f.columns) row[c.id] = "";
        if (Array.isArray(item)) f.columns.forEach((c, i) => (row[c.id] = scalar(item[i])));
        else if (item && typeof item === "object")
          for (const [ck, cv] of Object.entries(item)) {
            const id = colBy.get(normKey(ck)) ?? colBy.get(ck);
            if (id) row[id] = scalar(cv);
          }
        else continue;
        if (f.columns.some((c) => row[c.id])) out.push(row);
      }
      if (out.length) values[f.id] = out;
    } else {
      values[f.id] = scalar(v);
    }
  }
  return finish(values, sources);
}

function parseJson(section: SectionDef, text: string): ParsedAnswer | undefined {
  const data = extractJson(text);
  if (!data || typeof data !== "object") return undefined;
  const list = Array.isArray(data)
    ? data
    : Array.isArray((data as Record<string, unknown>)["候補"])
      ? ((data as Record<string, unknown>)["候補"] as unknown[])
      : null;
  if (list) {
    const cands = list.filter((x) => x && typeof x === "object" && !Array.isArray(x)).map((x) => fromObject(section, x as Record<string, unknown>)).filter((c) => c.count);
    if (cands.length === 1) return cands[0];
    if (cands.length > 1) return { values: {}, count: cands.length, candidates: cands };
    return undefined;
  }
  const r = fromObject(section, data as Record<string, unknown>);
  return r.count ? r : undefined;
}

// ---- 「項目名: 値」形式（改行が失われていても読めるよう、項目名の位置で区切る） ------------
const esc = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

function parseLabelled(section: SectionDef, text: string): ParsedAnswer {
  const values: Record<string, FieldValue> = {};
  let sources: string | undefined;
  const table = section.fields.find((f) => f.type === "table");
  const tableRows: Row[] = [];
  const rest: string[] = [];

  for (const raw of text.split(/\r?\n/)) {
    const line = raw.replace(/｜/g, "|").trim();
    if (table && table.type === "table" && line.includes("|") && !/[:：]/.test(line.split("|")[0])) {
      let cells = line.split("|").map((c) => c.trim());
      if (cells[0] === "") cells = cells.slice(1);
      if (cells[cells.length - 1] === "") cells = cells.slice(0, -1);
      if (cells.length < 2 || cells.every((c) => /^:?-{2,}:?$/.test(c))) continue;
      const first = clean(cells[0].replace(/^(\d+[.)．]|[-・•])\s*/, ""));
      if (!first || normKey(first) === normKey(table.columns[0].label)) continue; // 見出し行
      const row = { _id: rowId() } as Row;
      table.columns.forEach((c, i) => (row[c.id] = i === 0 ? first : clean(cells[i] ?? "")));
      tableRows.push(row);
      continue;
    }
    rest.push(raw);
  }

  const labels = new Map<string, string>(); // 表示ラベル → 項目ID
  for (const f of section.fields) if (f.type === "text" || f.type === "textarea" || f.type === "select") labels.set(f.label, f.id);
  for (const k of ["出典", "情報源", "根拠URL"]) labels.set(k, "__sources");
  // 長いラベルを先に試す（「国有企業・政府出資」と「国」など）
  const alt = [...labels.keys()].sort((a, b) => b.length - a.length).map(esc).join("|");
  const re = new RegExp(`(?:\\*\\*)?\\s*(${alt})\\s*(?:\\*\\*)?\\s*[:：]`, "g");
  const body = rest.join("\n");
  const hits = [...body.matchAll(re)];
  hits.forEach((m, i) => {
    const end = i + 1 < hits.length ? hits[i + 1].index! : body.length;
    const raw = body.slice(m.index! + m[0].length, end).replace(/^[\s>*\-・•]+|[\s>*\-・•]+$/g, "");
    const v = clean(raw.replace(/\s*\n\s*/g, "\n"));
    const id = labels.get(m[1])!;
    if (id === "__sources") {
      if (v) sources = v;
    } else if (!(id in values) || !values[id]) {
      values[id] = v; // 同じ項目が繰り返されたら最初の値を使う
    }
  });
  if (table && tableRows.length) values[table.id] = tableRows;
  return finish(values, sources);
}

/** AI の回答を読み取る。JSON（推奨）を優先し、見つからなければ「項目名: 値」形式として読む。 */
export function parseAnswer(section: SectionDef, text: string): ParsedAnswer {
  return parseJson(section, text) ?? parseLabelled(section, text);
}
