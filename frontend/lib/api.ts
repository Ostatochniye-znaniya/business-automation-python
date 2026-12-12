export const API = "/py/api";

export class ApiError extends Error {
  constructor(message: string, public readonly detail: unknown, public readonly status: number) {
    super(message);
  }
}

export function errorMessage(body: unknown, fallback: string): string {
  if (!body || typeof body !== "object") return fallback;
  const data = body as Record<string, unknown>;
  if (Array.isArray(data.detail)) {
    return data.detail.map(item => item?.message ?? item?.msg).filter(Boolean).join("; ") || fallback;
  }
  for (const value of [data.detail, data.message, data.error, data.title]) {
    if (typeof value === "string" && value) return value;
  }
  return fallback;
}

export async function responseError(response: Response, fallback: string) {
  const data = await response.json().catch(() => null);
  return errorMessage(data, `${fallback} (HTTP ${response.status})`);
}

export async function request<T = unknown>(
  path: string,
  method = "GET",
  body?: unknown,
  signal?: AbortSignal,
): Promise<T> {
  const form = body instanceof FormData;
  const response = await fetch(API + path, {
    method,
    signal,
    credentials: "same-origin",
    cache: "no-store",
    headers:
      body !== undefined && !form
        ? { "Content-Type": "application/json" }
        : undefined,
    body: body === undefined ? undefined : form ? body : JSON.stringify(body),
  });
  if (!response.ok) {
    const error = await response.json().catch(() => ({}));
    const detail = error.detail;
    throw new ApiError(errorMessage(error, `Ошибка HTTP ${response.status}`), detail, response.status);
  }
  return response.status === 204 ? (undefined as T) : response.json();
}

export async function download(path: string, fallback: string): Promise<void> {
  const response = await fetch(API + path, { credentials: "same-origin" });
  if (!response.ok) {
    throw new Error(await responseError(response, "Не удалось скачать файл"));
  }
  const header = response.headers.get("Content-Disposition") || "";
  const encoded = header.match(/filename\*=UTF-8''([^;]+)/i)?.[1];
  const plain = header.match(/filename="?([^";]+)/i)?.[1];
  const url = URL.createObjectURL(await response.blob());
  const link = document.createElement("a");
  link.href = url;
  link.download = encoded ? decodeURIComponent(encoded) : plain || fallback;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export const api = {
  get: <T>(path: string, options?: { signal?: AbortSignal }) => request<T>(path, "GET", undefined, options?.signal),
  post: <T>(path: string, body: unknown) => request<T>(path, "POST", body),
  put: <T>(path: string, body: unknown) => request<T>(path, "PUT", body),
  delete: (path: string) => request<void>(path, "DELETE"),
};
