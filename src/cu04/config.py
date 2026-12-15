"""Configuración del piloto digital y del diccionario de preparación."""

import json
from hashlib import sha256
from pathlib import Path
from typing import Annotated, Literal
from unicodedata import normalize

from pydantic import Field, FiniteFloat, StringConstraints, TypeAdapter, ValidationError, model_validator

from .contracts.documental import Modelo
from .contracts.preparacion import TipoCampo
from .definiciones_lote import DefinicionesIncompatibles, componer_definiciones
from .evaluador_visibilidad import PATRON_ID_CAMPO, ErrorEvaluacion, parsear_condicion_simple, parsear_expresion


FIELDS = ("tipo_tumor1", "tipo_de_tratamiento1", "fecha_ultimo_seguimiento_l")
KINDS = ("dropdown", "checkbox", "date_dmy")


class ConfigError(ValueError):
    """Error de configuración sin valores de entrada en el diagnóstico."""


def _identificador_diagnostico(valor: str) -> str:
    return ascii(valor if len(valor) <= 80 else valor[:77] + "...")


CATEGORICOS = ("yesno", "radio", "dropdown", "checkbox")
_CLAVES_CAMPO_V1 = {
    "id", "kind", "rule_ref", "options", "matches", "prefix", "context_prefix", "visibility", "clinical_scope",
}
type Referencia = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


def _codigo_canonico(codigo: str) -> bool:
    try:
        return codigo == str(int(codigo))
    except (TypeError, ValueError):
        return False


class CodigoAusencia(Modelo):
    code: int
    rule_ref: Referencia


class ReglaIncorporacion(Modelo):
    rule_ref: Referencia
    expression: str | None = None
    additional_rule: Literal["condicional", "no_aplica"] = "condicional"
    allow_partial: bool = False

    @model_validator(mode="after")
    def comprobar_regla(self):
        if (self.additional_rule == "condicional") != (self.expression is not None):
            raise ValueError("La regla condicional requiere expresión y la declaración no aplica carece de ella")
        return self


class CampoRCP(Modelo):
    id: str
    kind: TipoCampo | None = None
    variable_id: Referencia | None = None
    rule_ref: Referencia | None = None
    options: dict[str, str] = Field(default_factory=dict)
    matches: dict[str, int] = Field(default_factory=dict)
    negated_matches: dict[str, int] = Field(default_factory=dict)
    clinical_scope: Referencia | None = None
    temporal_scope: str | None = None
    absence_codes: list[int] = Field(default_factory=list)
    absence: CodigoAusencia | None = None
    formula: str | None = None
    annotation: str | None = None
    unit: str | None = None
    minimum: int | FiniteFloat | None = None
    maximum: int | FiniteFloat | None = None
    precision: int | None = Field(default=None, ge=0)
    max_length: int | None = Field(default=None, ge=0)
    visibility: str | None = None
    visibility_ref: Referencia | None = None
    incorporation: ReglaIncorporacion | None = None
    omit_if_equal_to: Referencia | None = None
    review_only: bool = False

    @model_validator(mode="after")
    def comprobar_definicion(self):
        if not self.id.strip():
            raise ValueError("Falta el identificador de campo")
        if self.minimum is not None and self.maximum is not None and self.minimum > self.maximum:
            raise ValueError("Límites de rango invertidos")
        if any(not _codigo_canonico(codigo) for codigo in self.options):
            raise ValueError("Los códigos deben ser enteros en representación canónica")
        if self.incorporation and self.incorporation.allow_partial and self.kind != "checkbox":
            raise ValueError("La incorporación parcial solo se define para selecciones múltiples")
        self.matches = normalizar_correspondencias(self.matches)
        self.negated_matches = normalizar_correspondencias(self.negated_matches)
        if self.kind in CATEGORICOS and self.options:
            etiquetas = _etiquetas_canonicas(self.options)
            _comprobar_colisiones(etiquetas, self.matches)
            if self.kind == "checkbox":
                _comprobar_colisiones(etiquetas, self.negated_matches)
        return self

    def etiquetas_canonicas(self) -> dict[str, int]:
        if self.kind not in CATEGORICOS or not self.options:
            return {}
        return _etiquetas_canonicas(self.options)


