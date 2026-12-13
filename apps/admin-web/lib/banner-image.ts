export const MAX_RAW_BANNER_BYTES = 5 * 1024 * 1024
export const MAX_STORED_BANNER_BYTES = 500 * 1024
export const ACCEPTED_BANNER_TYPES = new Set(["image/jpeg", "image/png", "image/webp"])

const MAX_CANVAS_WIDTH = 1280
const QUALITY_STEPS = [0.85, 0.72, 0.6, 0.48, 0.36] as const
const SCALE_STEPS = [1, 0.75, 0.55, 0.4] as const

export type BannerImageErrorCode =
  | "invalid_type"
  | "raw_too_large"
  | "compressed_too_large"
  | "read_failed"

export class BannerImageError extends Error {
  constructor(readonly code: BannerImageErrorCode) {
    super(code)
    this.name = "BannerImageError"
  }
}

export type CompressedBannerResult = {
  dataUrl: string
  fileName: string
  byteSize: number
}

function dataUrlByteSize(dataUrl: string): number {
  const commaIdx = dataUrl.indexOf(",")
  if (commaIdx === -1) return dataUrl.length
  const meta = dataUrl.slice(0, commaIdx)
  const payload = dataUrl.slice(commaIdx + 1)
  if (!meta.includes(";base64")) {
    return new TextEncoder().encode(decodeURIComponent(payload)).length
  }
  const padding = payload.endsWith("==") ? 2 : payload.endsWith("=") ? 1 : 0
  return Math.floor((payload.length * 3) / 4) - padding
}

function readFileAsDataUrl(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => {
      if (typeof reader.result !== "string") {
        reject(new BannerImageError("read_failed"))
        return
      }
      resolve(reader.result)
    }
    reader.onerror = () => reject(new BannerImageError("read_failed"))
    reader.readAsDataURL(file)
  })
}

function loadImage(dataUrl: string): Promise<HTMLImageElement> {
  return new Promise((resolve, reject) => {
    const image = new Image()
    image.onload = () => resolve(image)
    image.onerror = () => reject(new BannerImageError("read_failed"))
    image.src = dataUrl
  })
}

function encodeCanvas(
  canvas: HTMLCanvasElement,
  mimeType: "image/webp" | "image/jpeg",
  quality: number,
): string {
  const encoded = canvas.toDataURL(mimeType, quality)
  if (mimeType === "image/webp" && !encoded.startsWith("data:image/webp")) {
    return canvas.toDataURL("image/jpeg", quality)
  }
  return encoded
}

export async function compressBannerImage(file: File): Promise<CompressedBannerResult> {
  if (!ACCEPTED_BANNER_TYPES.has(file.type)) {
    throw new BannerImageError("invalid_type")
  }
  if (file.size > MAX_RAW_BANNER_BYTES) {
    throw new BannerImageError("raw_too_large")
  }

  const rawDataUrl = await readFileAsDataUrl(file)
  const rawByteSize = dataUrlByteSize(rawDataUrl)
  if (rawByteSize <= MAX_STORED_BANNER_BYTES) {
    return {
      dataUrl: rawDataUrl,
      fileName: file.name,
      byteSize: rawByteSize,
    }
  }

  const image = await loadImage(rawDataUrl)
  const sourceWidth = image.naturalWidth || image.width
  const sourceHeight = image.naturalHeight || image.height
  if (!sourceWidth || !sourceHeight) {
    throw new BannerImageError("read_failed")
  }

  const baseScale = sourceWidth > MAX_CANVAS_WIDTH ? MAX_CANVAS_WIDTH / sourceWidth : 1
  const canvas = document.createElement("canvas")
  const context = canvas.getContext("2d")
  if (!context) {
    throw new BannerImageError("read_failed")
  }

  for (const scaleFactor of SCALE_STEPS) {
    const width = Math.max(1, Math.round(sourceWidth * baseScale * scaleFactor))
    const height = Math.max(1, Math.round(sourceHeight * baseScale * scaleFactor))
    canvas.width = width
    canvas.height = height
    context.clearRect(0, 0, width, height)
    context.drawImage(image, 0, 0, width, height)

    for (const quality of QUALITY_STEPS) {
      const candidate = encodeCanvas(canvas, "image/webp", quality)
      const byteSize = dataUrlByteSize(candidate)
      if (byteSize <= MAX_STORED_BANNER_BYTES) {
        return {
          dataUrl: candidate,
          fileName: file.name,
          byteSize,
        }
      }
    }
  }

  throw new BannerImageError("compressed_too_large")
}
