// "Hướng dẫn sử dụng": the working rules of the return flow, in the order people do the work (adapted from the V25 guide).
import { ArrowRight, ScanLine, Smartphone, Truck } from 'lucide-react'
import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { FlowHeader } from '../../components/returns-flow'
import { Card, buttonClass } from '../../components/ui'

const STEPS = [
  { n: 1, img: '/guides/upload.svg', title: 'Nhập dữ liệu hàng hoàn', to: '/returns/import', text: 'Kéo thả file CSV / XLSX của TikTok hoặc Shopee. Hệ thống tự nhận diện sàn và khoảng ngày; xem trước, sửa dòng lỗi rồi xác nhận.' },
  { n: 2, img: '/guides/receive.svg', title: 'Tít nhận kiện, chưa mở', to: '/returns/receiving', text: 'Quét trực tiếp các kiện vừa giao, không cần mở ca. Mã rõ ràng tự nhận; chỉ phát tiếng xác nhận sau khi máy chủ đã lưu. Chưa có kết quả kiểm hàng.' },
  { n: 3, img: '/guides/inspect.svg', title: 'Quét lại, bóc kiện và kiểm áo', to: '/returns/inspection', text: 'Quét vận đơn / mã đơn để mở các SKU. Nhập số áo thực nhận, chọn tình trạng, lưu. Phải 2, nhận 1 → thiếu 1.' },
]

function Rules({ title, children, to, cta }: { title: string; children: ReactNode; to?: string; cta?: string }) {
  return (
    <Card title={title}>
      <div className="space-y-2 text-sm text-ink-700 [&_ol]:list-decimal [&_ol]:space-y-1.5 [&_ol]:pl-5">{children}</div>
      {to && <Link to={to} className={`${buttonClass('secondary', 'sm')} mt-3`}>{cta ?? 'Mở chức năng'}<ArrowRight className="h-4 w-4" aria-hidden /></Link>}
    </Card>
  )
}

