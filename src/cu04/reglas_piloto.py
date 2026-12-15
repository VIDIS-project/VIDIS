"""Generación de propuestas por las tres reglas explícitas de la issue #17."""

from datetime import datetime

from .contracts.clinico import Mencion
from .contracts.documental import ReferenciaDocumental
from .motor_extraccion import EntradaMotor, PropuestaVariable, bloques_evaluables


def _mencion(documento_id, pagina, bloque, *, rol="candidato", valor=None, fecha=False, temporalidad=None, mention_id="M1"):
    return Mencion.model_validate({
        "id": mention_id, "rol": rol,
        "polaridad": "afirmada" if rol == "candidato" else "indeterminada",
        "sujeto": "paciente", "valor": valor, "temporalidad": temporalidad,
        "evidencias": [{
            "referencia": {"documento_id": documento_id, "pagina": pagina, "elemento_id": bloque.id},
            "fragmento": bloque.contenido,
            "aporta": ["mencion", "fecha_hecho"] if fecha else ["mencion"],
        }],
        **({"fecha_hecho": {"expresion": valor, "precision": "dia"}} if fecha else {}),
    })


def _proponer(variable, bloques, referencias):
    campo = variable.criterios
    menciones = []
    motivo = None

    for documento_id, pagina, bloque in bloques:
        texto = bloque.contenido.strip()

        def agregar(**datos):
            menciones.append(_mencion(documento_id, pagina, bloque,
                                      mention_id=f"M{len(menciones) + 1}", **datos))

        if campo["kind"] == "dropdown" and texto.casefold().startswith(campo["prefix"].casefold()):
            etiqueta = texto[len(campo["prefix"]):].strip().rstrip(".")
            codigo = campo["matches"].get(etiqueta.casefold())
            if codigo is not None:
                agregar(valor=campo["options"][str(codigo)])
                motivo = None
            else:
                agregar(rol="contextual")
                motivo = "La categoría no tiene correspondencia explícita"
        elif campo["kind"] == "checkbox":
            for frase, codigo in campo["matches"].items():
                if frase.casefold() in texto.casefold():
                    agregar(valor=campo["options"][str(codigo)], temporalidad="recibido")
        elif campo["kind"] == "date_dmy":
            if texto.casefold().startswith(campo["prefix"].casefold()):
                fecha = texto[len(campo["prefix"]):].strip().rstrip(".")
                try:
                    datetime.strptime(fecha, "%d/%m/%Y")
                except ValueError:
                    agregar(rol="contextual")
                    motivo = "Fecha de seguimiento inválida o imprecisa"
                else:
                    agregar(valor=fecha, fecha=True)
                    motivo = None
            elif texto.casefold().startswith(campo["context_prefix"].casefold()):
                agregar(rol="contextual")
                motivo = "Falta vínculo con el seguimiento de la primera línea"

    return PropuestaVariable(
        variable_id=variable.id, desenlace_busqueda="terminada",
        bloques_evaluados=referencias, menciones=menciones, motivo_contextual=motivo,
    )


class MotorReglasPiloto:
    def extraer(self, entrada: EntradaMotor) -> tuple[PropuestaVariable, ...]:
        bloques = list(bloques_evaluables(entrada.entrada))
        referencias = [ReferenciaDocumental(documento_id=d, pagina=p, elemento_id=b.id)
                       for d, p, b in bloques]
        return tuple(_proponer(variable, bloques, referencias) for variable in entrada.variables)
