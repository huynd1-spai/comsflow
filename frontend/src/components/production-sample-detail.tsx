// One sample file: status steps, the technical content of a version, documents, acceptance rounds and market notes.
import { useMutation, useQuery } from '@tanstack/react-query'
import { Lock, Plus, Trash2 } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { api, get, post, put } from '../lib/api'
import { fmtDate, fmtNum } from '../lib/format'
import { Files, History, PickFiles, Tabs, filesForm, sendForm, useCapabilities, useKeyedPost, useRefresh } from './production-quality-parts'
import { SAMPLE_FILE_KINDS, SAMPLE_STATUSES, SAMPLE_TONE, SPEC_FIELDS, type CheckItem, type Gap, type Measurement, type SampleContent, type SampleDetail, type SampleVersion } from './production-quality-model'
import { Badge, Button, Empty, ErrorBox, Field, Modal, Notice, Spinner, Table, Td, useConfirm } from './ui'

const SIZES = ['S', 'M', 'L', 'XL']
type Tab = 'spec' | 'files' | 'review' | 'market' | 'history'

const fold = (v: string) => v.normalize('NFD').replace(/\p{M}/gu, '').replace(/đ/gi, 'd').toLowerCase().trim()
/** The standard shirt points; the first three are required before a sample can go to acceptance (same rule as the server). */
export const STANDARD_POINTS: { name: string; method: string; spellings: string[] }[] = [
  { name: 'Dài áo', method: 'Trải phẳng, đo từ đỉnh vai đến gấu áo', spellings: ['dai ao'] },
  { name: 'Rộng ngực', method: 'Đo phẳng, ngang dưới nách 2,5 cm', spellings: ['ngang nguc', 'rong nguc', 'vong nguc'] },
  { name: 'Dài tay', method: 'Đo từ đỉnh vai (hoặc điểm nối tay) đến hết cửa tay', spellings: ['dai tay'] },
  { name: 'Rộng vai', method: 'Đo phẳng, giữa hai điểm nối vai và tay', spellings: ['rong vai', 'ngang vai'] },
  { name: 'Rộng gấu', method: 'Đo phẳng, ngang gấu áo', spellings: ['rong gau', 'ngang gau'] },
]
const hasPoint = (ms: Measurement[], spellings: string[]) => ms.some((m) => spellings.some((sp) => fold(m.name).includes(sp)))
const missingStandardPoints = (ms: Measurement[]) => STANDARD_POINTS.filter((p) => !hasPoint(ms, p.spellings)).map((p) => p.name)
function nextStandardPoints(ms: Measurement[]): Measurement[] {
  const used = new Set(ms.map((m) => m.code.toUpperCase()))
  let n = 0
  return STANDARD_POINTS.filter((p) => !hasPoint(ms, p.spellings)).map((p) => {
    while (used.has(String.fromCharCode(65 + (n % 26)))) n += 1
    const code = String.fromCharCode(65 + (n % 26)); used.add(code)
    return { code, name: p.name, method: p.method, unit: 'cm', mode: 'phẳng', colors: [], guide_file_id: null, required: true, sizes: {} }
  })
}

