// Solo hace falta traducir offsets si la composición Unicode cambia el tramo.
function originalOffsets(text: string, normalized: string, start: number, end: number) {
  if (text === normalized) return [start, end] as const
  const offsets = new Map<number, number>([[0, 0]])
  let offset = 0
  for (const { segment, index } of new Intl.Segmenter().segment(text)) {
    offset += segment.normalize("NFC").length
    offsets.set(offset, index + segment.length)
  }
  return [offsets.get(start), offsets.get(end)] as const
}

export function locateEvidence(layer: HTMLElement, fragment: string): Range | null {
  const quote = fragment.trim().normalize("NFC")
  if (!quote) return null

  const pattern = quote.split(/\s+/u)
    .map(word => word.replace(/[.*+?^{}$()|[\]\\]/g, "\\$&"))
    .join("\\s+")
  const literal = new RegExp(pattern, "gu")
  const owner = layer.ownerDocument
  const walker = owner.createTreeWalker(layer, NodeFilter.SHOW_TEXT)
  let range: Range | null = null

  // PDF.js positions text runs independently. Search each run on its own.
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    const text = (node as Text).data
    const normalized = text.normalize("NFC")
    literal.lastIndex = 0
    const match = literal.exec(normalized)
    if (!match) continue

    literal.lastIndex = match.index + 1
    if (range || literal.test(normalized)) return null

    const [start, end] = originalOffsets(text, normalized, match.index, match.index + match[0].length)
    if (start === undefined || end === undefined) return null
    range = owner.createRange()
    range.setStart(node, start)
    range.setEnd(node, end)
  }

  return range
}