def _etiquetas_canonicas(options: dict[str, str]) -> dict[str, int]:
    etiquetas: dict[str, int] = {}
    for codigo_texto, etiqueta in options.items():
        if not isinstance(etiqueta, str) or not etiqueta.strip():
            raise ValueError("Las etiquetas de las opciones deben ser texto no vacío")
        clave = normalizar_etiqueta(etiqueta)
        codigo = int(codigo_texto)
        if clave in etiquetas and etiquetas[clave] != codigo:
            raise ValueError("Correspondencia categórica ambigua")
        etiquetas[clave] = codigo
    return etiquetas


def _comprobar_colisiones(etiquetas: dict[str, int], correspondencias: dict[str, int]) -> None:
    for clave, codigo in correspondencias.items():
        if clave in etiquetas and etiquetas[clave] != codigo:
            raise ValueError("Correspondencia categórica ambigua")


def normalizar_etiqueta(valor: str) -> str:
    return normalize("NFC", normalize("NFC", valor.strip()).casefold())


def normalizar_correspondencias(mapa: dict[str, int]) -> dict[str, int]:
    normalizado = {}
    for valor, codigo in mapa.items():
        clave = normalizar_etiqueta(valor)
        if clave in normalizado and normalizado[clave] != codigo:
            raise ValueError("Correspondencia categórica ambigua")
        normalizado[clave] = codigo
    return normalizado


class DiccionarioRCP(Modelo):
    version: Literal[2]
    dictionary_ref: Referencia
    fields: list[CampoRCP]

    @model_validator(mode="after")
    def comprobar_seleccion(self):
        if len({campo.id for campo in self.fields}) != len(self.fields):
            raise ValueError("Campo seleccionado más de una vez")
        return self


def diccionario_rcp(configuracion: dict, *, field_ids: frozenset[str] | None = None) -> DiccionarioRCP:
    """Adapta las correspondencias ya publicadas del piloto a la entrada de RCP."""
    if not isinstance(configuracion, dict) or type(configuracion.get("version", 1)) is not int:
        raise ConfigError("Versión de configuración no admitida")
    datos = configuracion
    if "clinical" in configuracion:
        datos = {key: configuracion[key] for key in ("version", "dictionary_ref", "fields")}
        scopes = {variable["id"]: variable["clinical_scope"] for variable in configuracion["clinical"]}
        datos["fields"] = [
            {**campo, "clinical_scope": scopes.get(campo.get("variable_id"))}
            for campo in datos["fields"]
        ]
    if configuracion.get("version", 1) == 1:
        _validar_configuracion_v1(configuracion)
        campos = []
        for campo in configuracion["fields"]:
            if field_ids is not None and campo["id"] not in field_ids:
                continue
            definicion = {k: v for k, v in campo.items() if k in CampoRCP.model_fields}
            definicion["variable_id"] = campo["id"]
            definicion.pop("visibility", None)
            campos.append(definicion)
        datos = {"version": 2, "dictionary_ref": configuracion.get("dictionary_ref"), "fields": campos}

    try:
        return DiccionarioRCP.model_validate(datos)
    except ValidationError:
        raise ConfigError("El diccionario de preparación no tiene una definición válida") from None


