import { FormEvent, useState } from "react";
import { post } from "../api";
import type { AdhocResponse } from "../types";
import { Card, ErrorBox, LevelBadge, pct, splitList } from "../ui";

export default function AdhocScreening({ canRun }: { canRun: boolean }) {
  const [form, setForm] = useState({ name: "", aliases: "", country: "", address: "", minScore: "" });
  const [result, setResult] = useState<AdhocResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const set = (k: keyof typeof form) => (e: { target: { value: string } }) => setForm({ ...form, [k]: e.target.value });

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const r = await post<AdhocResponse>("/screening/adhoc", {
        name: form.name,
        aliases: splitList(form.aliases),
        country: form.country || null,
        address: form.address || null,
        min_score: form.minScore ? Number(form.minScore) : null,
      });
      setResult(r);
    } catch (err) {
      setError(String((err as Error).message));
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <Card title="即時スクリーニング">
        {!canRun && <div className="info">即時スクリーニングの実行には screener_operator 以上のロールが必要です。</div>}
        <form className="grid-form" onSubmit={submit}>
          <label>
            社名 *
            <input required maxLength={300} value={form.name} onChange={set("name")} placeholder="例: Example Dynamics Ltd." />
          </label>
          <label>
            別名（カンマ/改行区切り）
            <textarea rows={2} value={form.aliases} onChange={set("aliases")} />
          </label>
          <label>
            国（ISO2 推奨）
            <input maxLength={64} value={form.country} onChange={set("country")} placeholder="CN / JP / 中国 ..." />
          </label>
          <label>
            住所
            <input maxLength={500} value={form.address} onChange={set("address")} />
          </label>
          <label>
            表示しきい値（0〜1, 空欄=MEDIUM）
            <input type="number" min={0} max={1} step={0.05} value={form.minScore} onChange={set("minScore")} />
          </label>
          <div className="form-actions">
            <button type="submit" disabled={busy || !canRun}>
              {busy ? "照合中..." : "照合する"}
            </button>
          </div>
        </form>
        <ErrorBox error={error} />
      </Card>

      {result && (
        <Card
          title={`照合結果（履歴ID #${result.log_id}）`}
          actions={
            <span>
              総合判定 <LevelBadge level={result.level} /> 最高スコア {pct(result.top_score)}（HIGH ≥ {result.thresholds.high} /
              MEDIUM ≥ {result.thresholds.medium}）
            </span>
          }
        >
          {result.matches.length === 0 ? (
            <p className="muted">しきい値以上の候補はありません。</p>
          ) : (
            <table>
              <thead>
                <tr>
                  <th>判定</th>
                  <th>スコア</th>
                  <th>リスト</th>
                  <th>登録名 / 別名</th>
                  <th>一致した名称</th>
                  <th>種別</th>
                  <th>国</th>
                  <th>住所</th>
                </tr>
              </thead>
              <tbody>
                {result.matches.map((m) => (
                  <tr key={m.entry_id}>
                    <td>
                      <LevelBadge level={m.level} />
                    </td>
                    <td title={`名称 ${pct(m.name_score)} / 国補正 ${m.country_adjustment}`}>{pct(m.score)}</td>
                    <td>
                      {m.list_source}
                      <div className="muted small">{m.source_entry_id}</div>
                    </td>
                    <td>
                      {m.primary_name}
                      {m.aliases.length > 0 && <div className="muted small">{m.aliases.join(" / ")}</div>}
                      {m.ai_summary && <div className="ai small">AI: {m.ai_summary}</div>}
                    </td>
                    <td>
                      {m.matched_name}
                      <div className="muted small">← {m.query_name}</div>
                    </td>
                    <td>{m.match_type}</td>
                    <td>{m.country || "-"}</td>
                    <td className="small">{m.address || "-"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {result.ai_assessment && <pre className="ai">{JSON.stringify(result.ai_assessment, null, 2)}</pre>}
        </Card>
      )}
    </>
  );
}
