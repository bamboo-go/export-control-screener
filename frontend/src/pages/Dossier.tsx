import { useRef, useState } from "react";
import { api, downloadPost } from "../api";
import type { ParsedAnswer } from "../dossier/ai";
import { SectionCard } from "../dossier/components";
import { useDefinition } from "../dossier/definition";
import { valuesHash } from "../dossier/hash";
import {
  buildTargets,
  emptySection,
  hasContent,
  isFresh,
  newDoc,
  normalizedValues,
  rows,
  sectionOf,
  sectionStatus,
  subjectName,
  useDossier,
  type SectionStatus,
} from "../dossier/state";
import type { DossierDoc, FieldValue, Row, SectionDef } from "../dossier/types";
import { Card, ErrorBox, LevelBadge, pct } from "../ui";

const STATUS: Record<SectionStatus, { icon: string; label: string; cls: string }> = {
  empty: { icon: "○", label: "未入力", cls: "st-empty" },
  unverified: { icon: "!", label: "要確認", cls: "st-warn" },
  verified: { icon: "✓", label: "確認済", cls: "st-ok" },
  filled: { icon: "✓", label: "入力済", cls: "st-ok" },
};

const today = () => new Date().toISOString().slice(0, 10).replace(/-/g, "");
const safeName = (s: string) => (s || "untitled").replace(/[\\/:*?"<>|\s]+/g, "_").slice(0, 60);

function downloadBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export default function Dossier({ username, onGoScreening }: { username: string; onGoScreening: () => void }) {
  const def = useDefinition();
  const { doc, update, replace } = useDossier(username);
  const [notices, setNotices] = useState<Record<string, string>>({});
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  if (!def) return <div className="center-inline muted">項目定義を読み込み中…</div>;

  const setSection = (id: string, f: (d: ReturnType<typeof emptySection>) => ReturnType<typeof emptySection>) =>
    update((d) => ({ ...d, sections: { ...d.sections, [id]: f(sectionOf(d, id)) } }));

  // 確認済みのセクションを変更したら、確認を自動で外す
  const unverifyNotice = (id: string, wasVerified: boolean) => {
    if (wasVerified) setNotices((n) => ({ ...n, [id]: "内容を変更したため、確認を解除しました。もう一度確認してください。" }));
  };

  const onValue = (s: SectionDef) => (fieldId: string, v: FieldValue) => {
    unverifyNotice(s.id, !!sectionOf(doc, s.id).verification);
    setSection(s.id, (d) => ({ ...d, values: { ...d.values, [fieldId]: v }, verification: null }));
  };

  const onApply = (s: SectionDef) => (p: ParsedAnswer) => {
    unverifyNotice(s.id, !!sectionOf(doc, s.id).verification);
    setSection(s.id, (d) => {
      const values = { ...d.values };
      for (const [k, v] of Object.entries(p.values)) {
        if (Array.isArray(v)) {
          // 表は既存の行に追加（1列目が同じ行は重複とみなす）
          const cur = rows(values[k]);
          const first = Object.keys(v[0] ?? {}).find((c) => c !== "_id") ?? "";
          const seen = new Set(cur.map((r) => (r[first] ?? "").trim()));
          values[k] = [...cur.filter((r) => Object.entries(r).some(([c, x]) => c !== "_id" && x)), ...(v as Row[]).filter((r) => !seen.has(r[first]))];
        } else if (typeof v === "string" && v) {
          values[k] = v; // 「不明」（空）で既存の入力を消さない
        }
      }
      return { ...d, values, sources: p.sources ? [d.sources, p.sources].filter(Boolean).join("; ") : d.sources, verification: null };
    });
  };

  const onVerify = (s: SectionDef) => async (checked: boolean) => {
    setNotices((n) => ({ ...n, [s.id]: "" }));
    if (!checked) return setSection(s.id, (d) => ({ ...d, verification: null }));
    const values = normalizedValues(s, sectionOf(doc, s.id));
    const hash = await valuesHash(values);
    setSection(s.id, (d) => ({ ...d, values, verification: { by: username, at: new Date().toISOString(), hash } }));
  };

  const name = subjectName(doc);
  const aiSections = def.sections.filter((s) => s.source === "ai");
  const unverified = aiSections.filter((s) => sectionStatus(s, sectionOf(doc, s.id)) !== "verified");
  const targets = buildTargets(doc);
  const freshCount = targets.filter((t) => isFresh(t, doc.screening.find((e) => e.target_id === t.id))).length;
  const anyContent = doc.received.name.trim() || def.sections.some((s) => hasContent(sectionOf(doc, s.id)));

  function saveJson() {
    downloadBlob(new Blob([JSON.stringify(doc, null, 2)], { type: "application/json" }), `取引先調査_${safeName(name)}_${today()}.json`);
  }

  async function loadJson(file: File) {
    setError(null);
    try {
      const parsed = JSON.parse(await file.text());
      const normalized = await api<DossierDoc>("/dossiers/normalize", { method: "POST", body: JSON.stringify(parsed) });
      if (anyContent && !window.confirm("今の入力内容を、読み込んだファイルの内容で置き換えます。よろしいですか？")) return;
      replace(normalized);
      setNotices({});
    } catch (e) {
      setError(`JSONを読み込めませんでした: ${(e as Error).message}`);
    } finally {
      if (fileRef.current) fileRef.current.value = "";
    }
  }

  async function exportPdf() {
    const warnings = [
      unverified.length ? `・未確認のセクション: ${unverified.map((s) => s.title).join("、")}（PDFに「未確認」と表示）` : "",
      freshCount < targets.length ? `・リスト照合が済んでいない対象: ${targets.length - freshCount} 件` : "",
    ].filter(Boolean);
    if (warnings.length && !window.confirm(`次の点が残っています。このまま出力しますか？\n${warnings.join("\n")}`)) return;
    // 入力が変わって古くなった照合結果は載せない
    const screening = targets
      .map((t) => doc.screening.find((e) => e.target_id === t.id && isFresh(t, e)))
      .filter((e): e is NonNullable<typeof e> => !!e);
    setBusy("pdf");
    setError(null);
    try {
      const { blob } = await downloadPost("/dossiers/report.pdf", { ...doc, screening });
      downloadBlob(blob, `取引先調査_${safeName(name)}_${today()}.pdf`);
    } catch (e) {
      setError(`PDFを出力できませんでした: ${(e as Error).message}`);
    } finally {
      setBusy(null);
    }
  }

  function startNew() {
    if (anyContent && !window.confirm("入力内容をクリアして、新しい取引先調査を始めますか？（必要ならJSONで保存してください）")) return;
    replace(newDoc(username));
    setNotices({});
  }

  const setReceived = (k: keyof DossierDoc["received"]) => (v: string) => update((d) => ({ ...d, received: { ...d.received, [k]: v } }));

  return (
    <>
      <Card
        title={name ? `取引先調査: ${name}` : "取引先調査"}
        actions={
          <span className="row-actions tight">
            <button type="button" onClick={exportPdf} disabled={!name || busy === "pdf"}>
              {busy === "pdf" ? "PDFを作成中…" : "PDFレポート出力"}
            </button>
            <button type="button" className="secondary" onClick={saveJson}>
              JSONで保存
            </button>
            <button type="button" className="secondary" onClick={() => fileRef.current?.click()}>
              JSONを読み込む
            </button>
            <input ref={fileRef} type="file" accept="application/json,.json" hidden onChange={(e) => e.target.files?.[0] && loadJson(e.target.files[0])} />
            <button type="button" className="secondary" onClick={startNew}>
              新規作成
            </button>
          </span>
        }
      >
        <p className="step-lead">
          需要者審査に必要な取引先の情報を、上から順に整理します。整理した内容は「リスト照合」タブで照合し、PDFレポートとして出力できます。
        </p>
        <div className="fields three">
          <label className="field">
            <span>受け取った社名</span>
            <input value={doc.received.name} onChange={(e) => setReceived("name")(e.target.value)} placeholder="取引先から受け取ったままの表記" maxLength={300} />
          </label>
          <label className="field">
            <span>国</span>
            <input value={doc.received.country} onChange={(e) => setReceived("country")(e.target.value)} maxLength={64} />
          </label>
          <label className="field">
            <span>住所</span>
            <input value={doc.received.address} onChange={(e) => setReceived("address")(e.target.value)} maxLength={500} />
          </label>
        </div>
        <div className="muted small">
          文書ID {doc.document_id.slice(0, 8)}…　作成 {doc.created_by}　{doc.created_at ? new Date(doc.created_at).toLocaleString("ja-JP") : ""}
        </div>
        <ErrorBox error={error} />
      </Card>

      <div className="dossier-layout">
        <nav className="dossier-nav">
          {def.sections.map((s, i) => {
            const st = STATUS[sectionStatus(s, sectionOf(doc, s.id))];
            return (
              <a key={s.id} href={`#sec-${s.id}`} className="nav-item">
                <span className={`nav-st ${st.cls}`}>{st.icon}</span>
                <span className="nav-title">
                  {i + 1}. {s.title}
                </span>
                <span className={`nav-label ${st.cls}`}>{st.label}</span>
              </a>
            );
          })}
          <a href="#sec-screening" className="nav-item">
            <span className={`nav-st ${targets.length && freshCount === targets.length ? "st-ok" : "st-empty"}`}>
              {targets.length && freshCount === targets.length ? "✓" : "○"}
            </span>
            <span className="nav-title">{def.sections.length + 1}. リスト照合の結果</span>
            <span className="nav-label">
              {freshCount}/{targets.length}
            </span>
          </a>
          <div className="nav-foot small muted">
            {unverified.length ? `要確認 ${unverified.length} 件` : "AI収集情報はすべて確認済"}
          </div>
        </nav>

        <div className="dossier-main">
          {def.sections.map((s, i) => (
            <SectionCard
              key={s.id}
              no={i + 1}
              section={s}
              def={def}
              doc={doc}
              data={sectionOf(doc, s.id)}
              notice={notices[s.id] || null}
              onValue={onValue(s)}
              onSources={(v) => setSection(s.id, (d) => ({ ...d, sources: v }))}
              onApply={onApply(s)}
              onVerify={onVerify(s)}
            />
          ))}

          <section id="sec-screening" className="card dossier-section src-system">
            <header className="step-header">
              <span className="step-no">{def.sections.length + 1}</span>
              <h2>リスト照合の結果</h2>
              <span className="src-badge system">リスト照合タブで実行</span>
            </header>
            <p className="step-lead">取引先・親会社/株主・役員を懸念事業者リストと照合した結果です。PDFレポートに載ります。</p>
            {targets.length === 0 ? (
              <p className="muted">基本情報の正式名称を入力すると、照合対象が決まります。</p>
            ) : (
              <table>
                <thead>
                  <tr>
                    <th>区分</th>
                    <th>名称</th>
                    <th>判定</th>
                    <th>最高スコア</th>
                    <th>照合日時</th>
                  </tr>
                </thead>
                <tbody>
                  {targets.map((t) => {
                    const e = doc.screening.find((x) => x.target_id === t.id);
                    const fresh = isFresh(t, e);
                    return (
                      <tr key={t.id}>
                        <td>{t.kind}</td>
                        <td>{t.name}</td>
                        <td>{!e ? <span className="muted small">未照合</span> : fresh ? <LevelBadge level={e.level} /> : <span className="badge">要再照合</span>}</td>
                        <td>{e && fresh ? pct(e.top_score) : ""}</td>
                        <td className="small">{e ? new Date(e.screened_at).toLocaleString("ja-JP") : ""}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            )}
            <div className="next-row">
              <button type="button" onClick={onGoScreening} disabled={!targets.length}>
                リスト照合タブで照合する →
              </button>
            </div>
          </section>
        </div>
      </div>
    </>
  );
}
