import { useEffect, useState } from "react";
import { api } from "../api";
import type { EntrySnapshot, ListEntryChange, ListEntryChangePage } from "../types";
import { Card, ErrorBox, fmt } from "../ui";

export const CHANGE_LABEL: Record<string, string> = {
  ADDED: "登録",
  UPDATED: "更新",
  REMOVED: "削除",
  REACTIVATED: "再登録",
};

const FIELD_LABEL: Record<string, string> = {
  primary_name: "名称",
  aliases: "別名",
  country: "国",
  address: "住所",
  identifiers: "識別子",
};

const PAGE = 50;

export interface ChangeFilter {
  runId?: number;
  entryId?: number;
  entryLabel?: string;
}

function show(v: unknown): string {
  if (v == null || v === "") return "（なし）";
  if (Array.isArray(v)) return v.length ? v.join(" / ") : "（なし）";
  if (typeof v === "object") {
    const e = Object.entries(v as Record<string, unknown>);
    return e.length ? e.map(([k, x]) => `${k}=${x}`).join(", ") : "（なし）";
  }
  return String(v);
}

function Detail({ c }: { c: ListEntryChange }) {
  if (c.change_type === "UPDATED" || (c.change_type === "REACTIVATED" && c.changed_fields.length > 0)) {
    return (
      <div className="small">
        {c.changed_fields.map((f) => (
          <div key={f}>
            <strong>{FIELD_LABEL[f] || f}</strong>: <span className="muted">{show(c.before?.[f as keyof EntrySnapshot])}</span>{" "}
            → {show(c.after?.[f as keyof EntrySnapshot])}
          </div>
        ))}
      </div>
    );
  }
  const snap = c.after || c.before;
  return (
    <div className="small muted">
      {snap?.country || "-"}
      {snap?.aliases?.length ? ` / 別名: ${snap.aliases.join(", ")}` : ""}
    </div>
  );
}

export default function ListChanges({
  sources,
  filter,
  onClearFilter,
  reloadKey,
}: {
  sources: string[];
  filter: ChangeFilter;
  onClearFilter: () => void;
  reloadKey: number;
}) {
  const [source, setSource] = useState("");
  const [type, setType] = useState("");
  const [q, setQ] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [offset, setOffset] = useState(0);
  const [page, setPage] = useState<ListEntryChangePage>({ total: 0, items: [] });
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const p = new URLSearchParams({ limit: String(PAGE), offset: String(offset) });
    if (source) p.set("source", source);
    if (type) p.set("change_type", type);
    if (q.trim()) p.set("q", q.trim());
    if (from) p.set("date_from", from);
    if (to) p.set("date_to", to);
    if (filter.runId) p.set("run_id", String(filter.runId));
    if (filter.entryId) p.set("entry_id", String(filter.entryId));
    const t = setTimeout(() => {
      api<ListEntryChangePage>(`/lists/changes?${p}`)
        .then((r) => (setPage(r), setError(null)))
        .catch((e) => setError(e.message));
    }, 250); // 名称入力中の連続リクエストを抑える
    return () => clearTimeout(t);
  }, [source, type, q, from, to, offset, filter.runId, filter.entryId, reloadKey]);

  useEffect(() => setOffset(0), [source, type, q, from, to, filter.runId, filter.entryId]);

  const scope = filter.entryId
    ? ` — ${filter.entryLabel}`
    : filter.runId
      ? ` — 取込ジョブ #${filter.runId}`
      : "";

  return (
    <Card
      title={`登録・削除履歴（対象事業者ごと）${scope}`}
      actions={
        (filter.runId || filter.entryId) && (
          <button className="secondary" onClick={onClearFilter}>
            絞り込み解除
          </button>
        )
      }
    >
      <div className="filters">
        <select value={source} onChange={(e) => setSource(e.target.value)}>
          <option value="">全ソース</option>
          {sources.map((s) => (
            <option key={s}>{s}</option>
          ))}
        </select>
        <select value={type} onChange={(e) => setType(e.target.value)}>
          <option value="">すべての種別</option>
          {Object.entries(CHANGE_LABEL).map(([k, v]) => (
            <option key={k} value={k}>
              {v}
            </option>
          ))}
        </select>
        <input placeholder="名称 / ソースID" value={q} onChange={(e) => setQ(e.target.value)} maxLength={100} />
        <label className="inline">
          期間
          <input type="date" value={from} onChange={(e) => setFrom(e.target.value)} />〜
          <input type="date" value={to} onChange={(e) => setTo(e.target.value)} />
        </label>
      </div>
      <ErrorBox error={error} />
      {page.items.length === 0 ? (
        <p className="muted">該当する履歴はありません。</p>
      ) : (
        <table>
          <thead>
            <tr>
              <th>日時</th>
              <th>種別</th>
              <th>ソース</th>
              <th>ソースID</th>
              <th>名称</th>
              <th>内容</th>
              <th>取込ジョブ</th>
            </tr>
          </thead>
          <tbody>
            {page.items.map((c) => (
              <tr key={c.id}>
                <td className="small nowrap">{fmt(c.changed_at)}</td>
                <td>
                  <span className={`badge change-${c.change_type}`}>{CHANGE_LABEL[c.change_type]}</span>
                </td>
                <td>{c.list_source}</td>
                <td className="small">{c.source_entry_id}</td>
                <td>{c.primary_name}</td>
                <td>
                  <Detail c={c} />
                </td>
                <td className="small">#{c.ingestion_run_id}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <div className="pager">
        <span className="muted small">
          {page.total === 0 ? 0 : offset + 1}–{Math.min(offset + PAGE, page.total)} / {page.total} 件
        </span>
        <button className="secondary" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE))}>
          前へ
        </button>
        <button className="secondary" disabled={offset + PAGE >= page.total} onClick={() => setOffset(offset + PAGE)}>
          次へ
        </button>
      </div>
    </Card>
  );
}
