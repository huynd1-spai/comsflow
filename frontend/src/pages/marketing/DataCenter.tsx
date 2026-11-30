import { AffiliateImport } from '../../components/marketing-affiliate-import'
import { VideoImport } from '../../components/marketing-video-import'
import { Button, PageHeader } from '../../components/ui'
import { useKept } from '../../lib/kept'

export default function DataCenter() {
  const [tab, setTab] = useKept<'affiliate' | 'video'>('DataCenter.tab', 'affiliate')
  return (
    <>
      <PageHeader title="TikTok Data Center" subtitle="Nhập báo cáo đã xuất từ TikTok (chưa có kết nối API). Luôn xem trước rồi mới ghi." />
      <div className="space-y-6">
        <div className="flex flex-wrap gap-2" role="tablist" aria-label="Loại file">
          <Button size="sm" role="tab" aria-selected={tab === 'affiliate'} variant={tab === 'affiliate' ? 'primary' : 'secondary'} onClick={() => setTab('affiliate')}>Creator List (GMV Affiliate theo kỳ)</Button>
          <Button size="sm" role="tab" aria-selected={tab === 'video'} variant={tab === 'video' ? 'primary' : 'secondary'} onClick={() => setTab('video')}>Số liệu theo video (tùy chọn)</Button>
        </div>
        {tab === 'affiliate' ? <AffiliateImport /> : <VideoImport />}
      </div>
    </>
  )
}
