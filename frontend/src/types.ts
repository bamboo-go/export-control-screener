export type Level = "HIGH" | "MEDIUM" | "NONE";

export interface Me {
  username: string;
  roles: string[];
  effective_roles: string[];
}

export interface Match {
  entry_id: number;
  list_source: string;
  source_entry_id: string;
  primary_name: string;
  aliases: string[];
  country: string | null;
  address: string | null;
  matched_name: string;
  query_name: string;
  match_type: string;
  name_score: number;
  country_adjustment: number;
  score: number;
  level: Level;
  ai_summary?: string | null;
}

export interface AdhocResponse {
  log_id: number;
  level: Level;
  top_score: number;
  thresholds: { high: number; medium: number };
  matches: Match[];
  ai_assessment?: Record<string, unknown> | null;
}

export interface Counterparty {
  id: number;
  name: string;
  aliases: string[];
  country: string | null;
  address: string | null;
  identifiers: Record<string, string>;
  notify_target: string | null;
  internal_note: string | null;
  last_status: Level | null;
  last_score: number | null;
  last_screened_at: string | null;
  updated_at: string;
}

export interface ScreeningRun {
  id: number;
  trigger: string;
  triggered_by: string | null;
  started_at: string;
  finished_at: string | null;
  status: string;
  counterparty_count: number;
  hit_count: number;
  delta_count: number;
  error_message: string | null;
}

export interface Delta {
  id: number;
  run_id: number;
  counterparty_id: number;
  counterparty_name: string;
  delta_type: string;
  previous_status: Level | null;
  current_status: Level;
  current_score: number;
  detail: { top_match?: Partial<Match> };
  created_at: string;
}

export interface IngestionRun {
  id: number;
  list_source: string;
  trigger: string;
  triggered_by: string | null;
  started_at: string;
  finished_at: string | null;
  status: string;
  fetched_count: number;
  inserted_count: number;
  updated_count: number;
  deactivated_count: number;
  error_message: string | null;
}

export interface SourceInfo {
  list_source: string;
  fetcher: string;
  active_entries: number;
  last_run: IngestionRun | null;
}

export interface AdhocLog {
  id: number;
  executed_by: string;
  query_payload: { name: string; aliases?: string[]; country?: string | null };
  match_count: number;
  top_score: number;
  top_status: Level;
  executed_at: string;
}

export type ChangeType = "ADDED" | "UPDATED" | "REMOVED" | "REACTIVATED";

export interface EntrySnapshot {
  primary_name: string;
  aliases: string[];
  country: string | null;
  address: string | null;
  identifiers: Record<string, string>;
}

export interface ListEntryChange {
  id: number;
  ingestion_run_id: number;
  list_entry_id: number;
  list_source: string;
  source_entry_id: string;
  change_type: ChangeType;
  primary_name: string;
  changed_fields: string[];
  before: EntrySnapshot | null;
  after: EntrySnapshot | null;
  changed_at: string;
}

export interface ListEntryChangePage {
  total: number;
  items: ListEntryChange[];
}
