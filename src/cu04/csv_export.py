"""Serialización local de la revisión para investigación y para el destino sintético."""

import csv
import io
import re
import unicodedata
from dataclasses import dataclass

from .inc_context import confirmed_context
from .revision import CODE_PATTERN, DECIMAL_PATTERN, OPTION_LABELS, AutomaticBase, ReviewedSet, ReviewSnapshot

OPERATIONS = ("actualizacion", "alta")
FORMAT_ID = "csv-sintetico-v1"
PENDING_IMPORT = "pendiente_importacion_manual"


class ExportBlocked(ValueError):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class SyntheticFormat:
    destination: str
    operations: tuple[str, ...]
    context_columns: tuple[tuple[str, str], ...]
    scalar_columns: tuple[tuple[str, str], ...]
    checkbox_columns: tuple[tuple[str, str, str], ...]

    def __post_init__(self):
        context_keys = [key for key, _ in self.context_columns]
        columns = [item[-1] for item in (*self.context_columns, *self.scalar_columns, *self.checkbox_columns)]
        assignments = [item[:-1] for item in (*self.scalar_columns, *self.checkbox_columns)]
        if (not self.destination.strip() or not self.operations
                or len(set(self.operations)) != len(self.operations)
                or not set(self.operations) <= set(OPERATIONS)
                or "record" not in context_keys or len(set(context_keys)) != len(context_keys)
                or any(not re.fullmatch(r"[a-z][a-z0-9_]*", name) for name in (*context_keys, *columns))
                or len(set(columns)) != len(columns) or len(set(assignments)) != len(assignments)):
            raise ValueError("Configuración CSV sintética inválida.")


def _safe_value(value: str, kind: str) -> str:
    pattern = {"code": CODE_PATTERN, "number": DECIMAL_PATTERN}.get(kind)
    if pattern and re.fullmatch(pattern, value):
        return value
    # Inspeccionar una proyección conservadora, pero escribir el valor original.
    normalized = unicodedata.normalize("NFKC", value)
    significant = next((char for char in normalized
                        if not char.isspace() and unicodedata.category(char) != "Cf"), "")
    if (significant in {"=", "+", "-", "@"} or value.startswith(("\t", "\r", "\n"))
            or any(unicodedata.category(char) in {"Cc", "Cs"} and char not in "\r\n\t" for char in value)):
        raise ExportBlocked("unsafe_csv_value")
    return value


def assignment_cells(reviewed: ReviewedSet, format: SyntheticFormat) -> dict[str, str]:
    """Comprueba que el formato puede representar el conjunto completo de REV."""
    if reviewed.review_version <= 0 or not reviewed.assignments:
        raise ExportBlocked("empty_reviewed_set")
    fields = {item[:-1]: item[-1] for item in (*format.scalar_columns, *format.checkbox_columns)}
    row = {}
    for assignment in reviewed.assignments:
        field = assignment["fieldId"]
        try:
            if assignment["kind"] == "checkbox":
                for option in assignment["options"]:
                    row[fields[field, option["optionCode"]]] = str(option["value"])
            else:
                value = assignment["value"]
                row[fields[field,]] = _safe_value(value["value"], value["kind"])
        except KeyError:
            raise ExportBlocked("unmapped_csv_assignment") from None

    return row


def render_csv(reviewed: ReviewedSet, format: SyntheticFormat, *, operation: str,
               context: dict[str, str], identity_confirmed: bool) -> bytes:
    """Recibe el conjunto vigente producido por REV y devuelve un encabezado y una fila."""
    assignments = assignment_cells(reviewed, format)
    if operation not in format.operations or not confirmed_context(
        context, (key for key, _ in format.context_columns), identity_confirmed,
    ):
        raise ExportBlocked("invalid_export_context")

    row = {column: _safe_value(context[key], "text") for key, column in format.context_columns}
    row.update(assignments)

    return _encode_csv((row.keys(), row.values()))


def _encode_csv(rows) -> bytes:
    content = io.StringIO(newline="")
    writer = csv.writer(content, delimiter=",", quotechar='"', lineterminator="\r\n")
    writer.writerows(rows)
    return content.getvalue().encode("utf-8")


def _research_cell(value: str, kind: str = "text") -> str:
    try:
        return _safe_value(value, kind)
    except ExportBlocked:
        return _safe_value("'" + value, "text")


def render_research_csv(automatic: AutomaticBase, review: ReviewSnapshot) -> bytes:
    def rows():
        yield ("variable", "valor", "codigo", "estado_revision", "estado_clinico", "alcance")
        for field, value, state, clinical_state, review_only, options in automatic.research_fields(review):
            suffix = (state, clinical_state, "solo_revision" if review_only else "investigacion")
            field = _research_cell(field)
            if value is None:
                yield (field, "", "", *suffix)
            elif value.kind == "checkbox":
                for code, option_state in value.data:
                    label = OPTION_LABELS[option_state] if option_state != "sin_determinar" else ""
                    yield (field, label, _research_cell(code, "code"), *suffix)
            elif value.kind == "code":
                yield (field, _research_cell(options[value.data]), _research_cell(value.data, "code"), *suffix)
            else:
                yield (field, _research_cell(value.data, value.kind), "", *suffix)

    return _encode_csv(rows())
