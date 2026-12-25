/** Scan-station building blocks shared by outbound scanning and return receiving:
 * a barcode-gun input that survives a Vietnamese input method, camera scanning, result sounds and safe request ids. */
import { Camera, CameraOff, Flashlight } from 'lucide-react'
import { useEffect, useRef, useState, type ChangeEvent, type ClipboardEvent, type KeyboardEvent } from 'react'
import { ApiError } from '../lib/api'
import { Button, Notice } from './ui'

export type ScanMethod = 'manual' | 'hid' | 'camera'

export const IME_HINT = 'Mã đang bị bộ gõ làm biến dạng. Chuyển UniKey/EVKey từ V sang E hoặc chọn bàn phím ENG rồi quét lại. Lượt này CHƯA gửi lên máy chủ.'

/** A scanner is a keyboard: keep the real ASCII keystrokes (including both E presses of a GHN code, which Telex would turn
 * into "Ê"). Removing accents from the final text cannot recover the code, so the physical key is read instead. */
function keyCharacter(e: KeyboardEvent): string | null {
  if (/^[\x20-\x7e]$/.test(e.key)) return e.key
  if (e.key.length !== 1 && !['Process', 'Unidentified', 'Dead', 'Spacebar'].includes(e.key)) return null
  const letter = /^Key([A-Z])$/.exec(e.code)?.[1]
  if (letter) return e.shiftKey !== e.getModifierState('CapsLock') ? letter : letter.toLowerCase()
  const digit = /^Digit([0-9])$/.exec(e.code)?.[1]
  if (digit) return e.shiftKey ? ')!@#$%^&*('[Number(digit)] : digit
  const numpad = /^Numpad([0-9])$/.exec(e.code)?.[1]
  if (numpad) return numpad
  const punctuation: Record<string, [string, string]> = {
    Space: [' ', ' '], Minus: ['-', '_'], Equal: ['=', '+'], BracketLeft: ['[', '{'], BracketRight: [']', '}'], Backslash: ['\\', '|'],
    Semicolon: [';', ':'], Quote: ["'", '"'], Comma: [',', '<'], Period: ['.', '>'], Slash: ['/', '?'], Backquote: ['`', '~'],
    NumpadDecimal: ['.', '.'], NumpadSubtract: ['-', '-'], NumpadAdd: ['+', '+'], NumpadMultiply: ['*', '*'], NumpadDivide: ['/', '/'],
  }
  return punctuation[e.code]?.[e.shiftKey ? 1 : 0] ?? null
}

/** Only the tracking identifier of a QR payload must be ASCII; other QR fields may be Vietnamese. */
export function hasNonAscii(raw: string): boolean {
  let code = raw.trim()
  if (code.startsWith('{')) {
    try {
      const v = JSON.parse(code) as { tracking_code?: unknown; tracking_number?: unknown }
      const id = v.tracking_code ?? v.tracking_number
      if (typeof id !== 'string') return false
      code = id
    } catch { return false }
  }
  return /[^\x20-\x7e]/.test(code)
}

/** Props for the code input. In "hid" mode the field is read-only (so the input method cannot edit it) and the value is built
 * from physical key presses; Enter or Tab submits. If any key was lost the whole attempt is refused, never truncated. */
