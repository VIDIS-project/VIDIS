"""Texto y propuestas sintéticas para el doble local de la fila 459."""

from dataclasses import dataclass

CAMPO = "fenotipo_dpyd"


@dataclass(frozen=True)
class Mencion:
    cita: str
    valor: str | None = None
    rol: str = "contextual"
    polaridad: str = "afirmada"
    sujeto: str = "paciente"

    def propuesta(self, identificador, referencia, *, cita_inventada=False):
        return {
            "id": identificador, "rol": self.rol, "sujeto": self.sujeto,
            "polaridad": self.polaridad, "valor": self.valor,
            "evidencias": [{
                "referencia": referencia,
                "fragmento": "Fenotipo DPYD: dato inventado" if cita_inventada else self.cita,
                "aporta": ["mencion"],
            }],
        }


EXPLICITO = Mencion("Fenotipo DPYD: metabolizador intermedio", "metabolizador intermedio", "candidato")
DISCORDANTE = Mencion("Fenotipo DPYD: metabolizador pobre", "metabolizador pobre", "candidato")
SIN_FENOTIPO = (
    Mencion("Genotipo DPYD: variante A/B."),
    Mencion("Puntuación de actividad DPYD: 1."),
    Mencion("DPYD: ausencia de variantes."),
    Mencion("Uracilo: 19 ng/mL. Concentración de fármaco: 3 mg/L."),
)
SOSPECHA = Mencion("Sospecha de fenotipo DPYD: metabolizador intermedio",
                   "metabolizador intermedio", polaridad="sospechada")
FAMILIAR = Mencion("Fenotipo DPYD de la madre: metabolizador intermedio",
                   "metabolizador intermedio", sujeto="familiar")
AMBITO_INCIERTO = Mencion("Fenotipo DPYD: metabolizador intermedio (informe sin sujeto identificado)",
                          "metabolizador intermedio", sujeto="no_determinado")