export function SampleDetailModal({ id, onClose }: { id: string; onClose: () => void }) {
  const q = useQuery({ queryKey: ['production', 'sample', id], queryFn: () => get<SampleDetail>(`/production/samples/${id}`) })
  const s = q.data
  const [tab, setTab] = useState<Tab>('spec')
  const [chosen, setChosen] = useState<string | null>(null)
  const version = s && (s.versions.find((v) => v.id === chosen) ?? s.versions[s.versions.length - 1])
  return (
    <Modal open wide title={s ? `${s.code} · ${s.name}` : 'Hồ sơ mẫu'} onClose={onClose} footer={<Button variant="secondary" onClick={onClose}>Đóng</Button>}>
      {q.isLoading && <Spinner />}
      <ErrorBox error={q.error} onRetry={() => q.refetch()} />
      {s && version && (
        <div className="space-y-4 text-sm">
          <Steps sample={s} />
          <Header key={s.version} sample={s} />
          <div className="flex flex-wrap items-center gap-2">
            <b>Phiên bản:</b>
            {s.versions.map((v) => <Button key={v.id} type="button" size="sm" variant={v.id === version.id ? 'primary' : 'secondary'} aria-pressed={v.id === version.id} onClick={() => setChosen(v.id)}>
              {v.state === 'approved' && <Lock className="h-3 w-3" />}v{v.seq}{v.state === 'draft' ? ' nháp' : v.effective ? ' · hiệu lực' : ''}</Button>)}
          </div>
          {version.state === 'approved' && <Notice tone="success">v{version.seq} đã chốt bởi {version.approved_by} ({fmtDate(version.approved_at?.slice(0, 10))}). Bất biến · mã băm <code className="break-all">{version.snapshot_hash.slice(0, 16)}…</code></Notice>}
          {version.change_reason && <p className="text-ink-500">Lý do tạo v{version.seq}: {version.change_reason}</p>}
          <Tabs value={tab} onChange={setTab} tabs={[['spec', 'Thông số'], ['files', `Ảnh & tài liệu (${version.files.length})`], ['review', 'Nghiệm thu & chốt'], ['market', 'Thị trường'], ['history', 'Lịch sử']]} />
          {tab === 'spec' && <SpecEditor key={`${version.id}-${version.version}`} sample={s} version={version} />}
          {tab === 'files' && <VersionFiles sample={s} version={version} />}
          {tab === 'review' && <Review sample={s} version={version} />}
          {tab === 'market' && <Market sample={s} />}
          {tab === 'history' && <div className="space-y-3">
            {!!s.orders.length && <div><b>Lệnh đang dùng:</b> {s.orders.map((o) => <Link key={o.id} className="mr-2 underline" to={`/production/orders?order=${o.id}`}>{o.code} ({o.versions.join(', ')})</Link>)}</div>}
            <History rows={s.history} />
          </div>}
        </div>
      )}
    </Modal>
  )
}

function Steps({ sample }: { sample: SampleDetail }) {
  const can = useCapabilities()
  const refresh = useRefresh()
  const [reason, setReason] = useState('')
  const move = useMutation({ meta: { success: 'Đã chuyển trạng thái hồ sơ mẫu.' },
    mutationFn: (status: string) => post(`/production/samples/${sample.id}/status`, { version: sample.version, status, reason }),
    onSuccess: () => { setReason(''); refresh() },
  })
  const newVersion = useMutation({ meta: { success: 'Đã tạo phiên bản mẫu mới.' },
    mutationFn: () => post(`/production/samples/${sample.id}/versions`, { version: sample.version, reason }),
    onSuccess: () => { setReason(''); refresh() },
  })
  const next: Record<string, [string, string][]> = {
    'Ý tưởng': [['Đang làm mẫu', 'Bắt đầu làm mẫu']], 'Đang làm mẫu': [['Nghiệm thu mẫu', 'Gửi nghiệm thu'], ['Chỉnh sửa mẫu', 'Cần chỉnh sửa']],
    'Chỉnh sửa mẫu': [['Nghiệm thu mẫu', 'Gửi nghiệm thu lại']], 'Nghiệm thu mẫu': [], 'Chốt sản xuất': [],
  }
  const needsReason = sample.status === 'Đang làm mẫu' || sample.status === 'Chốt sản xuất'
  return (
    <div className="space-y-2">
      <ol className="flex flex-wrap gap-1" aria-label="Trạng thái mẫu">
        {SAMPLE_STATUSES.map((s) => <li key={s}><Badge tone={s === sample.status ? SAMPLE_TONE[s] : 'gray'}>{s === sample.status ? `● ${s}` : s}</Badge></li>)}
      </ol>
      {can('sample_edit') && (next[sample.status].length > 0 || sample.status === 'Chốt sản xuất') && (
        <div className="flex flex-wrap items-end gap-2">
          {needsReason && <Field label={sample.status === 'Chốt sản xuất' ? 'Lý do tạo phiên bản mới' : 'Lý do (bắt buộc khi quay lại chỉnh sửa)'} className="min-w-[14rem] flex-1"><input value={reason} maxLength={450} onChange={(e) => setReason(e.target.value)} /></Field>}
          {next[sample.status].map(([to, label]) => <Button key={to} type="button" size="sm" variant={to === 'Chỉnh sửa mẫu' ? 'secondary' : 'primary'} loading={move.isPending} onClick={() => move.mutate(to)}>{label}</Button>)}
          {sample.status === 'Chốt sản xuất' && <Button type="button" size="sm" disabled={reason.trim().length < 3} loading={newVersion.isPending} onClick={() => newVersion.mutate()}><Plus className="h-4 w-4" />Tạo phiên bản mới để sửa</Button>}
        </div>
      )}
      <ErrorBox error={move.error ?? newVersion.error} />
    </div>
  )
}