export default function ReturnsGuide() {
  return (
    <>
      <FlowHeader title="Nhận đúng kiện, kiểm rõ từng áo" subtitle="3 bước thao tác cho đội kho. Hình dưới là sơ đồ minh họa, không phải dữ liệu thực tế." steps={false} />
      <div className="space-y-6">
        <div className="grid gap-4 lg:grid-cols-3">
          {STEPS.map((s) => (
            <article key={s.n} className="overflow-hidden rounded-xl border border-ink-100 bg-white">
              <img src={s.img} alt={`Minh họa bước ${s.n}: ${s.title}`} width={640} height={360} loading="lazy" className="w-full bg-ink-50" />
              <div className="space-y-2 p-4">
                <span className="text-[11px] font-bold tracking-wider text-brand-700">BƯỚC {s.n}</span>
                <h3 className="text-base font-semibold text-ink-900">{s.title}</h3>
                <p className="text-sm text-ink-500">{s.text}</p>
                <Link to={s.to} className={buttonClass('secondary', 'sm')}>Mở chức năng<ArrowRight className="h-4 w-4" aria-hidden /></Link>
              </div>
            </article>
          ))}
        </div>

        <div className="grid gap-4 lg:grid-cols-2">
          <Card title={<span className="flex items-center gap-2"><Smartphone className="h-5 w-5 text-brand-600" aria-hidden />Dùng camera iPhone / Samsung</span>}>
            <ol className="list-decimal space-y-1.5 pl-5 text-sm text-ink-700">
              <li>Mở liên kết bằng Safari trên iPhone hoặc Chrome / Samsung Internet trên Android.</li>
              <li>Nhấn Camera rồi cho phép quyền truy cập. Ứng dụng ưu tiên camera sau và xử lý mã ngay trên máy.</li>
              <li>Giữ tem cách máy 15–30 cm, đủ sáng, không cắt mép mã. Có thể đổi camera khi máy có nhiều ống kính.</li>
              <li>Nếu camera không chạy, mở bằng trình duyệt hoặc nhập mã tay.</li>
            </ol>
          </Card>
          <Card title={<span className="flex items-center gap-2"><ScanLine className="h-5 w-5 text-brand-600" aria-hidden />Dùng súng quét USB / Bluetooth</span>}>
            <ol className="list-decimal space-y-1.5 pl-5 text-sm text-ink-700">
              <li>Kết nối chế độ bàn phím HID; điện thoại có thể cần OTG hoặc ghép đôi Bluetooth.</li>
              <li>Ưu tiên cấu hình súng gửi Enter hoặc Tab sau mỗi mã; hệ thống cũng tự nhận chuỗi quét nhanh không có hậu tố.</li>
              <li>Chọn đúng màn hình Nhận kiện hoặc Trạm kiểm đếm, đặt con trỏ vào ô quét.</li>
              <li>Quét mã. Kiện trùng sẽ được báo; mã khớp nhiều hồ sơ phải kiểm tra danh sách trước khi xác nhận.</li>
            </ol>
            <p className="mt-2 text-xs text-ink-500">Quét ở Trạm kiểm đếm chỉ tra cứu; dữ liệu kho chỉ đổi khi bạn lưu kết quả kiểm.</p>
          </Card>
        </div>

        <Rules title="Chỉ hoàn tiền và hoàn tiền hàng mẫu" to="/returns/reports" cta="Mở báo cáo">
          <ol>
            <li>Nhập file Trả hàng / Hoàn tiền TikTok hoặc Shopee như thường lệ. Không cần file riêng cho nhóm chỉ hoàn tiền.</li>
            <li>Ở Tổng quan, chọn <b>Chỉ hoàn tiền</b>. Số lượng tính theo hồ sơ yêu cầu, không đếm lặp các dòng SKU.</li>
            <li>Hàng mẫu được nhận diện khi nguồn xác định chỉ hoàn tiền và lý do là đủ điều kiện hoàn tiền cho sản phẩm mẫu. Nhóm này không có bước nhận kiện hay kiểm đếm.</li>
            <li>Khi kiểm tra trực tiếp trên sàn thấy file thiếu thông tin, mở yêu cầu trong Đối soát giao hoàn, chọn nhóm, lý do và trạng thái kiểm tra rồi lưu. Xác minh được giữ khi nhập lại file và có lịch sử.</li>
          </ol>
        </Rules>

        <Rules title="Đối soát sàn báo đã trả nhưng kho chưa nhận" to="/returns/reconcile" cta="Mở đối soát giao hoàn">
          <ol>
            <li>Vào Đối soát giao hoàn → Danh bạ giao hoàn, thêm nhân viên giao hoàn, ĐVVC và bưu cục. Chưa biết bưu cục có thể bổ sung sau.</li>
            <li>Mở hồ sơ đơn hoàn / bom. Chọn trạng thái xác minh, gán người giao và hẹn liên hệ.</li>
            <li>Lưu ghi chú, mã khiếu nại và link bằng chứng. Mọi thay đổi được ghi trong lịch sử của hồ sơ.</li>
            <li>Khi kiện về thật, tít tại Nhận kiện. Hồ sơ tự ra khỏi nhóm cần đòi khi đủ các SKU đã được nhận; xác nhận trên sàn không tự tính là kho đã nhận.</li>
          </ol>
        </Rules>

        <Rules title="Nhập file từ “Vấn đề gửi hàng và kho vận”" to="/returns/import" cta="Mở nhập dữ liệu">
          <ol>
            <li>Trong Nhập dữ liệu, chọn nguồn <b>Vấn đề gửi hàng và kho vận</b> ở phần phân loại file.</li>
            <li>Nếu TikTok chỉ lọc “Đang trả lại cho người bán”, chọn đúng nhóm này; đơn vào “Đang giao hoàn”.</li>
            <li>Nếu lọc chung hàng mất, hỏng, đã trả và đang trả, giữ <b>Nhiều vấn đề / cần xác minh</b> rồi xác minh từng đơn ở Đối soát giao hoàn.</li>
            <li>Đánh dấu xác nhận nguồn, xem trước rồi nhập. Thông tin sàn “Đã trả lại” không tự tính là kho đã nhận; khi kiện thực tế về, vẫn phải tít ở Nhận kiện.</li>
          </ol>
        </Rules>

        <Rules title="Đọc báo cáo và tính tỷ lệ hoàn" to="/returns/reports" cta="Mở báo cáo">
          <ol>
            <li>Chọn Từ ngày / Đến ngày. Yêu cầu hoàn đếm theo ngày khách yêu cầu; hủy / bom theo ngày hủy, nếu chưa có thì dùng ngày tạo đơn gốc và ghi rõ căn cứ. Bao gồm trọn ngày giờ Việt Nam (UTC+7).</li>
            <li>Nhập <b>tổng đơn bán</b> của đúng khoảng ngày và đúng kênh đang xem ở phần Mẫu số tỷ lệ hoàn. Mỗi kỳ cần tổng đơn riêng, không lấy mẫu số của kỳ khác. Chưa nhập thì tỷ lệ để trống.</li>
            <li>Một đơn có thể có nhiều yêu cầu hoàn, nên số yêu cầu khác số đơn có yêu cầu hoàn. Báo cáo đếm riêng dòng SKU, hồ sơ yêu cầu và mã đơn.</li>
            <li>Tỷ lệ trong kỳ chưa phải tỷ lệ của cùng lô đơn bán: đơn yêu cầu hoàn hôm nay có thể đã mua từ kỳ trước.</li>
          </ol>
        </Rules>

        <Rules title="Quản lý Shopee cùng TikTok" to="/returns/import" cta="Mở nhập dữ liệu">
          <ol>
            <li>Ở Tổng quan, chọn Tất cả sàn / TikTok / Shopee. Số đơn, chỉ số kho và danh sách dùng cùng bộ lọc.</li>
            <li>Nhập hai mẫu Shopee: Giao hàng không thành công (.xlsx) và Trả hàng / Hoàn tiền (.xls hoặc .xlsx). Hệ thống tự nhận diện theo cột.</li>
            <li>Các dòng cùng đơn / vận đơn được gộp. Số lượng sản phẩm được cộng, SKU và phân loại vẫn giữ để kiểm từng áo. Set / combo chưa rõ cần xác nhận số áo trước khi kiểm.</li>
            <li>Shopee báo giao hoàn thành công chỉ là thông tin từ sàn. Vẫn quét nhận kiện tại kho; yêu cầu Hoàn tiền ngay không tạo nghĩa vụ nhận hàng.</li>
          </ol>
        </Rules>

        <Rules title="Xử lý hậu mãi (phiếu hoàn tiền cho khách)" to="/returns/aftercare" cta="Mở Xử lý hậu mãi">
          <ol>
            <li>Mở Xử lý hậu mãi → Tạo phiếu. Điền khách, mã / tên sản phẩm, số tiền, phân loại và lý do. Ngày và người tạo được ghi tự động.</li>
            <li>Có thể bổ sung ngân hàng, số tài khoản và chủ tài khoản sau khi tiếp nhận; khi ghi nhận Đã hoàn tiền cần điền đủ thông tin này.</li>
            <li>Mở Lý do &amp; phân loại để thêm, đổi tên hoặc xóa mục chưa dùng. Mục đã có phiếu sẽ ngừng dùng ở lựa chọn mới và vẫn tra cứu được trên phiếu cũ.</li>
            <li>Bảng che số tài khoản; chi tiết phiếu và CSV (quản lý) có thông tin đầy đủ. Dữ liệu hậu mãi lưu riêng, không đổi dữ liệu nhận kiện / kiểm đếm.</li>
          </ol>
        </Rules>

        <Rules title="Một mã đơn có nhiều yêu cầu hoàn">
          <p>Khi quét mã đơn, hệ thống có thể tìm thấy yêu cầu đang xử lý và yêu cầu cũ đã bị từ chối / chỉ hoàn tiền. Chỉ các SKU đủ điều kiện được nhận, các lần nhận đã lưu giữ nguyên và yêu cầu bị bỏ qua được thông báo. Nếu mã khớp nhiều yêu cầu hợp lệ, kiểm tra danh sách rồi xác nhận trước khi ghi.</p>
        </Rules>

        <Rules title="Đơn giao thất bại nhưng sau đó phát lại thành công" to="/returns/reconcile" cta="Mở đối soát giao hoàn">
          <ol>
            <li>Mở Đối soát giao hoàn, tìm mã đơn, chọn hồ sơ rồi <b>Xác nhận đã phát lại</b> khi đã xác minh khách thực sự nhận hàng giao lại. Ghi căn cứ kiểm tra.</li>
            <li>Trạng thái này không phải hàng đã trả về shop: không tạo lần nhận kho. Đơn ra khỏi nhóm chờ hoàn và cần đòi, nhưng lịch sử giao thất bại vẫn còn.</li>
            <li>Muốn mở lại, dùng nút Mở lại và ghi lý do. Hồ sơ đã có nhận / kiểm kho phải được điều chỉnh đúng thực tế trước.</li>
          </ol>
        </Rules>

        <Card title="Những điểm cần nhớ">
          <ul className="list-disc space-y-1.5 pl-5 text-sm text-ink-700">
            <li><b>2 phải hoàn, 1 thực nhận = thiếu 1.</b> Nhập 0 nếu SKU không có trong kiện. Số thừa ở SKU này không bù cho SKU khác.</li>
            <li><b>Combo 2 áo × 1 combo = 2 áo.</b> Bộ / set chưa xác định thành phần sẽ yêu cầu xác nhận số áo trước khi lưu.</li>
            <li><b>Tình trạng hàng có thể tùy chỉnh.</b> Vào Cấu hình tình trạng để sửa tên hoặc hướng xử lý; các tình trạng đã gắn vào kết quả kiểm được giữ lịch sử.</li>
            <li><Truck className="mr-1 inline h-4 w-4 text-brand-600" aria-hidden /><b>Sàn báo đã trả không phải kho đã nhận.</b> Chỉ nhận kiện thực tế mới đổi trạng thái kho.</li>
          </ul>
        </Card>
      </div>
    </>
  )
}
