import { useMutation, useQuery } from '@tanstack/react-query'
import { useId, useState, type FormEvent } from 'react'
import { get, post, put } from '../lib/api'
import { fmtNum } from '../lib/format'
import { toInt, strNum, isoToday, type Account, type Booking, type Campaign } from './marketing-model'
import { NumField, usePartnerList } from './marketing-ui'
import { Button, ErrorBox, Field, Modal, Notice } from './ui'

// ---------------------------------------------------------------- campaign
export function CampaignFormModal({ campaign, onClose, onSaved }: { campaign: Campaign | null; onClose: () => void; onSaved: (c: Campaign) => void }) {
  const id = useId()
  const [f, setF] = useState({
    code: campaign?.code ?? '', name: campaign?.name ?? '', start_date: campaign?.start_date ?? isoToday(), end_date: campaign?.end_date ?? isoToday(),
    budget: strNum(campaign?.budget), goal: campaign?.goal ?? '', products: (campaign?.product_codes ?? []).join(', '), note: campaign?.note ?? '',
  })
  const set = (k: keyof typeof f, v: string) => setF((s) => ({ ...s, [k]: v }))
  const locked = campaign != null && campaign.status !== 'draft'
  const save = useMutation({
    mutationFn: () => {
      const body = {
        code: f.code.trim(), name: f.name.trim(), start_date: f.start_date, end_date: f.end_date, budget: toInt(f.budget), goal: f.goal.trim(),
        product_codes: f.products.split(/[,\s]+/).filter(Boolean), note: f.note.trim(), version: campaign?.version,
      }
      return campaign ? put<Campaign>(`/marketing/campaigns/${campaign.id}`, body) : post<Campaign>('/marketing/campaigns', body)
    },
    onSuccess: onSaved,
  })
  function submit(e: FormEvent) { e.preventDefault(); save.mutate() }
  return (
    <Modal open wide title={campaign ? `Sửa chiến dịch ${campaign.code}` : 'Tạo chiến dịch'} onClose={onClose}
      footer={(<><Button variant="ghost" onClick={onClose}>Hủy</Button><Button type="submit" form={id} loading={save.isPending}>{campaign ? 'Lưu thay đổi' : 'Tạo chiến dịch'}</Button></>)}>
      <form id={id} onSubmit={submit} className="space-y-4">
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Mã chiến dịch *" hint={locked ? 'Chỉ đổi được mã khi còn Nháp.' : 'Chữ, số, - _ . (tự viết hoa)'}>
            <input value={f.code} onChange={(e) => set('code', e.target.value.toUpperCase())} required maxLength={40} disabled={locked} autoFocus autoComplete="off" />
          </Field>
          <Field label="Tên chiến dịch *"><input value={f.name} onChange={(e) => set('name', e.target.value)} required maxLength={200} /></Field>
          <Field label="Ngày bắt đầu *"><input type="date" value={f.start_date} onChange={(e) => set('start_date', e.target.value)} required /></Field>
          <Field label="Ngày kết thúc *"><input type="date" value={f.end_date} min={f.start_date} onChange={(e) => set('end_date', e.target.value)} required /></Field>
          <NumField label="Ngân sách (₫)" value={f.budget} onChange={(v) => set('budget', v)} hint="0 = chưa đặt ngân sách (không cảnh báo vượt)" />
          <Field label="Mã sản phẩm (cách nhau dấu phẩy)" hint="VD: MIU88, MIU25"><input value={f.products} onChange={(e) => set('products', e.target.value)} /></Field>
        </div>
        <Field label="Mục tiêu"><textarea rows={2} value={f.goal} onChange={(e) => set('goal', e.target.value)} /></Field>
        <Field label="Ghi chú"><textarea rows={2} value={f.note} onChange={(e) => set('note', e.target.value)} /></Field>
        <ErrorBox error={save.error} />
      </form>
    </Modal>
  )
}

