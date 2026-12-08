// 開発用の既定値。コンテナでは docker-entrypoint で上書き生成される。
window.__APP_CONFIG__ = {
  authMode: "oidc",
  oidcAuthority: "http://localhost:8080/realms/screener",
  oidcClientId: "screener-web",
};
