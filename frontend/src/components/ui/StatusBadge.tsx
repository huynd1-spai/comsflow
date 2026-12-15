import clsx from 'clsx'
import { AlertTriangle, CheckCircle2, Clock, Info, MinusCircle, XCircle, type LucideIcon } from 'lucide-react'
import type { ReactNode } from 'react'

export type BadgeTone = 'gray' | 'green' | 'amber' | 'red' | 'blue' | 'brand' | 'purple'
const TONES: Record<BadgeTone, [string, LucideIcon]> = {
  green: ['bg-success-bg text-success', CheckCircle2],
  amber: ['bg-warning-bg text-warning', AlertTriangle],
  red: ['bg-danger-bg text-danger', XCircle],
  blue: ['bg-info-bg text-info', Info],
  brand: ['bg-brand-50 text-brand-700', Clock],
  // "chưa đối chiếu" / legacy chưa đánh giá: neither good nor bad, so it never borrows green or red
  purple: ['border border-[#c4b5fd] bg-[#f5f3ff] text-[#6d28d9]', Info],
  gray: ['bg-muted text-ink-700', MinusCircle],
}

/** A status is always colour + icon + words. Pass `icon={false}` for plain category labels (channel, source, type). */
export function Badge({ tone = 'gray', icon = true, children }: { tone?: BadgeTone; icon?: boolean | LucideIcon; children: ReactNode }) {
  const [cls, Default] = TONES[tone]
  const Icon = icon === true ? Default : icon || null
  return (
    <span className={clsx('inline-flex items-center gap-1 whitespace-nowrap rounded-md px-2 py-0.5 text-xs font-semibold', cls)}>
      {Icon && <Icon className="h-3.5 w-3.5 shrink-0" aria-hidden />}{children}
    </span>
  )
}

export function ChannelBadge({ channel }: { channel: string }) {
  const tone: BadgeTone = channel === 'tiktok' ? 'blue' : channel === 'shopee' ? 'brand' : channel === 'retail' ? 'green' : 'gray'
  const label = ({ tiktok: 'TikTok', shopee: 'Shopee', retail: 'Bán lẻ', all: 'Tất cả', global: 'Chung' } as Record<string, string>)[channel] ?? channel
  return <Badge tone={tone} icon={false}>{label}</Badge>
}
