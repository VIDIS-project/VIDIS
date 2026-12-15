import re
from collections.abc import Iterable
from datetime import date, datetime
from typing import Literal

from pydantic import Field, FiniteFloat, JsonValue, TypeAdapter

from ..evaluador_visibilidad import ValorCampo, evaluar_condicion_v2_0
from .clinico import FechaDocumentada, SalidaClinica, SalidaClinicaTexto, SalidaClinicaTextoAsistida, SalidaColeccion, referencias_evaluadas
from .documental import IntervaloTexto, Modelo
from .integridad_documental import ErrorIntegridad


type ValorPreparado = str | int | FiniteFloat | list[str | int]
type TipoCampo = Literal["yesno", "radio", "dropdown", "checkbox", "number", "date_dmy",
                         "calc", "descriptive", "text"]
type EstadoDependencia = Literal["cumplida", "incumplida", "no_evaluable"]


class OrigenClinico(Modelo):
    resultado_id: str
    mencion_id: str | None = None


class Dependencia(Modelo):
    tipo: Literal["visibilidad", "incorporacion"]
    regla_ref: str
    campo_origen_id: str
    estado: EstadoDependencia
    motivo: str | None = None


class Incorporacion(Modelo):
    estado: Literal["proponible", "excluida", "pendiente"]
    motivo: str | None = None
    regla_ref: str | None = None


class IncidenciaPreparacion(Modelo):
    tipo: Literal["definicion", "correspondencia", "validacion", "trazabilidad", "dependencia", "revision"]
    motivo: str


class _ResultadoCampoBase(Modelo):
    campo_id: str
    estado_preparacion: Literal["validado", "sin_dato", "incompatible", "pendiente", "no_es_campo_de_entrada"]
    incorporacion: Incorporacion
    diccionario_ref: str | None = None
    correspondencia_ref: str | None = None
    motivo_sin_correspondencia: str | None = None
    origenes: list[OrigenClinico] = Field(default_factory=list)
    valor_preparado: ValorPreparado | None = None
    validaciones_refs: list[str] = Field(default_factory=list)


class ResultadoCampo(_ResultadoCampoBase):
    dependencias: list[Dependencia] = Field(default_factory=list)
    incidencias: list[IncidenciaPreparacion] = Field(default_factory=list)


class SalidaPreparacion(Modelo):
    version_esquema: Literal["1"]
    clinica: SalidaClinica
    campos: list[ResultadoCampo]


class DependenciaV2(Modelo):
    tipo: Literal["visibilidad", "incorporacion"]
    regla_ref: str = Field(min_length=1)
    expresion: str
    estado: EstadoDependencia
    motivo: str = Field(min_length=1)
    valores_usados: dict[str, JsonValue]
    aplicabilidad: Literal["aplica", "no_aplica", "pendiente_de_determinar"] | None = None


class OpcionPreparada(Modelo):
    codigo: int
    nombre: str
    estado: Literal["marcada", "no_marcada", "indeterminada"]
    correspondencia_ref: str | None = None
    origenes: list[OrigenClinico] = Field(default_factory=list)


class IncorporacionV2(Incorporacion):
    regla_adicional: Literal["ausente", "no_aplica", "condicional"]


class ResultadoCampoV2(_ResultadoCampoBase):
    incorporacion: IncorporacionV2
    tipo_campo: TipoCampo | None
    dependencias: list[DependenciaV2] = Field(default_factory=list)
    incidencias: list[IncidenciaPreparacion] = Field(default_factory=list)
    opciones: list[OpcionPreparada] = Field(default_factory=list)
    admite_incorporacion_parcial: bool = False


class SalidaPreparacionV2(Modelo):
    version_esquema: Literal["2.0"]
    clinica: SalidaClinica
    campos: list[ResultadoCampoV2]


class SalidaPreparacionTexto(SalidaPreparacion):
    version_esquema: Literal["1.1"]
    clinica: SalidaClinicaTexto


