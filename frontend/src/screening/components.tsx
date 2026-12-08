import { ReactNode, useState } from "react";
import type { Match } from "../types";
import { LevelBadge, pct } from "../ui";
import type { GuideLink } from "./guide";

export function StepShell({
  no,
  title,
  lead,
  details,
  links,
  done,
  system,
  children,
}: {
  no: number;
  title: string;
  lead: string;
  details?: string[];
  links?: GuideLink[];
  done: boolean;
  system?: boolean;
  children: ReactNode;
}) {
  return (
    <section id={`step-${no}`} className={`card step ${system ? "step-system" : "step-manual"}`}>
      <header className="step-header">
        <span className={`step-no ${done ? "done" : ""}`}>{done ? "✓" : no}</span>
        <h2>
          STEP {no}　{title}
        </h2>
        <span className={`step-kind ${system ? "step-kind-system" : "step-kind-manual"}`}>
          {system ? "このシステムで照合" : "各自で調べて入力"}
        </span>
      </header>
      <p className="step-lead">
        {lead}
        {details && (
          <details className="inline-details">
            <summary>詳しい手順</summary>
            <ul>
              {details.map((d) => (
                <li key={d}>{d}</li>
              ))}
            </ul>
          </details>
        )}
      </p>
      {links && (
        <div className="link-chips">
          <span className="muted small">公的サイトで確認:</span>
          {links.map((l) => (
            <a key={l.url} href={l.url} target="_blank" rel="noopener noreferrer" title={l.note}>
              {l.label} ↗
            </a>
          ))}
        </div>
      )}
      {children}
    </section>
  );
}

export function CopyPrompt({ prompt, ready, hint }: { prompt: string; ready: boolean; hint: string }) {
  const [copied, setCopied] = useState(false);
  async function copy() {
    try {
      await navigator.clipboard.writeText(prompt);
    } catch {
      // クリップボード API が使えない環境向けのフォールバック
      const ta = document.createElement("textarea");
      ta.value = prompt;
      document.body.appendChild(ta);
      ta.select();
      document.execCommand("copy");
      ta.remove();
    }
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  }
  return (
    <div className="ai-box">
      <div className="ai-box-head">
        <strong>生成AIで調べる</strong>
        <button type="button" onClick={copy} disabled={!ready}>
          {copied ? "コピーしました ✓" : "プロンプトをコピー"}
        </button>
      </div>
      {!ready && <div className="muted small">{hint}</div>}
      <details>
        <summary className="small">プロンプトの内容を見る</summary>
        <pre className="prompt">{prompt}</pre>
      </details>
    </div>
  );
}

export function PasteAnswer({ onApply, label }: { onApply: (text: string) => string; label: string }) {
  const [open, setOpen] = useState(false);
  const [text, setText] = useState("");
  const [msg, setMsg] = useState("");
  if (!open)
    return (
      <button type="button" className="link" onClick={() => setOpen(true)}>
        AIの回答を貼り付けて自動入力
      </button>
    );
  return (
    <div className="paste-box">
      <textarea rows={5} placeholder={label} value={text} onChange={(e) => setText(e.target.value)} />
      <div className="row-actions">
        <button type="button" disabled={!text.trim()} onClick={() => setMsg(onApply(text))}>
          入力欄に反映
        </button>
        <button type="button" className="secondary" onClick={() => (setOpen(false), setText(""), setMsg(""))}>
          閉じる
        </button>
        {msg && <span className="small muted">{msg}</span>}
      </div>
    </div>
  );
}

export function Field({
  label,
  value,
  onChange,
  placeholder,
  required,
  wide,
}: {
  label: string;
  value: string;
  onChange: (v: string) => void;
  placeholder?: string;
  required?: boolean;
  wide?: boolean;
}) {
  return (
    <label className={wide ? "field wide" : "field"}>
      <span>
        {label}
        {required && <em> *</em>}
      </span>
      <input value={value} onChange={(e) => onChange(e.target.value)} placeholder={placeholder} maxLength={300} />
    </label>
  );
}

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
              {m.ai_summary && <div className="ai small">AI: {m.ai_summary}</div>}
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
