"""Catálogo cerrado de incidencias clínicas para el registro y la interfaz."""

from enum import StrEnum


class Codigo(StrEnum):
    MODELO_VARIABLE = "modelo_variable_distinta"
    FORMATO = "formato_respuesta_invalido"
    CATEGORIA = "formato_mencion_categorica"
    COBERTURA_REFERENCIA = "cobertura_referencia_no_enviada"
    COBERTURA_REGION = "cobertura_region_no_admitida"
    COBERTURA_SOLAPADA = "cobertura_solapada"
    COBERTURA_INCOMPLETA = "cobertura_incompleta"
    COBERTURA_ASISTIDA = "cobertura_no_acreditada_asistida"
    EVIDENCIA_REFERENCIA = "evidencia_referencia_no_examinada"
    PISTA_REFERENCIA = "sugerencia_bloque_no_resuelto"
    CITA_AMBIGUA = "cita_posicion_ambigua"
    CITA_INTERVALO = "cita_intervalo_invalido"
    SUJETO = "evidencia_sujeto_incompatible"
    CITA = "cita_no_literal"
    MENCION = "evidencia_mencion_ausente"
    FECHA = "evidencia_fecha_ausente"
    DUPLICADA = "mencion_duplicada"
    RELACION_EXTREMO = "relacion_extremo_inexistente"
    RELACION_REFLEXIVA = "relacion_extremos_iguales"
    INTEGRIDAD = "integridad_resultado_invalido"
    LOTE = "integridad_lote_incompatible"
    EJECUCION = "ejecucion_clinica_fallida"
    INFERENCIA = "ejecucion_inferencia_fallida"
    TIMEOUT = "ollama_timeout"
    NO_DISPONIBLE = "ollama_unavailable"
    MODELO_AUSENTE = "ollama_model_missing"
    NO_SOPORTADO = "ollama_unsupported"
    RESPUESTA_RUNTIME = "ollama_response_invalid"
    NUBE_ACTIVA = "ollama_cloud_enabled"
    NUBE_SIN_VERIFICAR = "ollama_cloud_unverified"


MENSAJES = {
    Codigo.MODELO_VARIABLE: "El modelo devolvió una variable distinta de la solicitada.",
    Codigo.FORMATO: "La respuesta estructurada es incompleta o inválida.",
    Codigo.CATEGORIA: "La respuesta es incompleta por incumplimiento del formato categórico.",
    Codigo.COBERTURA_REFERENCIA: "La cobertura incluye un bloque fuera de la solicitud.",
    Codigo.COBERTURA_REGION: "La cobertura incluye una región en una referencia de bloque.",
    Codigo.COBERTURA_SOLAPADA: "Un bloque figura como examinado completa y parcialmente.",
    Codigo.COBERTURA_INCOMPLETA: "La búsqueda no completó la cobertura prevista.",
    Codigo.COBERTURA_ASISTIDA: "La búsqueda asistida propone valores sin acreditar cobertura completa.",
    Codigo.EVIDENCIA_REFERENCIA: "Una evidencia apunta fuera de los bloques examinados.",
    Codigo.PISTA_REFERENCIA: "Una sugerencia incluye una ubicación que no se pudo resolver.",
    Codigo.CITA_AMBIGUA: "La cita se repite y no dispone de una posición verificable.",
    Codigo.CITA_INTERVALO: "La cita no coincide con la posición indicada.",
    Codigo.SUJETO: "La ubicación citada corresponde a un familiar.",
    Codigo.CITA: "Una cita no coincide literalmente con su bloque.",
    Codigo.MENCION: "Falta evidencia que sustente la mención.",
    Codigo.FECHA: "Falta evidencia que sustente la fecha del hecho.",
    Codigo.DUPLICADA: "La propuesta repite un identificador de mención.",
    Codigo.RELACION_EXTREMO: "Una relación apunta a una mención inexistente o rechazada.",
    Codigo.RELACION_REFLEXIVA: "Una relación apunta dos veces a la misma mención.",
    Codigo.INTEGRIDAD: "El resultado no supera la validación clínica.",
    Codigo.LOTE: "Las propuestas no corresponden a la selección clínica.",
    Codigo.EJECUCION: "No se pudo completar la ejecución clínica.",
    Codigo.INFERENCIA: "Falló el cliente de inferencia.",
    Codigo.TIMEOUT: "El runtime local superó el tiempo de espera de inferencia.",
    Codigo.NO_DISPONIBLE: "El runtime local dejó de estar disponible.",
    Codigo.MODELO_AUSENTE: "El modelo seleccionado dejó de estar disponible.",
    Codigo.NO_SOPORTADO: "El runtime o el modelo rechazó la inferencia estructurada.",
    Codigo.RESPUESTA_RUNTIME: "El runtime devolvió una respuesta inválida.",
    Codigo.NUBE_ACTIVA: "Ollama tiene la nube activada. Desactívala en el daemon para continuar.",
    Codigo.NUBE_SIN_VERIFICAR: "No se pudo verificar que Ollama tenga la nube desactivada.",
}
