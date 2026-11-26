import { useQuery, useQueryClient } from '@tanstack/react-query'
import clsx from 'clsx'
import { useState, type ReactNode } from 'react'
import { useAuth } from '../context/AuthContext'
import { get } from '../lib/api'
import { fmtNum } from '../lib/format'
import {
  BOOKING_LABEL, BOOKING_TONE, CAMPAIGN_LABEL, CAMPAIGN_TONE, CONTENT_LABEL, CONTENT_TONE, DATA_NOTE, PAY_LABEL, PAY_TONE,
  type Booking, type Campaign, type Tone,
} from './marketing-model'
import type { PartnerDto } from './master-model'
import { Badge, Button, ErrorBox, Modal, Notice } from './ui'

export const useMkWrite = (): boolean => !!useAuth().workspace?.can.modules.marketing.write

export function ReadOnlyNote() {
  return <Notice tone="info">Bạn chỉ có quyền xem.</Notice>
}

export function DataNote({ children }: { children?: ReactNode }) {
  return <Notice tone="info">{children ?? DATA_NOTE}</Notice>
}

export function StatusTag({ kind, value }: { kind: 'campaign' | 'booking' | 'content' | 'payment'; value: string }) {
  const map: Record<string, [Record<string, string>, Record<string, Tone>]> = {
    campaign: [CAMPAIGN_LABEL, CAMPAIGN_TONE], booking: [BOOKING_LABEL, BOOKING_TONE], content: [CONTENT_LABEL, CONTENT_TONE], payment: [PAY_LABEL, PAY_TONE],
  }
  const [labels, tones] = map[kind]
  return <span className="whitespace-nowrap"><Badge tone={tones[value] ?? 'gray'}>{labels[value] ?? value}</Badge></span>
}

/** Digits-only money / count input that shows the grouped value below, so a missing zero is easy to spot. */
export function NumField({ label, value, onChange, hint, required, max }: { label: string; value: string; onChange: (v: string) => void; hint?: ReactNode; required?: boolean; max?: number }) {
  return (
    <label className="field block">
      <span>{label}{required ? ' *' : ''}</span>
      <input inputMode="numeric" value={value} maxLength={15} onChange={(e) => onChange(e.target.value.replace(/\D/g, ''))} aria-label={label} required={required} />
      <small className="mt-1 block text-xs text-ink-500 num">{value ? fmtNum(Number(value)) : '0'}{max ? ` (tối đa ${fmtNum(max)})` : ''}{hint ? ` · ${hint}` : ''}</small>
    </label>
  )
}

export function BudgetBar({ used, over }: { used: number | null; over: boolean }) {
  const pct = Math.min(100, Math.round((used ?? 0) * 100))
  return (
    <div className="h-2 w-full min-w-[5rem] overflow-hidden rounded-full bg-ink-100" role="img" aria-label={`Đã dùng ${Math.round((used ?? 0) * 100)}% ngân sách`}>
      <div className={clsx('h-full rounded-full', over ? 'bg-rose-500' : pct > 80 ? 'bg-amber-500' : 'bg-emerald-500')} style={{ width: `${pct}%` }} />
    </div>
  )
}

export function ConfirmModal({ title, children, confirmLabel, variant = 'primary', loading, error, onConfirm, onClose }:
  { title: string; children: ReactNode; confirmLabel: string; variant?: 'primary' | 'danger'; loading?: boolean; error?: unknown; onConfirm: () => void; onClose: () => void }) {
  return (
    <Modal open title={title} onClose={onClose} footer={(<><Button variant="ghost" onClick={onClose}>Đóng</Button><Button variant={variant} loading={loading} onClick={onConfirm}>{confirmLabel}</Button></>)}>
      <div className="space-y-3 text-sm"><div>{children}</div><ErrorBox error={error} /></div>
    </Modal>
  )
}

export function Flash({ items }: { items: { tone: 'success' | 'warning'; text: string }[] }) {
  return <>{items.map((f, i) => <Notice key={i} tone={f.tone}>{f.text}</Notice>)}</>
}

export function useFlash() {
  const [items, set] = useState<{ tone: 'success' | 'warning'; text: string }[]>([])
  return { items, ok: (text: string) => set([{ tone: 'success', text }]), warn: (text: string) => set([{ tone: 'warning', text }]), clear: () => set([]) }
}

// ---------------------------------------------------------------- shared queries
export const MK = 'marketing'
export const useInvalidateMk = () => { const qc = useQueryClient(); return () => { void qc.invalidateQueries({ queryKey: [MK] }) } }

export const usePartnerList = (type: 'koc' | 'agency') => useQuery({
  queryKey: [MK, 'partners', type], queryFn: () => get<PartnerDto[]>('/master/partners', { type }), staleTime: 30_000,
})
export const useCampaignList = (status?: string) => useQuery({
  queryKey: [MK, 'campaigns', status ?? ''], queryFn: () => get<Campaign[]>('/marketing/campaigns', { status }),
})
export const useBookingList = (params: { campaign_id?: string; koc_id?: string; agency_id?: string; status?: string }) => useQuery({
  queryKey: [MK, 'bookings', params], queryFn: () => get<Booking[]>('/marketing/bookings', params),
})

export const campaignText = (b: Pick<Booking, 'campaign_code' | 'campaign_name'>): string => b.campaign_code ?? b.campaign_name ?? 'Không có chiến dịch'

export const bookingLabel = (b: Pick<Booking, 'koc_name' | 'campaign_code' | 'campaign_name' | 'handle'>): string =>
  `${b.koc_name ?? '?'}${b.handle ? ` (@${b.handle})` : ''} · ${campaignText(b)}`

export function Th({ children }: { children: ReactNode }) {
  return <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-ink-500">{children}</h3>
}
