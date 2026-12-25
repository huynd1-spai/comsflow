import { Badge, ChannelBadge } from './ui'
import { CHANNEL_NAME, STATUS_NAME, statusTone, type OrderChannel } from './orders-model'

/** TikTok / Shopee / Bán lẻ reuse ChannelBadge; Sỉ and Nội bộ get their own badges. */
export function OrderChannelBadge({ channel }: { channel: string }) {
  if (channel === 'wholesale') return <Badge icon={false}>Sỉ</Badge>
  if (channel === 'internal') return <Badge icon={false}>Nội bộ</Badge>
  return <ChannelBadge channel={channel} />
}

export const channelName = (c: string): string => CHANNEL_NAME[c as OrderChannel] ?? c

export function OrderStatusBadge({ status, label }: { status: string; label?: string }) {
  return <Badge tone={statusTone(status)}>{label || STATUS_NAME[status] || status}</Badge>
}
