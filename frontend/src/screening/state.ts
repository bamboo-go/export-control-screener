// 即時スクリーニング（STEP 1〜3）の作業状態。タブを切り替えても消えないよう sessionStorage に保存する。
import { useEffect, useState } from "react";
import type { AdhocResponse } from "../types";

export interface Received {
  name: string;
  country: string;
  address: string;
}

export interface Company {
  officialName: string;
  englishName: string;
  aliases: string; // ; 区切り
  country: string;
  address: string;
  sourceUrl: string;
}

export interface Owner {
  id: string;
  name: string;
  country: string;
  share: string;
  relation: string;
}

export interface TargetResult {
  queryKey: string; // 照合時の入力。現在の入力と違えば「再照合が必要」
  response: AdhocResponse;
}

export interface WorkState {
  received: Received;
  company: Company;
  owners: Owner[];
  noOwners: boolean; // 確認した結果、該当する親会社・主要株主がいない
  results: Record<string, TargetResult>;
}

export const emptyState = (): WorkState => ({
  received: { name: "", country: "", address: "" },
  company: { officialName: "", englishName: "", aliases: "", country: "", address: "", sourceUrl: "" },
  owners: [],
  noOwners: false,
  results: {},
});

const KEY = "screeningWork.v1";

export function useWorkState(): [WorkState, (f: (s: WorkState) => WorkState) => void, () => void] {
  const [state, setState] = useState<WorkState>(() => {
    try {
      const raw = sessionStorage.getItem(KEY);
      return raw ? { ...emptyState(), ...JSON.parse(raw) } : emptyState();
    } catch {
      return emptyState();
    }
  });
  useEffect(() => {
    sessionStorage.setItem(KEY, JSON.stringify(state));
  }, [state]);
  return [state, (f) => setState((s) => f(s)), () => setState(emptyState())];
}

export const newOwner = (p: Partial<Owner> = {}): Owner => ({
  id: Math.random().toString(36).slice(2, 10),
  name: "",
  country: "",
  share: "",
  relation: "",
  ...p,
});

export const splitAliases = (s: string) =>
  s
    .split(/[;；、\n]/)
    .map((x) => x.trim())
    .filter(Boolean);

/** STEP 3 の照合対象（取引先本体 + 親会社・株主） */
export interface Target {
  id: string;
  kind: string;
  name: string;
  aliases: string[];
  country: string;
  address: string;
}

export function buildTargets(s: WorkState): Target[] {
  const c = s.company;
  const main = c.officialName.trim() || c.englishName.trim() || s.received.name.trim();
  const out: Target[] = [];
  if (main) {
    // 正式名称以外（英語表記・別名・受け取った社名）は別名として照合する
    const aliases = [c.officialName, c.englishName, ...splitAliases(c.aliases), s.received.name]
      .map((x) => x.trim())
      .filter((x, i, a) => x && x !== main && a.indexOf(x) === i);
    out.push({
      id: "company",
      kind: "取引先",
      name: main,
      aliases,
      country: c.country.trim() || s.received.country.trim(),
      address: c.address.trim() || s.received.address.trim(),
    });
  }
  for (const o of s.owners) {
    if (o.name.trim()) {
      out.push({ id: o.id, kind: o.relation.trim() || "株主", name: o.name.trim(), aliases: [], country: o.country.trim(), address: "" });
    }
  }
  return out;
}

export const targetKey = (t: Target) => JSON.stringify([t.name, t.aliases, t.country, t.address]);
