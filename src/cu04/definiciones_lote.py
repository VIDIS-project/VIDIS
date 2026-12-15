"""Composición de definiciones de extracción de un catálogo normalizado."""

from .motor_extraccion import Definicion


class DefinicionesIncompatibles(ValueError):
    def __init__(self, variable_id: str, primer_campo: str, segundo_campo: str):
        super().__init__("Una variable tiene definiciones de extracción incompatibles")
        self.variable_id = variable_id
        self.campos = (primer_campo, segundo_campo)


def componer_definiciones(
    configuracion: dict, field_ids: frozenset[str] | None = None,
) -> tuple[Definicion, ...]:
    clinicas = {variable["id"]: variable for variable in configuracion["clinical"]}
    variables: dict[str, tuple[Definicion, str]] = {}
    for campo in configuracion["fields"]:
        campo_id = campo["id"]
        if field_ids is not None and campo_id not in field_ids:
            continue
        variable = clinicas[campo["variable_id"]]
        criterios = {clave: variable[clave] for clave in (
            "subject", "clinical_scope", "sources", "evidence", "prefix", "context_prefix", "value_type", "unit",
        ) if variable.get(clave) is not None}
        criterios.update({clave: campo[clave] for clave in (
            "kind", "matches", "options", "negated_matches", "absence_codes", "absence",
        ) if clave in campo})
        variable_id = variable["id"]
        definicion = Definicion(
            variable_id, variable["reference"], criterios, ambito_temporal=variable["temporal_scope"],
            requiere_cobertura_completa=variable["complete_coverage"],
        )
        anterior = variables.get(variable_id)
        if anterior is not None:
            if anterior[0] != definicion:
                raise DefinicionesIncompatibles(variable_id, anterior[1], campo_id)
        else:
            variables[variable_id] = (definicion, campo_id)

    return tuple(definicion for definicion, _ in variables.values())
