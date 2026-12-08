import { useState } from "react";
import { post } from "../api";
import { AI_CAUTION, buildCompanyPrompt, buildOwnersPrompt, STEP1, STEP2 } from "../screening/guide";
import { parseCompanyAnswer, parseOwnersAnswer } from "../screening/parse";
import { CopyPrompt, Field, MatchTable, PasteAnswer, StepShell } from "../screening/components";
import {
  buildTargets,
  newOwner,
  targetKey,
  useWorkState,
  type Company,
  type Owner,
  type Target,
  type WorkState,
} from "../screening/state";
import type { AdhocResponse } from "../types";
import { ErrorBox, LevelBadge, pct } from "../ui";

const STEPS = ["正式名称", "株主構成", "リスト照合"];

const scrollTo = (no: number) => document.getElementById(`step-${no}`)?.scrollIntoView({ behavior: "smooth", block: "start" });

export default function AdhocScreening({ canRun }: { canRun: boolean }) {
  const [state, update, reset] = useWorkState();
  const targets = buildTargets(state);

  const done1 = !!(state.company.officialName.trim() || state.company.englishName.trim());
  const done2 = state.noOwners || state.owners.some((o) => o.name.trim());
  const done3 =
    targets.length > 0 && targets.every((t) => state.results[t.id]?.queryKey === targetKey(t));
  const doneList = [done1, done2, done3];

  return (
    <>
      <div className="stepper">
        {STEPS.map((label, i) => (
          <button key={label} type="button" className={`stepper-item ${doneList[i] ? "done" : ""}`} onClick={() => scrollTo(i + 1)}>
            <span className="stepper-no">{doneList[i] ? "✓" : i + 1}</span>
            {label}
          </button>
        ))}
        <span className="stepper-hint muted small">上から順に進めてください</span>
        <button
          type="button"
          className="secondary"
          onClick={() => window.confirm("入力内容と照合結果をクリアして、新しい取引先の確認を始めますか？") && reset()}
        >
          新しい確認を始める
        </button>
      </div>

      <Step1 state={state} update={update} done={done1} />
      <Step2 state={state} update={update} done={done2} />
      <Step3 state={state} update={update} targets={targets} done={done3} canRun={canRun} />
    </>
  );
}

type StepProps = { state: WorkState; update: (f: (s: WorkState) => WorkState) => void; done: boolean };

function Step1({ state, update, done }: StepProps) {
  const r = state.received;
  const c = state.company;
  const setR = (k: keyof typeof r) => (v: string) => update((s) => ({ ...s, received: { ...s.received, [k]: v } }));
  const setC = (k: keyof Company) => (v: string) => update((s) => ({ ...s, company: { ...s.company, [k]: v } }));

  function apply(text: string) {
    const parsed = parseCompanyAnswer(text);
    const n = Object.keys(parsed).length;
    if (!n) return "読み取れる項目がありませんでした。「正式名称: …」の形式か確認してください。";
    update((s) => ({ ...s, company: { ...s.company, ...parsed } }));
    return `${n} 項目を反映しました。内容を確認してください。`;
  }

  return (
    <StepShell no={1} title={STEP1.title} lead={STEP1.lead} details={STEP1.details} links={STEP1.links} done={done}>
      <div className="step-body">
        <div className="step-col">
          <h3>① 受け取った情報</h3>
          <div className="fields">
            <Field label="受け取った社名" value={r.name} onChange={setR("name")} placeholder="例: Example Dynamics" />
            <Field label="国" value={r.country} onChange={setR("country")} placeholder="例: 中国 / CN" />
            <Field label="住所" value={r.address} onChange={setR("address")} wide />
          </div>
          <CopyPrompt prompt={buildCompanyPrompt(r)} ready={!!r.name.trim()} hint="受け取った社名を入力するとコピーできます。" />
          <p className="caution small">⚠ {AI_CAUTION}</p>
        </div>
        <div className="step-col">
          <h3>② 確認した結果</h3>
          <div className="fields">
            <Field label="正式名称" value={c.officialName} onChange={setC("officialName")} required wide />
            <Field label="英語表記" value={c.englishName} onChange={setC("englishName")} wide />
            <Field label="別名（; 区切り）" value={c.aliases} onChange={setC("aliases")} placeholder="略称・旧社名・現地語表記" wide />
            <Field label="国" value={c.country} onChange={setC("country")} />
            <Field label="住所" value={c.address} onChange={setC("address")} />
            <Field label="根拠URL" value={c.sourceUrl} onChange={setC("sourceUrl")} wide />
          </div>
          <PasteAnswer onApply={apply} label="AIの回答をそのまま貼り付けてください（末尾の「正式名称: …」の部分を読み取ります）" />
        </div>
      </div>
      <NextButton to={2} enabled={done} />
    </StepShell>
  );
}

