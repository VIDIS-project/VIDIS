"""Admisión multipart acotada para la carga local de PDF."""

from dataclasses import dataclass
import unicodedata

from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser
from python_multipart.multipart import parse_options_header
from starlette.requests import Request

MAX_FILES = 8
MAX_FILE_BYTES = 20 * 1024 * 1024
MAX_TOTAL_BYTES = 50 * 1024 * 1024
MAX_BODY_BYTES = MAX_TOTAL_BYTES + 64 * 1024
PAGES_PER_FILE = 50
PAGES_TOTAL = 100
UPLOAD_TIMEOUT = 30
RUN_TIMEOUT = 600


@dataclass(frozen=True, repr=False)
class UploadedPDF:
    filename: str
    data: bytes | None
    rejection: str | None = None


class UploadSizeError(ValueError):
    pass


class MemoryMultipart(MultiPartParser):
    # La carga acotada queda en RAM hasta que se admite una ejecución privada.
    spool_max_size = MAX_BODY_BYTES
    finished = False

    def on_end(self) -> None:
        self.finished = True


async def bounded_body(request: Request, length: int, maximum: int = MAX_BODY_BYTES):
    received = 0
    async for chunk in request.stream():
        received += len(chunk)
        if received > length or received > maximum:
            raise UploadSizeError
        yield chunk
    if received != length:
        raise UploadSizeError


async def validate_files(parts: list[UploadFile]) -> list[UploadedPDF]:
    if sum(part.size or 0 for part in parts) > MAX_TOTAL_BYTES:
        raise UploadSizeError
    documents = []
    for part in parts:
        name = (part.filename or "").replace("\\", "/").rsplit("/", 1)[-1]
        name = "".join(c for c in name if not unicodedata.category(c).startswith("C")).strip()
        filename = name[-200:] or "Archivo sin nombre"
        mime = (part.content_type or "").lower()
        reason = None
        if not name.lower().endswith(".pdf") or mime not in ("", "application/pdf", "application/octet-stream"):
            reason = "Formato incompatible con PDF"
        elif not part.size:
            reason = "PDF vacío"
        elif part.size > MAX_FILE_BYTES:
            reason = "El archivo supera el límite de 20 MiB"
        data = await part.read() if reason is None else None
        documents.append(UploadedPDF(filename, data, reason))
    return documents


MAX_NOTES = 4


class CollectionMultipart(MemoryMultipart):
    """Acota los campos antes de acumularlos y solo admite archivos en files."""

    def __init__(self, headers, stream, *, text_bytes, maximum):
        super().__init__(headers, stream, max_files=MAX_FILES, max_fields=1 + MAX_NOTES,
                         max_part_size=text_bytes)
        self.spool_max_size = maximum
        self.text_bytes = text_bytes
        self.notes_size = 0
        self.files_size = 0
        self.header_size = 0
        self.selection_size = 0
        self.names = []

    def on_header_field(self, data, start, end):
        self._count_header(end - start)
        super().on_header_field(data, start, end)

    def on_header_value(self, data, start, end):
        self._count_header(end - start)
        super().on_header_value(data, start, end)

    def _count_header(self, size):
        self.header_size += size
        if self.header_size > 64 * 1024:
            raise UploadSizeError

    def on_headers_finished(self):
        if sum(field == b"content-disposition" for field, _ in self._current_part.item_headers) != 1:
            raise MultiPartException("Invalid content disposition")
        disposition, options = parse_options_header(self._current_part.content_disposition)
        name = options.get(b"name")
        if (disposition != b"form-data" or name not in (b"selection", b"text", b"files")
                or (b"filename" in options) != (name == b"files")):
            raise MultiPartException("Invalid collection part")
        if bool(self.names) == (name == b"selection"):
            raise MultiPartException("Invalid collection metadata")
        limit = MAX_FILES if name == b"files" else MAX_NOTES
        if self.names.count(name) >= limit:
            raise UploadSizeError
        self.names.append(name)
        super().on_headers_finished()

    def on_part_data(self, data, start, end):
        size = end - start
        name = self.names[-1]
        if name == b"files":
            self.files_size += size
            if self.files_size > MAX_TOTAL_BYTES:
                raise UploadSizeError
        elif name == b"text":
            self.notes_size += size
            if self.notes_size > self.text_bytes:
                raise UploadSizeError
        else:
            self.selection_size += size
            if self.selection_size > 4096:
                raise UploadSizeError
        super().on_part_data(data, start, end)

    def on_part_end(self):
        if self._current_part.file is None:
            self.items.append((self._current_part.field_name, self._current_part.data.decode("utf-8")))
        else:
            super().on_part_end()
