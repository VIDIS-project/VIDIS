"""Lanzador local para el arnés #30. Solo consume el corpus acreditado."""

import argparse
from collections import Counter
from datetime import datetime, timezone
import json
from pathlib import Path
from statistics import median
import subprocess
from threading import Event, Thread
from time import perf_counter
from types import SimpleNamespace
from unittest.mock import patch

from experiments.extraccion_clinica_poc import motores
from experiments.extraccion_clinica_poc.motor_integrado import AdaptadorMotorIntegrado
from src.cu04.diagnosticos import Codigo
from src.cu04.adaptador_llm import AdaptadorLLM, ConfiguracionLLM
from src.cu04.ollama import ClienteOllama, _transportar
from src.cu04.procedencia_llm import huella
from tests.test_evaluacion_clinica import CASOS_DESARROLLO, CASOS_PRUEBA, EvaluadorClinico, MotorReglas

MODELOS = ("qwen2.5:7b-instruct-q4_K_M", "qwen3.5:9b-q4_K_M", "gemma4:12b-it-q4_K_M")


def gpu():
    salida = subprocess.check_output([
        "nvidia-smi", "--query-gpu=name,driver_version,memory.total,memory.used,utilization.gpu",
        "--format=csv,noheader,nounits",
    ], text=True, timeout=3).strip()
    nombre, driver, total, usada, utilizacion = (parte.strip() for parte in salida.split(","))
    return {"nombre": nombre, "driver": driver, "total_mib": int(total),
            "usada_mib": int(usada), "utilizacion_pct": int(utilizacion)}


class Medicion:
    def __init__(self, total_casos):
        self.solicitudes = []
        self.total_casos = total_casos
        self.caso = None
        self.casos = 0
        self.residencia = set()
        self.muestras = []
        self.coberturas = []

    def extraer(self, entrada):
        self.caso = entrada.entrada.id
        inicio = perf_counter()
        estado = "error"
        try:
            salida = self.motor.extraer(entrada)
            estado = salida.estado
            if salida.diagnosticos:
                estado += " / " + ", ".join(sorted({codigo.value for _, codigo in salida.diagnosticos}))
            return salida
        finally:
            self.casos += 1
            print(f"{self.nombre} [{self.casos}/{self.total_casos}] {self.caso} "
                  f"{estado}, {perf_counter() - inicio:.2f} s", flush=True)

    @property
    def nombre(self):
        return self.motor.nombre

    def transporte(self, ruta, datos, timeout):
        if ruta != "/api/chat":
            return _transportar(ruta, datos, timeout)
        solicitud = json.loads(datos["messages"][1]["content"])
        registro = {
            "caso": self.caso, "variable": solicitud["variable"]["id"],
            "bloques_enviados": len(solicitud["bloques"]),
            "entrada": huella(solicitud), "esquema": huella(datos["format"]),
            "prompt": huella(datos["messages"][0]["content"]),
            "parametros": datos["options"], "think": datos.get("think"), "timeout": timeout,
        }
        inicio = perf_counter()
        try:
            respuesta = _transportar(ruta, datos, timeout)
        except Exception as error:
            registro["error"] = getattr(error, "codigo", type(error).__name__)
            raise
        else:
            registro.update({k: respuesta.get(k) for k in (
                "done", "done_reason", "total_duration", "load_duration", "prompt_eval_count", "eval_count",
            )})
            mensaje = respuesta.get("message")
            mensaje = mensaje if isinstance(mensaje, dict) else {}
            registro["razonamiento"] = bool(mensaje.get("thinking"))
            try:
                propuesta = json.loads(mensaje.get("content", ""))
                registro["json_objeto"] = isinstance(propuesta, dict)
                if isinstance(propuesta, dict) and isinstance(propuesta.get("menciones"), list):
                    menciones = [m for m in propuesta["menciones"] if isinstance(m, dict)]
                    registro["estructura_original"] = {
                        "menciones": len(menciones),
                        "candidatos": sum(m.get("rol") == "candidato" for m in menciones),
                        **{k: sum(m.get(k) is not None for m in menciones) for k in ("valor", "unidad", "fecha_hecho")},
                    }
            except (TypeError, ValueError):
                registro["json_objeto"] = False
            return respuesta
        finally:
            registro["segundos"] = perf_counter() - inicio
            self.solicitudes.append(registro)
            estado = registro.get("error") or registro.get("done_reason") or "sin desenlace"
            print(f"  solicitud {len(self.solicitudes)} · {registro['variable']} · {estado} · "
                  f"{registro['segundos']:.2f} s", flush=True)
            try:
                for modelo in _transportar("/api/ps", None, 2)["models"]:
                    self.residencia.add((modelo["name"], modelo["size"], modelo["size_vram"]))
            except (KeyError, ValueError):
                pass

    def muestrear(self, fin):
        while not fin.is_set():
            try:
                self.muestras.append(gpu())
            except (OSError, ValueError, subprocess.SubprocessError):
                pass
            fin.wait(0.2)