function Header({ sample }: { sample: SampleDetail }) {
  const can = useCapabilities()
  const refresh = useRefresh()
  const [editing, setEditing] = useState(false)
  const [f, setF] = useState({ name: sample.name, temp_code: sample.temp_code, product_code: sample.product_code, category: sample.category, goods_type: sample.goods_type ?? '', season: sample.season, owner_name: sample.owner_name, workshop: sample.workshop, due_date: sample.due_date ?? '' })
  const locked = !!sample.effective_version_id
  const save = useMutation({ meta: { success: 'Đã lưu thông tin hồ sơ mẫu.' },
    mutationFn: () => {
      const body: Record<string, unknown> = { version: sample.version, ...f, goods_type: f.goods_type || null, due_date: f.due_date || null }
      if (locked || sample.status === 'Nghiệm thu mẫu') for (const k of ['name', 'product_code', 'goods_type']) delete body[k]
      return put(`/production/samples/${sample.id}`, body)
    },
    onSuccess: () => { setEditing(false); refresh() },
  })
  const rows: [string, string][] = [['Mã SP chính thức', sample.product_code || 'Chưa ánh xạ'], ['Mã tạm', sample.temp_code || '—'], ['Loại hàng', sample.goods_type ?? 'Chưa chọn'], ['Nhóm hàng', sample.category || '—'], ['Mùa / bộ sưu tập', sample.season || '—'], ['Phụ trách', sample.owner_name], ['Xưởng làm mẫu', sample.workshop || '—'], ['Hạn', sample.due_date ? fmtDate(sample.due_date) : '—'], ['Số vòng sửa', String(sample.revision_rounds)]]
  if (!editing) return (
    <div>
      <dl className="grid grid-cols-2 gap-x-4 gap-y-1 sm:grid-cols-3">{rows.map(([k, v]) => <div key={k} className="min-w-0"><dt className="text-[11px] text-ink-500">{k}</dt><dd className="break-words font-semibold">{v}</dd></div>)}</dl>
      {can('sample_edit') && <Button type="button" size="sm" variant="ghost" onClick={() => setEditing(true)}>Sửa thông tin định danh</Button>}
    </div>
  )
  const text = (k: keyof typeof f, label: string, disabled = false) => <Field label={label}><input disabled={disabled} value={f[k]} onChange={(e) => setF({ ...f, [k]: e.target.value })} /></Field>
  return (
    <div className="space-y-2 rounded-lg border border-ink-100 p-3">
      <div className="grid gap-2 sm:grid-cols-3">
        {text('name', 'Tên mẫu', locked)}{text('product_code', 'Mã sản phẩm', locked)}{text('temp_code', 'Mã tạm')}
        <Field label="Loại hàng"><select disabled={locked} value={f.goods_type} onChange={(e) => setF({ ...f, goods_type: e.target.value })}><option value="">Chưa chọn</option><option>In</option><option>Trơn</option></select></Field>
        {text('category', 'Nhóm hàng')}{text('season', 'Mùa / bộ sưu tập')}{text('owner_name', 'Phụ trách')}{text('workshop', 'Xưởng làm mẫu')}
        <Field label="Hạn"><input type="date" value={f.due_date} onChange={(e) => setF({ ...f, due_date: e.target.value })} /></Field>
      </div>
      <div className="flex gap-2"><Button type="button" size="sm" loading={save.isPending} onClick={() => save.mutate()}>Lưu</Button><Button type="button" size="sm" variant="secondary" onClick={() => setEditing(false)}>Hủy</Button></div>
      <ErrorBox error={save.error} />
    </div>
  )
}

const Gaps = ({ title, gaps }: { title: string; gaps: Gap[] }) => (
  <Notice tone="warning"><b>{title}</b><ul className="list-disc pl-5">{gaps.map((g) => <li key={g.field}>{g.message}</li>)}</ul></Notice>
)

