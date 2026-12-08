import { useEffect, useState } from "react";
import { api, post } from "../api";
import type { IngestionRun, SourceInfo } from "../types";
import { Card, ErrorBox, fmt, StatusBadge } from "../ui";

interface Entry {
  id: number;
  list_source: string;
  source_entry_id: string;
  primary_name: string;
  aliases: string[];
  country: string | null;
  fetched_at: string;
}

export default function Lists({ canIngest }: { canIngest: boolean }) {
  const [sources, setSources] = useState<SourceInfo[]>([]);
  const [jobs, setJobs] = useState<IngestionRun[]>([]);
  const [entries, setEntries] = useState<Entry[]>([]);
  const [source, setSource] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = async () => {
    try {
      setSources(await api<SourceInfo[]>("/lists/sources"));
      setJobs(await api<IngestionRun[]>("/lists/jobs"));
      setEntries(await api<Entry[]>(`/lists/entries${source ? `?source=${source}` : ""}`));
    } catch (e) {
      setError((e as Error).message);
    }
  };
  useEffect(() => {
    load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [source]);

  async function ingest(sources?: string[]) {
    setBusy(true);
    setError(null);
    try {
      await post("/lists/ingest", { sources });
    } catch (e) {
      setError((e as Error).message);
    }
    setBusy(false);
    load();
  }

  return (
    <>
      <Card
        title="リストソース"
        actions={
          canIngest && (
            <button onClick={() => ingest()} disabled={busy}>
              {busy ? "取込中..." : "全ソースを取込"}
            </button>
          )
        }
      >
        <ErrorBox error={error} />
        <table>
          <thead>
            <tr>
              <th>ソース</th>
              <th>Fetcher</th>
              <th>有効件数</th>
              <th>最終取込</th>
              <th>状態</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            {sources.map((s) => (
              <tr key={s.list_source}>
                <td>{s.list_source}</td>
                <td className="small">{s.fetcher}</td>
                <td>{s.active_entries}</td>
                <td className="small">{fmt(s.last_run?.finished_at)}</td>
                <td>{s.last_run && <StatusBadge status={s.last_run.status} />}</td>
                <td>
                  {canIngest && (
                    <button className="link" disabled={busy} onClick={() => ingest([s.list_source])}>
                      取込
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
      <Card title="取込ジョブ履歴">
        <table>
          <thead>
            <tr>
              <th>ID</th>
              <th>ソース</th>
              <th>開始</th>
              <th>終了</th>
              <th>状態</th>
              <th>起動</th>
              <th>取得</th>
              <th>新規</th>
              <th>更新</th>
              <th>無効化</th>
              <th>エラー</th>
            </tr>
          </thead>
          <tbody>
            {jobs.map((j) => (
              <tr key={j.id}>
                <td>{j.id}</td>
                <td>{j.list_source}</td>
                <td className="small">{fmt(j.started_at)}</td>
                <td className="small">{fmt(j.finished_at)}</td>
                <td>
                  <StatusBadge status={j.status} />
                </td>
                <td className="small">
                  {j.trigger} {j.triggered_by && `(${j.triggered_by})`}
                </td>
                <td>{j.fetched_count}</td>
                <td>{j.inserted_count}</td>
                <td>{j.updated_count}</td>
                <td>{j.deactivated_count}</td>
                <td className="small error-text">{j.error_message || ""}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
      <Card
        title={`リストエントリ（${entries.length} 件表示）`}
        actions={
          <select value={source} onChange={(e) => setSource(e.target.value)}>
            <option value="">全ソース</option>
            {sources.map((s) => (
              <option key={s.list_source}>{s.list_source}</option>
            ))}
          </select>
        }
      >
        <table>
          <thead>
            <tr>
              <th>ソース</th>
              <th>ID</th>
              <th>名称 / 別名</th>
              <th>国</th>
              <th>取得日時</th>
            </tr>
          </thead>
          <tbody>
            {entries.map((e) => (
              <tr key={e.id}>
                <td>{e.list_source}</td>
                <td className="small">{e.source_entry_id}</td>
                <td>
                  {e.primary_name}
                  {e.aliases.length > 0 && <div className="muted small">{e.aliases.join(" / ")}</div>}
                </td>
                <td>{e.country || "-"}</td>
                <td className="small">{fmt(e.fetched_at)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
    </>
  );
}
