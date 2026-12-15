import inventory from "../../../specs/variables-prioritarias-redcap.md?raw"
import pilotConfig from "../../../tests/fixtures/onco_309_342_367.json"

export interface CatalogField {
  id: string
  row: number | null
  label: string
  available: boolean
  status?: "no_disponible" | "experimental" | "validado"
}

export interface CatalogGroup {
  name: string
  fields: CatalogField[]
}

export const pilotFieldIds = pilotConfig.fields.map(field => field.id)
export const fieldsById = new Map<string, CatalogField>()

const availableIds = new Set(pilotFieldIds)
const formGroups = new Map<string, CatalogGroup>()
const fieldRows = inventory.split(/^## Opciones y códigos\s*$/m)[0]
const entry = /^\| \d+(?:[–-]\d+)? \| ([^|]+) \| (\d+) \| `([^`]+)` \| ([^|]+) \|/gm

for (const [, form, row, id, label] of fieldRows.matchAll(entry)) {
  const name = form.trim()
  const field = { id, row: Number(row), label: label.trim(), available: availableIds.has(id) }
  const group = formGroups.get(name) ?? { name, fields: [] }
  group.fields.push(field)
  formGroups.set(name, group)
  fieldsById.set(id, field)
}

export const catalogGroups = [...formGroups.values()]

export interface TextLimits {
  maxCodePoints: number
  inferenceMaxCodePoints: number
}

export interface CollectionLimits {
  maxNotes: number
  maxNoteCodePoints: number
  maxTotalCodePoints: number
}

export interface PresentationCatalog {
  groups: CatalogGroup[]
  exampleFieldIds: readonly string[]
  uploadFieldIds: readonly string[]
  text?: TextLimits
  collection?: CollectionLimits
}

export const demoCatalog: PresentationCatalog = {
  groups: catalogGroups,
  exampleFieldIds: pilotFieldIds,
  uploadFieldIds: pilotFieldIds,
}