function SpecEditor({ sample, version }: { sample: SampleDetail; version: SampleVersion }) {
  const can = useCapabilities()
  const refresh = useRefresh()
  const editable = version.state === 'draft' && sample.status !== 'Nghiệm thu mẫu' && can('sample_edit')
  const [c, setC] = useState<SampleContent>(version.content)
  const [color, setColor] = useState('')
  const guides = version.files.filter((f) => f.kind === 'measure_guide' || f.kind === 'reference')
  const save = useMutation({ meta: { success: 'Đã lưu phiên bản mẫu.' },
    mutationFn: () => {
      const { file_ids: _ignored, ...content } = c as SampleContent & { file_ids?: string[] }
      return put(`/production/sample-versions/${version.id}`, { version: version.version, content })
    },
    onSuccess: refresh,
  })
  const set = (p: Partial<SampleContent>) => setC((x) => ({ ...x, ...p }))
  const sizes = SIZES.filter((s) => c.sizes.includes(s))
  const measure = (i: number, p: Partial<Measurement>) => set({ measurements: c.measurements.map((m, n) => (n === i ? { ...m, ...p } : m)) })
  const check = (i: number, p: Partial<CheckItem>) => set({ checklist: c.checklist.map((m, n) => (n === i ? { ...m, ...p } : m)) })
  const answer = (code: string) => c.sample_check.find((a) => a.code === code)?.result ?? ''
  const setAnswer = (code: string, result: string) => set({ sample_check: [...c.sample_check.filter((a) => a.code !== code), ...(result ? [{ code, result, note: '' }] : [])] })
  return (
    <div className="space-y-4">
      {!editable && version.state === 'draft' && sample.status === 'Nghiệm thu mẫu' && <Notice tone="info">Đang nghiệm thu: nội dung bị khóa để người duyệt xét đúng bản đã gửi.</Notice>}
      <fieldset disabled={!editable} className="space-y-4">
        <div className="grid gap-3 sm:grid-cols-2">{SPEC_FIELDS.map(([k, label]) => <Field key={k} label={label}><textarea rows={2} value={c[k]} onChange={(e) => set({ [k]: e.target.value } as Partial<SampleContent>)} /></Field>)}</div>
        <section className="space-y-2">
          <h4 className="font-semibold">Phạm vi màu – size được duyệt</h4>
          <div className="flex flex-wrap items-center gap-2">
            {c.colors.map((x) => <span key={x} className="inline-flex items-center gap-1 rounded-full border border-ink-100 px-2 py-0.5">{x}{editable && <button type="button" aria-label={`Bỏ màu ${x}`} onClick={() => set({ colors: c.colors.filter((y) => y !== x) })}>×</button>}</span>)}
            {editable && <><input className="!w-40" aria-label="Thêm màu" placeholder="Thêm màu…" value={color} onChange={(e) => setColor(e.target.value)} />
              <Button type="button" size="sm" variant="secondary" disabled={!color.trim() || c.colors.some((x) => x.toLowerCase() === color.trim().toLowerCase())} onClick={() => { set({ colors: [...c.colors, color.trim()] }); setColor('') }}>Thêm màu</Button></>}
          </div>
          <div className="flex flex-wrap gap-4">{SIZES.map((s) => <label key={s} className="flex items-center gap-1"><input type="checkbox" checked={c.sizes.includes(s)} onChange={(e) => set({ sizes: e.target.checked ? [...c.sizes, s] : c.sizes.filter((x) => x !== s) })} />{s}</label>)}</div>
        </section>
        <section className="space-y-2">
          <h4 className="font-semibold">Bảng thông số: giá trị chuẩn và dung sai (−/+) từng size</h4>
          <p className="text-ink-500">Bắt buộc có: <b>Dài áo</b>, <b>Rộng ngực (ngang ngực)</b>, <b>Dài tay</b> để gửi nghiệm thu. Mỗi điểm cần giá trị chuẩn và dung sai cho từng size đã chọn, cùng ảnh minh họa cách đo.</p>
          {editable && missingStandardPoints(c.measurements).length > 0 && (
            <div><Button type="button" size="sm" variant="secondary" onClick={() => set({ measurements: [...c.measurements, ...nextStandardPoints(c.measurements)] })}><Plus className="h-4 w-4" />Thêm bộ điểm đo chuẩn của áo ({missingStandardPoints(c.measurements).join(', ')})</Button></div>
          )}
          {!c.measurements.length && <p className="text-ink-500">Chưa có điểm đo.</p>}
          {c.measurements.map((m, i) => (
            <div key={i} className="space-y-2 rounded-lg border border-ink-100 p-3">
              <div className="grid gap-2 sm:grid-cols-4">
                <Field label="Mã điểm đo"><input value={m.code} onChange={(e) => measure(i, { code: e.target.value.toUpperCase() })} /></Field>
                <Field label="Tên"><input value={m.name} onChange={(e) => measure(i, { name: e.target.value })} /></Field>
                <Field label="Đơn vị"><select value={m.unit} onChange={(e) => measure(i, { unit: e.target.value })}><option value="">Chọn</option><option>cm</option><option>mm</option></select></Field>
                <Field label="Cách đo"><select value={m.mode} onChange={(e) => measure(i, { mode: e.target.value })}><option value="">Theo mô tả</option><option value="phẳng">Đo phẳng</option><option value="vòng">Đo vòng</option></select></Field>
                <Field label="Phương pháp / cách đặt điểm đo" className="sm:col-span-2"><input value={m.method} onChange={(e) => measure(i, { method: e.target.value })} /></Field>
                <Field label="Ảnh minh họa"><select value={m.guide_file_id ?? ''} onChange={(e) => measure(i, { guide_file_id: e.target.value || null })}><option value="">Chọn ảnh đã tải</option>{guides.map((f) => <option key={f.id} value={f.id}>{SAMPLE_FILE_KINDS[f.kind]}: {f.name}</option>)}</select></Field>
                <Field label="Chỉ áp dụng cho màu"><select value={m.colors[0] ?? ''} onChange={(e) => measure(i, { colors: e.target.value ? [e.target.value] : [] })}><option value="">Mọi màu</option>{c.colors.map((x) => <option key={x}>{x}</option>)}</select></Field>
              </div>
              <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
                {sizes.map((s) => {
                  const spec = m.sizes[s] ?? { nominal: null, minus: null, plus: null }
                  const edit = (k: 'nominal' | 'minus' | 'plus', v: string) => measure(i, { sizes: { ...m.sizes, [s]: { ...spec, [k]: v.trim() === '' ? null : v } } })
                  return (
                    <div key={s} className="min-w-0 rounded-lg bg-ink-50 p-2"><b>{s}</b>
                      <div className="grid grid-cols-3 gap-1">{(['nominal', 'minus', 'plus'] as const).map((k) => <label key={k} className="min-w-0 text-[11px] text-ink-500">{k === 'nominal' ? 'Chuẩn' : k === 'minus' ? '− dung sai' : '+ dung sai'}<input className="num !px-1.5" inputMode="decimal" aria-label={`${m.code} ${s} ${k}`} value={spec[k] ?? ''} onChange={(e) => edit(k, e.target.value)} /></label>)}</div>
                    </div>
                  )
                })}
              </div>
              {editable && <Button type="button" size="sm" variant="ghost" onClick={() => set({ measurements: c.measurements.filter((_, n) => n !== i) })}><Trash2 className="h-4 w-4 text-rose-600" />Bỏ điểm đo</Button>}
            </div>
          ))}
          {editable && <Button type="button" size="sm" variant="secondary" onClick={() => set({ measurements: [...c.measurements, { code: String.fromCharCode(65 + (c.measurements.length % 26)), name: '', method: '', unit: 'cm', mode: '', colors: [], guide_file_id: null, required: true, sizes: {} }] })}><Plus className="h-4 w-4" />Thêm điểm đo</Button>}
        </section>
        <section className="space-y-2">
          <h4 className="font-semibold">Checklist ngoại quan và kết quả trên bản mẫu</h4>
          {c.checklist.map((item, i) => (
            <div key={i} className="grid gap-2 sm:grid-cols-[6rem_minmax(0,1fr)_11rem_auto] sm:items-end">
              <Field label="Mã"><input value={item.code} onChange={(e) => check(i, { code: e.target.value.toUpperCase() })} /></Field>
              <Field label="Tiêu chí"><input value={item.text} onChange={(e) => check(i, { text: e.target.value })} /></Field>
              <Field label="Kiểm trên bản mẫu"><select value={answer(item.code)} onChange={(e) => setAnswer(item.code, e.target.value)}><option value="">Chưa kiểm</option><option value="ok">Đạt</option><option value="not_ok">Không đạt</option><option value="na">Không áp dụng</option></select></Field>
              {editable && <Button type="button" size="sm" variant="ghost" aria-label={`Bỏ tiêu chí ${item.code}`} onClick={() => set({ checklist: c.checklist.filter((_, n) => n !== i) })}><Trash2 className="h-4 w-4 text-rose-600" /></Button>}
            </div>
          ))}
          {editable && <Button type="button" size="sm" variant="secondary" onClick={() => set({ checklist: [...c.checklist, { code: `NQ${c.checklist.length + 1}`, text: '', category: '', required: true }] })}><Plus className="h-4 w-4" />Thêm tiêu chí</Button>}
        </section>
      </fieldset>
      {editable && <Button type="button" loading={save.isPending} onClick={() => save.mutate()}>Lưu bản nháp</Button>}
      <ErrorBox error={save.error} />
      {version.state === 'draft' && version.approval_gaps.length > 0 && <Gaps title={`Còn thiếu để chốt (${version.approval_gaps.length}) — bản nháp vẫn lưu được:`} gaps={version.approval_gaps} />}
    </div>
  )
}

