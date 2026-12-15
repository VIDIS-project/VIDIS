"""Editor local de rectángulos para el mismo JSON que usa el benchmark."""

import json
import unicodedata
from pathlib import Path
from tempfile import NamedTemporaryFile

from .config import (EXCLUSION_REASONS, FULL_PAGE, REVIEW_STATUS, ROI_KINDS, ConfigError, bounds,
                     parse_regions, read_json, table_cells)
from .pdf import EngineError, open_pdf, render

REVIEW_LABEL = "Ilegible · revisar"
DEAD_KEYS = {
    "dead_acute": ("\u0301", "´"),
    "dead_grave": ("\u0300", "`"),
    "dead_diaeresis": ("\u0308", "¨"),
    "dead_circumflex": ("\u0302", "^"),
    "dead_tilde": ("\u0303", "~"),
}


def read_annotations(path):
    return read_json(path) if path.exists() else {"version": 1, "regions": []}


def save_annotations(path: Path, previous, updated, documents):
    from fcntl import LOCK_EX, flock

    parse_regions(updated, documents)
    path.parent.mkdir(parents=True, exist_ok=True)
    lock = path.with_name(f".{path.name}.lock")
    with lock.open("a") as guard:
        flock(guard, LOCK_EX)
        if read_annotations(path) != previous:
            raise ConfigError("El JSON cambió en otra sesión. Reabre el editor antes de guardar.")
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as target:
            temporary = Path(target.name)
            try:
                json.dump(updated, target, ensure_ascii=False, indent=2)
                target.write("\n")
                target.close()
                temporary.replace(path)
            finally:
                temporary.unlink(missing_ok=True)


def selection_box(raster, start, end):
    x0, x1 = sorted((start[0], end[0]))
    y0, y1 = sorted((start[1], end[1]))
    box = [round(value, 6) for value in raster.page_bbox((x0, y0, x1, y1))]
    bounds(box)
    return box


