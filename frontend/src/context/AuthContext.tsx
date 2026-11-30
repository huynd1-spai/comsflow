import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react'
import { TOKEN_STORAGE_KEY, get, post, session } from '../lib/api'
import type { Me, Workspace } from '../lib/types'
import { forgetScreenState } from '../lib/kept'

interface AuthState {
  me: Me | null
  loading: boolean
  workspace: Workspace | null
  login: (email: string, password: string) => Promise<void>
  register: (email: string, password: string, fullName: string, workspaceName: string) => Promise<void>
  logout: () => void
  selectWorkspace: (id: string) => void
}

const Ctx = createContext<AuthState | null>(null)

function pickWorkspace(me: Me): Workspace | null {
  const saved = session.workspace
  return me.workspaces.find((w) => w.id === saved) ?? me.workspaces.find((w) => w.finance_access) ?? me.workspaces[0] ?? null
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [me, setMe] = useState<Me | null>(null)
  const [loading, setLoading] = useState(!!session.token)
  const [wsId, setWsId] = useState<string | null>(session.workspace)

  const apply = useCallback((m: Me) => {
    setMe(m)
    const w = pickWorkspace(m)
    session.workspace = w?.id ?? null
    setWsId(w?.id ?? null)
  }, [])

  useEffect(() => {
    // The server re-validates the session on every load; a cached role is never trusted (FR-AUTH-01).
    if (!session.token) return
    get<Me>('/auth/me').then(apply).catch(() => { session.token = null }).finally(() => setLoading(false))
  }, [apply])

  useEffect(() => {
    const h = () => { setMe(null) }
    window.addEventListener('comsflow:unauthorized', h)
    return () => window.removeEventListener('comsflow:unauthorized', h)
  }, [])

  useEffect(() => {
    // Sign-in is shared by all tabs. When another tab logs out or signs in as someone else, reload so no stale user data stays on screen.
    const h = (e: StorageEvent) => { if (e.key === TOKEN_STORAGE_KEY || e.key === null) window.location.reload() }
    window.addEventListener('storage', h)
    return () => window.removeEventListener('storage', h)
  }, [])

  const value = useMemo<AuthState>(() => ({
    me,
    loading,
    workspace: me?.workspaces.find((w) => w.id === wsId) ?? null,
    async login(email, password) {
      const r = await post<{ token: string; me: Me }>('/auth/login', { email, password })
      session.token = r.token
      apply(r.me)
    },
    async register(email, password, fullName, workspaceName) {
      const r = await post<{ token: string; me: Me }>('/auth/register', { email, password, full_name: fullName, workspace_name: workspaceName })
      session.token = r.token
      apply(r.me)
    },
    logout() { forgetScreenState(); session.token = null; session.workspace = null; setMe(null); setWsId(null) },
    selectWorkspace(id) { session.workspace = id; setWsId(id) },
  }), [me, loading, wsId, apply])

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>
}

export function useAuth(): AuthState {
  const v = useContext(Ctx)
  if (!v) throw new Error('useAuth outside AuthProvider')
  return v
}