class SalidaPreparacionTextoV2(SalidaPreparacionV2):
    version_esquema: Literal["2.1"]
    clinica: SalidaClinicaTexto


class SalidaPreparacionColeccion(SalidaPreparacion):
    version_esquema: Literal["1.2"]
    clinica: SalidaColeccion


class SalidaPreparacionColeccionV2(SalidaPreparacionV2):
    version_esquema: Literal["2.2"]
    clinica: SalidaColeccion


class SalidaPreparacionTextoAsistido(SalidaPreparacion):
    version_esquema: Literal["1.3"]
    clinica: SalidaClinicaTextoAsistida


class SalidaPreparacionTextoAsistidoV2(SalidaPreparacionV2):
    version_esquema: Literal["2.3"]
    clinica: SalidaClinicaTextoAsistida


type EntregaPreparacion = (SalidaPreparacion | SalidaPreparacionV2 | SalidaPreparacionTexto
                          | SalidaPreparacionTextoV2 | SalidaPreparacionColeccion | SalidaPreparacionColeccionV2
                          | SalidaPreparacionTextoAsistido | SalidaPreparacionTextoAsistidoV2)

_MODELOS = {
    "1": SalidaPreparacion, "2.0": SalidaPreparacionV2,
    "1.1": SalidaPreparacionTexto, "2.1": SalidaPreparacionTextoV2,
    "1.2": SalidaPreparacionColeccion, "2.2": SalidaPreparacionColeccionV2,
    "1.3": SalidaPreparacionTextoAsistido, "2.3": SalidaPreparacionTextoAsistidoV2,
}

_ESTADOS_CASILLA = {"marcada": True, "no_marcada": False, "indeterminada": None}
APLICABILIDAD_VISIBILIDAD = {"cumplida": "aplica", "incumplida": "no_aplica",
                            "no_evaluable": "pendiente_de_determinar"}
_OBJETO_JSON = TypeAdapter(dict[str, JsonValue])


def valor_evaluable(campo_id: str, tipo: TipoCampo, valor: ValorPreparado | None,
                    opciones: Iterable[tuple[int, str]]) -> ValorCampo:
    if tipo == "checkbox" and valor is not None:
        return ValorCampo(campo_id, tipo, {str(codigo): _ESTADOS_CASILLA[estado] for codigo, estado in opciones})
    return ValorCampo(campo_id, tipo, valor)


def fecha_dmy(valor: object) -> date:
    if not isinstance(valor, str) or not re.fullmatch(r"[0-9]{1,2}/[0-9]{1,2}/[0-9]{4}", valor):
        raise ValueError("La fecha requiere día, mes y año")
    try:
        return datetime.strptime(valor, "%d/%m/%Y").date()
    except ValueError:
        raise ValueError("La fecha no es válida en el calendario") from None


def fecha_coincide_con_hecho(fecha: date, hecho: FechaDocumentada | None) -> bool:
    if hecho is None:
        return True
    if hecho.precision != "dia":
        return False
    expresion = hecho.expresion
    try:
        if re.fullmatch(r"[0-9]{1,2}/[0-9]{1,2}/[0-9]{4}", expresion):
            return fecha_dmy(expresion) == fecha
        if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", expresion):
            return date.fromisoformat(expresion) == fecha
    except ValueError:
        return False
    return True  # La expresión literal puede estar en lenguaje natural.