class Editor:
    def __init__(self, root, tk, ttk, dialogs, page, doc, page_number, path, documents, data):
        self.root, self.tk, self.ttk = root, tk, ttk
        self.messagebox, self.simpledialog = dialogs
        self.page, self.doc, self.page_number = page, doc, page_number
        self.path, self.documents, self.data = path, documents, data
        self.kind = tk.StringVar(value=doc.kind)
        self.status = tk.StringVar(value="pendiente")
        self.reason = tk.StringVar(value="ilegible")
        self.checkbox = tk.StringVar(value="")
        self.notice = tk.StringVar()
        self.zoom = tk.StringVar(value="96")
        self.index = None
        self.box = None
        self.cells = []
        self.start = None
        self.drag = None
        self.drawing_cell = False
        self.pending_dead_key = None

        root.title(f"Anotar ROI · {doc.key} · página {page_number}")
        root.geometry("1160x780")
        root.columnconfigure(0, weight=1)
        root.rowconfigure(0, weight=1)
        viewer = ttk.Frame(root)
        viewer.grid(row=0, column=0, sticky="nsew")
        viewer.columnconfigure(0, weight=1)
        viewer.rowconfigure(1, weight=1)

        toolbar = ttk.Frame(viewer, padding=4)
        toolbar.grid(row=0, column=0, sticky="w")
        ttk.Label(toolbar, text="Resolución de la vista (DPI)").pack(side="left")
        zoom = ttk.Combobox(toolbar, values=("72", "96", "144", "216"), textvariable=self.zoom,
                            state="readonly", width=5)
        zoom.pack(side="left", padx=6)
        zoom.bind("<<ComboboxSelected>>", lambda _: self.draw_page())

        self.canvas = tk.Canvas(viewer, background="#dedede", highlightthickness=0)
        self.canvas.grid(row=1, column=0, sticky="nsew")
        vertical = ttk.Scrollbar(viewer, command=self.canvas.yview)
        vertical.grid(row=1, column=1, sticky="ns")
        horizontal = ttk.Scrollbar(viewer, orient="horizontal", command=self.canvas.xview)
        horizontal.grid(row=2, column=0, sticky="ew")
        self.canvas.configure(xscrollcommand=horizontal.set, yscrollcommand=vertical.set)
        self.canvas.bind("<ButtonPress-1>", self.begin_drag)
        self.canvas.bind("<B1-Motion>", self.move_drag)
        self.canvas.bind("<ButtonRelease-1>", self.end_drag)

        panel = ttk.Frame(root, padding=10)
        panel.grid(row=0, column=1, sticky="ns")

        self.regions = tk.Listbox(panel, width=34, height=9, exportselection=False)
        self.regions.pack(fill="x")
        self.regions.bind("<Double-Button-1>", lambda _: self.load())
        buttons = ttk.Frame(panel)
        buttons.pack(fill="x", pady=5)
        ttk.Button(buttons, text="Nueva ROI", command=self.reset).pack(side="left")
        ttk.Button(buttons, text="Cargar seleccionada", command=self.load).pack(side="right")

        self.combo(panel, "Categoría", self.kind, sorted(ROI_KINDS))
        self.combo(panel, "Estado", self.status, ("validada", "pendiente", REVIEW_LABEL, "excluida"))
        self.fields = ttk.Frame(panel)
        self.fields.pack(fill="x")
        self.reason_field = self.combo(self.fields, "Motivo de exclusión", self.reason,
                                       sorted(EXCLUSION_REASONS), refresh=False)
        self.review_field = ttk.Frame(self.fields)
        ttk.Label(self.review_field, text="Motivo: ilegible · visible para OCR, sin CER/WER",
                  wraplength=240).pack(anchor="w")
        self.checkbox_field = self.combo(self.fields, "Estado de la casilla", self.checkbox,
                                         ("marcada", "sin_marcar"), refresh=False)
        self.text_field = ttk.Frame(self.fields)
        ttk.Label(self.text_field, text="Transcripción literal").pack(anchor="w")
        self.transcript = tk.Text(self.text_field, width=34, height=7, wrap="word")
        self.transcript.pack(fill="x")
        self.transcript.bind("<KeyPress>", self.on_transcript_key, add="+")
        self.transcript.bind("<<Paste>>", self.clear_pending_dead_key, add="+")
        self.transcript.bind("<FocusOut>", self.clear_pending_dead_key, add="+")
        self.table_field = ttk.Frame(self.fields)
        ttk.Button(self.table_field, text="Dibujar celda", command=self.arm_cell).pack(anchor="w")
        self.cell_count = ttk.Label(self.table_field)
        self.cell_count.pack(anchor="w")

        ttk.Button(panel, text="Guardar ROI", command=self.save).pack(fill="x", pady=8)
        ttk.Button(panel, text="Eliminar ROI", command=self.delete).pack(fill="x")
        ttk.Label(panel, textvariable=self.notice, wraplength=240).pack(fill="x")

        self.refresh_list()
        self.refresh_fields()
        self.draw_page()
        self.notice.set("Arrastra sobre la página para dibujar una ROI.")

    def combo(self, parent, label, variable, choices, refresh=True):
        field = self.ttk.Frame(parent)
        self.ttk.Label(field, text=label).pack(anchor="w")
        box = self.ttk.Combobox(field, values=choices, textvariable=variable, state="readonly")
        box.pack(fill="x")
        if refresh:
            field.pack(fill="x", pady=3)
            box.bind("<<ComboboxSelected>>", lambda _: self.refresh_fields())
        return field

    def refresh_fields(self):
        self.drawing_cell = False
        for field in (self.reason_field, self.review_field, self.checkbox_field,
                      self.text_field, self.table_field):
            field.pack_forget()
        status = self.selected_status()
        if status == "excluida":
            self.reason_field.pack(fill="x")
        elif status == REVIEW_STATUS:
            self.review_field.pack(fill="x")
        elif status == "validada":
            fields = {"casilla": self.checkbox_field, "tabla": self.table_field}
            fields.get(self.kind.get(), self.text_field).pack(fill="x")
        self.cell_count.configure(text=f"Celdas registradas {len(self.cells)}")

    def selected_status(self):
        return REVIEW_STATUS if self.status.get() == REVIEW_LABEL else self.status.get()

    def clear_pending_dead_key(self, _event=None):
        self.pending_dead_key = None

    def on_transcript_key(self, event):
        # Tk/X11 puede entregar un keysym Unicode con char vacío cuando XIM no está disponible.
        # En ese caso la vinculación estándar de Text descarta la tecla.
        if event.state & 0xC:  # Control o Alt; conservar atajos y pegado de Tk.
            self.clear_pending_dead_key()
            return None
        keysym, char = event.keysym or "", event.char or ""
        if keysym in DEAD_KEYS:
            self.pending_dead_key = keysym
            return "break"
        if self.pending_dead_key:
            combining, spacing = DEAD_KEYS[self.pending_dead_key]
            self.clear_pending_dead_key()
            base = char or (keysym if len(keysym) == 1 and keysym.isprintable() else "")
            if not base:
                return None
            if base == " ":
                value = spacing
            elif combining in unicodedata.normalize("NFD", base):
                value = base
            else:
                composed = unicodedata.normalize("NFC", base + combining)
                value = composed if len(composed) == 1 else spacing + base
            self.transcript.insert("insert", value)
            return "break"
        if not char and len(keysym) == 1 and ord(keysym) > 127 and keysym.isprintable():
            self.transcript.insert("insert", keysym)
            return "break"
        return None

    def refresh_list(self):
        self.regions.delete(0, "end")
        self.indices = []
        for index, entry in enumerate(self.data["regions"]):
            if (entry["document"], entry["page"]) != (self.doc.key, self.page_number):
                continue
            self.indices.append(index)
            self.regions.insert("end", f"{entry['id']} · {entry['kind']} · {entry['status']}")
            if index == self.index:
                self.regions.selection_set("end")
                self.regions.see("end")

    def load(self):
        selected = self.regions.curselection()
        if not selected:
            return
        self.index = self.indices[selected[0]]
        entry = self.data["regions"][self.index]
        self.box = entry["bbox"]
        self.kind.set(entry["kind"])
        self.status.set(REVIEW_LABEL if entry["status"] == REVIEW_STATUS else entry["status"])
        self.reason.set(entry.get("reason", "ilegible"))
        self.checkbox.set(entry.get("state", ""))
        self.cells = list(entry.get("cells", ()))
        self.transcript.delete("1.0", "end")
        self.transcript.insert("1.0", entry.get("text", ""))
        self.refresh_fields()
        self.draw_boxes()
        self.notice.set(f"Editando {entry['id']}.")

    def reset(self):
        self.index, self.box, self.cells = None, None, []
        self.kind.set(self.doc.kind)
        self.status.set("pendiente")
        self.reason.set("ilegible")
        self.checkbox.set("")
        self.transcript.delete("1.0", "end")
        self.regions.selection_clear(0, "end")
        self.refresh_fields()
        self.draw_boxes()
        self.notice.set("Arrastra sobre la página para dibujar otra ROI.")

    def draw_page(self):
        try:
            raster = render(self.page, FULL_PAGE, int(self.zoom.get()))
            photo = self.tk.PhotoImage(data=raster.png(), format="png")
        except (EngineError, OSError, RuntimeError, self.tk.TclError):
            reason = "No se pudo dibujar la página con esta resolución."
            if not hasattr(self, "raster"):
                raise ConfigError(reason) from None
            self.zoom.set(str(round(self.raster.scale * 72)))
            self.messagebox.showerror("Vista no disponible", reason, parent=self.root)
            return
        self.raster, self.photo = raster, photo
        self.canvas.delete("all")
        self.canvas.create_image(0, 0, anchor="nw", image=self.photo)
        self.canvas.configure(scrollregion=(0, 0, self.photo.width(), self.photo.height()))
        self.draw_boxes()

    def draw_boxes(self):
        self.canvas.delete("box")
        for index in self.indices:
            entry = self.data["regions"][index]
            color = ("#b4202a" if entry["status"] == "excluida"
                     else "#b36b00" if entry["status"] == REVIEW_STATUS else "#17744b")
            self.outline(entry["bbox"], color)
        if self.box:
            self.outline(self.box, "#1264ce", width=2)
        if self.kind.get() == "tabla" and self.status.get() == "validada":
            for cell in self.cells:
                self.outline(cell["bbox"], "#1264ce", label=f"{cell['row']},{cell['column']}")

    def outline(self, box, color, width=1, label=None):
        x0, y0, x1, y1 = (coordinate * size * self.raster.scale
                          for coordinate, size in zip(box, (self.raster.page_width, self.raster.page_height) * 2))
        self.canvas.create_rectangle(x0, y0, x1, y1, outline=color, width=width, tags="box")
        if label:
            self.canvas.create_text(x0 + 2, y0 + 2, text=label, fill=color, anchor="nw", tags="box")

    def position(self, event):
        return self.canvas.canvasx(event.x), self.canvas.canvasy(event.y)

    def begin_drag(self, event):
        self.start = self.position(event)
        self.drag = self.canvas.create_rectangle(*self.start, *self.start, outline="#1264ce", dash=(3, 2))

    def move_drag(self, event):
        if self.start is not None:
            self.canvas.coords(self.drag, *self.start, *self.position(event))

    def end_drag(self, event):
        if self.start is None:
            return
        self.canvas.delete(self.drag)
        start, self.start = self.start, None
        try:
            box = selection_box(self.raster, start, self.position(event))
            if self.drawing_cell:
                self.add_cell(box)
            else:
                self.box = box
                self.notice.set("Rectángulo listo. Revisa los campos y guarda la ROI.")
            self.draw_boxes()
        except ConfigError as exc:
            self.messagebox.showerror("Rectángulo inválido", str(exc), parent=self.root)

    def arm_cell(self):
        if not self.box:
            self.notice.set("Dibuja primero el rectángulo de la tabla.")
            return
        self.drawing_cell = True
        self.notice.set("Arrastra un rectángulo dentro de la tabla para añadir o actualizar una celda.")

    def add_cell(self, box):
        self.drawing_cell = False
        position = self.simpledialog.askstring("Celda", "Fila y columna separadas por espacio",
                                               parent=self.root)
        if position is None:
            return
        try:
            row, column = map(int, position.split())
        except ValueError:
            raise ConfigError("Introduce dos números, por ejemplo 1 2.") from None
        previous = next((cell for cell in self.cells if (cell["row"], cell["column"]) == (row, column)), None)
        text = self.simpledialog.askstring("Transcripción de celda",
                                           "Valor literal. Déjalo vacío solo si la celda está vacía.",
                                           initialvalue=previous["text"] if previous else "", parent=self.root)
        if text is None:
            return
        cells = [cell for cell in self.cells if cell is not previous]
        cells.append({"row": row, "column": column, "bbox": box, "text": text})
        table_cells(cells, self.box)
        self.cells = cells
        self.refresh_fields()
        self.notice.set("Celda registrada. Guarda la ROI de tabla para escribir el JSON.")

    def save(self):
        if not self.box:
            self.notice.set("Dibuja un rectángulo antes de guardar.")
            return
        entries = self.data["regions"].copy()
        if self.index is None:
            taken = {entries[i]["id"] for i in self.indices}
            number = len(taken) + 1
            while f"roi-{number:03}" in taken:
                number += 1
            key = f"roi-{number:03}"
        else:
            key = entries[self.index]["id"]
        kind, status = self.kind.get(), self.selected_status()
        entry = {"document": self.doc.key, "page": self.page_number, "id": key,
                 "kind": kind, "status": status, "bbox": self.box}
        if status == "excluida":
            entry["reason"] = self.reason.get()
        elif status == REVIEW_STATUS:
            entry["reason"] = "ilegible"
        elif status == "validada":
            if kind == "tabla":
                entry["cells"] = self.cells
            elif kind == "casilla":
                entry["state"] = self.checkbox.get()
            else:
                entry["text"] = self.transcript.get("1.0", "end-1c")
        index = self.index if self.index is not None else len(entries)
        entries[index:index + 1] = [entry]
        updated = self.data | {"regions": entries}
        if not self.persist(updated):
            return
        self.index = index
        self.refresh_list()
        self.draw_boxes()
        self.notice.set(f"Guardada {key}. Selecciona Nueva ROI para añadir otra.")

    def delete(self):
        selected = self.regions.curselection()
        if not selected:
            self.notice.set("Selecciona una ROI de la lista para eliminarla.")
            return
        index = self.indices[selected[0]]
        entries = self.data["regions"]
        key = entries[index]["id"]
        if not self.messagebox.askyesno("Eliminar ROI", f"¿Eliminar la ROI {key}?",
                                        default="no", parent=self.root):
            return
        updated = self.data | {"regions": entries[:index] + entries[index + 1:]}
        if not self.persist(updated):
            return
        self.index = None
        self.refresh_list()
        self.reset()
        self.notice.set(f"Eliminada {key}. Selecciona otra ROI o dibuja una nueva.")

    def persist(self, updated):
        try:
            save_annotations(self.path, self.data, updated, self.documents)
        except ConfigError as exc:
            self.messagebox.showerror("Anotación inválida", str(exc), parent=self.root)
            return False
        except OSError:
            self.messagebox.showerror("Error de escritura", "No se pudo guardar el JSON local.", parent=self.root)
            return False
        self.data = updated
        return True


def open_editor(doc, page_number, path, documents):
    try:
        import tkinter as tk
        from tkinter import messagebox, simpledialog, ttk
    except ImportError:
        raise ConfigError("Tkinter no está disponible. Usa preview y edita el JSON manualmente.") from None

    data = read_annotations(path)
    parse_regions(data, documents)
    try:
        root = tk.Tk()
    except tk.TclError:
        raise ConfigError("No hay pantalla gráfica disponible. Usa preview y edita el JSON manualmente.") from None
    try:
        root.protocol("WM_DELETE_WINDOW", root.quit)
        with open_pdf(doc.path) as pdf:
            if page_number > pdf.page_count:
                raise ConfigError("Página física fuera de rango.")
            Editor(root, tk, ttk, (messagebox, simpledialog), pdf[page_number - 1], doc,
                   page_number, path, documents, data)
            root.mainloop()
    finally:
        root.destroy()