function VersionFiles({ sample, version }: { sample: SampleDetail; version: SampleVersion }) {
  const can = useCapabilities()
  const refresh = useRefresh()
  const editable = version.state === 'draft' && sample.status !== 'Nghiệm thu mẫu' && can('sample_edit')
  const [color, setColor] = useState('')
  const upload = useMutation({ meta: { success: 'Đã tải tệp lên phiên bản mẫu.' },
    mutationFn: ({ files, kind }: { files: File[]; kind: string }) => sendForm(`/production/sample-versions/${version.id}/files`, filesForm(files, { version: version.version, kind, color: kind === 'reference' || kind === 'actual' ? color : '' })),
    onSuccess: refresh,
  })
  const remove = useMutation({ meta: { success: 'Đã gỡ tệp khỏi bản nháp.' }, mutationFn: (fileId: string) => api('DELETE', `/production/sample-versions/${version.id}/files/${fileId}`, { query: { version: version.version } }), onSuccess: refresh })
  return (
    <div className="space-y-3">
      {editable && <Field label="Màu của ảnh chuẩn / ảnh thực tế sắp tải (để trống: dùng chung)"><select value={color} onChange={(e) => setColor(e.target.value)}><option value="">Dùng chung mọi màu</option>{version.content.colors.map((x) => <option key={x}>{x}</option>)}</select></Field>}
      {Object.entries(SAMPLE_FILE_KINDS).map(([kind, label]) => (
        <section key={kind} className="space-y-1">
          <div className="flex flex-wrap items-center gap-2"><h4 className="font-semibold">{label}</h4>
            {editable && <PickFiles label={`Tải ${label.toLowerCase()}`} accept={kind === 'techpack' ? 'image/jpeg,image/png,image/webp,application/pdf' : undefined} disabled={upload.isPending} onPick={(files) => upload.mutate({ files, kind })} />}</div>
          <Files files={version.files.filter((f) => f.kind === kind)} onRemove={editable ? (f) => remove.mutate(f.id) : undefined} />
        </section>
      ))}
      <p className="text-xs text-ink-500">Ảnh chuẩn của phiên bản đã chốt được giữ nguyên bản (có mã băm). Ảnh nhận diện ở "SKU & ảnh" chỉ để nhận biết, không dùng để QC.</p>
      <ErrorBox error={upload.error ?? remove.error} />
    </div>
  )
}

