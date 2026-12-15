"""Lectura acotada y esquema estricto de comandos de revisión."""

import json
from typing import Annotated, Literal

from pydantic import Field, StrictInt, TypeAdapter
from starlette.requests import ClientDisconnect, Request

from .uploads import UploadSizeError, bounded_body
from ..contracts.documental import Modelo
from ..revision import Command, InvalidCommand

MAX_REVIEW_BODY = 65536


class ScalarInput(Modelo):
    kind: Literal["code", "number", "date_dmy", "text"]
    value: str


class CheckboxInput(Modelo):
    kind: Literal["checkbox"]
    options: dict[str, Literal["si", "no", "sin_determinar"]]


class BaseCommand(Modelo):
    fieldId: str
    expectedVersion: Annotated[StrictInt, Field(ge=0, le=2**53 - 1)]


class SimpleCommand(BaseCommand):
    kind: Literal["accept", "reject", "leave_empty", "undo"]


class SuggestionOrigin(Modelo):
    resultId: Annotated[str, Field(min_length=1)]
    mentionId: Annotated[str, Field(min_length=1)]


class CorrectCommand(BaseCommand):
    kind: Literal["correct"]
    value: Annotated[ScalarInput | CheckboxInput, Field(discriminator="kind")]
    suggestionOrigins: list[SuggestionOrigin] = Field(default_factory=list)


class ConfirmSuggestion(BaseCommand):
    kind: Literal["confirm_suggestion"]
    suggestionOrigin: SuggestionOrigin | None = None
    suggestionOrigins: Annotated[list[SuggestionOrigin], Field(min_length=1)] | None = None


_COMMAND = TypeAdapter(Annotated[SimpleCommand | CorrectCommand | ConfirmSuggestion, Field(discriminator="kind")])


class InvalidMediaType(ValueError):
    pass


def _unique_keys(pairs: list[tuple]) -> dict:
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Claves JSON duplicadas")
    return obj


def parse_json_model(body: bytes, adapter: TypeAdapter):
    data = json.loads(body.decode("utf-8"), object_pairs_hook=_unique_keys)
    parsed = adapter.validate_python(data)
    # Rechaza sustitutos Unicode aislados, incluso si llegaron como escapes JSON.
    parsed.model_dump_json()
    return parsed


def parse_command(body: bytes) -> Command:
    try:
        parsed = parse_json_model(body, _COMMAND)
    except (ValueError, RecursionError):
        raise InvalidCommand("El comando de revisión no cumple el esquema.") from None
    if isinstance(parsed, ConfirmSuggestion):
        individual, conjunto = parsed.suggestionOrigin, parsed.suggestionOrigins
        if (individual is None) == (conjunto is None):
            raise InvalidCommand("Identifica las sugerencias seleccionadas.")
        return Command(
            parsed.fieldId, parsed.expectedVersion, parsed.kind,
            suggestion_origin=(individual.resultId, individual.mentionId) if individual else None,
            suggestion_origins=tuple((item.resultId, item.mentionId) for item in conjunto or ()),
        )
    if isinstance(parsed, CorrectCommand):
        return Command(parsed.fieldId, parsed.expectedVersion, parsed.kind, parsed.value.model_dump(),
                       suggestion_origins=tuple((item.resultId, item.mentionId) for item in parsed.suggestionOrigins))
    return Command(parsed.fieldId, parsed.expectedVersion, parsed.kind)


async def read_command_body(request: Request, *, max_bytes: int = MAX_REVIEW_BODY) -> bytes:
    lengths = request.headers.getlist("content-length")
    if len(lengths) != 1 or "transfer-encoding" in request.headers:
        raise UploadSizeError
    declared = lengths[0]
    significant = declared.lstrip("0")
    if (not declared.isascii() or not declared.isdigit() or not 1 <= len(significant) <= len(str(max_bytes))
            or int(significant) > max_bytes):
        raise UploadSizeError
    content_types = request.headers.getlist("content-type")
    if len(content_types) != 1 or content_types[0].partition(";")[0].strip().lower() != "application/json":
        raise InvalidMediaType
    content = bytearray()
    try:
        async for part in bounded_body(request, int(significant)):
            content.extend(part)
    except ClientDisconnect:
        raise UploadSizeError from None
    return bytes(content)
