import { useMutation, useQuery } from '@tanstack/react-query'
import { useId, useState, type FormEvent } from 'react'
import { get, post, put } from '../lib/api'
import { fmtNum } from '../lib/format'
import { BOOKING_LABEL, BOOKING_STATUS_LIST, toInt, strNum, isoToday, type Account, type Booking, type Campaign } from './marketing-model'
import { NumField, usePartnerList } from './marketing-ui'
import { Button, ErrorBox, Field, Modal } from './ui'

// ---------------------------------------------------------------- campaign
export function CampaignFormModal({ campaign, onClose, onSaved }: { campaign: Campaign | null; onClose: () => void; onSaved: (c: Campaign) => void }) {
  const id = useId()
  const [f, setF] = useState({
    code: campaign?.code ?? '', name: campaign?.name ?? '', start_date: campaign?.start_date ?? isoToday(), end_date: campaign?.end_date ?? isoToday(),
    budget: strNum(campaign?.budget), goal: campaign?.goal ?? '', products: (campaign?.product_codes ?? []).join(', '), note: campaign?.note ?? '',
  })
  const set = (k: keyof typeof f, v: string) => setF((s) => ({ ...s, [k]: v }))
  const locked = campaign != null && campaign.status !== 'draft'
  const save = useMutation({ meta: { success: 'Đã lưu chiến dịch.' },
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
  const [f, setF] = useState({
    campaign_id: booking ? booking.campaign_id ?? '' : campaign?.id ?? '', campaign_label: booking?.campaign_label ?? '', koc: booking?.koc_partner_id ?? '', account: booking?.account_id ?? '',
    type: booking?.booking_type ?? 'SHOP', agency: booking?.agency_partner_id ?? '', fee: strNum(booking?.fixed_fee), agency_fee: strNum(booking?.agency_fee), owner: booking?.owner_name ?? '',
    start: booking?.start_date ?? '', end: booking?.end_date ?? '', approved: booking?.attribution_approved ?? false, status: 'draft',
    pct: booking && booking.commission_percent ? String(booking.commission_percent) : '', videos: strNum(booking?.deliverables.videos), lives: strNum(booking?.deliverables.lives),
    followups: strNum(booking?.deliverables.followups), booked_at: booking?.booked_at ?? isoToday(), due_date: booking?.due_date ?? '', note: booking?.note ?? '',
  })
  const set = (k: keyof typeof f, v: string | boolean) => setF((s) => ({ ...s, [k]: v }))
  const accounts = useQuery({ queryKey: ['marketing', 'accounts', f.koc], queryFn: () => get<Account[]>('/marketing/accounts', { partner_id: f.koc }), enabled: !!f.koc })
  const isAgency = f.type === 'AGENCY'
  const save = useMutation({ meta: { success: 'Đã lưu booking.' },
    mutationFn: () => {
      const body = {
        campaign_id: f.campaign_id || null, campaign_label: f.campaign_id ? '' : f.campaign_label.trim(), koc_partner_id: f.koc, account_id: f.account || null,
        booking_type: f.type, agency_partner_id: isAgency ? f.agency || null : null, fixed_fee: toInt(f.fee), agency_fee: isAgency ? toInt(f.agency_fee) : 0, owner_name: f.owner.trim(),
        start_date: f.start || null, end_date: f.end || null, attribution_approved: f.approved, commission_percent: Number((f.pct || '0').replace(',', '.')),
        deliverables: { videos: toInt(f.videos), lives: toInt(f.lives), followups: toInt(f.followups) },
        booked_at: f.booked_at, due_date: f.due_date || null, note: f.note.trim(), version: booking?.version, ...(booking ? {} : { status: f.status }),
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
      footer={(<><Button variant="ghost" onClick={onClose}>Hủy</Button><Button type="submit" form={id} loading={save.isPending} disabled={!f.koc}>{booking ? 'Lưu thay đổi' : 'Tạo booking'}</Button></>)}>
      <form id={id} onSubmit={submit} className="space-y-4">
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="KOC *" hint="Thêm KOC mới ở trang Danh sách KOC.">
            <select value={f.koc} onChange={(e) => pickKoc(e.target.value)} required>
              <option value="">— Chọn KOC —</option>
              {activeKocs.map((k) => <option key={k.id} value={k.id}>{k.code} · {k.name}</option>)}
            </select>
          </Field>
          <Field label="Tài khoản TikTok">
            <select value={f.account} onChange={(e) => set('account', e.target.value)} disabled={!f.koc}>
              <option value="">— Chưa chọn —</option>
              {(accounts.data ?? []).filter((a) => a.status === 'active' || a.id === f.account).map((a) => <option key={a.id} value={a.id}>@{a.handle}</option>)}
            </select>
          </Field>
          <Field label="Loại booking *"><select value={f.type} onChange={(e) => set('type', e.target.value)}><option value="SHOP">Shop booking</option><option value="AGENCY">Agency booking</option></select></Field>
          <Field label={isAgency ? 'Agency *' : 'Agency'}>
            <select value={isAgency ? f.agency : ''} onChange={(e) => set('agency', e.target.value)} disabled={!isAgency} required={isAgency}>
              <option value="">— Chọn agency —</option>
              {(agencies.data ?? []).map((a) => <option key={a.id} value={a.id}>{a.code} · {a.name}</option>)}
            </select>
          </Field>
          <NumField label="Booking fee (₫)" value={f.fee} onChange={(v) => set('fee', v)} hint="tính vào chi phí ghi nhận" />
          {isAgency ? <NumField label="Phí Agency (₫)" value={f.agency_fee} onChange={(v) => set('agency_fee', v)} hint="chi phí ghi nhận, không nằm trong công nợ KOC" /> : <div />}
          <Field label="Chiến dịch có ngân sách (không bắt buộc)">
            <select value={f.campaign_id} onChange={(e) => set('campaign_id', e.target.value)} disabled={!!campaign}>
              <option value="">— Không thuộc —</option>
              {campaigns.filter((c) => c.status !== 'closed' || c.id === f.campaign_id).map((c) => <option key={c.id} value={c.id}>{c.code} · {c.name}</option>)}
            </select>
          </Field>
          {f.campaign_id ? <div /> : <Field label="Tên chiến dịch (ghi tự do)"><input value={f.campaign_label} onChange={(e) => set('campaign_label', e.target.value)} maxLength={200} /></Field>}
          <Field label="Nhân viên booking"><input value={f.owner} onChange={(e) => set('owner', e.target.value)} maxLength={120} /></Field>
          {booking ? <div /> : <Field label="Trạng thái"><select value={f.status} onChange={(e) => set('status', e.target.value)}>{BOOKING_STATUS_LIST.filter((s) => s !== 'settled').map((s) => <option key={s} value={s}>{BOOKING_LABEL[s]}</option>)}</select></Field>}
          <Field label="Ngày bắt đầu" hint="Dùng để phân GMV Affiliate theo kỳ; để trống = không giới hạn."><input type="date" value={f.start} onChange={(e) => set('start', e.target.value)} /></Field>
          <Field label="Ngày kết thúc"><input type="date" value={f.end} min={f.start} onChange={(e) => set('end', e.target.value)} /></Field>
        </div>
        <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={f.approved} onChange={(e) => set('approved', e.target.checked)} />Attribution đã được duyệt (chế độ phân loại GMV theo attribution)</label>
        <details className="rounded-lg border border-ink-100 p-3" open={!!(booking && (booking.commission_percent || booking.due_date))}>
          <summary className="cursor-pointer text-sm font-medium">Cam kết nội dung và tùy chọn thanh toán</summary>
          <div className="mt-3 grid gap-3 sm:grid-cols-2">
            <NumField label="Số video cam kết" value={f.videos} onChange={(v) => set('videos', v)} />
            <NumField label="Số LIVE cam kết" value={f.lives} onChange={(v) => set('lives', v)} />
            <NumField label="Số follow-up cam kết" value={f.followups} onChange={(v) => set('followups', v)} />
            <Field label="Hoa hồng (%) trên GMV video đã xác minh" hint="Tùy chọn, mặc định 0; không nằm trong chi phí ghi nhận.">
              <input inputMode="decimal" value={f.pct} onChange={(e) => set('pct', e.target.value.replace(/[^\d.,]/g, ''))} />
            </Field>
            <Field label="Ngày booking"><input type="date" value={f.booked_at} onChange={(e) => set('booked_at', e.target.value)} /></Field>
            <Field label="Hạn giao"><input type="date" value={f.due_date} min={f.booked_at} onChange={(e) => set('due_date', e.target.value)} /></Field>
          </div>
        </details>
        <Field label="Ghi chú"><textarea rows={2} value={f.note} onChange={(e) => set('note', e.target.value)} /></Field>
        <div className="text-xs text-ink-500">Chi phí ghi nhận = booking fee {fmtNum(toInt(f.fee))} ₫{isAgency ? ` + phí Agency ${fmtNum(toInt(f.agency_fee))} ₫` : ''} + chi phí đơn mẫu gắn booking.</div>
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
  const save = useMutation({ meta: { success: 'Đã lưu tài khoản KOC.' },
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
