import { useState, type FormEvent } from 'react'
import wordmark from '../assets/comsflow-wordmark.png'
import { useAuth } from '../context/AuthContext'
import { Button, ErrorBox, Field } from '../components/ui'

export default function Login() {
  const { login, register } = useAuth()
  const [mode, setMode] = useState<'login' | 'register'>('login')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [name, setName] = useState('')
  const [ws, setWs] = useState('ComsFlow')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<unknown>(null)

  async function submit(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    setError(null)
    try {
      if (mode === 'login') await login(email, password)
      else await register(email, password, name, ws)
    } catch (err) {
      setError(err)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="flex min-h-full items-center justify-center bg-gradient-to-br from-[#fff6ee] via-ink-50 to-white p-4">
      <form onSubmit={submit} className="w-full max-w-sm space-y-4 rounded-3xl border border-ink-100 bg-white p-7 shadow-md">
        <div>
          <img src={wordmark} alt="COMS-FLOW" className="h-auto w-[200px] object-contain" />
          <div className="mt-2 text-[11px] font-bold uppercase tracking-[0.14em] text-[#99908c]">ERP · Hợp nhất dữ liệu – vận hành – tài chính</div>
        </div>
        {mode === 'register' && <Field label="Họ tên"><input value={name} onChange={(e) => setName(e.target.value)} autoComplete="name" /></Field>}
        <Field label="Email"><input type="email" required value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="email" /></Field>
        <Field label="Mật khẩu" hint={mode === 'register' ? 'Tối thiểu 8 ký tự.' : undefined}>
          <input type="password" required minLength={mode === 'register' ? 8 : 1} value={password} onChange={(e) => setPassword(e.target.value)} autoComplete={mode === 'login' ? 'current-password' : 'new-password'} />
        </Field>
        {mode === 'register' && <Field label="Tên workspace"><input value={ws} onChange={(e) => setWs(e.target.value)} /></Field>}
        <ErrorBox error={error} />
        <Button type="submit" className="w-full" loading={busy}>{mode === 'login' ? 'Đăng nhập' : 'Tạo tài khoản'}</Button>
        <button type="button" className="w-full text-center text-xs text-ink-500 hover:text-brand-600" onClick={() => { setMode(mode === 'login' ? 'register' : 'login'); setError(null) }}>
          {mode === 'login' ? 'Chưa có tài khoản? Tạo tài khoản và workspace' : 'Đã có tài khoản? Đăng nhập'}
        </button>
      </form>
    </div>
  )
}
