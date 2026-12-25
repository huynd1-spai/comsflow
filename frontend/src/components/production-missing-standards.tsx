// Shown in the "make official" confirmation: the lines that have no locked sample, and what that means.
import { Notice } from './ui'

export interface LineRef { sku: string; color: string; size: string; how: string }

export function MissingStandards({ lines }: { lines: LineRef[] }) {
  const names = (how: string) => lines.filter((l) => l.how === how).map((l) => `${l.sku} ${l.color} ${l.size}`)
  const missing = names('missing')
  const ambiguous = names('ambiguous')
  const list = (items: string[]) => <ul className="mt-1 max-h-32 list-disc overflow-auto pl-5">{items.map((x) => <li key={x}>{x}</li>)}</ul>
  return (
    <>
      {missing.length > 0 && <Notice tone="warning">
        <b>{missing.length} dòng chưa có mẫu chốt.</b> Vẫn lên chính thức được và vẫn nhận hàng được, nhưng QC của các dòng này treo đến khi có mẫu chốt.
        {list(missing)}
      </Notice>}
      {ambiguous.length > 0 && <Notice tone="warning">
        <b>{ambiguous.length} dòng có nhiều mẫu chốt cùng phù hợp.</b> Lệnh sẽ được lưu nháp để bạn chọn mẫu trong chi tiết lệnh.
        {list(ambiguous)}
      </Notice>}
    </>
  )
}
