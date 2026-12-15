"""Cliente Ollama restringido al daemon local de escritorio."""

import json
import re
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass
from http.client import HTTPConnection, HTTPException

from .adaptador_llm import ConfiguracionLLM, ErrorInferencia, RespuestaInferencia, SolicitudInferencia

type TransporteOllama = Callable[[str, dict | None, float], dict]
MODELO = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,199}")
_MAX_RESPUESTA = 2 * 1024 * 1024
_MENSAJES = {
    "ollama_unavailable": "Ollama no está disponible en el entorno local.",
    "ollama_model_missing": "Selecciona un modelo Ollama instalado en Ajustes.",
    "ollama_unsupported": "Ollama o el modelo seleccionado no admite la inferencia local requerida.",
    "ollama_cloud_enabled": "Ollama tiene la nube activada. Desactívala en el daemon para continuar.",
    "ollama_cloud_unverified": "No se pudo verificar que Ollama tenga la nube desactivada. Revisa GET /api/status o actualiza Ollama.",
    "ollama_timeout": "Ollama superó el tiempo de espera de inferencia.",
    "ollama_response_invalid": "Ollama devolvió una respuesta inválida.",
}


class ErrorOllama(ErrorInferencia):
    def __init__(self, codigo: str):
        self.codigo = codigo
        super().__init__(_MENSAJES[codigo])


def _transportar(path: str, payload: dict | None, timeout: float) -> dict:
    try:
        # HTTPConnection conecta directamente y no sigue Location ni lee proxies del entorno.
        with closing(HTTPConnection("127.0.0.1", 11434, timeout=timeout)) as conexion:
            body = json.dumps(payload).encode() if payload is not None else None
            conexion.request("GET" if body is None else "POST", path, body=body,
                             headers={"Content-Type": "application/json"} if body else {})
            respuesta = conexion.getresponse()
            if respuesta.status == 404 and path == "/api/chat":
                raise ErrorOllama("ollama_model_missing")
            if respuesta.status in (400, 404, 405, 422, 501) or 300 <= respuesta.status < 400:
                raise ErrorOllama("ollama_unsupported")
            if respuesta.status != 200:
                raise ErrorOllama("ollama_unavailable")
            datos = respuesta.read(_MAX_RESPUESTA + 1)
    except TimeoutError:
        raise ErrorOllama("ollama_timeout") from None
    except (OSError, HTTPException):
        raise ErrorOllama("ollama_unavailable") from None
    if len(datos) > _MAX_RESPUESTA:
        raise ErrorOllama("ollama_response_invalid")
    try:
        respuesta_json = json.loads(datos)
    except (ValueError, RecursionError):
        raise ErrorOllama("ollama_response_invalid") from None
    if not isinstance(respuesta_json, dict):
        raise ErrorOllama("ollama_response_invalid")
    return respuesta_json


def _remoto(datos: dict) -> bool:
    return any(datos.get(clave) for clave in ("remote_host", "remote_model"))


def modelo_local(nombre: str) -> bool:
    return bool(MODELO.fullmatch(nombre)) and not nombre.lower().endswith(("-cloud", ":cloud"))


@dataclass(frozen=True)
class ClienteOllama:
    transportar: TransporteOllama = _transportar
    retencion_segundos: int = 300

    def __post_init__(self):
        if type(self.retencion_segundos) is not int or self.retencion_segundos < 0:
            raise ValueError("La retención de Ollama debe expresarse en segundos no negativos")

    def comprobar_nube_desactivada(self) -> None:
        # El cliente Go oficial usa este endpoint del daemon, no el de la app de escritorio.
        try:
            estado = self.transportar("/api/status", None, 2)
        except ErrorOllama:
            raise ErrorOllama("ollama_cloud_unverified") from None
        cloud = estado.get("cloud") if isinstance(estado, dict) and not estado.get("error") else None
        disabled = cloud.get("disabled") if isinstance(cloud, dict) else None
        if disabled is False:
            raise ErrorOllama("ollama_cloud_enabled")
        if disabled is not True:
            raise ErrorOllama("ollama_cloud_unverified")

    def modelos(self) -> list[str]:
        datos = self.transportar("/api/tags", None, 2).get("models")
        if not isinstance(datos, list):
            raise ErrorOllama("ollama_response_invalid")
        modelos = set()
        for item in datos:
            if not isinstance(item, dict):
                raise ErrorOllama("ollama_response_invalid")
            nombre = item.get("name") or item.get("model")
            if isinstance(nombre, str) and modelo_local(nombre) and not _remoto(item):
                modelos.add(nombre)
        return sorted(modelos)

    def comprobar_modelo(self, modelo: str, *, instalados: list[str] | None = None) -> bool:
        if not modelo:
            raise ErrorOllama("ollama_model_missing")
        if not modelo_local(modelo):
            raise ErrorOllama("ollama_unsupported")
        if modelo not in (self.modelos() if instalados is None else instalados):
            raise ErrorOllama("ollama_model_missing")
        detalles = self.transportar("/api/show", {"model": modelo}, 3)
        capacidades = detalles.get("capabilities")
        if _remoto(detalles) or not isinstance(capacidades, list) or "completion" not in capacidades:
            raise ErrorOllama("ollama_unsupported")
        self.comprobar_nube_desactivada()
        return "thinking" in capacidades

    def inferir(self, solicitud: SolicitudInferencia, config: ConfiguracionLLM, /) -> RespuestaInferencia:
        # Revalidar cada envío por si el modelo fue sustituido tras iniciar la ejecución.
        pensar = self.comprobar_modelo(config.modelo)
        resultado = self.transportar("/api/chat", {
            "model": config.modelo, "stream": False, "format": solicitud.esquema_json,
            "truncate": False, "shift": False,
            **({"think": False} if pensar else {}),
            "messages": [
                {"role": "system", "content": solicitud.instrucciones},
                {"role": "user", "content": solicitud.datos_json},
            ],
            "options": {"temperature": 0, "num_ctx": config.max_tokens_contexto, "num_predict": config.max_tokens_salida},
            "keep_alive": self.retencion_segundos,
        }, config.timeout_segundos)
        mensaje = resultado.get("message")
        if _remoto(resultado) or resultado.get("error") or not isinstance(mensaje, dict):
            raise ErrorOllama("ollama_response_invalid")
        contenido = mensaje.get("content")
        if not isinstance(contenido, str):
            raise ErrorOllama("ollama_response_invalid")
        motivo = resultado.get("done_reason")
        tokens = {"tokens_entrada": resultado.get("prompt_eval_count"), "tokens_salida": resultado.get("eval_count")}
        if motivo == "length":
            return RespuestaInferencia(contenido, "truncada", **tokens, limite="salida")
        if motivo == "stop" and resultado.get("done") is True:
            # Una entrada que saturó la ventana tampoco acredita la búsqueda completa.
            usados = resultado.get("prompt_eval_count", 0)
            if type(usados) is int and usados >= config.max_tokens_contexto:
                return RespuestaInferencia(contenido, "truncada", **tokens, limite="contexto")
            return RespuestaInferencia(contenido, **tokens)
        return RespuestaInferencia(contenido, "interrumpida", **tokens)