def _comprobar_integridad(salida: EntregaPreparacion, entrada_cli: SalidaClinica) -> None:
    # RCP-001 §5.5 mantiene las evidencias y el contexto de CLI-001 durante la preparación.
    if salida.clinica != entrada_cli:
        raise ErrorIntegridad(("clinica",), "la información clínica no coincide con la entrada de CLI-001")

    resultados_cli = {resultado.id: resultado for resultado in entrada_cli.resultados}
    campos = {campo.campo_id: campo for campo in salida.campos}
    if len(campos) != len(salida.campos):
        raise ErrorIntegridad(("campos",), "identificador de campo duplicado")

    version_nueva = isinstance(salida, SalidaPreparacionV2)
    valores = {}
    if version_nueva:
        valores = {
            campo.campo_id: valor_evaluable(
                campo.campo_id, campo.tipo_campo, campo.valor_preparado if campo.estado_preparacion == "validado" else None,
                ((opcion.codigo, opcion.estado) for opcion in campo.opciones),
            )
            for campo in salida.campos if campo.tipo_campo is not None
        }
    for i, campo in enumerate(salida.campos):
        ruta = ("campos", i)
        validado = campo.estado_preparacion == "validado"
        if validado != (campo.valor_preparado is not None):
            raise ErrorIntegridad(ruta + ("valor_preparado",), "valor incompatible con el estado de preparación")
        if bool(campo.correspondencia_ref) == bool(campo.motivo_sin_correspondencia):
            raise ErrorIntegridad(ruta + ("correspondencia_ref",), "indique una regla o el motivo de su ausencia")
        if validado and not (campo.diccionario_ref and campo.correspondencia_ref and campo.origenes):
            raise ErrorIntegridad(ruta, "un valor validado requiere diccionario, correspondencia y origen clínico")
        if campo.estado_preparacion == "incompatible" and not any(
            incidencia.tipo == "validacion" for incidencia in campo.incidencias
        ):
            raise ErrorIntegridad(
                ruta + ("incidencias",), "falta una incidencia de validación para la incompatibilidad"
            )

        fecha = _comprobar_tipo_v2(campo, ruta) if isinstance(campo, ResultadoCampoV2) else None
        for j, origen in enumerate(campo.origenes):
            ruta_origen = ruta + ("origenes", j)
            resultado = resultados_cli.get(origen.resultado_id)
            if resultado is None:
                raise ErrorIntegridad(ruta_origen + ("resultado_id",), "resultado clínico inexistente")
            if origen.mencion_id is None:
                # RCP-001 §§5.3 y 5.5 permiten una ausencia con regla explícita y cobertura.
                if validado and (
                    resultado.estado != "no_encontrado" or not referencias_evaluadas(resultado.cobertura)
                    or (version_nueva and (resultado.seleccion_temporal_pendiente
                                           or resultado.cobertura.desenlace_busqueda != "terminada"
                                           or resultado.cobertura.incidencias))
                ):
                    raise ErrorIntegridad(ruta_origen + ("mencion_id",), "falta la mención de un valor validado")
                continue
            mencion = next((m for m in resultado.menciones if m.id == origen.mencion_id), None)
            if mencion is None:
                raise ErrorIntegridad(ruta_origen + ("mencion_id",), "mención clínica inexistente")
            if fecha is not None and not fecha_coincide_con_hecho(fecha, mencion.fecha_hecho):
                raise ErrorIntegridad(ruta_origen, "la fecha preparada discrepa de la fecha del hecho")
            if version_nueva and validado and (
                resultado.estado not in ("respaldado", "negacion_documentada")
                or resultado.seleccion_temporal_pendiente or mencion.rol != "candidato"
                or mencion.sujeto != "paciente" or mencion.polaridad not in ("afirmada", "negada")
            ):
                raise ErrorIntegridad(ruta_origen, "falta un candidato clínico aplicable para el valor validado")
            if validado and (
                not mencion.evidencias
                or any(
                    not isinstance(evidencia.referencia, IntervaloTexto)
                    and (not evidencia.referencia.documento_id
                         or evidencia.referencia.pagina is None
                         or not evidencia.referencia.elemento_id)
                    for evidencia in mencion.evidencias
                )
            ):
                raise ErrorIntegridad(
                    ruta_origen + ("mencion_id",), "falta evidencia localizable para el valor validado"
                )

        if isinstance(campo, ResultadoCampoV2):
            _comprobar_opciones(campo, resultados_cli, ruta)
            _comprobar_dependencias_v2(campo, valores, ruta)
        else:
            _comprobar_dependencias_v1(campo, campos, ruta)

        if campo.incorporacion.estado != "proponible" and not campo.incorporacion.motivo:
            raise ErrorIntegridad(ruta + ("incorporacion", "estado"), "falta el motivo de incorporación")
        if campo.incorporacion.estado == "excluida" and not campo.incorporacion.regla_ref:
            raise ErrorIntegridad(ruta + ("incorporacion", "regla_ref"), "exclusión sin regla explícita")


