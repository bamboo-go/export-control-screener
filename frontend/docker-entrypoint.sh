#!/bin/sh
# 実行時設定の生成（ビルド成果物に環境依存値を焼き込まない）
set -eu
: "${AUTH_MODE:=oidc}"
: "${OIDC_AUTHORITY:=http://localhost:8080/realms/screener}"
: "${OIDC_CLIENT_ID:=screener-web}"
OIDC_ORIGIN=$(echo "$OIDC_AUTHORITY" | sed -E 's#^(https?://[^/]+).*#\1#')
export OIDC_ORIGIN
cat > /usr/share/nginx/html/config.js <<JS
window.__APP_CONFIG__ = {
  authMode: "${AUTH_MODE}",
  oidcAuthority: "${OIDC_AUTHORITY}",
  oidcClientId: "${OIDC_CLIENT_ID}"
};
JS
envsubst '$OIDC_ORIGIN' < /etc/nginx/templates/default.conf.tpl > /etc/nginx/conf.d/default.conf
exec nginx -g 'daemon off;'