def _validar_configuracion_v1(data: dict) -> None:
    fields = data.get("fields")
    if (not isinstance(fields, list) or not all(isinstance(item, dict) for item in fields)
            or [item.get("id") for item in fields] != list(FIELDS)):
        raise ConfigError("La configuración debe seleccionar exactamente los campos 309, 342 y 367")
    if not isinstance(data.get("dictionary_ref"), str) or not data["dictionary_ref"].strip():
        raise ConfigError("Falta la referencia del diccionario")
    for field, kind in zip(fields, KINDS, strict=True):
        if field.get("kind") != kind or not isinstance(field.get("rule_ref"), str) or not field["rule_ref"].strip():
            raise ConfigError("Falta una regla explícita o el tipo de un campo no coincide")
        visibilidad = field.get("visibility")
        if visibilidad is not None and not isinstance(visibilidad, str):
            raise ConfigError("La descripción de visibilidad debe ser texto")
        if ((visibilidad and ("[" in visibilidad or "]" in visibilidad))
                or "incorporation_rule" in field or (field.keys() & CampoRCP.model_fields.keys()) - _CLAVES_CAMPO_V1):
            raise ConfigError("Las reglas personalizadas requieren un diccionario RCP de versión 2")
        if kind in ("dropdown", "checkbox"):
            options, matches = field.get("options"), field.get("matches")
            if not isinstance(options, dict) or not isinstance(matches, dict) or not matches:
                raise ConfigError("Faltan opciones o correspondencias explícitas")
            if any(not _codigo_canonico(codigo) for codigo in options):
                raise ConfigError("Los códigos deben ser enteros en representación canónica")
            if any(not isinstance(etiqueta, str) or not etiqueta for etiqueta in options.values()):
                raise ConfigError("Las etiquetas de las opciones deben ser texto")
            if any(not isinstance(clave, str) or not clave for clave in matches):
                raise ConfigError("Las correspondencias necesitan una mención textual explícita")
            if any(type(code) is not int or str(code) not in options for code in matches.values()):
                raise ConfigError("Una correspondencia usa un código ajeno al campo")
        alcance = field.get("clinical_scope")
        if alcance is not None and (not isinstance(alcance, str) or not alcance.strip()):
            raise ConfigError("El alcance clínico debe ser texto")
        claves = {"date_dmy": ("prefix", "context_prefix", "visibility"), "dropdown": ("prefix",)}
        if not all(isinstance(field.get(key), str) and field[key].strip() for key in claves.get(kind, ())):
            raise ConfigError("Falta un criterio de extracción o la descripción de visibilidad")


class DefinicionLote(Modelo):
    id: Referencia
    reference: Referencia
    label: Referencia
    form: Referencia
    subject: Literal["paciente"]
    clinical_scope: Referencia
    sources: Referencia
    evidence: Referencia
    prefix: Referencia | None = None
    context_prefix: Referencia | None = None
    temporal_scope: Referencia | None = None
    complete_coverage: bool = False
    value_type: Literal["number", "integer", "string"] | None = None
    unit: Referencia | None = None


class Lote(Modelo):
    version: Literal[2]
    dictionary_ref: Referencia
    fields: Annotated[list[CampoRCP], Field(min_length=1)]
    clinical: Annotated[list[DefinicionLote], Field(min_length=1)]


class _MiembroJSONDuplicado(ValueError):
    """Se recibió dos veces la misma clave dentro de un objeto JSON."""


def _objeto_sin_duplicados(pares: list[tuple[str, object]]) -> dict[str, object]:
    objeto = {}
    for clave, valor in pares:
        if clave in objeto:
            raise _MiembroJSONDuplicado(clave)
        objeto[clave] = valor
    return objeto


def _leer_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_objeto_sin_duplicados)
    except _MiembroJSONDuplicado as error:
        archivo = _identificador_diagnostico(path.name)
        clave = _identificador_diagnostico(error.args[0])
        raise ConfigError(f"El archivo JSON {archivo} contiene una clave duplicada {clave}") from None
    except (OSError, UnicodeError, ValueError):
        raise ConfigError("No se pudo leer la configuración JSON") from None
    if not isinstance(data, dict) or type(data.get("version")) is not int:
        raise ConfigError("Versión de configuración no admitida")
    return data