def evaluar_modelo(modelo, casos):
    if _transportar("/api/ps", None, 2)["models"]:
        raise RuntimeError("El daemon debe empezar con todos los modelos descargados de memoria")
    datos = next(m for m in _transportar("/api/tags", None, 2)["models"] if m["name"] == modelo)
    capacidades = _transportar("/api/show", {"model": modelo}, 3)["capabilities"]
    medicion = Medicion(len(casos))
    configuracion = ConfiguracionLLM(
        modelo, max_caracteres_documento=8000, max_tokens_contexto=8192,
        max_tokens_salida=2048, timeout_segundos=120,
    )
    adaptador = AdaptadorLLM(configuracion, ClienteOllama(medicion.transporte))

    def medir_propuestas(entrada):
        propuestas = adaptador.extraer(entrada)
        for propuesta in propuestas:
            medicion.coberturas.append({
                "caso": medicion.caso, "variable": propuesta.variable_id,
                "completos": len(propuesta.bloques_evaluados),
                "parciales": len(propuesta.bloques_parciales),
                "menciones_verificadas": len(propuesta.menciones),
                "candidatos_verificados": sum(m.rol == "candidato" for m in propuesta.menciones),
                "diagnosticos": propuesta._diagnosticos,
            })
        return propuestas

    medicion.motor = AdaptadorMotorIntegrado(modelo, SimpleNamespace(extraer=medir_propuestas))
    inicio = perf_counter()
    fin = Event()
    hilo = Thread(target=medicion.muestrear, args=(fin,), daemon=True)
    hilo.start()
    try:
        informe = EvaluadorClinico(medicion).evaluar(casos)
    finally:
        fin.set()
        hilo.join()
        if any(m["name"] == modelo for m in _transportar("/api/ps", None, 3)["models"]):
            _transportar("/api/generate", {"model": modelo, "keep_alive": 0}, 30)
        if _transportar("/api/ps", None, 3)["models"]:
            raise RuntimeError("Ollama conserva modelos cargados tras finalizar el ensayo")
    return {
        **resumen(informe), "modelo": modelo, "digest": datos["digest"],
        "cuantizacion": datos["details"]["quantization_level"], "capacidades": capacidades,
        "segundos": perf_counter() - inicio, "solicitudes": medicion.solicitudes,
        "residencia": sorted(medicion.residencia), "cobertura_bloques": medicion.coberturas,
        "gpu": {
            "muestras": len(medicion.muestras),
            "pico_mib": max((m["usada_mib"] for m in medicion.muestras), default=None),
            "utilizacion_media_pct": (
                sum(m["utilizacion_pct"] for m in medicion.muestras) / len(medicion.muestras)
                if medicion.muestras else None
            ),
        },
    }



def evaluar_reglas(casos):
    tiempos = []
    original = motores._resultado

    def medir(definicion, indice, documental):
        inicio = perf_counter()
        try:
            return original(definicion, indice, documental)
        finally:
            tiempos.append({"caso": documental.id, "variable": definicion.id,
                            "segundos": perf_counter() - inicio})

    inicio = perf_counter()
    with patch.object(motores, "_resultado", medir):
        informe = EvaluadorClinico(MotorReglas()).evaluar(casos)
    return {**resumen(informe), "segundos": perf_counter() - inicio, "evaluaciones": tiempos}

def resumen(informe):
    return {"motor": informe.motor,
            "casos": [informe.casos_ejecutados, informe.casos_bloqueados, informe.casos_fallidos],
            "errores_ejecucion": informe.errores_ejecucion,
            "resultados": informe.resultados_benchmark}


_INTEGRIDAD = frozenset({
    Codigo.COBERTURA_REGION, Codigo.COBERTURA_REFERENCIA, Codigo.COBERTURA_SOLAPADA,
    Codigo.EVIDENCIA_REFERENCIA, Codigo.CITA, Codigo.MENCION, Codigo.FECHA, Codigo.DUPLICADA,
    Codigo.RELACION_EXTREMO, Codigo.RELACION_REFLEXIVA, Codigo.INTEGRIDAD, Codigo.LOTE,
})


