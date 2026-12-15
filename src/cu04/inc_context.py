"""Contrato común para un contexto de incorporación declarado por el operador."""

from collections.abc import Iterable


def confirmed_context(context: dict[str, str], keys: Iterable[str], confirmed: bool) -> bool:
    return (confirmed is True and context.keys() == set(keys)
            and all(isinstance(value, str) and value.strip() for value in context.values()))
