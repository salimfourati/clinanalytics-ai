import type { ChatResponse, Session } from './types';

export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
  }
}

async function request<T>(path: string, method = 'GET', body?: object): Promise<T> {
  let response: Response;
  try {
    response = await fetch('/api/v1' + path, {
      method,
      headers: body ? { 'Content-Type': 'application/json', Accept: 'application/json' } : { Accept: 'application/json' },
      body: body ? JSON.stringify(body) : undefined,
      cache: 'no-store',
    });
  } catch {
    throw new ApiError('Connexion au service impossible. Réessayez.', 0);
  }
  if (response.status === 204) return undefined as T;
  if (!response.ok) {
    let detail = '';
    try {
      const json = await response.json();
      if (typeof json.detail === 'string') detail = json.detail;
    } catch { /* do not expose HTML error pages or traces */ }
    throw new ApiError(detail || (response.status === 503
      ? 'Service temporairement indisponible.'
      : 'Une erreur est survenue. Réessayez.'), response.status);
  }
  try { return await response.json() as T; }
  catch { throw new ApiError('Réponse indisponible. Réessayez.', response.status); }
}

export const api = {
  health: () => request<{ status: 'ready'; data_scope: 'synthetic' }>('/health'),
  createSession: () => request<Session>('/sessions', 'POST'),
  closeSession: (session_id: string) => request<void>('/sessions/close', 'POST', { session_id }),
  chat: (session_id: string, question: string) =>
    request<ChatResponse>('/chat', 'POST', { session_id, question }),
};
