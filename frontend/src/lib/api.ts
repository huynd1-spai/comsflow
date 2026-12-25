const TOKEN_KEY = 'comsflow.token'
const WS_KEY = 'comsflow.workspace'

export const session = {
  get token() { try { return localStorage.getItem(TOKEN_KEY) } catch { return null } },
  set token(v: string | null) { try { v ? localStorage.setItem(TOKEN_KEY, v) : localStorage.removeItem(TOKEN_KEY) } catch { /* private mode */ } },
  /** Per tab (sessionStorage) so switching workspace in one tab never redirects another tab's requests; localStorage only seeds new tabs. */
  get workspace() { try { return sessionStorage.getItem(WS_KEY) ?? localStorage.getItem(WS_KEY) } catch { return null } },
  set workspace(v: string | null) {
    try {
      if (v) { sessionStorage.setItem(WS_KEY, v); localStorage.setItem(WS_KEY, v) } else { sessionStorage.removeItem(WS_KEY); localStorage.removeItem(WS_KEY) }
    } catch { /* private mode */ }
  },
}
export const TOKEN_STORAGE_KEY = TOKEN_KEY

export class ApiError extends Error {
  status: number
  detail: unknown
  constructor(status: number, message: string, detail: unknown) {
    super(message)
    this.status = status
    this.detail = detail
  }
  /** Validation errors list from the backend ({message, errors: []}) if present. */
  get errors(): string[] {
    const d = this.detail as { errors?: string[] } | null
    return d && Array.isArray(d.errors) ? d.errors : []
  }
}

function messageOf(detail: unknown, status: number): string {
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail)) return detail.map((e) => (e as { msg?: string }).msg ?? JSON.stringify(e)).join('; ')
  if (detail && typeof detail === 'object' && 'message' in detail) return String((detail as { message: unknown }).message)
  return `Lỗi ${status}`
}

type Query = Record<string, string | number | boolean | null | undefined>

export async function api<T = unknown>(
  method: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE',
  path: string,
  opts: { body?: unknown; query?: Query; form?: FormData } = {},
): Promise<T> {
  const url = new URL(`/api${path}`, window.location.origin)
  for (const [k, v] of Object.entries(opts.query ?? {})) if (v !== undefined && v !== null && v !== '') url.searchParams.set(k, String(v))
  const headers: Record<string, string> = {}
  if (session.token) headers.Authorization = `Bearer ${session.token}`
  if (session.workspace) headers['X-Workspace-Id'] = session.workspace
  let body: BodyInit | undefined
  if (opts.form) body = opts.form
  else if (opts.body !== undefined) {
    headers['Content-Type'] = 'application/json'
    body = JSON.stringify(opts.body)
  }
  let res: Response
  try { res = await fetch(url, { method, headers, body }) }
  catch { throw new ApiError(0, 'Không kết nối được máy chủ. Kiểm tra mạng rồi thử lại; nội dung đang nhập vẫn được giữ.', null) }
  if (res.status === 204) return undefined as T
  const text = await res.text()
  let data: unknown = null
  try { data = text ? JSON.parse(text) : null } catch { data = text }
  if (!res.ok) {
    const detail = data && typeof data === 'object' && 'detail' in data ? (data as { detail: unknown }).detail : data
    if (res.status === 401) { session.token = null; window.dispatchEvent(new Event('comsflow:unauthorized')) }
    // A gateway or crash page is not a message for people.
    const temporary = res.status >= 500 && (typeof detail !== 'object' || detail === null)
    throw new ApiError(res.status, temporary ? `Máy chủ đang gặp lỗi tạm thời (mã ${res.status}). Vui lòng thử lại sau ít phút.` : messageOf(detail, res.status), detail)
  }
  return data as T
}

export const get = <T,>(path: string, query?: Query) => api<T>('GET', path, { query })
export const post = <T,>(path: string, body?: unknown, query?: Query) => api<T>('POST', path, { body, query })
export const put = <T,>(path: string, body?: unknown) => api<T>('PUT', path, { body })
export const patch = <T,>(path: string, body?: unknown) => api<T>('PATCH', path, { body })
export const del = <T,>(path: string, query?: Query) => api<T>('DELETE', path, { query })
export const upload = <T,>(path: string, form: FormData) => api<T>('POST', path, { form })