// ---------------------------------------------------------------- booking
export function BookingFormModal({ booking, campaign, campaigns, onClose, onSaved }:
  { booking: Booking | null; campaign?: Campaign; campaigns: Campaign[]; onClose: () => void; onSaved: (b: Booking) => void }) {
  const id = useId()
  const kocs = usePartnerList('koc')
  const agencies = usePartnerList('agency')
  const limited = booking != null && (booking.status === 'in_progress' || booking.status === 'delivered')
  const [f, setF] = useState({
    campaign_id: booking?.campaign_id ?? campaign?.id ?? campaigns[0]?.id ?? '', koc: booking?.koc_partner_id ?? '', account: booking?.account_id ?? '',
    agency: booking?.agency_partner_id ?? '', fee: strNum(booking?.fixed_fee), pct: booking ? String(booking.commission_percent) : '', videos: strNum(booking?.deliverables.videos ?? 1),
    lives: strNum(booking?.deliverables.lives), followups: strNum(booking?.deliverables.followups), booked_at: booking?.booked_at ?? isoToday(), due_date: booking?.due_date ?? '', note: booking?.note ?? '',
  })
  const set = (k: keyof typeof f, v: string) => setF((s) => ({ ...s, [k]: v }))
  const accounts = useQuery({ queryKey: ['marketing', 'accounts', f.koc], queryFn: () => get<Account[]>('/marketing/accounts', { partner_id: f.koc }), enabled: !!f.koc })
  const save = useMutation({
    mutationFn: () => {
      const body = {
        campaign_id: f.campaign_id, koc_partner_id: f.koc, account_id: f.account || null, agency_partner_id: f.agency || null, fixed_fee: toInt(f.fee),
        commission_percent: Number((f.pct || '0').replace(',', '.')), deliverables: { videos: toInt(f.videos), lives: toInt(f.lives), followups: toInt(f.followups) },
        booked_at: f.booked_at, due_date: f.due_date || null, note: f.note.trim(), version: booking?.version,
      }
      return booking ? put<Booking>(`/marketing/bookings/${booking.id}`, body) : post<Booking>('/marketing/bookings', body)
    },
    onSuccess: onSaved,
  })
  function pickKoc(pid: string) {
    const p = (kocs.data ?? []).find((x) => x.id === pid)
    const def = p?.extra?.commission_percent
    setF((s) => ({ ...s, koc: pid, account: '', pct: s.pct === '' && def != null ? String(def) : s.pct }))
  }
  function submit(e: FormEvent) { e.preventDefault(); save.mutate() }
  const activeKocs = (kocs.data ?? []).filter((k) => k.status === 'active' || k.id === booking?.koc_partner_id)
  return (
    <Modal open wide title={booking ? `Sửa booking ${booking.koc_name ?? ''}` : 'Tạo booking KOC'} onClose={onClose}
      footer={(<><Button variant="ghost" onClick={onClose}>Hủy</Button><Button type="submit" form={id} loading={save.isPending} disabled={!f.campaign_id || !f.koc}>{booking ? 'Lưu thay đổi' : 'Tạo booking (Nháp)'}</Button></>)}>
      <form id={id} onSubmit={submit} className="space-y-4">
        {limited && <Notice tone="info">Booking đang thực hiện: chỉ sửa được ghi chú, hạn giao và số lượng cam kết. Phí, hoa hồng và KOC đã khóa.</Notice>}
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Chiến dịch *">
            <select value={f.campaign_id} onChange={(e) => set('campaign_id', e.target.value)} disabled={!!booking || !!campaign} required>
              <option value="">— Chọn chiến dịch —</option>
              {campaigns.filter((c) => c.status !== 'closed' || c.id === f.campaign_id).map((c) => <option key={c.id} value={c.id}>{c.code} · {c.name}</option>)}
            </select>
          </Field>
          <Field label="KOC *" hint="KOC lấy từ Dữ liệu gốc > Đối tác (loại KOC).">
            <select value={f.koc} onChange={(e) => pickKoc(e.target.value)} disabled={limited} required>
              <option value="">— Chọn KOC —</option>
              {activeKocs.map((k) => <option key={k.id} value={k.id}>{k.code} · {k.name}</option>)}
            </select>
          </Field>
          <Field label="Tài khoản TikTok">
            <select value={f.account} onChange={(e) => set('account', e.target.value)} disabled={limited || !f.koc}>
              <option value="">— Chưa chọn —</option>
              {(accounts.data ?? []).filter((a) => a.status === 'active' || a.id === f.account).map((a) => <option key={a.id} value={a.id}>@{a.handle}</option>)}
            </select>
          </Field>
          <Field label="Agency (nếu qua agency)">
            <select value={f.agency} onChange={(e) => set('agency', e.target.value)} disabled={limited}>
              <option value="">— Không qua agency —</option>
              {(agencies.data ?? []).map((a) => <option key={a.id} value={a.id}>{a.code} · {a.name}</option>)}
            </select>
          </Field>
          <NumField label="Phí cố định (₫)" value={f.fee} onChange={(v) => set('fee', v)} hint="cam kết = phí cố định" />
          <Field label="Hoa hồng (%) trên GMV nội dung đã xác minh" hint="Từ 0 đến 100">
            <input inputMode="decimal" value={f.pct} onChange={(e) => set('pct', e.target.value.replace(/[^\d.,]/g, ''))} disabled={limited} />
          </Field>
          <NumField label="Số video cam kết" value={f.videos} onChange={(v) => set('videos', v)} />
          <NumField label="Số LIVE cam kết" value={f.lives} onChange={(v) => set('lives', v)} />
          <NumField label="Số follow-up cam kết" value={f.followups} onChange={(v) => set('followups', v)} />
          <Field label="Ngày booking"><input type="date" value={f.booked_at} onChange={(e) => set('booked_at', e.target.value)} disabled={limited} /></Field>
          <Field label="Hạn giao" hint="Bắt buộc để chốt booking."><input type="date" value={f.due_date} min={f.booked_at} onChange={(e) => set('due_date', e.target.value)} /></Field>
        </div>
        <Field label="Ghi chú"><textarea rows={2} value={f.note} onChange={(e) => set('note', e.target.value)} /></Field>
        <div className="text-xs text-ink-500">Tổng phải trả tạm tính = phí cố định {fmtNum(toInt(f.fee))} ₫ + hoa hồng (tính khi nội dung được xác minh).</div>
        <ErrorBox error={save.error} />
      </form>
    </Modal>
  )
}

