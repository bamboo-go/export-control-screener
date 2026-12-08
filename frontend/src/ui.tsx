import type { ReactNode } from "react";
import type { Level } from "./types";

export const fmt = (s: string | null | undefined) => (s ? new Date(s).toLocaleString("ja-JP") : "-");
export const pct = (n: number | null | undefined) => (n == null ? "-" : n.toFixed(3));

export function LevelBadge({ level }: { level: Level | string | null }) {
  const l = level || "-";
  return <span className={`badge badge-${l}`}>{l}</span>;
}

export function StatusBadge({ status }: { status: string }) {
  return <span className={`badge status-${status}`}>{status}</span>;
}

export function ErrorBox({ error }: { error: string | null }) {
  return error ? <div className="error">{error}</div> : null;
}

export function Card({ title, actions, children }: { title: string; actions?: ReactNode; children: ReactNode }) {
  return (
    <section className="card">
      <header>
        <h2>{title}</h2>
        <div>{actions}</div>
      </header>
      {children}
    </section>
  );
}

export const splitList = (s: string) =>
  s
    .split(/[\n,|]/)
    .map((x) => x.trim())
    .filter(Boolean);

