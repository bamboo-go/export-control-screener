import { accessToken, isMock, mockIdentity, userManager } from "./auth";

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

async function authHeaders(): Promise<Record<string, string>> {
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (isMock) {
    headers["X-Mock-User"] = mockIdentity.user;
    headers["X-Mock-Roles"] = mockIdentity.roles;
  } else {
    const token = await accessToken();
    if (token) headers["Authorization"] = `Bearer ${token}`;
  }
  return headers;
}

/** POST してファイル（PDF 等）を受け取る */
export async function downloadPost(path: string, body: unknown): Promise<{ blob: Blob; sha256: string | null }> {
  const res = await fetch(`/api${path}`, { method: "POST", headers: await authHeaders(), body: JSON.stringify(body) });
  if (res.status === 401 && userManager) {
    await userManager.removeUser();
    window.location.reload();
  }
  if (!res.ok) {
    let msg = `${res.status}`;
    try {
      const b = await res.json();
      msg = typeof b.detail === "string" ? b.detail : JSON.stringify(b.detail);
    } catch {
      /* ignore */
    }
    throw new ApiError(res.status, msg);
  }
  return { blob: await res.blob(), sha256: res.headers.get("X-Content-SHA256") };
}

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = await authHeaders();
  const res = await fetch(`/api${path}`, { ...init, headers: { ...headers, ...(init.headers || {}) } });
  if (res.status === 401 && userManager) {
    await userManager.removeUser();
    window.location.reload();
  }
  if (!res.ok) {
    let msg = `${res.status}`;
    try {
      const body = await res.json();
      msg = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
    } catch {
      /* ignore */
    }
    throw new ApiError(res.status, msg);
  }
  return res.status === 204 ? (undefined as T) : res.json();
}

export const post = <T,>(path: string, body: unknown) => api<T>(path, { method: "POST", body: JSON.stringify(body) });
export const put = <T,>(path: string, body: unknown) => api<T>(path, { method: "PUT", body: JSON.stringify(body) });