def agregar(motor):
    filas = motor["resultados"]
    evaluables = [f for f in filas if f["aciertos"]]
    calidad = {}
    for dimension in sorted({k for f in evaluables for k in f["aciertos"]}):
        medidas = [f["aciertos"][dimension] for f in evaluables if dimension in f["aciertos"]]
        calidad[dimension] = {"aciertos": sum(medidas), "total": len(medidas)}
    calidad["global"] = {"aciertos": sum(all(f["aciertos"].values()) for f in evaluables),
                         "total": len(evaluables)}
    por_variable = {(f["caso"], f["variable"]): f for f in filas}
    codigos = Counter(c for f in por_variable.values() for c in f["codigos"])
    solicitudes = motor.get("solicitudes", [])
    tiempos = solicitudes or motor.get("evaluaciones", [])
    latencias = {}
    for variable in sorted({s["variable"] for s in tiempos}):
        muestras = [s["segundos"] for s in tiempos if s["variable"] == variable]
        latencias[variable] = {"n": len(muestras), "mediana_s": median(muestras), "total_s": sum(muestras)}
    return {
        "motor": motor["motor"], "casos": motor["casos"], "calidad": calidad,
        "no_evaluables": Counter(f["no_evaluable"] for f in filas if f["no_evaluable"]),
        "cobertura": Counter(f["cobertura"] or "sin_desenlace" for f in por_variable.values()),
        "diagnosticos": codigos,
        "rechazos_integridad": {k: v for k, v in codigos.items() if k in _INTEGRIDAD},
        "omisiones": Counter(k for f in filas for k in f["omisiones"]),
        "errores_semanticos": Counter(k for f in filas for k in f["errores_semanticos"]),
        "discrepancias_evaluador": Counter(k for f in filas for k in f["discrepancias_evaluador"]),
        "errores_ejecucion": motor["errores_ejecucion"],
        "solicitudes": len(solicitudes), "solicitudes_completadas": sum("error" not in s for s in solicitudes),
        "inferencias_finalizadas": sum(s.get("done") is True for s in solicitudes),
        "errores_transporte": Counter(s["error"] for s in solicitudes if "error" in s),
        "segundos": motor["segundos"], "latencia_por_variable": latencias,
        "gpu": motor.get("gpu"), "residencia": motor.get("residencia"),
    }


def guardar(directorio, ejecucion):
    agregado = {**ejecucion, "motores": [agregar(m) for m in ejecucion["motores"]]}
    for nombre, contenido in (("detalle", ejecucion), ("agregado", agregado)):
        destino = directorio / f"{nombre}.json"
        temporal = destino.with_suffix(".tmp")
        temporal.write_text(json.dumps(contenido, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        temporal.replace(destino)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--conjunto", choices=("desarrollo", "regresion"))
    parser.add_argument("--modelo", choices=(*MODELOS, "reglas", "todos"))
    parser.add_argument("--caso", action="append", help="Identificador exacto dentro del conjunto; repetible")
    parser.add_argument("--salida", type=Path, help="Directorio nuevo para los JSON")
    parser.add_argument("--consultar", type=Path, help="Lee el agregado de una ejecución existente sin inferencia")
    args = parser.parse_args(argv)
    if args.consultar is not None:
        if any((args.conjunto, args.modelo, args.caso, args.salida)):
            parser.error("--consultar se usa sin opciones de ejecución")
        print((args.consultar / "agregado.json").read_text(encoding="utf-8"), end="")
        return
    if not args.conjunto or not args.modelo:
        parser.error("Indica --conjunto y --modelo")
    casos = CASOS_DESARROLLO if args.conjunto == "desarrollo" else CASOS_PRUEBA
    if args.caso:
        if not set(args.caso) <= {c.id for c in casos}:
            parser.error("Algún identificador no pertenece al conjunto seleccionado")
        casos = tuple(c for c in casos if c.id in args.caso)

    fecha = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    directorio = args.salida or Path(f"benchmark-cu04-{args.conjunto}-{fecha}")
    try:
        directorio.mkdir()
    except FileExistsError:
        parser.error("El directorio de salida ya existe; indica uno nuevo")
    modelos = MODELOS if args.modelo == "todos" else (() if args.modelo == "reglas" else (args.modelo,))
    salida = {"metodologia": "hecho-por-mencion-v2", "conjunto": args.conjunto,
              "casos_previstos": [c.id for c in casos], "motores": []}
    try:
        if modelos:
            cliente = ClienteOllama()
            cliente.comprobar_nube_desactivada()
            if not set(modelos) <= set(cliente.modelos()):
                raise ValueError("modelos_no_instalados")
            salida["ollama"] = _transportar("/api/version", None, 2)["version"]
            salida["gpu_inicial"] = gpu()
        tareas = []
        if args.modelo in ("reglas", "todos"):
            tareas.append(("reglas", evaluar_reglas))
        tareas.extend((modelo, lambda casos, modelo=modelo: evaluar_modelo(modelo, casos)) for modelo in modelos)
        for nombre, evaluar in tareas:
            print(f"Evaluando {nombre} · {len(casos)} casos", flush=True)
            resultado = evaluar(casos)
            salida["motores"].append(resultado)
            guardar(directorio, salida)
            metricas = agregar(resultado)
            print(f"{nombre} · solicitudes completadas {metricas['solicitudes_completadas']}/"
                  f"{metricas['solicitudes']} · {resultado['segundos']:.2f} s · "
                  f"diagnósticos {dict(metricas['diagnosticos'])}", flush=True)
    except Exception as error:
        salida["error_ejecucion"] = getattr(error, "codigo", type(error).__name__)
        guardar(directorio, salida)
        parser.exit(1, f"Evaluación interrumpida ({salida['error_ejecucion']}). Resultados: {directorio}\n")
    print(f"Resultados: {directorio.resolve()}", flush=True)


if __name__ == "__main__":
    main()
