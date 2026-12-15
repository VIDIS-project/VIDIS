import { useEffect, useRef } from "react"
import { Button } from "./ui/button"

export function CloseReviewDialog({ onCancel, onClose }: { onCancel: () => void; onClose: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null)
  const keepReviewing = useRef<HTMLButtonElement>(null)

  useEffect(() => {
    const element = dialog.current!
    if (typeof element.showModal === "function") element.showModal()
    else element.setAttribute("open", "")
    keepReviewing.current?.focus()
    return () => {
      if (typeof element.close === "function") element.close()
    }
  }, [])

  return <dialog ref={dialog} role="alertdialog" aria-labelledby="close-review-title" aria-describedby="close-review-description"
    onCancel={event => { event.preventDefault(); onCancel() }}
    className="m-auto w-[min(28rem,calc(100%-2rem))] app-panel p-6 text-foreground backdrop:bg-slate-950/30">
    <h2 id="close-review-title" className="text-xl font-semibold">¿Cerrar la ejecución?</h2>
    <p id="close-review-description" className="mt-2 text-sm leading-relaxed text-muted">Se eliminarán los documentos, resultados y decisiones de revisión de esta ejecución.</p>
    <div className="mt-4 flex flex-wrap justify-end gap-2">
      <Button ref={keepReviewing} onClick={onCancel}>Seguir revisando</Button>
      <Button variant="outline" onClick={onClose}>Descartar y cerrar</Button>
    </div>
  </dialog>
}
