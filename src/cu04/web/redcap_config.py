"""Destino y procedimiento exclusivamente sintéticos, inyectados por el servidor."""

from collections.abc import Callable
from dataclasses import dataclass, field

from ..inc_context import confirmed_context
from ..incorporacion import CreateSource, UpdateSource
from ..redcap import CreationPolicy, Destination, FormTransport, Metadata, RowContext


def context_values(context: RowContext) -> dict[str, str]:
    values = {"record": context.record}
    if context.event is not None:
        values["event"] = context.event
    if context.instrument is not None:
        values["instrument"] = context.instrument
    if context.instance is not None:
        values["instance"] = str(context.instance)
    return values


@dataclass(frozen=True)
class SyntheticRedcapConfig:
    destination: Destination
    metadata: Metadata
    dictionary_ref: str
    contexts: tuple[RowContext, ...]
    transport: FormTransport = field(repr=False)
    overwrite: tuple[tuple[RowContext, frozenset[str]], ...] = field(default=(), repr=False)
    authorize: Callable[[str, RowContext], bool] = field(default=lambda _actor, _context: True, repr=False)

    creation: CreationPolicy | None = None
    authorize_creation: Callable[[str, RowContext, str], bool] = field(
        default=lambda _actor, _context, _identity: False, repr=False,
    )

    def resolve(self, context: dict[str, str], confirmed: bool) -> RowContext | None:
        for allowed in self.contexts:
            expected = context_values(allowed)
            if confirmed_context(context, expected, confirmed) and context == expected:
                return allowed
        return None

    def authorized(self, actor: str, context: RowContext) -> bool:
        try:
            return self.authorize(actor, context) is True
        except Exception:
            return False

    def resolve_creation(self, context: dict[str, str], confirmed: bool) -> RowContext | None:
        policy = self.creation
        keys = {"identity"}
        if not policy.auto_number:
            keys.add("record")
        if policy.event is not None:
            keys.add("event")
        if not confirmed_context(context, keys, confirmed) or context.get("event") != policy.event:
            return None
        return RowContext(context.get("record", ""), policy.event)

    def permits(self, source: UpdateSource) -> bool:
        if source.destination != self.destination or source.context is None:
            return False
        if isinstance(source, CreateSource):
            try:
                return (self.creation is not None and source.policy == self.creation
                        and self.authorize_creation(source.actor, source.context, source.identity) is True)
            except Exception:
                return False
        return source.context in self.contexts and self.authorized(source.actor, source.context)

    def context_fields(self) -> list[dict]:
        names = [set(context_values(context)) for context in self.contexts]
        return [{"key": key, "required": all(key in keys for keys in names)}
                for key in ("record", "event", "instrument", "instance")
                if any(key in keys for keys in names)]
