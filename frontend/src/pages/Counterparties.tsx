import { FormEvent, useEffect, useState } from "react";
import { api, post, put } from "../api";
import type { Counterparty } from "../types";
import { Card, ErrorBox, fmt, LevelBadge, pct, splitList } from "../ui";

const empty = { name: "", aliases: "", country: "", address: "", notify_target: "", internal_note: "" };

export default function Counterparties({ canEdit, canDelete }: { canEdit: boolean; canDelete: boolean }) {
  const [rows, setRows] = useState<Counterparty[]>([]);
  const [filter, setFilter] = useState("");
  const [form, setForm] = useState(empty);
  const [editId, setEditId] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = () =>
    api<Counterparty[]>(`/counterparties${filter ? `?status=${filter}` : ""}`)
      .then(setRows)
      .catch((e) => setError(e.message));
  useEffect(() => {
    load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [filter]);

  const set = (k: keyof typeof form) => (e: { target: { value: string } }) => setForm({ ...form, [k]: e.target.value });

  function edit(c: Counterparty) {
    setEditId(c.id);
    setForm({
      name: c.name,
      aliases: c.aliases.join(", "),
      country: c.country || "",
      address: c.address || "",
      notify_target: c.notify_target || "",
      internal_note: c.internal_note || "",
    });
  }

  async function save(e: FormEvent) {
    e.preventDefault();
    setError(null);
    const body = {
      name: form.name,
      aliases: splitList(form.aliases),
      country: form.country || null,
      address: form.address || null,
      identifiers: {},
      notify_target: form.notify_target || null,
      internal_note: form.internal_note || null,
    };
    try {
      if (editId) await put(`/counterparties/${editId}`, body);
      else await post("/counterparties", body);
      setForm(empty);
      setEditId(null);
      load();
    } catch (err) {
      setError((err as Error).message);
    }
  }

  async function deactivate(id: number) {
    if (!window.confirm("この取引先を無効化しますか？（履歴は保持されます）")) return;
    await api(`/counterparties/${id}`, { method: "DELETE" }).catch((e) => setError(e.message));
    load();
  }

  return (
    <>
      {canEdit && (
        <Card title={editId ? `取引先の編集 #${editId}` : "取引先の登録"}>
          <form className="grid-form" onSubmit={save}>
            <label>
              社名 *<input required value={form.name} onChange={set("name")} />
            </label>
            <label>
              別名（カンマ区切り）
              <input value={form.aliases} onChange={set("aliases")} />
            </label>
            <label>
              国<input value={form.country} onChange={set("country")} />
            </label>
            <label>
              住所<input value={form.address} onChange={set("address")} />
            </label>
            <label>
              通知先
              <input value={form.notify_target} onChange={set("notify_target")} placeholder="担当部署のメール等" />
            </label>
            <label>
              社内メモ（AI・通知には送信されません）
              <input value={form.internal_note} onChange={set("internal_note")} />
            </label>
            <div className="form-actions">
              <button type="submit">{editId ? "更新" : "登録"}</button>
              {editId && (
                <button type="button" className="secondary" onClick={() => (setEditId(null), setForm(empty))}>
                  キャンセル
                </button>
              )}
            </div>
          </form>
        </Card>
      )}
      <Card
        title={`取引先マスタ（${rows.length} 件）`}
        actions={
          <select value={filter} onChange={(e) => setFilter(e.target.value)}>
            <option value="">すべての判定</option>
            <option value="HIGH">HIGH</option>
            <option value="MEDIUM">MEDIUM</option>
            <option value="NONE">NONE</option>
          </select>
        }
      >
        <ErrorBox error={error} />
        <table>
          <thead>
            <tr>
              <th>ID</th>
              <th>社名 / 別名</th>
              <th>国</th>
              <th>前回判定</th>
              <th>スコア</th>
              <th>最終スキャン</th>
              <th>通知先</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            {rows.map((c) => (
              <tr key={c.id}>
                <td>{c.id}</td>
                <td>
                  {c.name}
                  {c.aliases.length > 0 && <div className="muted small">{c.aliases.join(" / ")}</div>}
                </td>
                <td>{c.country || "-"}</td>
                <td>
                  <LevelBadge level={c.last_status} />
                </td>
                <td>{pct(c.last_score)}</td>
                <td className="small">{fmt(c.last_screened_at)}</td>
                <td className="small">{c.notify_target || "-"}</td>
                <td className="nowrap">
                  {canEdit && (
                    <button className="link" onClick={() => edit(c)}>
                      編集
                    </button>
                  )}
                  {canDelete && (
                    <button className="link danger" onClick={() => deactivate(c.id)}>
                      無効化
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
    </>
  );
}
