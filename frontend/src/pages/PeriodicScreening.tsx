import { useEffect, useState } from "react";
import { api, post } from "../api";
import type { Delta, ScreeningRun } from "../types";
import { Card, ErrorBox, fmt, LevelBadge, pct, StatusBadge } from "../ui";

export default function PeriodicScreening({ canRun }: { canRun: boolean }) {
  const [runs, setRuns] = useState<ScreeningRun[]>([]);
  const [deltas, setDeltas] = useState<Delta[]>([]);
  const [runFilter, setRunFilter] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = async () => {
    try {
      setRuns(await api<ScreeningRun[]>("/screening/runs"));
      setDeltas(await api<Delta[]>(`/screening/deltas${runFilter ? `?run_id=${runFilter}` : ""}`));
    } catch (e) {
      setError((e as Error).message);
    }
  };
  useEffect(() => {
    load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [runFilter]);

  async function runNow() {
    setBusy(true);
    setError(null);
    try {
      await post("/screening/periodic/run", {});
    } catch (e) {
      setError((e as Error).message);
    }
    setBusy(false);
    load();
  }

  return (
    <>
      <Card
        title={`差分（新規ヒット / ステータス悪化）${runFilter ? ` — 実行 #${runFilter}` : ""}`}
        actions={runFilter && <button className="secondary" onClick={() => setRunFilter(null)}>すべて表示</button>}
      >
        <ErrorBox error={error} />
        {deltas.length === 0 ? (
          <p className="muted">差分はありません。</p>
        ) : (
          <table>
            <thead>
              <tr>
                <th>検知日時</th>
                <th>実行</th>
                <th>取引先</th>
                <th>種別</th>
                <th>前回 → 今回</th>
                <th>スコア</th>
                <th>最上位候補</th>
              </tr>
            </thead>
            <tbody>
              {deltas.map((d) => (
                <tr key={d.id}>
                  <td className="small">{fmt(d.created_at)}</td>
                  <td>#{d.run_id}</td>
                  <td>{d.counterparty_name}</td>
                  <td>
                    <span className={`badge delta-${d.delta_type}`}>{d.delta_type}</span>
                  </td>
                  <td>
                    <LevelBadge level={d.previous_status} /> → <LevelBadge level={d.current_status} />
                  </td>
                  <td>{pct(d.current_score)}</td>
                  <td className="small">
                    {d.detail.top_match?.primary_name} ({d.detail.top_match?.list_source}, {d.detail.top_match?.match_type})
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
      <Card
        title="定期スクリーニング実行履歴"
        actions={
          canRun && (
            <button onClick={runNow} disabled={busy}>
              {busy ? "実行中..." : "今すぐ実行"}
            </button>
          )
        }
      >
        <table>
          <thead>
            <tr>
              <th>ID</th>
              <th>開始</th>
              <th>終了</th>
              <th>状態</th>
              <th>起動</th>
              <th>対象</th>
              <th>ヒット</th>
              <th>差分</th>
              <th>エラー</th>
            </tr>
          </thead>
          <tbody>
            {runs.map((r) => (
              <tr key={r.id} className="clickable" onClick={() => setRunFilter(r.id)}>
                <td>{r.id}</td>
                <td className="small">{fmt(r.started_at)}</td>
                <td className="small">{fmt(r.finished_at)}</td>
                <td>
                  <StatusBadge status={r.status} />
                </td>
                <td className="small">
                  {r.trigger} {r.triggered_by && `(${r.triggered_by})`}
                </td>
                <td>{r.counterparty_count}</td>
                <td>{r.hit_count}</td>
                <td>{r.delta_count > 0 ? <strong>{r.delta_count}</strong> : 0}</td>
                <td className="small">{r.error_message || ""}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
    </>
  );
}