def _comprobar_dependencias_v1(campo: ResultadoCampo, campos: dict[str, ResultadoCampo], ruta: tuple) -> None:
    # La versión 1 conserva las comprobaciones publicadas por la PoC.
    for j, dependencia in enumerate(campo.dependencias):
        ruta_dependencia = ruta + ("dependencias", j)
        origen = campos.get(dependencia.campo_origen_id)
        if dependencia.estado == "no_evaluable":
            if not dependencia.motivo:
                raise ErrorIntegridad(
                    ruta_dependencia + ("motivo",), "falta el motivo de la dependencia no evaluable"
                )
        elif origen is None or origen.estado_preparacion != "validado":
            raise ErrorIntegridad(ruta_dependencia + ("estado",), "dependencia sin valor de origen validado")

    incorporacion = campo.incorporacion
    ruta_incorporacion = ruta + ("incorporacion",)
    dependencias_incorporacion = [d for d in campo.dependencias if d.tipo == "incorporacion"]
    if incorporacion.estado != "excluida" and any(d.estado == "incumplida" for d in dependencias_incorporacion):
        raise ErrorIntegridad(
            ruta_incorporacion + ("estado",), "una dependencia de incorporación incumplida exige exclusión"
        )
    if incorporacion.estado == "proponible":
        if campo.estado_preparacion != "validado" or any(d.estado == "no_evaluable" for d in campo.dependencias):
            raise ErrorIntegridad(
                ruta_incorporacion + ("estado",), "incorporación sin validación o con dependencia pendiente"
            )
        if not (incorporacion.regla_ref or dependencias_incorporacion) and any(
            d.tipo == "visibilidad" and d.estado == "incumplida" for d in campo.dependencias
        ):
            raise ErrorIntegridad(
                ruta_incorporacion + ("estado",), "visibilidad incumplida sin regla de incorporación"
            )


def _comprobar_tipo_v2(campo: ResultadoCampoV2, ruta: tuple) -> date | None:
    if campo.tipo_campo is None and campo.estado_preparacion != "pendiente":
        raise ErrorIntegridad(ruta + ("tipo_campo",), "un campo sin tipo requiere una definición pendiente")
    no_asignable = campo.tipo_campo in ("calc", "descriptive")
    if no_asignable != (campo.estado_preparacion == "no_es_campo_de_entrada"):
        raise ErrorIntegridad(ruta + ("estado_preparacion",), "estado incompatible con el tipo de campo")
    if campo.estado_preparacion != "validado":
        return None
    tipos = {"checkbox": (list,), "number": (int, float), "date_dmy": (str,), "text": (str,),
             "dropdown": (int,), "radio": (int,), "yesno": (int,)}
    if type(campo.valor_preparado) not in tipos[campo.tipo_campo]:
        raise ErrorIntegridad(ruta + ("valor_preparado",), "valor incompatible con el tipo de campo")
    if campo.tipo_campo == "date_dmy":
        try:
            return fecha_dmy(campo.valor_preparado)
        except ValueError as error:
            raise ErrorIntegridad(ruta + ("valor_preparado",), str(error)) from None
    return None


