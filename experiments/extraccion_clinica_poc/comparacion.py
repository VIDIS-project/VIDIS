"""Equivalencias explícitas para puntuar observaciones sintéticas."""

from datetime import date
from decimal import Decimal
import re

_MESES = "enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre diciembre".split()
_NUMERO = re.compile(r"[+-]?[0-9]+(?:[.,][0-9]+)?")


def numero(valor):
    if type(valor) in (int, float):
        decimal = Decimal(str(valor))
        return decimal if decimal.is_finite() else None
    if isinstance(valor, str) and _NUMERO.fullmatch(valor.strip()):
        return Decimal(valor.strip().replace(",", "."))
    return None


def fecha_documentada(expresion):
    if not expresion:
        return None
    texto = " ".join(expresion.casefold().split()).removeprefix("el ")
    literal = re.fullmatch(r"(?:(\d{1,2}) de )?([a-z]+) de (\d{4})", texto)
    if literal and literal[2] in _MESES:
        dia, mes, anio = literal[1], _MESES.index(literal[2]) + 1, literal[3]
    elif iso := re.fullmatch(r"(\d{4})(?:-(\d{2})(?:-(\d{2}))?)?", texto):
        anio, mes, dia = iso.groups()
    elif corta := re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{4})", texto):
        dia, mes, anio = corta.groups()
    else:
        return None
    try:
        validada = date(int(anio), int(mes or 1), int(dia or 1))
    except ValueError:
        return None
    precision = "dia" if dia else "mes" if mes else "anio"
    return precision, validada


def unidad_normalizada(unidad):
    texto = unidad.strip()
    if texto.casefold() in ("unidad", "unidades"):
        return "unidad"
    return texto
