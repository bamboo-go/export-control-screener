// 項目定義（サーバーの app/dossier/definition.py から取得）と、取引先調査ドキュメントの型。

export interface GuideLink {
  label: string;
  url: string;
  note: string;
}

export interface Column {
  id: string;
  label: string;
}

export type FieldDef =
  | { id: string; label: string; type: "text" | "textarea"; required?: boolean; hint?: string }
  | { id: string; label: string; type: "select"; options: string[]; hint?: string }
  | { id: string; label: string; type: "table"; columns: Column[] }
  | { id: string; label: string; type: "checklist"; items: Column[] };

export interface SectionDef {
  id: string;
  title: string;
  source: "ai" | "internal";
  lead: string;
  ai_instruction?: string;
  links?: GuideLink[];
  fields: FieldDef[];
}

export interface Definition {
  schema_version: number;
  check_answers: string[];
  sections: SectionDef[];
}

export type Row = Record<string, string> & { _id: string };
export type FieldValue = string | Row[] | Record<string, string>;

export interface Verification {
  by: string;
  at: string;
  hash: string;
}

export interface SectionData {
  values: Record<string, FieldValue>;
  sources: string;
  verification: Verification | null;
}

export interface ScreeningCandidate {
  list_source: string;
  source_entry_id: string;
  primary_name: string;
  country: string | null;
  match_type: string;
  score: number;
  level: string;
}

export interface ScreeningEntry {
  target_id: string;
  kind: string;
  name: string;
  aliases: string[];
  country: string;
  level: string;
  top_score: number;
  log_id: number | null;
  screened_at: string;
  screened_by: string;
  candidates: ScreeningCandidate[];
  lists_as_of: Record<string, string | null>;
}

export interface DossierDoc {
  schema_version: number;
  document_id: string;
  created_at: string | null;
  created_by: string;
  updated_at: string | null;
  received: { name: string; country: string; address: string };
  sections: Record<string, SectionData>;
  screening: ScreeningEntry[];
}
