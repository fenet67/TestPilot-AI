/**
 * Typed client for the TestPilot AI API.
 *
 * The types below mirror `backend/app/schemas/*.py`. They are written by hand
 * because there is no generated OpenAPI client yet; when one is introduced this
 * file is the only place that changes.
 */

export const API_BASE_URL: string = import.meta.env.VITE_API_BASE_URL ?? 'http://127.0.0.1:8000'

const API_PREFIX = '/api/v1'

export type SessionStatus =
  | 'created'
  | 'queued'
  | 'running'
  | 'completed'
  | 'failed'
  | 'cancelled'

export type SessionLimits = {
  max_steps: number
  max_duration_seconds: number
}

export type Session = {
  id: string
  url: string
  objective: string
  status: SessionStatus
  limits: SessionLimits
  created_at: string
  updated_at: string
}

export type SessionCreatePayload = {
  url: string
  objective: string
  limits: SessionLimits
}

export type HealthResponse = {
  status: 'ok' | 'degraded'
  service: string
  version: string
  environment: string
}

/** An HTTP or transport failure, with the server's `detail` already flattened. */
export class ApiError extends Error {
  readonly status: number | null
  readonly detail: string

  constructor(message: string, status: number | null = null, detail = message) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.detail = detail
  }
}

/** FastAPI returns `{detail: string}` for refusals and `{detail: [...items]}` for 422s. */
function readDetail(body: unknown): string | null {
  if (!body || typeof body !== 'object' || !('detail' in body)) return null

  const detail = (body as { detail: unknown }).detail
  if (typeof detail === 'string') return detail

  if (Array.isArray(detail)) {
    const messages = detail
      .map((item) => {
        if (!item || typeof item !== 'object') return null
        const entry = item as { loc?: unknown; msg?: unknown }
        const field = Array.isArray(entry.loc) ? entry.loc.filter((p) => p !== 'body').join('.') : ''
        const text = typeof entry.msg === 'string' ? entry.msg : 'Invalid value'
        return field ? `${field}: ${text}` : text
      })
      .filter((message): message is string => message !== null)

    if (messages.length > 0) return messages.join('; ')
  }

  return null
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response

  try {
    response = await fetch(`${API_BASE_URL}${API_PREFIX}${path}`, {
      ...init,
      headers: {
        Accept: 'application/json',
        ...(init?.body ? { 'Content-Type': 'application/json' } : {}),
        ...init?.headers,
      },
    })
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') throw error
    throw new ApiError(
      `Cannot reach the API at ${API_BASE_URL}. Is the backend running?`,
      null,
      'network_error',
    )
  }

  if (!response.ok) {
    let detail: string | null = null
    try {
      detail = readDetail(await response.json())
    } catch {
      detail = null
    }
    throw new ApiError(
      detail ?? `The API answered with HTTP ${response.status}.`,
      response.status,
      detail ?? 'http_error',
    )
  }

  return (await response.json()) as T
}

export function fetchHealth(signal?: AbortSignal): Promise<HealthResponse> {
  return request<HealthResponse>('/health', { signal })
}

export function fetchSessions(signal?: AbortSignal): Promise<Session[]> {
  return request<Session[]>('/sessions', { signal })
}

export function createSession(payload: SessionCreatePayload): Promise<Session> {
  return request<Session>('/sessions', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}
