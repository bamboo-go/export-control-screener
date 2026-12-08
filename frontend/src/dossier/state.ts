// 取引先調査ドキュメントの状態。タブを切り替えても消えないよう sessionStorage に保持する
// （「取引先調査」と「リスト照合」の両タブが同じドキュメントを使う）。
import { useEffect, useState } from "react";
import type { DossierDoc, FieldValue, Row, ScreeningEntry, SectionData, SectionDef } from "./types";

const KEY = "dossier.v1";

const uuid = () =>
  typeof crypto !== "undefined" && "randomUUID" in crypto
    ? crypto.randomUUID()
    : `${Date.now().toString(16)}-${Math.random().toString(16).slice(2)}`;

export const rowId = () => Math.random().toString(36).slice(2, 10);

export function newDoc(user: string): DossierDoc {
  const now = new Date().toISOString();
  return {
    schema_version: 1,
    document_id: uuid(),
    created_at: now,
    created_by: user,
    updated_at: now,
    received: { name: "", country: "", address: "" },
    sections: {},
    screening: [],
  };
}

function load(user: string): DossierDoc {
  try {
    const raw = sessionStorage.getItem(KEY);
    if (raw) return JSON.parse(raw) as DossierDoc;
  } catch {
    /* 壊れていれば作り直す */
  }
  return newDoc(user);
}

/** ドキュメントを読み書きするフック。update は updated_at を自動で進める。 */
export function useDossier(user: string) {
  const [doc, setDoc] = useState<DossierDoc>(() => load(user));
  useEffect(() => {
    sessionStorage.setItem(KEY, JSON.stringify(doc));
  }, [doc]);
  const update = (f: (d: DossierDoc) => DossierDoc) =>
    setDoc((d) => ({ ...f(d), updated_at: new Date().toISOString() }));
  return { doc, update, replace: setDoc };
}

export const emptySection = (): SectionData => ({ values: {}, sources: "", verification: null });

export function sectionOf(doc: DossierDoc, id: string): SectionData {
  return doc.sections[id] ?? emptySection();
}

export const str = (v: FieldValue | undefined) => (typeof v === "string" ? v : "");
export const rows = (v: FieldValue | undefined) => (Array.isArray(v) ? (v as Row[]) : []);

export function hasContent(data: SectionData): boolean {
  return Object.values(data.values).some((v) =>
    typeof v === "string" ? v.trim() !== "" : Array.isArray(v) ? v.length > 0 : Object.values(v).some((x) => x),
  );
}

/** サーバーへ送る前に、定義どおりの値の形（空欄も含む）に揃える。ハッシュもこの形で計算する。 */
export function normalizedValues(section: SectionDef, data: SectionData): Record<string, FieldValue> {
  const out: Record<string, FieldValue> = {};
  for (const f of section.fields) {
    const v = data.values[f.id];
    if (f.type === "table") {
      out[f.id] = rows(v)
        .map((r) => {
          const row: Row = { _id: r._id || rowId() } as Row;
          for (const c of f.columns) row[c.id] = (r[c.id] ?? "").trim();
          return row;
        })
        .filter((r) => f.columns.some((c) => r[c.id]));
    } else if (f.type === "checklist") {
      const src = (v && typeof v === "object" && !Array.isArray(v) ? v : {}) as Record<string, string>;
      out[f.id] = Object.fromEntries(f.items.map((i) => [i.id, src[i.id] ?? ""]));
    } else {
      out[f.id] = str(v).trim();
    }
  }
  return out;
}

export type SectionStatus = "empty" | "unverified" | "verified" | "filled";

export function sectionStatus(section: SectionDef, data: SectionData): SectionStatus {
  if (!hasContent(data)) return "empty";
  if (section.source === "internal") return "filled";
  return data.verification ? "verified" : "unverified";
}

/** 照合に使う企業名（正式名称 → 英語表記 → 受け取った社名） */
export function subjectName(doc: DossierDoc): string {
  const b = sectionOf(doc, "basic").values;
  return str(b.official_name).trim() || str(b.english_name).trim() || doc.received.name.trim();
}

export const splitAliases = (s: string) =>
  s
    .split(/[;；、\n]/)
    .map((x) => x.trim())
    .filter(Boolean);

export interface Target {
  id: string;
  kind: string;
  name: string;
  aliases: string[];
  country: string;
  address: string;
}

/** リスト照合の対象: 取引先本体・親会社/主要株主・役員 */
export function buildTargets(doc: DossierDoc): Target[] {
  const b = sectionOf(doc, "basic").values;
  const main = subjectName(doc);
  const out: Target[] = [];
  if (main) {
    const aliases = [str(b.official_name), str(b.english_name), ...splitAliases(str(b.aliases)), doc.received.name]
      .map((x) => x.trim())
      .filter((x, i, a) => x && x !== main && a.indexOf(x) === i);
    out.push({
      id: "company",
      kind: "取引先",
      name: main,
      aliases,
      country: str(b.country).trim() || doc.received.country.trim(),
      address: str(b.head_office).trim() || doc.received.address.trim(),
    });
  }
  for (const r of rows(sectionOf(doc, "ownership").values.owners)) {
    if (r.name?.trim())
      out.push({ id: `owner:${r._id}`, kind: r.relation?.trim() || "株主", name: r.name.trim(), aliases: [], country: (r.country ?? "").trim(), address: "" });
  }
  for (const r of rows(sectionOf(doc, "officers").values.people)) {
    if (r.name?.trim())
      out.push({
        id: `officer:${r._id}`,
        kind: r.title?.trim() ? `役員（${r.title.trim()}）` : "役員",
        name: r.name.trim(),
        aliases: [],
        country: (r.nationality ?? "").trim(),
        address: "",
      });
  }
  return out;
}

/** 照合結果が、現在の照合対象の内容と一致しているか（入力を変えたら再照合が必要） */
export const isFresh = (t: Target, e: ScreeningEntry | undefined) =>
  !!e && e.name === t.name && e.country === t.country && JSON.stringify(e.aliases) === JSON.stringify(t.aliases);
