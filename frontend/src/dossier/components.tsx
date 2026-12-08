import { useState } from "react";
import type { Match } from "../types";
import { LevelBadge, pct } from "../ui";
import { AI_CAUTION, buildPrompt, parseAnswer, type ParsedAnswer } from "./ai";
import { rowId, rows, str } from "./state";
import type { Definition, DossierDoc, FieldDef, FieldValue, Row, SectionData, SectionDef } from "./types";

// ---- 入力欄 -------------------------------------------------------------------
export function FieldEditor({
  field,
  value,
  answers,
  onChange,
}: {
  field: FieldDef;
  value: FieldValue | undefined;
  answers: string[];
  onChange: (v: FieldValue) => void;
}) {
  if (field.type === "text")
    return (
      <label className="field">
        <span>
          {field.label}
          {field.required && <em> *</em>}
        </span>
        <input value={str(value)} onChange={(e) => onChange(e.target.value)} placeholder={field.hint} maxLength={500} />
      </label>
    );
  if (field.type === "textarea")
    return (
      <label className="field wide">
        <span>{field.label}</span>
        <textarea rows={2} value={str(value)} onChange={(e) => onChange(e.target.value)} maxLength={5000} />
      </label>
    );
  if (field.type === "select")
    return (
      <label className="field">
        <span>{field.label}</span>
        <select value={str(value)} onChange={(e) => onChange(e.target.value)}>
          <option value="">（選択）</option>
          {field.options.map((o) => (
            <option key={o}>{o}</option>
          ))}
        </select>
      </label>
    );
  if (field.type === "table") return <TableEditor field={field} value={rows(value)} onChange={onChange} />;
  if (field.type !== "checklist") return null;
  const v = (value && typeof value === "object" && !Array.isArray(value) ? value : {}) as Record<string, string>;
  return (
    <div className="field wide">
      <table className="checklist">
        <tbody>
          {field.items.map((i) => (
            <tr key={i.id}>
              <td>{i.label}</td>
              <td className="nowrap">
                {answers.map((a) => (
                  <button
                    key={a}
                    type="button"
                    className={`seg ${v[i.id] === a ? `on seg-${a}` : ""}`}
                    onClick={() => onChange({ ...v, [i.id]: v[i.id] === a ? "" : a })}
                  >
                    {a}
                  </button>
                ))}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function TableEditor({
  field,
  value,
  onChange,
}: {
  field: Extract<FieldDef, { type: "table" }>;
  value: Row[];
  onChange: (v: Row[]) => void;
}) {
  const set = (id: string, col: string, v: string) => onChange(value.map((r) => (r._id === id ? { ...r, [col]: v } : r)));
  return (
    <div className="field wide">
      <span>{field.label}</span>
      {value.length > 0 && (
        <table className="edit-table">
          <thead>
            <tr>
              {field.columns.map((c) => (
                <th key={c.id}>{c.label}</th>
              ))}
              <th></th>
            </tr>
          </thead>
          <tbody>
            {value.map((r) => (
              <tr key={r._id}>
                {field.columns.map((c) => (
                  <td key={c.id}>
                    <input value={r[c.id] ?? ""} onChange={(e) => set(r._id, c.id, e.target.value)} maxLength={500} />
                  </td>
                ))}
                <td>
                  <button type="button" className="link danger" onClick={() => onChange(value.filter((x) => x._id !== r._id))}>
                    削除
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <div>
        <button type="button" className="secondary small-btn" onClick={() => onChange([...value, { _id: rowId() } as Row])}>
          ＋ 行を追加
        </button>
      </div>
    </div>
  );
}

// ---- 生成AI ---------------------------------------------------------------------
async function copyText(text: string) {
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    const ta = document.createElement("textarea");
    ta.value = text;
    document.body.appendChild(ta);
    ta.select();
    document.execCommand("copy");
    ta.remove();
  }
}

export function AiBox({
  section,
  doc,
  onApply,
}: {
  section: SectionDef;
  doc: DossierDoc;
  onApply: (p: ParsedAnswer) => void;
}) {
  const [copied, setCopied] = useState(false);
  const [pasteOpen, setPasteOpen] = useState(false);
  const [text, setText] = useState("");
  const [msg, setMsg] = useState("");
  const [cands, setCands] = useState<ParsedAnswer[]>([]);
  const apply = (p: ParsedAnswer) => {
    onApply(p);
    setCands([]);
    setMsg(`${p.count} 項目を反映しました。内容を一次情報で確認してください。`);
  };
  const prompt = buildPrompt(section, doc);
  const ready = section.id === "basic" ? !!doc.received.name.trim() : !!prompt && !prompt.includes("（正式名称）");

  return (
    <div className="ai-box">
      <div className="ai-box-head">
        <strong>生成AIで調べる</strong>
        <span className="row-actions tight">
          <button
            type="button"
            disabled={!ready}
            onClick={() => copyText(prompt).then(() => (setCopied(true), setTimeout(() => setCopied(false), 2000)))}
          >
            {copied ? "コピーしました ✓" : "プロンプトをコピー"}
          </button>
          <button type="button" className="secondary" onClick={() => setPasteOpen(!pasteOpen)}>
            回答を貼り付けて自動入力
          </button>
        </span>
      </div>
      {!ready && <div className="muted small">{section.id === "basic" ? "上の「受け取った社名」を入力するとコピーできます。" : "基本情報の正式名称を入力するとコピーできます。"}</div>}
      {section.links && (
        <div className="link-chips">
          <span className="muted small">公的サイト:</span>
          {section.links.map((l) => (
            <a key={l.url} href={l.url} target="_blank" rel="noopener noreferrer" title={l.note}>
              {l.label} ↗
            </a>
          ))}
        </div>
      )}
      <details>
        <summary className="small">プロンプトの内容を見る</summary>
        <pre className="prompt">{prompt}</pre>
      </details>
      {pasteOpen && (
        <div className="paste-box">
          <textarea rows={5} placeholder="AIの回答を貼り付けてください（最後のJSONを読み取ります。コードブロックのコピーボタンを使うと確実です）" value={text} onChange={(e) => setText(e.target.value)} />
          <div className="row-actions">
            <button
              type="button"
              disabled={!text.trim()}
              onClick={() => {
                const p = parseAnswer(section, text);
                setCands([]);
                if (!p.count) return setMsg("読み取れる項目がありませんでした。回答の最後のJSONを含めて貼り付けてください。");
                if (p.candidates) {
                  setCands(p.candidates);
                  return setMsg(`候補が ${p.candidates.length} 社あります。反映する企業を選んでください。`);
                }
                apply(p);
              }}
            >
              入力欄に反映
            </button>
            {msg && <span className="small muted">{msg}</span>}
          </div>
          {cands.length > 0 && (
            <div className="cand-list">
              {cands.map((c, i) => (
                <button key={i} type="button" className="secondary cand" onClick={() => apply(c)}>
                  <strong>{str(c.values.official_name) || str(c.values.english_name) || `候補 ${i + 1}`}</strong>
                  <span className="small muted">
                    {[c.values.english_name, c.values.country, c.values.head_office].map(str).filter(Boolean).join(" ／ ")}
                  </span>
                </button>
              ))}
            </div>
          )}
        </div>
      )}
      <p className="caution small">⚠ {AI_CAUTION}</p>
    </div>
  );
}

// ---- セクション -------------------------------------------------------------------
export function SectionCard({
  no,
  section,
  data,
  def,
  doc,
  notice,
  onValue,
  onSources,
  onApply,
  onVerify,
}: {
  no: number;
  section: SectionDef;
  data: SectionData;
  def: Definition;
  doc: DossierDoc;
  notice: string | null;
  onValue: (fieldId: string, v: FieldValue) => void;
  onSources: (v: string) => void;
  onApply: (p: ParsedAnswer) => void;
  onVerify: (checked: boolean) => void;
}) {
  const ai = section.source === "ai";
  const filled = Object.values(data.values).some((v) => (typeof v === "string" ? v.trim() : Array.isArray(v) ? v.length : Object.values(v).some(Boolean)));
  return (
    <section id={`sec-${section.id}`} className={`card dossier-section ${ai ? "src-ai" : "src-internal"}`}>
      <header className="step-header">
        <span className="step-no">{no}</span>
        <h2>{section.title}</h2>
        <span className={`src-badge ${ai ? "ai" : "internal"}`}>{ai ? "公開情報・AI利用可" : "社内情報・AIに入力しない"}</span>
      </header>
      <p className="step-lead">{section.lead}</p>
      {ai && <AiBox section={section} doc={doc} onApply={onApply} />}
      <div className="fields">
        {section.fields.map((f) => (
          <FieldEditor key={f.id} field={f} value={data.values[f.id]} answers={def.check_answers} onChange={(v) => onValue(f.id, v)} />
        ))}
        {ai && (
          <label className="field wide">
            <span>情報源（URL・資料名）</span>
            <input value={data.sources} onChange={(e) => onSources(e.target.value)} maxLength={5000} />
          </label>
        )}
      </div>
      {ai && (
        <div className={`verify-row ${data.verification ? "done" : ""}`}>
          <label className="inline big">
            <input type="checkbox" checked={!!data.verification} disabled={!filled} onChange={(e) => onVerify(e.target.checked)} />
            AIで収集した内容を、公式サイト・登記などの一次情報で確認しました
          </label>
          {data.verification ? (
            <span className="small">
              確認: {data.verification.by}　{new Date(data.verification.at).toLocaleString("ja-JP")}
            </span>
          ) : (
            <span className="small muted">{filled ? "未確認です（PDFに「未確認」と表示されます）" : "入力すると確認できます"}</span>
          )}
          {notice && <span className="small warn-text">{notice}</span>}
        </div>
      )}
    </section>
  );
}

// ---- 照合結果 ---------------------------------------------------------------------
export function MatchTable({ matches }: { matches: Match[] }) {
  if (matches.length === 0) return <p className="muted">しきい値以上の候補はありません。</p>;
  return (
    <table>
      <thead>
        <tr>
          <th>判定</th>
          <th>スコア</th>
          <th>リスト</th>
          <th>登録名 / 別名</th>
          <th>一致した名称</th>
          <th>国</th>
          <th>住所</th>
        </tr>
      </thead>
      <tbody>
        {matches.map((m) => (
          <tr key={m.entry_id}>
            <td>
              <LevelBadge level={m.level} />
            </td>
            <td title={`名称 ${pct(m.name_score)} / 国補正 ${m.country_adjustment} / ${m.match_type}`}>{pct(m.score)}</td>
            <td>
              {m.list_source}
              <div className="muted small">{m.source_entry_id}</div>
            </td>
            <td>
              {m.primary_name}
              {m.aliases.length > 0 && <div className="muted small">{m.aliases.join(" / ")}</div>}
            </td>
            <td>
              {m.matched_name}
              <div className="muted small">← {m.query_name}</div>
            </td>
            <td>{m.country || "-"}</td>
            <td className="small">{m.address || "-"}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