function Step2({ state, update, done }: StepProps) {
  const setOwner = (id: string, k: keyof Owner, v: string) =>
    update((s) => ({ ...s, owners: s.owners.map((o) => (o.id === id ? { ...o, [k]: v } : o)) }));
  const removeOwner = (id: string) => update((s) => ({ ...s, owners: s.owners.filter((o) => o.id !== id) }));
  const addOwner = () => update((s) => ({ ...s, owners: [...s.owners, newOwner()], noOwners: false }));
  const ready = !!(state.company.officialName.trim() || state.company.englishName.trim() || state.received.name.trim());

  function apply(text: string) {
    const rows = parseOwnersAnswer(text);
    if (!rows.length) return "読み取れる行がありませんでした。「名称 | 国 | 持株比率 | 関係」の形式か確認してください。";
    update((s) => {
      const existing = new Set(s.owners.map((o) => o.name.trim()));
      const added = rows.filter((r) => !existing.has(r.name)).map((r) => newOwner(r));
      return { ...s, owners: [...s.owners.filter((o) => o.name.trim()), ...added], noOwners: false };
    });
    return `${rows.length} 件を読み取りました。内容を確認してください。`;
  }

  return (
    <StepShell no={2} title={STEP2.title} lead={STEP2.lead} details={STEP2.details} links={STEP2.links} done={done}>
      <CopyPrompt
        prompt={buildOwnersPrompt(state.company, state.received)}
        ready={ready}
        hint="STEP 1 で正式名称を入力するとコピーできます。"
      />
      <h3>確認した親会社・主要株主</h3>
      {state.owners.length > 0 && (
        <table className="edit-table">
          <thead>
            <tr>
              <th>名称</th>
              <th>国</th>
              <th>持株比率</th>
              <th>関係</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            {state.owners.map((o) => (
              <tr key={o.id}>
                <td>
                  <input value={o.name} onChange={(e) => setOwner(o.id, "name", e.target.value)} placeholder="名称" maxLength={300} />
                </td>
                <td>
                  <input value={o.country} onChange={(e) => setOwner(o.id, "country", e.target.value)} maxLength={64} />
                </td>
                <td>
                  <input value={o.share} onChange={(e) => setOwner(o.id, "share", e.target.value)} placeholder="例: 60%" maxLength={20} />
                </td>
                <td>
                  <input
                    value={o.relation}
                    onChange={(e) => setOwner(o.id, "relation", e.target.value)}
                    list="relations"
                    placeholder="親会社 など"
                    maxLength={30}
                  />
                </td>
                <td>
                  <button type="button" className="link danger" onClick={() => removeOwner(o.id)}>
                    削除
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <datalist id="relations">
        <option value="親会社" />
        <option value="最終親会社" />
        <option value="主要株主" />
        <option value="実質的支配者" />
      </datalist>
      <div className="row-actions">
        <button type="button" className="secondary" onClick={addOwner}>
          ＋ 行を追加
        </button>
        <PasteAnswer onApply={apply} label="AIの回答をそのまま貼り付けてください（「名称 | 国 | 持株比率 | 関係」の行を読み取ります）" />
        <label className="inline">
          <input
            type="checkbox"
            checked={state.noOwners}
            disabled={state.owners.some((o) => o.name.trim())}
            onChange={(e) => update((s) => ({ ...s, noOwners: e.target.checked }))}
          />
          確認した結果、該当する親会社・主要株主はいない
        </label>
      </div>
      <NextButton to={3} enabled={done} />
    </StepShell>
  );
}

function Step3({
  state,
  update,
  targets,
  done,
  canRun,
}: StepProps & { targets: Target[]; canRun: boolean }) {
  const [busy, setBusy] = useState<string | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [minScore, setMinScore] = useState("");
  const [error, setError] = useState<string | null>(null);

  async function screen(t: Target) {
    const r = await post<AdhocResponse>("/screening/adhoc", {
      name: t.name,
      aliases: t.aliases,
      country: t.country || null,
      address: t.address || null,
      min_score: minScore ? Number(minScore) : null,
    });
    update((s) => ({ ...s, results: { ...s.results, [t.id]: { queryKey: targetKey(t), response: r } } }));
  }

  async function run(list: Target[]) {
    setError(null);
    for (const t of list) {
      setBusy(t.id);
      try {
        await screen(t);
      } catch (e) {
        setError(`${t.name}: ${(e as Error).message}`);
        break;
      }
    }
    setBusy(null);
    if (list.length === 1) setSelected(list[0].id);
  }

  const shown = targets.find((t) => t.id === selected) ?? null;
  const shownResult = shown ? state.results[shown.id] : undefined;

  return (
    <StepShell
      no={3}
      title="懸念事業者リストで照合"
      lead="STEP 1・2 で確認した取引先と親会社・株主を、まとめて照合します。HIGH / MEDIUM が出たら同一性を確認し、社内手順に従って報告してください。"
      done={done}
      system
    >
      {!canRun && <div className="info">照合の実行には screener_operator 以上のロールが必要です。</div>}
      {targets.length === 0 ? (
        <p className="muted">STEP 1 で正式名称（または受け取った社名）を入力すると、ここに照合対象が表示されます。</p>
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
                const res = state.results[t.id];
                const stale = res && res.queryKey !== targetKey(t);
                return (
                  <tr key={t.id} className={selected === t.id ? "selected" : ""}>
                    <td>{t.kind}</td>
                    <td>
                      {t.name}
                      {t.aliases.length > 0 && <div className="muted small">別名: {t.aliases.join(" / ")}</div>}
                    </td>
                    <td>{t.country || "-"}</td>
                    <td>
                      {busy === t.id ? (
                        <span className="muted small">照合中…</span>
                      ) : !res ? (
                        <span className="muted small">未照合</span>
                      ) : stale ? (
                        <span className="badge">入力変更あり・要再照合</span>
                      ) : (
                        <LevelBadge level={res.response.level} />
                      )}
                    </td>
                    <td>{res && !stale ? pct(res.response.top_score) : ""}</td>
                    <td className="nowrap">
                      <button type="button" className="link" disabled={!canRun || !!busy} onClick={() => run([t])}>
                        照合
                      </button>
                      {res && (
                        <button type="button" className="link" onClick={() => setSelected(t.id)}>
                          結果を見る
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
      {shown && shownResult && (
        <div className="result-panel">
          <div className="result-head">
            <strong>照合結果: {shown.name}</strong>
            <span className="small">
              総合判定 <LevelBadge level={shownResult.response.level} /> 最高スコア {pct(shownResult.response.top_score)}（HIGH ≥{" "}
              {shownResult.response.thresholds.high} / MEDIUM ≥ {shownResult.response.thresholds.medium}）・履歴ID #
              {shownResult.response.log_id}
            </span>
          </div>
          <MatchTable matches={shownResult.response.matches} />
        </div>
      )}
    </StepShell>
  );
}

function NextButton({ to, enabled }: { to: number; enabled: boolean }) {
  return (
    <div className="next-row">
      <button type="button" className={enabled ? "" : "secondary"} onClick={() => scrollTo(to)}>
        STEP {to} へ進む ↓
      </button>
    </div>
  );
}