def _validar_dependencias(campos: dict[str, CampoRCP]) -> None:
    referencias = {}
    for campo in campos.values():
        referencias[campo.id] = []
        if campo.omit_if_equal_to is not None:
            antecedente = campos.get(campo.omit_if_equal_to)
            if (campo.kind != "text" or antecedente is not None
                    and (antecedente.kind != "text" or antecedente.omit_if_equal_to is not None)):
                raise ConfigError("La comparación literal requiere dos campos de texto independientes")
            referencias[campo.id].append(campo.omit_if_equal_to)
        if campo.visibility is None:
            continue
        try:
            for parte in parsear_expresion(campo.visibility):
                tipo, antecedente, _, esperado, codigo = parsear_condicion_simple(parte)
                referencias[campo.id].append(antecedente)
                regla = campos.get(antecedente)
                if regla is None:
                    continue
                if (tipo == "casilla" and (regla.kind != "checkbox" or codigo not in regla.options)
                        or tipo == "comparacion" and regla.kind != "number"
                        or tipo == "igualdad" and (regla.kind == "checkbox"
                                                   or regla.options and esperado not in regla.options)):
                    raise ConfigError("Una dependencia es incompatible con el campo antecedente")
        except ErrorEvaluacion:
            raise ConfigError("La sintaxis de visibilidad no está soportada") from None
    pendientes = set(referencias)
    while pendientes:
        resueltas = {campo for campo in pendientes if pendientes.isdisjoint(referencias[campo])}
        if not resueltas:
            raise ConfigError("La configuración contiene dependencias circulares")
        pendientes -= resueltas


def _validar_atributos_campo(campo: CampoRCP) -> None:
    identificador = _identificador_diagnostico(campo.id)
    if not PATRON_ID_CAMPO.fullmatch(campo.id):
        raise ConfigError(f"El campo {identificador} tiene un identificador incompatible con las referencias")
    if campo.omit_if_equal_to is not None and not PATRON_ID_CAMPO.fullmatch(campo.omit_if_equal_to):
        raise ConfigError(f"El campo {identificador} tiene una referencia omit_if_equal_to no válida")

    atributos = {
        "formula": False,
        "clinical_scope": False,
        "visibility_ref": campo.visibility is not None,
        "max_length": campo.kind == "text",
        "absence": campo.kind in ("radio", "dropdown"),
    }
    atributos.update(dict.fromkeys(("unit", "minimum", "maximum", "precision"), campo.kind == "number"))
    for atributo, permitido in atributos.items():
        if not permitido and getattr(campo, atributo) is not None:
            detalle = " (declarar en clinical)" if atributo == "clinical_scope" else ""
            raise ConfigError(f"El campo {identificador} no admite el atributo {atributo}{detalle}")

    if campo.kind == "yesno":
        etiquetas = campo.etiquetas_canonicas()
        if (etiquetas != {"no": 0, "sí": 1} or campo.absence_codes
                or campo.matches.get("si", 1) != 1
                or set(campo.negated_matches.values()) - {0}
                or {"sí", "si"}.intersection(campo.negated_matches)):
            raise ConfigError(f"El campo {identificador} de tipo yesno requiere 0=No, 1=Sí y alias compatibles")


