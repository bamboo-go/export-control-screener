// 認証レイヤー（フロント）: OIDC Authorization Code + PKCE。
// IdP 固有の値は /config.js（authority / client_id）だけなので Okta 等へは設定変更で切替可能。
import { User, UserManager, WebStorageStateStore } from "oidc-client-ts";

type AppConfig = { authMode: "oidc" | "mock"; oidcAuthority: string; oidcClientId: string };
export const config: AppConfig = (window as unknown as { __APP_CONFIG__: AppConfig }).__APP_CONFIG__;

export const isMock = config.authMode === "mock";

const origin = window.location.origin;
export const userManager = isMock
  ? null
  : new UserManager({
      authority: config.oidcAuthority,
      client_id: config.oidcClientId,
      redirect_uri: `${origin}/`,
      post_logout_redirect_uri: `${origin}/`,
      response_type: "code",
      scope: "openid profile email",
      automaticSilentRenew: true,
      // トークンはタブを閉じれば消える sessionStorage に保持（localStorage は使わない）
      userStore: new WebStorageStateStore({ store: window.sessionStorage }),
    });

// mock モード時のロール切替（開発専用）
export const mockIdentity = {
  user: sessionStorage.getItem("mockUser") || "dev-admin",
  roles: sessionStorage.getItem("mockRoles") || "screener_admin",
};
export function setMockIdentity(user: string, roles: string) {
  sessionStorage.setItem("mockUser", user);
  sessionStorage.setItem("mockRoles", roles);
  window.location.reload();
}

export async function initAuth(): Promise<User | null> {
  if (!userManager) return null;
  const params = new URLSearchParams(window.location.search);
  if (params.has("code") && params.has("state")) {
    const user = await userManager.signinRedirectCallback();
    window.history.replaceState({}, document.title, window.location.pathname);
    return user;
  }
  const user = await userManager.getUser();
  return user && !user.expired ? user : null;
}

export async function accessToken(): Promise<string | null> {
  if (!userManager) return null;
  const user = await userManager.getUser();
  return user && !user.expired ? user.access_token : null;
}
