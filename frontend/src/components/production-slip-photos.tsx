// Photos of the paper slip: what will be saved with the receipt is shown as thumbnails, and big phone photos are
// made smaller in the browser before they are sent (handwriting stays readable).
import { X } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { PickFiles } from './production-quality-parts'
import { Modal, Spinner, toast } from './ui'

const MAX_PHOTOS = 4 // the server's limit for one upload
const MAX_EDGE = 2200
const SMALL_ENOUGH = 1.2 * 1024 * 1024

async function shrink(file: File): Promise<File> {
  if (file.size <= SMALL_ENOUGH) return file
  try {
    const bitmap = await createImageBitmap(file, { imageOrientation: 'from-image' })
    const scale = Math.min(1, MAX_EDGE / Math.max(bitmap.width, bitmap.height))
    const canvas = document.createElement('canvas')
    canvas.width = Math.round(bitmap.width * scale)
    canvas.height = Math.round(bitmap.height * scale)
    const ctx = canvas.getContext('2d')
    if (!ctx) return file
    ctx.fillStyle = '#fff' // transparent PNG areas would turn black in JPEG
    ctx.fillRect(0, 0, canvas.width, canvas.height)
    ctx.drawImage(bitmap, 0, 0, canvas.width, canvas.height)
    bitmap.close()
    const blob = await new Promise<Blob | null>((done) => canvas.toBlob(done, 'image/jpeg', 0.85))
    return blob && blob.size < file.size ? new File([blob], `${file.name.replace(/\.\w+$/, '')}.jpg`, { type: 'image/jpeg' }) : file
  } catch {
    return file // a format this browser cannot read: the server answers with the reason
  }
}

function Photo({ file, className }: { file: File; className: string }) {
  const img = useRef<HTMLImageElement>(null)
  useEffect(() => {
    const url = URL.createObjectURL(file)
    if (img.current) img.current.src = url
    return () => URL.revokeObjectURL(url)
  }, [file])
  return <img ref={img} alt={file.name} className={className} />
}

export function SlipPhotos({ files, onChange }: { files: File[]; onChange: (files: File[]) => void }) {
  const [open, setOpen] = useState<File | null>(null)
  const [busy, setBusy] = useState(false)

  /** Adds to what is already chosen, so two pages can be picked one after the other. */
  async function add(picked: File[]) {
    setBusy(true)
    const made = await Promise.all(picked.map(shrink))
    setBusy(false)
    const next = [...files, ...made.filter((m) => !files.some((f) => f.name === m.name && f.size === m.size))]
    if (next.length > MAX_PHOTOS) toast.error(`Mỗi phiếu chọn tối đa ${MAX_PHOTOS} ảnh.`)
    onChange(next.slice(0, MAX_PHOTOS))
  }

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-3">
        <PickFiles label={files.length ? 'Thêm ảnh phiếu' : 'Ảnh phiếu giấy (tùy chọn)'} disabled={busy || files.length >= MAX_PHOTOS} onPick={(f) => void add(f)} />
        {busy && <Spinner />}
        {files.length > 0 && <span className="text-[13px] text-ink-500">{files.length} ảnh đã chọn, được lưu cùng phiếu khi bạn xác nhận nhận hàng.</span>}
      </div>
      {files.length > 0 && (
        <ul className="flex flex-wrap gap-3">
          {files.map((f, i) => (
            <li key={`${f.name}-${f.size}`} className="relative">
              <button type="button" className="block overflow-hidden rounded-lg border border-ink-200" aria-label={`Xem ảnh phiếu ${i + 1}`} onClick={() => setOpen(f)}>
                <Photo file={f} className="h-28 w-24 object-cover" />
              </button>
              <button type="button" aria-label={`Bỏ ảnh phiếu ${i + 1}`} className="absolute -right-2 -top-2 grid h-6 w-6 place-items-center rounded-full border border-ink-200 bg-white text-ink-700 shadow hover:text-danger"
                onClick={() => onChange(files.filter((x) => x !== f))}><X className="h-3.5 w-3.5" aria-hidden /></button>
            </li>
          ))}
        </ul>
      )}
      {open && <Modal open wide title={open.name} onClose={() => setOpen(null)}><Photo file={open} className="mx-auto max-h-[70vh] w-auto max-w-full" /></Modal>}
    </div>
  )
}