def _componer_lotes(datos: list[dict], piloto: dict | None, definiciones_piloto: list[DefinicionLote]) -> dict:
    if not datos:
        raise ConfigError("No se configuraron lotes")
    try:
        lotes = [Lote.model_validate(lote) for lote in datos]
        for lote in lotes:
            for campo in lote.fields:
                _validar_atributos_campo(campo)
        if piloto is not None:
            adaptado = _lote_piloto(piloto, definiciones_piloto)
            datos = [adaptado, *datos]
            lotes.insert(0, Lote.model_validate(adaptado))
    except ValidationError:
        raise ConfigError("La definición de un lote no es válida") from None
    definiciones = [variable for lote in lotes for variable in lote.clinical]
    variables = {variable.id: variable for variable in definiciones}
    reglas = [campo for lote in lotes for campo in lote.fields]
    campos = {campo.id: campo for campo in reglas}
    if (len(variables) != len(definiciones) or len(campos) != len(reglas)
            or len({lote.dictionary_ref for lote in lotes}) != len(lotes)):
        raise ConfigError("La configuración contiene identificadores duplicados")
    for campo in reglas:
        variable = variables.get(campo.variable_id)
        if (variable is None or campo.kind not in (*CATEGORICOS, "text", "number", "date_dmy")
                or campo.temporal_scope != variable.temporal_scope or campo.incorporation is not None
                or campo.annotation is not None
                or not campo.review_only and (not campo.rule_ref or campo.kind == "text" and campo.max_length is None)
                or campo.kind not in CATEGORICOS and (campo.options or campo.matches or campo.negated_matches
                                                      or campo.absence_codes or campo.absence is not None)):
            raise ConfigError("La definición clínica y la preparación experimental no son compatibles")
        if campo.kind in CATEGORICOS:
            reservados = set(campo.absence_codes)
            codigos = {int(code) for code in campo.options}
            if (not codigos or not reservados <= codigos
                    or campo.absence is not None and campo.absence.code not in reservados
                    or not (set(campo.matches.values()) | set(campo.negated_matches.values())) <= codigos - reservados):
                raise ConfigError("Faltan opciones o una correspondencia usa un código no permitido")
    _validar_dependencias(campos)
    huella = sha256(json.dumps(datos, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    configuracion = {
        "version": 2, "dictionary_ref": f"sha256:{huella}",
        "fields": [campo.model_dump(mode="json", exclude_none=True) for campo in reglas],
        "clinical": [variable.model_dump(mode="json") for variable in definiciones],
    }
    try:
        componer_definiciones(configuracion)
    except DefinicionesIncompatibles as error:
        primero, segundo = map(_identificador_diagnostico, error.campos)
        variable = _identificador_diagnostico(error.variable_id)
        raise ConfigError(f"Definiciones clínicas incompatibles para {variable} en {primero} y {segundo}") from None
    return configuracion


def _lote_piloto(piloto: dict, definiciones_clinicas: list[DefinicionLote]) -> dict:
    diccionario = diccionario_rcp(piloto)
    por_id = {variable.id: variable for variable in definiciones_clinicas}
    if len(por_id) != len(definiciones_clinicas) or por_id.keys() - {campo.id for campo in diccionario.fields}:
        raise ConfigError("Las definiciones clínicas de la base deben corresponder a campos distintos del piloto")
    definiciones = []
    for campo in piloto["fields"]:
        variable = por_id.get(campo["id"])
        if variable is not None:
            definiciones.append(variable.model_dump(mode="json", exclude_none=True))
            continue
        prefijo = campo.get("prefix")
        contexto = campo.get("context_prefix")
        alcance = campo.get("clinical_scope")
        if alcance is None:
            alcance = f"Recuperar el valor explícitamente vinculado a «{prefijo}»."
            if contexto is not None:
                alcance += f" Conservar «{contexto}» como contexto si falta ese vínculo."
        definiciones.append({
            "id": campo["id"], "reference": campo["rule_ref"],
            "label": campo["id"], "form": "Piloto sintético",
            "subject": "paciente", "clinical_scope": alcance,
            "prefix": prefijo, "context_prefix": contexto,
            "sources": "Bloques documentales de la ejecución.",
            "evidence": "Cita literal que vincule el valor con el hecho solicitado.",
        })
    return {**diccionario.model_dump(mode="json"), "clinical": definiciones}


def load_config(path: Path, *, piloto: dict | None = None, asistida: bool = False) -> dict:
    definiciones_piloto = []
    if path.is_dir():
        lotes = [_leer_json(fragmento) for fragmento in sorted(path.glob("*.json"))]
        base = path / "asistida" / "piloto.json"
        if asistida and piloto is not None and base.is_file():
            datos_base = _leer_json(base)
            if datos_base["version"] != 2:
                raise ConfigError("Versión de la base clínica asistida no admitida")
            try:
                definiciones_piloto = TypeAdapter(list[DefinicionLote]).validate_python(datos_base.get("clinical"))
            except ValidationError:
                raise ConfigError("La base clínica asistida no tiene una definición válida") from None
    else:
        data = _leer_json(path)
        if data["version"] == 1 and piloto is None:
            _validar_configuracion_v1(data)
            return data
        lotes = [data]
    return _componer_lotes(lotes, piloto, definiciones_piloto)
