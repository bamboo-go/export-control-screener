// 項目定義（サーバーの app/dossier/definition.py）を取得するフック。
import { useEffect, useState } from "react";
import { api } from "../api";
import type { Definition } from "./types";

let definitionCache: Promise<Definition> | null = null;
export function useDefinition(): Definition | null {
  const [def, setDef] = useState<Definition | null>(null);
  useEffect(() => {
    definitionCache ??= api<Definition>("/dossiers/definition");
    definitionCache.then(setDef).catch(() => (definitionCache = null));
  }, []);
  return def;
}

