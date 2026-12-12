import { API, errorMessage } from "@/lib/api";
export async function adminRequest<T>(path: string, options: RequestInit = {}): Promise<T> {
  const headers = new Headers(options.headers);
  if (options.body !== undefined) headers.set('Content-Type', 'application/json');

  const response = await fetch(`${API}/admin${path}`, {
    ...options,
    headers,
    credentials: 'same-origin',
    cache: 'no-store',
  });
  if (!response.ok) {
    const data: unknown = await response.json().catch(() => null);
    const message = response.status === 401 ? 'Необходим вход в систему.'
      : response.status === 403 ? 'Нет доступа к панели администратора.'
      : errorMessage(data, 'Не удалось выполнить запрос к API администратора.');
    throw new Error(`${message} (HTTP ${response.status})`);
  }
  if (response.status === 204) return undefined as T;
  return response.json() as Promise<T>;
}
