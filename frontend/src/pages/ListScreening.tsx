import { FormEvent, useState } from "react";
import { api, post } from "../api";
import { MatchTable } from "../dossier/components";
import { buildTargets, isFresh, splitAliases, subjectName, useDossier, type Target } from "../dossier/state";
import type { ScreeningEntry } from "../dossier/types";
import type { AdhocResponse, SourceInfo } from "../types";
import { Card, ErrorBox, LevelBadge, pct } from "../ui";

async function listsAsOf(): Promise<Record<string, string | null>> {
  try {
    const sources = await api<SourceInfo[]>("/lists/sources");
    return Object.fromEntries(sources.map((s) => [s.list_source, s.last_run?.status === "SUCCESS" ? s.last_run.finished_at : null]));
  } catch {
    return {};
  }
}

export default function ListScreening({
  username,
  canRun,
  onGoDossier,
}: {
  username: string;
  canRun: boolean;
  onGoDossier: () => void;
}) {
  const { doc, update } = useDossier(username);
  const targets = buildTargets(doc);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [minScore, setMinScore] = useState("");
  const [detail, setDetail] = useState<{ title: string; response: AdhocResponse } | null>(null);
  // 照合結果の明細（候補の全件）は画面表示用に保持。取引先調査には上位候補だけを記録する
  const [responses, setResponses] = useState<Record<string, AdhocResponse>>({});

  async function screenTarget(t: Target, asOf: Record<string, string | null>) {
    const r = await post<AdhocResponse>("/screening/adhoc", {
      name: t.name,
      aliases: t.aliases,
      country: t.country || null,
      address: t.address || null,
      min_score: minScore ? Number(minScore) : null,
    });
    const entry: ScreeningEntry = {
      target_id: t.id,
      kind: t.kind,
      name: t.name,
      aliases: t.aliases,
      country: t.country,
      level: r.level,
      top_score: r.top_score,
      log_id: r.log_id,
      screened_at: new Date().toISOString(),
      screened_by: username,
      candidates: r.matches.slice(0, 10).map((m) => ({
        list_source: m.list_source,
        source_entry_id: m.source_entry_id,
        primary_name: m.primary_name,
        country: m.country,
        match_type: m.match_type,
        score: m.score,
        level: m.level,
      })),
      lists_as_of: asOf,
    };
    update((d) => ({ ...d, screening: [...d.screening.filter((e) => e.target_id !== t.id), entry] }));
    setResponses((x) => ({ ...x, [t.id]: r }));
    return r;
  }

  async function run(list: Target[]) {
    setError(null);
    const asOf = await listsAsOf();
    for (const t of list) {
      setBusy(t.id);
      try {
        const r = await screenTarget(t, asOf);
        if (list.length === 1) setDetail({ title: t.name, response: r });
      } catch (e) {
        setError(`${t.name}: ${(e as Error).message}`);
        break;
      }
    }
    setBusy(null);
  }

  const name = subjectName(doc);

  return (
    <>
      <Card title={name ? `取引先調査の内容で照合: ${name}` : "取引先調査の内容で照合"}>
        <p className="step-lead">
          取引先調査で整理した取引先・親会社/株主・役員を、懸念事業者リストと照合します。結果は取引先調査に記録され、PDFレポートに載ります。
        </p>
        {!canRun && <div className="info">照合の実行には screener_operator 以上のロールが必要です。</div>}
        {targets.length === 0 ? (
          <div className="info">
            照合対象がありません。先に「取引先調査」タブで基本情報（正式名称）を入力してください。{" "}
            <button type="button" className="link" onClick={onGoDossier}>
              取引先調査へ →
            </button>
          </div>
        ) : (
          <>
            <table>
              <thead>
                <tr>
                  <th>区分</th>
                  <th>照合する名称</th>
                  <th>国</th>
                  <th>判定</th>
                  <th>最高スコア</th>
                  <th></th>
                </tr>
              </thead>
              <tbody>
                {targets.map((t) => {
                  const e = doc.screening.find((x) => x.target_id === t.id);
                  const fresh = isFresh(t, e);
                  return (
                    <tr key={t.id}>
                      <td>{t.kind}</td>
                      <td>
                        {t.name}
                        {t.aliases.length > 0 && <div className="muted small">別名: {t.aliases.join(" / ")}</div>}
                      </td>
                      <td>{t.country || "-"}</td>
                      <td>
                        {busy === t.id ? (
                          <span className="muted small">照合中…</span>
                        ) : !e ? (
                          <span className="muted small">未照合</span>
                        ) : !fresh ? (
                          <span className="badge">入力変更あり・要再照合</span>
                        ) : (
                          <LevelBadge level={e.level} />
                        )}
                      </td>
                      <td>{e && fresh ? pct(e.top_score) : ""}</td>
                      <td className="nowrap">
                        <button type="button" className="link" disabled={!canRun || !!busy} onClick={() => run([t])}>
                          照合
                        </button>
                        {responses[t.id] && (
                          <button type="button" className="link" onClick={() => setDetail({ title: t.name, response: responses[t.id] })}>
                            明細
                          </button>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
            <div className="row-actions">
              <button type="button" disabled={!canRun || !!busy} onClick={() => run(targets)}>
                {busy ? "照合中…" : `すべて照合（${targets.length} 件）`}
              </button>
              <button type="button" className="secondary" onClick={onGoDossier}>
                取引先調査に戻る
              </button>
              <details className="inline-details">
                <summary>詳細設定</summary>
                <label className="inline">
                  表示しきい値（0〜1、空欄は MEDIUM）
                  <input type="number" min={0} max={1} step={0.05} value={minScore} onChange={(e) => setMinScore(e.target.value)} />
                </label>
              </details>
            </div>
          </>
        )}
        <ErrorBox error={error} />
      </Card>

      {detail && <ResultCard title={detail.title} response={detail.response} />}

      <QuickCheck canRun={canRun} />
    </>
  );
}

function ResultCard({ title, response }: { title: string; response: AdhocResponse }) {
  return (
    <Card
      title={`照合結果: ${title}`}
      actions={
        <span className="small">
          総合判定 <LevelBadge level={response.level} /> 最高スコア {pct(response.top_score)}（HIGH ≥ {response.thresholds.high} / MEDIUM ≥{" "}
          {response.thresholds.medium}）・履歴ID #{response.log_id}
        </span>
      }
    >
      <MatchTable matches={response.matches} />
    </Card>
  );
}

/** 取引先調査を作らずに、名称だけで素早く照合する（結果は照合履歴にだけ残る） */
function QuickCheck({ canRun }: { canRun: boolean }) {
  const [form, setForm] = useState({ name: "", aliases: "", country: "" });
  const [result, setResult] = useState<AdhocResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      setResult(
        await post<AdhocResponse>("/screening/adhoc", {
          name: form.name,
          aliases: splitAliases(form.aliases),
          country: form.country || null,
        }),
      );
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <details className="card quick-check">
      <summary>
        <strong>名称を直接入力して照合（簡易チェック）</strong>
        <span className="muted small">　取引先調査には記録されません。照合履歴には残ります。</span>
      </summary>
      <form className="fields three" onSubmit={submit}>
        <label className="field">
          <span>
            名称<em> *</em>
          </span>
          <input required maxLength={300} value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />
        </label>
        <label className="field">
          <span>別名（; 区切り）</span>
          <input maxLength={1000} value={form.aliases} onChange={(e) => setForm({ ...form, aliases: e.target.value })} />
        </label>
        <label className="field">
          <span>国</span>
          <input maxLength={64} value={form.country} onChange={(e) => setForm({ ...form, country: e.target.value })} />
        </label>
        <div className="row-actions">
          <button type="submit" disabled={busy || !canRun}>
            {busy ? "照合中…" : "照合する"}
          </button>
        </div>
      </form>
      <ErrorBox error={error} />
      {result && (
        <div className="result-panel">
          <div className="result-head">
            <strong>照合結果: {form.name}</strong>
            <span className="small">
              総合判定 <LevelBadge level={result.level} /> 最高スコア {pct(result.top_score)}・履歴ID #{result.log_id}
            </span>
          </div>
          <MatchTable matches={result.matches} />
        </div>
      )}
    </details>
  );
}