function Review({ sample, version }: { sample: SampleDetail; version: SampleVersion }) {
  const [ask, askDialog] = useConfirm()
  const can = useCapabilities()
  const refresh = useRefresh()
  const keyed = useKeyedPost()
  const reviewing = version.state === 'draft' && sample.status === 'Nghiệm thu mẫu'
  const [note, setNote] = useState('')
  const [points, setPoints] = useState('')
  const [requestedBy, setRequestedBy] = useState('')
  const [evidence, setEvidence] = useState<string[]>([])
  const photo = useMutation({ meta: { success: 'Đã tải ảnh lên.' },
    mutationFn: (files: File[]) => sendForm(`/production/sample-versions/${version.id}/files`, filesForm(files, { version: version.version, kind: 'reject_evidence' })),
    onSuccess: refresh,
  })
  const approve = useMutation({ meta: { success: 'Đã duyệt và chốt phiên bản mẫu.' }, mutationFn: () => keyed(`/production/sample-versions/${version.id}/approve`, { version: version.version, note }), onSuccess: refresh })
  const reject = useMutation({ meta: { success: 'Đã từ chối phiên bản mẫu.' },
    mutationFn: () => post(`/production/sample-versions/${version.id}/reject`, { version: version.version, failed_points: points.split('\n').filter((x) => x.trim()), note, requested_by: requestedBy, evidence_ids: evidence }),
    onSuccess: () => { setNote(''); setPoints(''); setEvidence([]); refresh() },
  })
  const rejectPhotos = useQuery({ queryKey: ['production', 'reject-evidence', version.id, version.version], queryFn: () => get<{ files: import('./production-quality-model').FileInfo[] }>(`/production/sample-versions/${version.id}/evidence`), enabled: reviewing })
  const mine = sample.reviews.filter((r) => r.version_id === version.id)
  return (
    <div className="space-y-4">
      {version.state === 'draft' && version.review_gaps.length > 0 && <Gaps title="Chưa đủ để gửi nghiệm thu:" gaps={version.review_gaps} />}
      {version.state === 'draft' && version.approval_gaps.length > 0 && <Gaps title="Chưa đủ để chốt:" gaps={version.approval_gaps} />}
      {reviewing && can('sample_approve') && (
        <div className="space-y-3 rounded-lg border border-brand-200 bg-brand-50 p-3">
          <Field label="Nhận xét / lý do"><input value={note} maxLength={450} onChange={(e) => setNote(e.target.value)} /></Field>
          <Button type="button" disabled={version.approval_gaps.length > 0} loading={approve.isPending} onClick={() => ask({ title: `Chốt phiên bản v${version.seq}?`, confirmLabel: 'Duyệt và chốt', body: <>Thông số, ảnh chuẩn và phạm vi SKU của phiên bản v{version.seq} sẽ bị <b>khóa vĩnh viễn</b>. Muốn sửa phải tạo phiên bản mới.</>, onConfirm: () => approve.mutate() })}><Lock className="h-4 w-4" />Duyệt và chốt sản xuất v{version.seq}</Button>
          <p className="text-xs text-ink-500">Chốt sẽ khóa vĩnh viễn thông số, ảnh chuẩn và phạm vi SKU của phiên bản này.</p>
          <hr className="border-ink-100" />
          <b>Hoặc trả lại chỉnh sửa</b>
          <div className="grid gap-2 sm:grid-cols-2">
            <Field label="Điểm không đạt (mỗi dòng một điểm)"><textarea rows={3} value={points} onChange={(e) => setPoints(e.target.value)} /></Field>
            <Field label="Người yêu cầu"><input value={requestedBy} onChange={(e) => setRequestedBy(e.target.value)} /></Field>
          </div>
          <PickFiles label="Tải ảnh điểm không đạt" disabled={photo.isPending} onPick={(files) => photo.mutate(files)} />
          <div className="flex flex-wrap gap-2">{rejectPhotos.data?.files.map((f) => <label key={f.id} className="flex items-center gap-1"><input type="checkbox" checked={evidence.includes(f.id)} onChange={(e) => setEvidence(e.target.checked ? [...evidence, f.id] : evidence.filter((x) => x !== f.id))} />{f.name}</label>)}</div>
          <Button type="button" variant="danger" loading={reject.isPending} onClick={() => reject.mutate()}>Không đạt: trả về Chỉnh sửa mẫu</Button>
        </div>
      )}
      <ErrorBox error={approve.error ?? reject.error ?? photo.error} />
      <section>
        <h4 className="mb-1 font-semibold">Các vòng nghiệm thu của v{version.seq} (không ghi đè)</h4>
        {!mine.length ? <p className="text-ink-500">Chưa gửi nghiệm thu.</p> : (
          <ol className="space-y-1">{mine.map((r) => <li key={r.id} className="rounded-lg border border-ink-100 px-3 py-2"><b>Vòng {r.round}: {r.decision === 'submitted' ? 'Gửi nghiệm thu' : r.decision === 'rejected' ? 'Không đạt' : 'Đã chốt'}</b> <span className="text-ink-500">· {r.actor} · {fmtDate(r.at.slice(0, 10))}{r.note && ` · ${r.note}`}{r.requested_by && ` · yêu cầu bởi ${r.requested_by}`}</span>{r.failed_points.length > 0 && <ul className="list-disc pl-5">{r.failed_points.map((p) => <li key={p}>{p}</li>)}</ul>}</li>)}</ol>
        )}
      </section>
      {askDialog}
    </div>
  )
}