export function useBarcodeInput({ value, setValue, method, onSubmit, onReject }: {
  value: string; setValue: (v: string) => void; method: 'manual' | 'hid'
  onSubmit: (value: string, method: ScanMethod) => void; onReject: (message: string) => void
}) {
  const stream = useRef({ text: '', active: false, blocked: false, method })
  const reset = () => { stream.current = { text: '', active: false, blocked: false, method } }
  const current = () => { if (stream.current.method !== method) reset(); return stream.current }
  const submit = () => {
    const state = current()
    if (method === 'hid' && state.blocked) { reset(); setValue(''); onReject(IME_HINT); return }
    const code = method === 'hid' && state.active ? state.text : value
    reset()
    if (!code.trim()) return
    if (hasNonAscii(code)) { if (method === 'hid') setValue(''); onReject(IME_HINT); return }
    onSubmit(code, method)
  }
  return {
    reset,
    submit,
    inputProps: {
      readOnly: method === 'hid',
      inputMode: method === 'hid' ? ('none' as const) : ('text' as const),
      lang: 'en', autoCapitalize: 'off', autoCorrect: 'off', autoComplete: 'off', spellCheck: false,
      onChange(e: ChangeEvent<HTMLInputElement>) { if (method !== 'hid') { reset(); setValue(e.target.value) } },
      onPaste(e: ClipboardEvent<HTMLInputElement>) {
        reset()
        if (method === 'hid') { e.preventDefault(); setValue(e.clipboardData.getData('text/plain')) }
      },
      onKeyDown(e: KeyboardEvent<HTMLInputElement>) {
        if (method !== 'hid') {
          // Enter that only closes an input-method composition must not submit
          if (e.key === 'Enter' && (e.nativeEvent.isComposing || e.keyCode === 229)) { e.preventDefault(); return }
          if (e.key === 'Enter') { e.preventDefault(); submit() }
          return
        }
        const state = current()
        if (e.ctrlKey || e.metaKey || e.altKey) {
          if ((e.ctrlKey || e.metaKey) && e.code === 'KeyA') { e.preventDefault(); reset(); e.currentTarget.select() }
          else if (['Backspace', 'Delete'].includes(e.key) || ['Backspace', 'Delete'].includes(e.code)) { e.preventDefault(); state.blocked = true }
          return
        }
        if (['Enter', 'Tab'].includes(e.key) || ['Enter', 'NumpadEnter', 'Tab'].includes(e.code)) {
          if ((e.key === 'Tab' || e.code === 'Tab') && !state.active && !state.blocked && !value.trim()) return
          e.preventDefault(); submit(); return
        }
        if (e.key === 'Escape') { e.preventDefault(); reset(); setValue(''); return }
        if (e.key === 'Shift' || e.key === 'CapsLock' || /^(Arrow|Home|End|Page)/.test(e.key) || /^F\d{1,2}$/.test(e.key) || ['Insert', 'Pause', 'PrintScreen', 'ScrollLock', 'ContextMenu'].includes(e.key)) return
        e.preventDefault()
        if (['Backspace', 'Delete'].includes(e.key)) { if (state.active) state.blocked = true; else setValue(''); return }
        const ch = keyCharacter(e)
        if (ch === null || state.text.length >= 2048) { state.blocked = true; return }
        if (state.blocked) return
        state.active = true
        state.text += ch
        setValue(state.text)
      },
    },
  }
}

export function MethodSwitch({ value, onChange, disabled }: { value: 'manual' | 'hid'; onChange: (v: 'manual' | 'hid') => void; disabled?: boolean }) {
  return (
    <div role="group" aria-label="Phương thức nhập" className="flex flex-wrap gap-2">
      {([['hid', 'Súng quét USB / Bluetooth'], ['manual', 'Nhập tay']] as const).map(([id, label]) => (
        <Button key={id} type="button" size="sm" variant={value === id ? 'primary' : 'secondary'} aria-pressed={value === id} disabled={disabled} onClick={() => onChange(id)}>{label}</Button>
      ))}
    </div>
  )
}

// ---------------------------------------------------------------- safe resend

/** One id per physical scan: resending the same id after a lost answer cannot count the parcel twice. */
export function newRequestId(): string {
  if (typeof crypto !== 'undefined' && 'randomUUID' in crypto) return crypto.randomUUID()
  return `r-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`
}
/** True when the outcome is unknown (network lost, or a server error): the same request should be resent. */
export const isRetryable = (e: unknown) => !(e instanceof ApiError) || e.status >= 500 || e.status === 408 || e.status === 429

// ---------------------------------------------------------------- sounds and vibration

export type Sound = 'success' | 'duplicate' | 'error'
const TONES: Record<Sound, { type: OscillatorType; notes: [number, number, number][] }> = {
  success: { type: 'sine', notes: [[880, 0, 0.1], [1320, 0.13, 0.14]] },
  duplicate: { type: 'triangle', notes: [[660, 0, 0.07], [660, 0.12, 0.07], [660, 0.24, 0.07]] },
  error: { type: 'square', notes: [[220, 0, 0.17], [165, 0.21, 0.22]] },
}
let audio: AudioContext | null = null

