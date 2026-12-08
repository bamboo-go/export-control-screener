import { useEffect, useRef, useState } from "react";
import { api } from "./api";
import { initAuth, isMock, mockIdentity, setMockIdentity, userManager } from "./auth";
import Counterparties from "./pages/Counterparties";
import Dossier from "./pages/Dossier";
import History from "./pages/History";
import Lists from "./pages/Lists";
import ListScreening from "./pages/ListScreening";
import PeriodicScreening from "./pages/PeriodicScreening";
import type { Me } from "./types";

const TABS = [
  ["dossier", "取引先調査"],
  ["screening", "リスト照合"],
  ["periodic", "定期スクリーニング"],
  ["counterparties", "取引先"],
  ["lists", "リスト取込"],
  ["history", "照合履歴"],
] as const;
type Tab = (typeof TABS)[number][0];

export default function App() {
  const [me, setMe] = useState<Me | null>(null);
  const [state, setState] = useState<"loading" | "login" | "ready" | "error">("loading");
  const [error, setError] = useState("");
  const [tab, setTab] = useState<Tab>("dossier");
  const started = useRef(false);

  useEffect(() => {
    if (started.current) return; // StrictMode の二重実行で認可コードを 2 回使わない
    started.current = true;
    (async () => {
      try {
        const user = await initAuth();
        if (!isMock && !user) return setState("login");
        setMe(await api<Me>("/me"));
        setState("ready");
      } catch (e) {
        setError((e as Error).message);
        setState("error");
      }
    })();
  }, []);

  if (state === "loading") return <div className="center">読み込み中...</div>;
  if (state === "login")
    return (
      <div className="center login">
        <h1>懸念事業者スクリーニング (PoC)</h1>
        <p className="muted">組織の IdP（OIDC）でサインインしてください。</p>
        <button onClick={() => userManager?.signinRedirect()}>サインイン</button>
      </div>
    );
  if (state === "error" || !me)
    return (
      <div className="center">
        <div className="error">初期化に失敗しました: {error}</div>
        <button onClick={() => userManager?.removeUser().then(() => location.reload())}>再試行</button>
      </div>
    );

  const roles = new Set(me.effective_roles);
  const go = (t: Tab) => {
    setTab(t);
    window.scrollTo({ top: 0 });
  };
  const isOperator = roles.has("screener_operator");
  const isAdmin = roles.has("screener_admin");

  return (
    <div className="layout">
      <header className="topbar">
        <h1>懸念事業者スクリーニング</h1>
        <nav>
          {TABS.map(([key, label]) => (
            <button key={key} className={tab === key ? "tab active" : "tab"} onClick={() => setTab(key)}>
              {label}
            </button>
          ))}
        </nav>
        <div className="user">
          {isMock ? (
            <select
              title="開発用: ロール切替（AUTH_MODE=mock）"
              value={mockIdentity.roles}
              onChange={(e) => setMockIdentity(e.target.value.replace("screener_", "dev-"), e.target.value)}
            >
              <option value="screener_operator">mock: operator</option>
              <option value="screener_admin">mock: admin</option>
            </select>
          ) : (
            <>
              <span>
                {me.username} <span className="muted small">({me.roles.join(", ") || "ロールなし"})</span>
              </span>
              <button className="secondary" onClick={() => userManager?.signoutRedirect()}>
                ログアウト
              </button>
            </>
          )}
        </div>
      </header>
      {isMock && <div className="warn-banner">AUTH_MODE=mock: 認証バイパス中（開発専用）</div>}
      {roles.size === 0 && <div className="error">このユーザーには screener_* ロールが割り当てられていません。</div>}
      <main>
        {roles.size > 0 && tab === "dossier" && <Dossier username={me.username} onGoScreening={() => go("screening")} />}
        {roles.size > 0 && tab === "screening" && (
          <ListScreening username={me.username} canRun={isOperator} onGoDossier={() => go("dossier")} />
        )}
        {roles.size > 0 && tab === "periodic" && <PeriodicScreening canRun={isOperator} />}
        {roles.size > 0 && tab === "counterparties" && <Counterparties canEdit={isOperator} canDelete={isAdmin} />}
        {roles.size > 0 && tab === "lists" && <Lists canIngest={isAdmin} />}
        {roles.size > 0 && tab === "history" && <History isAdmin={isAdmin} />}
      </main>
    </div>
  );
}
