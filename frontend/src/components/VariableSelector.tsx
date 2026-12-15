import { useState } from "react"
import { ChevronRight, Search } from "lucide-react"
import { type CatalogField, type CatalogGroup } from "../variables/catalog"

interface VariableSelectorProps {
  catalog: readonly CatalogGroup[]
  available: readonly string[]
  selected: ReadonlySet<string>
  onChange: (selection: ReadonlySet<string>) => void
}

interface SelectionCheckboxProps {
  ids: readonly string[]
  label: string
  selected: ReadonlySet<string>
  onToggle: (ids: readonly string[], checked: boolean) => void
}

function SelectionCheckbox({ ids, label, selected, onToggle }: SelectionCheckboxProps) {
  const count = ids.filter(id => selected.has(id)).length
  return (
    <input type="checkbox" aria-label={label} disabled={!ids.length}
      checked={ids.length > 0 && count === ids.length}
      ref={input => { if (input) input.indeterminate = count > 0 && count < ids.length }}
      onChange={event => onToggle(ids, event.target.checked)}
      className="size-4 shrink-0 accent-primary disabled:opacity-50" />
  )
}

function normalize(text: string) {
  return text.toLowerCase().normalize("NFD").replace(/\p{Diacritic}/gu, "")
}

function VariableGroup({ group, fields, searching, selected, onToggle }: {
  group: CatalogGroup
  fields: readonly CatalogField[]
  searching: boolean
  selected: ReadonlySet<string>
  onToggle: SelectionCheckboxProps["onToggle"]
}) {
  const availableIds = group.fields.filter(field => field.available).map(field => field.id)
  const count = availableIds.filter(id => selected.has(id)).length

  return (
    <div className="relative">
      <div className="absolute left-3 top-2.5 z-10 flex">
        <SelectionCheckbox ids={availableIds} label={`Seleccionar campos disponibles de ${group.name}`}
          selected={selected} onToggle={onToggle} />
      </div>
      <details key={searching ? "filtered" : "full"} open={searching || undefined} className="group">
        <summary className="flex min-h-9 cursor-pointer list-none items-center gap-2 py-1.5 pl-10 pr-3 marker:content-none hover:bg-background [&::-webkit-details-marker]:hidden">
          <span className="font-medium">{group.name}</span>
          <span className="ml-auto whitespace-nowrap text-xs tabular-nums text-muted">{availableIds.length ? `${count}/${availableIds.length} seleccionados` : "Sin campos disponibles"}</span>
          <ChevronRight aria-hidden="true" className="size-4 shrink-0 text-muted group-open:rotate-90" />
        </summary>
        <ul className="divide-y divide-border border-t border-border bg-background">
          {fields.map(field => (
            <li key={field.id}>
              <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1 px-3 py-2.5">
                <label className="flex items-center gap-2.5 text-sm">
                  <input type="checkbox" checked={selected.has(field.id)} disabled={!field.available}
                    aria-label={`${field.label}${field.row === null ? "" : ` · ${field.row}`}${field.available ? "" : " · Todavía no disponible"}`}
                    onChange={event => onToggle([field.id], event.target.checked)}
                    className="size-4 shrink-0 accent-primary disabled:opacity-50" />
                  <span>{field.label}</span>
                </label>
                {!field.available && <span className="text-xs text-muted">Todavía no disponible</span>}
                {field.available && field.status === "experimental" && <span className="text-xs text-muted">Experimental</span>}
                {field.available && field.status === "validado" && <span className="text-xs text-muted">Validado</span>}
                <details className="text-xs text-muted">
                  <summary className="cursor-pointer">Identificador</summary>
                  <span className="break-all">{field.row === null ? null : `${field.row} · `}<code>{field.id}</code></span>
                </details>
              </div>
            </li>
          ))}
        </ul>
      </details>
    </div>
  )
}

export function VariableSelector({ catalog, available, selected, onChange }: VariableSelectorProps) {
  const [search, setSearch] = useState("")
  const query = normalize(search.trim())
  const groups = catalog.map(group => ({
    ...group, fields: group.fields.map(field => ({ ...field, available: available.includes(field.id) })),
  })).map(group => ({
    group,
    fields: group.fields.filter(field =>
      normalize(`${field.row} ${field.label} ${field.id} ${group.name}`).includes(query)),
  })).filter(({ fields }) => fields.length > 0)

  function toggle(ids: readonly string[], checked: boolean) {
    const next = new Set(selected)
    for (const id of ids) {
      if (checked) next.add(id)
      else next.delete(id)
    }
    onChange(next)
  }

  return (
    <section aria-labelledby="variables-title" className="border-t border-border px-6 py-4">
      <div className="mb-3 flex flex-wrap items-baseline justify-between gap-2">
        <h2 id="variables-title" className="text-lg font-semibold">Variables de extracción</h2>
        <p aria-live="polite" className="text-sm font-medium text-primary">
          {selected.size === 1 ? "1 campo seleccionado" : `${selected.size} campos seleccionados`}
        </p>
      </div>
      <label className="relative block">
        <span className="sr-only">Buscar variables</span>
        <Search aria-hidden="true" className="pointer-events-none absolute left-3 top-2.5 size-4 text-muted" />
        <input type="search" value={search} onChange={event => setSearch(event.target.value)}
          placeholder="Buscar por nombre, fila o identificador"
          className="w-full rounded-lg border border-border bg-surface-muted py-2 pl-9 pr-3 text-sm" />
      </label>
      <label className="my-3 flex items-center gap-2 text-sm">
        <SelectionCheckbox ids={available} label="Seleccionar todos los campos disponibles"
          selected={selected} onToggle={toggle} />
        Seleccionar todos los campos disponibles
      </label>
      {groups.length ? (
        <div className="max-h-80 divide-y divide-border overflow-y-auto rounded-md border border-border">
          {groups.map(({ group, fields }) => <VariableGroup key={group.name} group={group} fields={fields} searching={!!query}
            selected={selected} onToggle={toggle} />)}
        </div>
      ) : <p className="py-2 text-xs text-muted">No hay variables que coincidan con la búsqueda.</p>}
      {!selected.size && <p className="mt-3 text-xs text-red-800">Selecciona al menos una variable para iniciar.</p>}
    </section>
  )
}
