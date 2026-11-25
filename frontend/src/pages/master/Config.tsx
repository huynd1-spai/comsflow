import { useQuery } from '@tanstack/react-query'
import { ArrowRight, Calculator, Receipt, Settings2 } from 'lucide-react'
import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { Card, ErrorBox, Notice, PageHeader, Spinner, Stat } from '../../components/ui'
import { PARTNER_TYPES, type PartnerDto, type ProductDto, type ShopDto, type WarehouseDto } from '../../components/master-model'
import { useAuth } from '../../context/AuthContext'
import { get } from '../../lib/api'
import { fmtNum } from '../../lib/format'

function ConfigLink({ to, icon, title, desc, enabled }: { to: string; icon: ReactNode; title: string; desc: string; enabled: boolean }) {
  const body = (
    <>
      <div className="flex items-center gap-2 font-semibold text-ink-900">{icon}{title}</div>
      <p className="mt-1 text-sm text-ink-700">{desc}</p>
      <div className="mt-3 text-xs font-medium">
        {enabled ? <span className="inline-flex items-center gap-1 text-brand-600">Mở trang<ArrowRight className="h-3.5 w-3.5" /></span> : <span className="text-ink-500">Cần quyền Owner/Admin</span>}
      </div>
    </>
  )
  const base = 'block rounded-xl border p-4 shadow-sm'
  return enabled
    ? <Link to={to} className={`${base} border-ink-100 bg-white transition hover:border-brand-500 hover:shadow`}>{body}</Link>
    : <div className={`${base} border-ink-100 bg-ink-50 opacity-70`} aria-disabled="true">{body}</div>
}

export default function Config() {
  const { workspace } = useAuth()
  const canFinance = !!workspace?.can.finance

  const products = useQuery({ queryKey: ['master', 'products'], queryFn: () => get<ProductDto[]>('/master/products') })
  const shops = useQuery({ queryKey: ['master', 'shops'], queryFn: () => get<ShopDto[]>('/master/shops') })
  const warehouses = useQuery({ queryKey: ['master', 'warehouses'], queryFn: () => get<WarehouseDto[]>('/master/warehouses') })
  const partners = useQuery({ queryKey: ['master', 'partners', 'all'], queryFn: () => get<PartnerDto[]>('/master/partners') })

  const loading = products.isLoading || shops.isLoading || warehouses.isLoading || partners.isLoading
  const error = products.error ?? shops.error ?? warehouses.error ?? partners.error
  const retry = () => { void products.refetch(); void shops.refetch(); void warehouses.refetch(); void partners.refetch() }

  const p = products.data
  const noCost = p ? p.filter((x) => x.cost_status === 'none').length : null
  const count = (n: number | undefined) => (n == null ? '—' : fmtNum(n))

  return (
    <>
      <PageHeader
        title="Giá vốn & cấu hình"
        subtitle="Cấu hình dùng chung cho mọi module. Giá vốn, phí, thuế và chi phí do module Tài chính quản lý; Master Data cung cấp danh mục để chúng khớp với đơn hàng."
      />
      <div className="space-y-5">
        {!canFinance && <Notice tone="info">Giá vốn, phí/thuế và chi phí chỉ dành cho Owner/Admin. Bạn vẫn xem được các số liệu Master Data bên dưới.</Notice>}

        <section aria-label="Cấu hình thuộc Tài chính" className="grid gap-3 md:grid-cols-3">
          <ConfigLink to="/finance/costs" enabled={canFinance} icon={<Calculator className="h-4 w-4 text-brand-600" aria-hidden />} title="Giá vốn & SKU"
            desc="Cấu trúc giá vốn theo phân loại, giá vốn đơn và kiểm tra SKU chưa có giá vốn." />
          <ConfigLink to="/finance/settings" enabled={canFinance} icon={<Settings2 className="h-4 w-4 text-brand-600" aria-hidden />} title="Thiết lập phí / thuế / hoàn"
            desc="Tỷ lệ phí sàn, thuế và chính sách hoàn/trả áp dụng khi tính P&L." />
          <ConfigLink to="/finance/expenses" enabled={canFinance} icon={<Receipt className="h-4 w-4 text-brand-600" aria-hidden />} title="Chi phí & phân bổ"
            desc="Định phí, biến phí và cách phân bổ theo kênh, theo kỳ." />
        </section>

        <Card title="Số liệu Master Data hiện có">
          {loading && <Spinner />}
          <ErrorBox error={error} onRetry={retry} />
          {!loading && !error && (
            <div className="space-y-4">
              <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
                <Stat label="Sản phẩm" value={count(p?.length)} sub={p ? `${fmtNum(p.reduce((n, x) => n + x.skus.length, 0))} SKU` : undefined} />
                <Stat label="Chưa có giá vốn" value={count(noCost ?? undefined)} tone={noCost ? 'bad' : 'good'}
                  sub={noCost ? (canFinance ? <Link to="/finance/costs" className="text-brand-600 hover:underline">Khai báo giá vốn</Link> : 'Nhờ Owner/Admin khai báo') : 'Tất cả đã có giá vốn'} />
                <Stat label="Shop / kênh bán" value={count(shops.data?.length)} />
                <Stat label="Kho" value={count(warehouses.data?.length)} sub={warehouses.data ? `${fmtNum(warehouses.data.reduce((n, w) => n + w.locations.length, 0))} vị trí` : undefined} />
              </div>
              <div>
                <h3 className="mb-2 text-xs font-medium uppercase tracking-wide text-ink-500">Đối tác theo loại</h3>
                <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5">
                  {PARTNER_TYPES.map((t) => <Stat key={t.value} label={t.short} value={count(partners.data ? partners.data.filter((x) => x.type === t.value).length : undefined)} />)}
                </div>
              </div>
              {noCost ? <Notice tone="warning">Có {noCost} sản phẩm chưa có giá vốn. Đơn của các sản phẩm này sẽ không tính được giá vốn trong P&L cho đến khi khai báo.</Notice> : null}
            </div>
          )}
        </Card>

        <Card title="Master Data nuôi các module như thế nào?">
          <ol className="space-y-3 text-sm text-ink-700">
            <li><strong className="text-ink-900">Sản phẩm & SKU</strong> là danh mục chuẩn. Mỗi sản phẩm có mã và nhiều SKU; mã đơn trên TikTok/Shopee được đối chiếu với các mã này.</li>
            <li><strong className="text-ink-900">Sản phẩm ↔ cấu trúc giá vốn:</strong> mã cấu trúc giá vốn (mặc định = mã sản phẩm) trỏ tới cấu trúc giá vốn hoặc giá vốn đơn ở Tài chính. Sản phẩm không khớp sẽ hiện "Chưa có giá vốn".</li>
            <li><strong className="text-ink-900">Đơn hàng:</strong> đơn sàn được nhập từ Trung tâm dữ liệu; mã lạ được gợi ý tạo sản phẩm. Đơn sỉ và nội bộ chọn kho, đối tác (khách sỉ, KOC, vận chuyển) từ Master Data.</li>
            <li><strong className="text-ink-900">Tài chính:</strong> P&L lấy giá vốn theo sản phẩm/SKU của từng đơn, phí và thuế từ thiết lập, rồi trừ chi phí đã duyệt theo kênh. Shop và kênh bán là cơ sở để tách báo cáo.</li>
            <li><strong className="text-ink-900">Tài khoản & phân quyền</strong> quyết định ai được sửa Master Data, xem Đơn hàng và vào Tài chính (chỉ Owner/Admin).</li>
          </ol>
        </Card>
      </div>
    </>
  )
}