function Market({ sample }: { sample: SampleDetail }) {
  const can = useCapabilities()
  const refresh = useRefresh()
  const blank = { source: '', observed_on: '', confidence: 'thấp', competitor: '', channel: '', link: '', price: '', observed_sold: '', audience: '', comment: '' }
  const [f, setF] = useState(blank)
  const save = useMutation({ meta: { success: 'Đã lưu ghi chú thị trường.' },
    mutationFn: () => post(`/production/samples/${sample.id}/market-notes`, { ...f, price: f.price ? Number(f.price) : null, observed_sold: f.observed_sold ? Number(f.observed_sold) : null }),
    onSuccess: () => { setF(blank); refresh() },
  })
  const s = sample.internal_sales
  const text = (k: keyof typeof blank, label: string, type = 'text') => <Field label={label}><input type={type} value={f[k]} onChange={(e) => setF({ ...f, [k]: e.target.value })} /></Field>
  return (
    <div className="space-y-4">
      <section className="space-y-1">
        <h4 className="font-semibold">Bán hàng nội bộ (dữ liệu đã xác nhận)</h4>
        <p className="text-ink-500">{s.period_start ? `Kỳ dữ liệu ${fmtDate(s.period_start)} – ${fmtDate(s.period_end)}` : 'Chưa có file bán hàng.'} · tổng {fmtNum(s.total)} sp. {s.note}</p>
        {s.rows.length > 0 && <Table head={[{ label: 'Màu' }, { label: 'Size' }, { label: 'SL', right: true }, { label: 'TB 2 ngày', right: true }, { label: 'TB 7 ngày', right: true }, { label: 'Tín hiệu' }]}>{s.rows.map((r) => <tr key={`${r.color}-${r.size}`}><Td>{r.color}</Td><Td>{r.size}</Td><Td right>{fmtNum(r.qty)}</Td><Td right>{r.r2.toFixed(1)}</Td><Td right>{r.r7.toFixed(1)}</Td><Td>{r.signal}</Td></tr>)}</Table>}
        <Link className="text-sm underline" to="/production/analysis">Mở phân tích bán hàng</Link>
      </section>
      <section className="space-y-2">
        <h4 className="font-semibold">Tham khảo thị trường (ước tính, không bao giờ cộng vào nhịp bán)</h4>
        {!sample.market_notes.length && <Empty>Chưa có ghi nhận.</Empty>}
        {sample.market_notes.map((n) => <div key={n.id} className="rounded-lg border border-ink-100 px-3 py-2"><b>{n.competitor || 'Ghi nhận'}</b> <span className="text-ink-500">· {n.source} · {fmtDate(n.observed_on)} · tin cậy {n.confidence}</span><div className="text-xs">{[n.channel, n.price != null && `giá ${fmtNum(n.price)}`, n.observed_sold != null && `lượt bán quan sát (ước tính) ${fmtNum(n.observed_sold)}`, n.audience, n.comment].filter(Boolean).join(' · ')}</div>{n.link && /^https?:\/\//.test(n.link) && <a className="break-all text-xs underline" href={n.link} target="_blank" rel="noreferrer noopener">{n.link}</a>}</div>)}
        {(can('sample_edit') || can('plan')) && (
          <div className="space-y-2 rounded-lg border border-dashed border-ink-300 p-3">
            <div className="grid gap-2 sm:grid-cols-3">
              {text('source', 'Nguồn (bắt buộc)')}{text('observed_on', 'Ngày quan sát', 'date')}
              <Field label="Độ tin cậy"><select value={f.confidence} onChange={(e) => setF({ ...f, confidence: e.target.value })}><option>thấp</option><option>trung bình</option><option>cao</option></select></Field>
              {text('competitor', 'Đối thủ')}{text('channel', 'Kênh')}{text('link', 'Link sản phẩm')}{text('price', 'Giá tham khảo', 'number')}{text('observed_sold', 'Lượt bán quan sát', 'number')}{text('audience', 'Đối tượng khách')}
            </div>
            {text('comment', 'Nhận xét / bằng chứng')}
            <Button type="button" size="sm" disabled={!f.source.trim() || !f.observed_on} loading={save.isPending} onClick={() => save.mutate()}>Thêm ghi nhận</Button>
            <ErrorBox error={save.error} />
          </div>
        )}
      </section>
    </div>
  )
}