// ---------------------------------------------------------------- TikTok account of a KOC
export function AccountFormModal({ account, partner, onClose, onSaved }:
  { account: Account | null; partner: { id: string; name: string }; onClose: () => void; onSaved: () => void }) {
  const id = useId()
  const [f, setF] = useState({ handle: account?.handle ?? '', followers: strNum(account?.followers), category: account?.category ?? '', status: account?.status ?? 'active', note: account?.note ?? '' })
  const set = (k: keyof typeof f, v: string) => setF((s) => ({ ...s, [k]: v }))
  const save = useMutation({
    mutationFn: () => {
      const body = { handle: f.handle.trim(), platform: 'tiktok', followers: toInt(f.followers), category: f.category.trim(), status: f.status, note: f.note.trim(), version: account?.version }
      return account ? put(`/marketing/accounts/${account.id}`, body) : post(`/marketing/kocs/${partner.id}/accounts`, body)
    },
    onSuccess: onSaved,
  })
  return (
    <Modal open title={account ? `Sửa tài khoản @${account.handle}` : `Thêm tài khoản TikTok cho ${partner.name}`} onClose={onClose}
      footer={(<><Button variant="ghost" onClick={onClose}>Hủy</Button><Button type="submit" form={id} loading={save.isPending}>Lưu</Button></>)}>
      <form id={id} onSubmit={(e) => { e.preventDefault(); save.mutate() }} className="space-y-3">
        <Field label="Handle TikTok *" hint="Không cần dấu @; duy nhất trong workspace."><input value={f.handle} onChange={(e) => set('handle', e.target.value)} required autoFocus autoComplete="off" /></Field>
        <div className="grid gap-3 sm:grid-cols-2">
          <NumField label="Số người theo dõi" value={f.followers} onChange={(v) => set('followers', v)} hint="nhập tay" />
          <Field label="Ngành hàng / nội dung"><input value={f.category} onChange={(e) => set('category', e.target.value)} maxLength={100} /></Field>
          <Field label="Trạng thái"><select value={f.status} onChange={(e) => set('status', e.target.value)}><option value="active">Đang dùng</option><option value="inactive">Ngừng dùng</option></select></Field>
        </div>
        <Field label="Ghi chú"><textarea rows={2} value={f.note} onChange={(e) => set('note', e.target.value)} /></Field>
        <ErrorBox error={save.error} />
      </form>
    </Modal>
  )
}
