import { BarChart3, Boxes, Eye, EyeOff, Factory, RotateCw } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import wordmark from '../assets/comsflow-wordmark.png'
import { useAuth } from '../context/AuthContext'
import { ApiError } from '../lib/api'
import { Button, ErrorBox, Field } from '../components/ui'

const POINTS = [
  { icon: Boxes, title: 'Kho vận và hàng hoàn', text: 'Quét vận đơn, đối soát xuất kho, kiểm đếm hàng về.' },
  { icon: Factory, title: 'Sản xuất', text: 'Mẫu chốt, lệnh sản xuất, QC và hàng lỗi.' },
  { icon: BarChart3, title: 'Bán hàng và tài chính', text: 'Đơn đa kênh, lãi lỗ theo kênh, cảnh báo cần xử lý.' },
]

export default function Login() {
  const { login, register } = useAuth()
  const [mode, setMode] = useState<'login' | 'register'>('login')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [reveal, setReveal] = useState(false)
  const [name, setName] = useState('')
  const [ws, setWs] = useState('ComsFlow')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<unknown>(null)
  /** Network or server trouble is worth retrying as is; a wrong password is not. */
  const temporary = error instanceof ApiError && (error.status === 0 || error.status >= 500)
  const signingIn = mode === 'login'

  async function submit(e?: FormEvent) {
    e?.preventDefault()
    if (busy) return
    setBusy(true)
    setError(null)
    try {
      if (signingIn) await login(email, password)
      else await register(email, password, name, ws)
    } catch (err) {
      setError(err)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="grid min-h-full bg-ink-50 lg:grid-cols-2">
      <aside className="relative hidden flex-col justify-between overflow-hidden border-r border-ink-100 bg-brand-50 p-10 lg:flex xl:p-16">
        <div className="pointer-events-none absolute -right-24 -top-24 h-80 w-80 rounded-full bg-brand-100" aria-hidden />
        <img src={wordmark} alt="COMS-FLOW" className="relative h-auto w-56" />
        <div className="relative max-w-lg">
          <h2 className="text-3xl font-bold leading-tight tracking-tight text-ink-900 xl:text-4xl">Một nơi cho vận hành, bán hàng và tài chính.</h2>
          <p className="mt-3 text-[15px] text-ink-700">Các phân hệ dùng chung danh mục sản phẩm và một nguồn dữ liệu.</p>
          <ul className="mt-8 space-y-4">
            {POINTS.map((p) => (
              <li key={p.title} className="flex gap-3 rounded-xl border border-ink-100 bg-white p-4 shadow-sm">
                <span className="grid h-10 w-10 shrink-0 place-items-center rounded-lg bg-brand-50 text-brand-500"><p.icon className="h-5 w-5" strokeWidth={1.75} aria-hidden /></span>
                <span><b className="block text-sm text-ink-900">{p.title}</b><span className="text-[13px] text-ink-500">{p.text}</span></span>
              </li>
            ))}
          </ul>
        </div>
        <p className="relative text-[13px] text-ink-700">COMS-FLOW ERP · Giờ làm việc theo múi giờ Việt Nam</p>
      </aside>

      <main className="flex items-center justify-center px-4 py-10">
        <div className="w-full max-w-md">
          <img src={wordmark} alt="COMS-FLOW" className="mb-6 h-14 w-auto lg:hidden" />
          <form onSubmit={submit} className="space-y-4 rounded-xl border border-ink-100 bg-white p-6 shadow-md sm:p-8">
            <div className="mb-2">
              <h1 className="text-[26px] font-bold leading-9 tracking-tight text-ink-900">{signingIn ? 'Đăng nhập' : 'Tạo tài khoản'}</h1>
              <p className="mt-1 text-sm text-ink-500">{signingIn ? 'Dùng email công việc được cấp quyền.' : 'Tạo tài khoản đầu tiên và workspace mới.'}</p>
            </div>
            {!signingIn && <Field label="Họ tên"><input value={name} onChange={(e) => setName(e.target.value)} autoComplete="name" placeholder="VD: Nguyễn Văn An" /></Field>}
            <Field label="Email"><input type="email" required value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="email" placeholder="ten@congty.vn" /></Field>
            <Field label="Mật khẩu" required hint={signingIn ? undefined : 'Tối thiểu 8 ký tự.'}>
              <div className="relative">
                <input type={reveal ? 'text' : 'password'} required minLength={signingIn ? 1 : 8} value={password} onChange={(e) => setPassword(e.target.value)} autoComplete={signingIn ? 'current-password' : 'new-password'} className="!pr-12" />
                <button type="button" onClick={() => setReveal((v) => !v)} aria-pressed={reveal} aria-label={reveal ? 'Ẩn mật khẩu' : 'Hiện mật khẩu'} className="absolute right-1 top-1/2 grid h-9 w-9 -translate-y-1/2 place-items-center rounded-md text-ink-500 hover:bg-muted">
                  {reveal ? <EyeOff className="h-4 w-4" aria-hidden /> : <Eye className="h-4 w-4" aria-hidden />}
                </button>
              </div>
            </Field>
            {!signingIn && <Field label="Tên workspace"><input value={ws} onChange={(e) => setWs(e.target.value)} /></Field>}
            <ErrorBox error={error} onRetry={temporary ? () => void submit() : undefined} />
            <Button type="submit" className="w-full" loading={busy}>{signingIn ? 'Đăng nhập' : 'Tạo tài khoản'}</Button>
            <button type="button" className="min-h-10 w-full text-center text-[13px] font-medium text-ink-500 hover:text-brand-700" onClick={() => { setMode(signingIn ? 'register' : 'login'); setError(null) }}>
              {signingIn ? 'Chưa có tài khoản? Tạo tài khoản và workspace' : 'Đã có tài khoản? Đăng nhập'}
            </button>
          </form>
          {temporary && <p className="mt-3 flex items-center justify-center gap-1.5 text-[13px] text-ink-500"><RotateCw className="h-3.5 w-3.5" aria-hidden />Email và mật khẩu vẫn được giữ, bạn chỉ cần bấm Thử lại.</p>}
        </div>
      </main>
    </div>
  )
}