def _comprobar_opciones(campo: ResultadoCampoV2, resultados_cli: dict, ruta: tuple) -> None:
    if campo.tipo_campo != "checkbox":
        if campo.opciones or isinstance(campo.valor_preparado, list):
            raise ErrorIntegridad(ruta + ("opciones",), "las opciones múltiples requieren un checkbox")
        return

    codigos = set()
    marcados = []
    origenes_opciones = set()
    for i, opcion in enumerate(campo.opciones):
        ruta_opcion = ruta + ("opciones", i)
        if opcion.codigo in codigos or opcion.nombre != f"{campo.campo_id}___{opcion.codigo}":
            raise ErrorIntegridad(ruta_opcion, "código duplicado o nombre de opción incompatible")
        codigos.add(opcion.codigo)
        if opcion.estado == "indeterminada":
            if opcion.origenes or opcion.correspondencia_ref is not None:
                raise ErrorIntegridad(ruta_opcion, "una opción indeterminada carece de asignación")
            continue
        if (campo.estado_preparacion != "validado" or not opcion.origenes or not opcion.correspondencia_ref):
            raise ErrorIntegridad(ruta_opcion, "la opción determinada requiere validación, origen y regla")
        if opcion.correspondencia_ref != campo.correspondencia_ref:
            raise ErrorIntegridad(ruta_opcion + ("correspondencia_ref",),
                                  "la correspondencia de la opción difiere de la del campo")

        polaridad = "afirmada" if opcion.estado == "marcada" else "negada"
        for origen in opcion.origenes:
            resultado = resultados_cli.get(origen.resultado_id)
            mencion = next((m for m in resultado.menciones if m.id == origen.mencion_id), None) if resultado else None
            if (mencion is None or origen not in campo.origenes or mencion.rol != "candidato"
                    or mencion.sujeto != "paciente" or mencion.polaridad != polaridad):
                raise ErrorIntegridad(
                    ruta_opcion + ("origenes",), "la opción carece de una mención con la polaridad declarada"
                )
            clave_origen = (origen.resultado_id, origen.mencion_id)
            if clave_origen in origenes_opciones:
                raise ErrorIntegridad(ruta_opcion + ("origenes",), "origen de casilla duplicado")
            origenes_opciones.add(clave_origen)
        if opcion.estado == "marcada":
            marcados.append(opcion.codigo)
    if campo.estado_preparacion == "validado" and (
        not origenes_opciones or campo.valor_preparado != sorted(marcados)
        or origenes_opciones != {(o.resultado_id, o.mencion_id) for o in campo.origenes}
    ):
        raise ErrorIntegridad(ruta + ("opciones",), "el valor preparado no coincide con sus opciones y orígenes")


