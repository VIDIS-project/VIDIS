"""Conecta motores de producción al evaluador sintético de #30."""

from dataclasses import asdict, dataclass

from experiments.formato_intermedio_poc.cli_rcp import modelo_dataclasses
from src.cu04.cli import extraer_con_motor
from src.cu04.contracts import documental
from src.cu04.motor_extraccion import Definicion, MotorExtraccion
from src.cu04.procedencia_llm import ErrorProcedenciaSintetica, acreditar_catalogo

from .contrato import EntradaMotor, SalidaMotor
from .motores import salida_bloqueada


@dataclass(frozen=True)
class AdaptadorMotorIntegrado:
    nombre: str
    motor: MotorExtraccion

    def extraer(self, entrada: EntradaMotor) -> SalidaMotor:
        if entrada.entrada.estado_global == "entrada_no_admitida":
            return salida_bloqueada(self.nombre, "La entrada documental no fue admitida por DOC-001")
        if entrada.variables is None:
            return salida_bloqueada(self.nombre, "No se proporcionó la selección de variables")

        documento = documental.desde_datos(asdict(entrada.entrada))
        definiciones = tuple(
            Definicion(
                id=variable.id, referencia=variable.id,
                criterios={
                    "descripcion": variable.descripcion,
                    "terminos": variable.terminos,
                    "abreviaturas": variable.abreviaturas,
                    **{k: v for k, v in (("value_type", variable.value_type), ("unit", variable.unit))
                       if v is not None},
                },
                ambito_temporal=variable.ambito_temporal, exige_valor=variable.exige_valor,
            )
            for variable in entrada.variables
        )
        diagnosticos = []
        try:
            salida = extraer_con_motor(
                documento, definiciones, self.motor, huella_catalogo=acreditar_catalogo(documento),
                diagnosticar=lambda ordinal, codigo: diagnosticos.append((ordinal, codigo)),
            )
        except ErrorProcedenciaSintetica:
            return salida_bloqueada(self.nombre, "La solicitud no está habilitada para inferencia sintética.")
        clinica = modelo_dataclasses.desde_datos(salida.model_dump(exclude={"resultados": {"__all__": {"pistas_revision"}}}), entrada.entrada)
        return SalidaMotor(self.nombre, "ejecutado", tuple(clinica.resultados),
                           diagnosticos=tuple(diagnosticos))