/** Call during the key press / click that starts a scan, so that mobile browsers allow the later sound. */
export function prepareSound() {
  try {
    const AC = window.AudioContext ?? (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext
    if (!AC) return
    audio = audio ?? new AC()
    if (audio.state !== 'running') void audio.resume().catch(() => {})
  } catch { /* sound is optional */ }
}

export function playSound(sound: Sound) {
  prepareSound()
  try {
    if (!audio) return
    const start = audio.currentTime + 0.005
    for (const [frequency, offset, duration] of TONES[sound].notes) {
      const o = audio.createOscillator()
      const g = audio.createGain()
      o.type = TONES[sound].type
      o.frequency.value = frequency
      o.connect(g)
      g.connect(audio.destination)
      g.gain.setValueAtTime(0.0001, start + offset)
      g.gain.exponentialRampToValueAtTime(0.1, start + offset + 0.008)
      g.gain.exponentialRampToValueAtTime(0.0001, start + offset + duration)
      o.start(start + offset)
      o.stop(start + offset + duration + 0.01)
    }
  } catch { /* feedback stays visual */ }
}

export function vibrate(ok: boolean) {
  try { navigator.vibrate?.(ok ? 80 : [100, 60, 100]) } catch { /* not supported */ }
}

// ---------------------------------------------------------------- camera

interface DetectedBarcode { rawValue: string }
interface BarcodeDetectorLike { detect: (source: HTMLVideoElement) => Promise<DetectedBarcode[]> }
type BarcodeDetectorCtor = { new (options?: { formats: string[] }): BarcodeDetectorLike; getSupportedFormats?: () => Promise<string[]> }
const detectorCtor = () => (window as unknown as { BarcodeDetector?: BarcodeDetectorCtor }).BarcodeDetector
export const cameraSupported = () => !!detectorCtor() && !!navigator.mediaDevices?.getUserMedia
const FORMATS = ['qr_code', 'code_128', 'code_39', 'ean_13', 'itf', 'data_matrix']

/** Rear-camera scanning with the browser's own BarcodeDetector (no extra library). The same code is ignored for 2.5 s. */
export function CameraScanner({ onCode }: { onCode: (value: string) => void }) {
  const video = useRef<HTMLVideoElement>(null)
  const callback = useRef(onCode)
  callback.current = onCode
  const track = useRef<MediaStreamTrack | null>(null)
  const [error, setError] = useState('')
  const [ready, setReady] = useState(false)
  const [torch, setTorch] = useState<boolean | null>(null)

  useEffect(() => {
    let stopped = false
    let media: MediaStream | null = null
    let timer = 0
    const last = { code: '', at: 0 }
    async function start() {
      try {
        if (!window.isSecureContext) throw new Error('Camera cần HTTPS (hoặc localhost).')
        const Ctor = detectorCtor()
        if (!Ctor) throw new Error('Trình duyệt này chưa hỗ trợ đọc mã bằng camera.')
        const supported = Ctor.getSupportedFormats ? await Ctor.getSupportedFormats() : FORMATS
        const detector = new Ctor({ formats: FORMATS.filter((f) => supported.includes(f)) })
        media = await navigator.mediaDevices.getUserMedia({ video: { facingMode: 'environment' }, audio: false })
        if (stopped) { media.getTracks().forEach((t) => t.stop()); return }
        track.current = media.getVideoTracks()[0] ?? null
        const el = video.current!
        el.srcObject = media
        await el.play()
        setReady(true)
        const caps = (track.current?.getCapabilities?.() ?? {}) as { torch?: boolean }
        if (caps.torch) setTorch(false)
        const tick = async () => {
          if (stopped) return
          try {
            const found = await detector.detect(el)
            const code = found[0]?.rawValue
            if (code && !stopped && !(last.code === code && Date.now() - last.at < 2500)) {
              last.code = code
              last.at = Date.now()
              callback.current(code)
            }
          } catch { /* a frame that cannot be read is skipped */ }
          timer = window.setTimeout(tick, 120)
        }
        void tick()
      } catch (e) {
        if (!stopped) setError(`Không mở được camera: ${(e as Error).message} Kiểm tra quyền camera, hoặc dùng súng quét / nhập tay.`)
      }
    }
    void start()
    return () => { stopped = true; window.clearTimeout(timer); media?.getTracks().forEach((t) => t.stop()); track.current = null }
  }, [])

  return (
    <div className="space-y-2">
      {error && <Notice tone="warning">{error}</Notice>}
      <video ref={video} muted playsInline className={`max-h-72 w-full rounded-xl bg-ink-900 object-cover ${error ? 'hidden' : ''}`} />
      {!ready && !error && <p className="text-sm text-ink-500">Đang xin quyền dùng camera sau…</p>}
      {torch !== null && (
        <Button type="button" size="sm" variant="secondary" onClick={async () => {
          try { await track.current?.applyConstraints({ advanced: [{ torch: !torch } as MediaTrackConstraintSet] }); setTorch(!torch) }
          catch { setError('Thiết bị không cho phép điều khiển đèn flash.') }
        }}><Flashlight className="h-4 w-4" />{torch ? 'Tắt đèn' : 'Bật đèn'}</Button>
      )}
    </div>
  )
}

export function CameraToggle({ open, onToggle, disabled }: { open: boolean; onToggle: () => void; disabled?: boolean }) {
  if (!cameraSupported()) {
    return <p className="text-xs text-ink-500">Trình duyệt này chưa đọc được mã bằng camera (ví dụ Safari trên iPhone). Dùng Chrome trên Android, súng quét hoặc nhập tay.</p>
  }
  return (
    <Button type="button" variant="secondary" disabled={disabled} onClick={onToggle}>
      {open ? <CameraOff className="h-4 w-4" /> : <Camera className="h-4 w-4" />}{open ? 'Đóng camera' : 'Quét bằng camera'}
    </Button>
  )
}