def _comprobar_dependencias_v2(campo: ResultadoCampoV2, valores: dict[str, ValorCampo], ruta: tuple) -> None:
    tipos = set()
    dependencia_inc = None
    for i, dependencia in enumerate(campo.dependencias):
        ruta_dependencia = ruta + ("dependencias", i)
        if dependencia.tipo in tipos:
            raise ErrorIntegridad(ruta_dependencia + ("tipo",), "dependencia duplicada")
        tipos.add(dependencia.tipo)
        evaluacion = evaluar_condicion_v2_0(dependencia.expresion, valores)
        if (dependencia.estado != evaluacion.estado.value
                or dependencia.valores_usados != evaluacion.valores_usados):
            raise ErrorIntegridad(ruta_dependencia, "la traza no coincide con la evaluación de valores preparados")
        aplicabilidad = APLICABILIDAD_VISIBILIDAD[dependencia.estado] if dependencia.tipo == "visibilidad" else None
        if dependencia.aplicabilidad != aplicabilidad:
            raise ErrorIntegridad(ruta_dependencia + ("aplicabilidad",), "aplicabilidad incompatible con la condición")
        if dependencia.tipo == "incorporacion":
            dependencia_inc = dependencia

    incorporacion = campo.incorporacion
    ruta_incorporacion = ruta + ("incorporacion", "estado")
    if dependencia_inc and dependencia_inc.regla_ref != incorporacion.regla_ref:
        raise ErrorIntegridad(ruta_incorporacion, "la incorporación remite a una regla distinta de la evaluada")
    tiene_referencia = bool(incorporacion.regla_ref and incorporacion.regla_ref.strip())
    referencia_valida = incorporacion.regla_ref is None if incorporacion.regla_adicional == "ausente" else tiene_referencia
    tiene_condicion = incorporacion.regla_adicional == "condicional"
    if not referencia_valida or tiene_condicion != (dependencia_inc is not None):
        raise ErrorIntegridad(ruta_incorporacion, "la referencia y la dependencia no corresponden a la configuración")
    if campo.admite_incorporacion_parcial and (campo.tipo_campo != "checkbox" or not tiene_referencia):
        raise ErrorIntegridad(ruta_incorporacion, "la selección parcial requiere una regla de incorporación")

    estado_regla = dependencia_inc.estado if dependencia_inc else None
    if (incorporacion.estado == "excluida") != (estado_regla == "incumplida"):
        raise ErrorIntegridad(ruta_incorporacion, "la exclusión requiere una regla explícita incumplida")
    if incorporacion.estado == "proponible":
        autorizada = estado_regla == "cumplida" or incorporacion.regla_adicional == "no_aplica"
        if campo.estado_preparacion != "validado" or not autorizada:
            raise ErrorIntegridad(ruta_incorporacion, "incorporación sin valor validado o autorización evaluada")
        if not campo.admite_incorporacion_parcial and any(o.estado == "indeterminada" for o in campo.opciones):
            raise ErrorIntegridad(ruta_incorporacion, "incorporación parcial sin autorización expresa")


def _datos_sin_instancias(datos: object) -> object:
    # Las instancias pueden haber cambiado desde su construcción, también dentro de una carga.
    if isinstance(datos, Modelo):
        datos = vars(datos)
    if isinstance(datos, dict):
        return {clave: _datos_sin_instancias(valor) for clave, valor in datos.items()}
    if isinstance(datos, list):
        return [_datos_sin_instancias(valor) for valor in datos]
    return datos


def deserializar_datos(datos: object, entrada_cli: SalidaClinica) -> EntregaPreparacion:
    """Comprueba estructura y coherencia interna. La versión 2.0 requiere verificación en RCP."""
    datos = _datos_sin_instancias(datos)
    version = datos.get("version_esquema") if isinstance(datos, dict) else None
    modelo = _MODELOS.get(version) if isinstance(version, str) else None
    salida = (modelo or SalidaPreparacion).model_validate(datos)
    _comprobar_integridad(salida, entrada_cli)
    return salida


def comprobar_integridad(salida: EntregaPreparacion, entrada_cli: SalidaClinica) -> None:
    """Comprueba la coherencia interna y las referencias a CLI."""
    deserializar_datos(salida, entrada_cli)


def deserializar_json(datos: str, entrada_cli: SalidaClinica) -> EntregaPreparacion:
    return deserializar_datos(_OBJETO_JSON.validate_json(datos), entrada_cli)


def desde_datos(datos: object, entrada_cli: SalidaClinica) -> SalidaPreparacion:
    """Lee la entrega histórica v1. Para consumir 2.0 se necesita verificar_preparacion."""
    if isinstance(datos, SalidaPreparacionV2) or (isinstance(datos, dict) and datos.get("version_esquema") == "2.0"):
        raise ErrorIntegridad(("version_esquema",), "use rcp.verificar_preparacion para consumir una entrega 2.0")
    salida = SalidaPreparacion.model_validate(_datos_sin_instancias(datos))
    _comprobar_integridad(salida, entrada_cli)
    return salida


def desde_json(datos: str, entrada_cli: SalidaClinica) -> SalidaPreparacion:
    return desde_datos(_OBJETO_JSON.validate_json(datos), entrada_cli)


def a_json(salida: EntregaPreparacion) -> str:
    return salida.model_dump_json()
