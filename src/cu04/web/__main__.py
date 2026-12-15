"""Servidor local del piloto. Arrancar con python -m src.cu04.web."""

from argparse import ArgumentParser
from copy import deepcopy
from os import getenv
from pathlib import Path

import uvicorn

from ..adaptador_llm import LimitesLLM
from . import create_app


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--modo", choices=("piloto", "hibrido"), default="piloto",
                        help="hibrido habilita colecciones experimentales con Ollama local")
    hibrido = parser.parse_args().modo == "hibrido"
    defaults = LimitesLLM()
    limites = LimitesLLM(
        max_caracteres_documento=int(getenv("CU04_OLLAMA_CARACTERES", str(defaults.max_caracteres_documento))),
        max_tokens_contexto=int(getenv("CU04_OLLAMA_CONTEXTO", str(defaults.max_tokens_contexto))),
        max_tokens_salida=int(getenv("CU04_OLLAMA_SALIDA", str(defaults.max_tokens_salida))),
        timeout_segundos=float(getenv("CU04_OLLAMA_TIMEOUT", str(defaults.timeout_segundos))),
    )
    lotes = getenv("CU04_UPLOAD_LOTS")
    directorio_lotes = Path(lotes) if lotes else None
    if directorio_lotes is None and hibrido:
        directorio_lotes = Path(__file__).resolve().parents[3] / "config" / "lotes"
    app = create_app(
        limites_ollama=limites,
        retencion_ollama_segundos=int(getenv("CU04_OLLAMA_RETENCION", "300")),
        upload_lots=directorio_lotes,
        collection_local=hibrido,
        text_limit=int(getenv("CU04_TEXTO_MAX_CARACTERES", "8000")),
        text_body_limit=int(getenv("CU04_TEXTO_MAX_BYTES_HTTP", str(256 * 1024))),
    )
    log_config = deepcopy(uvicorn.config.LOGGING_CONFIG)
    log_config["loggers"]["cu04.inferencia.metricas"] = {
        "handlers": ["default"], "level": "INFO", "propagate": False,
    }
    uvicorn.run(
        app, host="127.0.0.1", port=8000,
        proxy_headers=False, access_log=False, log_config=log_config,
    )
