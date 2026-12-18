export interface ApiResult<T> {
  ok: boolean;
  status: number;
  data: T;
  error?: string;
}

const TOKEN_STORAGE_KEY = "skillabl8_operator_token";

export function getStoredToken(): string {
  try {
    return sessionStorage.getItem(TOKEN_STORAGE_KEY) || "";
  } catch {
    return "";
  }
}

export function setStoredToken(token: string): void {
  try {
    if (token) sessionStorage.setItem(TOKEN_STORAGE_KEY, token);
    else sessionStorage.removeItem(TOKEN_STORAGE_KEY);
  } catch {
    // Ignore storage restrictions in sandboxed iframes/file:// views.
  }
}

export async function apiFetch<T>(
  url: string,
  options: { method?: "GET" | "POST" | "PUT"; body?: unknown; token?: string } = {},
): Promise<ApiResult<T>> {
  const headers: Record<string, string> = {};
  const tok = options.token ?? getStoredToken();
  if (tok) headers["Authorization"] = `Bearer ${tok}`;
  let payload: string | undefined;
  if (options.body !== undefined) {
    headers["Content-Type"] = "application/json";
    payload = JSON.stringify(options.body);
  }
  try {
    const resp = await fetch(url, {
      method: options.method ?? (payload !== undefined ? "POST" : "GET"),
      headers,
      body: payload,
    });
    const parsed = (await resp.json().catch(() => ({}))) as T & { error?: string };
    return {
      ok: resp.ok,
      status: resp.status,
      data: parsed,
      error: !resp.ok ? parsed.error || `HTTP ${resp.status}` : undefined,
    };
  } catch {
    return {
      ok: false,
      status: 0,
      data: {} as T,
      error: "Unable to reach the local SkillAbl8 workbench server.",
    };
  }
}
