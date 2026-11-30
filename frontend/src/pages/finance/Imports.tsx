import { PageHeader } from '../../components/ui'
import ImportCoverage from '../../components/imports-coverage'
import ImportHistory from '../../components/imports-history'
import ImportWizard from '../../components/imports-wizard'

export default function Imports() {
  return (
    <>
      <PageHeader title="Trung tâm dữ liệu" subtitle="Nhập file TikTok, Shopee, ADS, payout và sao kê. Mỗi lần nhập đều xem trước, kiểm tra trùng/chồng kỳ rồi mới ghi nhận." />
      <div className="space-y-6">
        <ImportWizard />
        <ImportCoverage />
        <ImportHistory />
      </div>
    </>
  )
}
