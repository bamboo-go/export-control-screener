import { useEffect, useState } from "react";
import { api } from "../api";
import type { AdhocLog } from "../types";
import { Card, ErrorBox, fmt, LevelBadge, pct } from "../ui";

export default function History({ isAdmin }: { isAdmin: boolean }) {
  const [rows, setRows] = useState<AdhocLog[]>([]);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    api<AdhocLog[]>("/screening/adhoc-logs?limit=200").then(setRows).catch((e) => setError(e.message));
  }, []);
  return (
    <Card title={`即時照合の実行履歴${isAdmin ? "（全ユーザー）" : "（自分の実行分）"}`}>
      <ErrorBox error={error} />
      <table>
        <thead>
          <tr>
            <th>ID</th>
            <th>実行日時</th>
            <th>実行者</th>
            <th>照会内容</th>
            <th>候補数</th>
            <th>最高スコア</th>
            <th>判定</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.id}>
              <td>{r.id}</td>
              <td className="small">{fmt(r.executed_at)}</td>
              <td>{r.executed_by}</td>
              <td>
                {r.query_payload.name}
                <span className="muted small">
                  {" "}
                  {r.query_payload.country || ""} {(r.query_payload.aliases || []).join(" / ")}
                </span>
              </td>
              <td>{r.match_count}</td>
              <td>{pct(r.top_score)}</td>
              <td>
                <LevelBadge level={r.top_status} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </Card>
  );
}
