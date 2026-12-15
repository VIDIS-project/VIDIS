"""Evalúa el resultado asistido que entrega la API web, sin confirmar propuestas."""

import argparse
import asyncio
import hashlib
import json
import math
import os
import platform
import sys
import subprocess
import tempfile
from collections import Counter
from pathlib import Path
from statistics import median
from time import perf_counter

from httpx import ASGITransport, AsyncClient, HTTPStatusError

from src.cu04.adaptador_llm import LimitesLLM
from src.cu04.config import CATEGORICOS, ConfigError
from src.cu04.ollama import ErrorOllama, _transportar
from src.cu04.diagnosticos import Codigo
from src.cu04.contracts.preparacion import fecha_dmy
from src.cu04.web import create_app
from src.cu04.web.execution import CONFIG, load_fixtures
from src.cu04.web.temporaries import exclusive_root

from src.cu04.definiciones_asistidas import PerfilAsistido

HOST = "http://127.0.0.1:8000"
FIELDS = ("tipo_tumor1", "tipo_de_tratamiento1", "fecha_ultimo_seguimiento_l")
EXPERIMENTOS = ("baseline", "definiciones-v1", "definiciones-v1-thinking", "definiciones-v2")
REPO = Path(__file__).resolve().parents[2]
LOTES = REPO / "config/lotes"


def ruta_privada(path):
    resolved = Path(path).resolve()
    if resolved.is_relative_to(REPO) and subprocess.run(
        ["git", "check-ignore", "-q", "--", str(resolved.relative_to(REPO))], cwd=REPO,
    ).returncode != 0:
        raise ValueError("Usa rutas fuera del repositorio o ignoradas por Git")
    return resolved


def puntuar(field, referencia, *, fallo=False, fecha=False, experimental=False):
    def canonico(valor):
        return fecha_dmy(valor).isoformat() if fecha else valor

    def valores(clave):
        return {canonico(valor) for valor in referencia.get(clave, [])}

    propuestas = {}
    filas = [] if field is None else field["suggestions"]
    for item in filas:
        ubicaciones = propuestas.setdefault(canonico(item["value"]), set())
        ubicaciones.update(
            (ref["documento_id"], ref["pagina"], ref["bloque_id"])
            for ref in [*item["evidence"], *item.get("sourceBlocks", [])]
        )
    resultado = Counter(propuestas=len(propuestas), duplicadas=len(filas) - len(propuestas))
    if referencia is None:
        resultado["no_evaluable"] = 1
        return resultado
    esperados = valores("positivos")
    if "plausibles" in referencia:
        plausibles = valores("plausibles") | esperados
        resultado.update(temporales_recuperadas=len(propuestas.keys() & plausibles),
                         temporales_esperadas=len(plausibles))
    if "administrativas" in referencia:
        resultado["administrativas"] = len(propuestas.keys() & valores("administrativas"))
    if referencia.get("exclusion_estricta_manual"):
        resultado.update(no_evaluable=1, propuestas_excluidas=len(propuestas))
        return resultado
    excluidos = valores("excluidos")
    visibles = propuestas.keys() - excluidos
    if experimental:
        resultado["evaluable"] = 1
        negativos = valores("negativos")
        desconocidos = valores("desconocidos")
        resultado["positivos_anotados"] = len(esperados)
        resultado["negativos_anotados"] = len(negativos)
        resultado["propuestas_desconocidas"] = len(visibles & desconocidos)
        resultado["propuestas_sin_anotar"] = len(visibles - esperados - negativos - desconocidos)
        visibles = visibles & (esperados | negativos)
    elif referencia.get("parcial"):
        resultado["referencia_parcial"] = 1
        negativos = valores("negativos")
        resultado["propuestas_sin_anotar"] = len(visibles - esperados - negativos)
        visibles = visibles & (esperados | negativos)
    resultado.update(tp=len(visibles & esperados), fp=len(visibles - esperados),
                     fn=len(esperados - visibles), propuestas_excluidas=len(propuestas.keys() & excluidos))
    abstencion_esperada = referencia.get("abstencion_esperada", False) if experimental else (
        not referencia.get("parcial") and not esperados
    )
    if experimental:
        resultado["abstenciones_esperadas"] = int(abstencion_esperada)
    resultado["abstencion_correcta"] = int(field is not None and not fallo and not propuestas and abstencion_esperada)
    for anotacion in referencia.get("respaldo", []):
        valor = canonico(anotacion["valor"])
        if valor in visibles:
            resultado["contexto_evaluado"] += 1
            resultado["contexto_adecuado"] += any(
                set(map(tuple, alternativa)) <= propuestas[valor] for alternativa in anotacion["alternativas"]
            )
    return resultado


def resumen(cuentas):
    tp, fp, fn = (cuentas[k] for k in ("tp", "fp", "fn"))
    ratio = lambda n, d: n / d if d else None
    return {**cuentas, "precision": ratio(tp, tp + fp), "recall": ratio(tp, tp + fn),
            "f1": ratio(2 * tp, 2 * tp + fp + fn),
            "recall_temporal_plausible": ratio(cuentas["temporales_recuperadas"], cuentas["temporales_esperadas"])}


async def evaluar(casos, modelo, transporte=None, *, campos=FIELDS, previos=(), guardar=None,
                  experimento="baseline", presupuesto_thinking=None, catalogo_experimental=False,
                  huella_catalogo=None):
    perfiles: dict[str, PerfilAsistido] = {
        "baseline": "original",
        "definiciones-v1": "v1",
        "definiciones-v1-thinking": "v1",
        "definiciones-v2": "v2",
    }
    perfil = perfiles[experimento]
    if catalogo_experimental and perfil != "v2":
        raise ValueError("El catálogo experimental requiere definiciones-v2")
    thinking = experimento == "definiciones-v1-thinking"
    if presupuesto_thinking is not None and not thinking:
        raise ValueError("El presupuesto alternativo solo se aplica al experimento con thinking")
    base = LimitesLLM()
    limites = (base if presupuesto_thinking is None else LimitesLLM(max_tokens_salida=presupuesto_thinking))
    llamadas = []
    enviar = transporte or _transportar

    def medir(path, payload, timeout):
        if path != "/api/chat":
            return enviar(path, payload, timeout)
        if thinking:
            if "think" not in payload:
                raise ErrorOllama("ollama_unsupported")
            payload = {**payload, "think": True}
        comienzo = perf_counter()
        mensajes = payload["messages"]
        definicion = json.loads(mensajes[1]["content"])["variable"]
        huella = hashlib.sha256(json.dumps(
            [mensajes[0]["content"], definicion, payload["format"]], sort_keys=True,
        ).encode()).hexdigest()
        metadatos = {"variable": definicion["id"], "huella_contrato": huella,
                     "parametros": payload["options"], "think": payload.get("think"), "timeout": timeout}
        llamadas.append(metadatos)
        try:
            respuesta = enviar(path, payload, timeout)
            campos_runtime = ("prompt_eval_count", "eval_count", "done_reason", "total_duration",
                              "load_duration", "prompt_eval_duration", "eval_duration")
            metadatos.update({k: respuesta.get(k) for k in campos_runtime})
            return respuesta
        finally:
            metadatos["segundos"] = perf_counter() - comienzo

    detalles = list(previos)
    with tempfile.TemporaryDirectory() as carpeta:
        raiz = Path(carpeta)
        app = create_app(temp_root=raiz / "runs", settings_root=raiz / "prefs",
                         ollama_transport=medir, limites_ollama=limites, perfil_asistido=perfil,
                         upload_lots=LOTES if catalogo_experimental else None)
        async with app.router.lifespan_context(app), AsyncClient(
            transport=ASGITransport(app=app), base_url=HOST,
        ) as client:
            config = app.state.runs.upload_configuration
            if huella_catalogo is not None and (config is None or config["dictionary_ref"] != huella_catalogo):
                raise ValueError("El catálogo cambió después de validar el manifiesto")
            definiciones = definiciones_campos(config)
            campos = seleccionar_campos(campos, definiciones)
            variables = dict.fromkeys(definiciones[campo].get("variable_id", campo) for campo in campos)
            ordinales = {variable: i for i, variable in enumerate(variables, 1)}
            totales = {campo: Counter() for campo in campos}
            for detalle in detalles:
                for campo, puntos in detalle["puntuaciones"].items():
                    totales[campo].update(puntos)
            for indice, caso in enumerate(casos[len(detalles):], len(detalles) + 1):
                desde = len(llamadas)
                inicio = perf_counter()
                sesion = await client.post("/api/session", headers={"Origin": HOST, "X-CU04-Session": "new"})
                sesion.raise_for_status()
                headers = {"Origin": HOST, "Authorization": "Bearer " + sesion.json()["token"]}
                resultado, fallo = None, None
                try:
                    path = "/api/settings/preferences"
                    config = (await client.get(path, headers=headers)).raise_for_status().json()
                    config["inference"].update(mode="local", localModel=modelo)
                    (await client.put(path, headers=headers, json=config)).raise_for_status()
                    admitida = await client.post("/api/executions/uploads", headers=headers, data={
                        "selection": json.dumps({"singlePatient": True, "fieldIds": campos}),
                    }, files=[("files", (f"entrada-{i}.pdf", pdf.read_bytes(), "application/pdf"))
                              for i, pdf in enumerate(caso["pdfs"], 1)])
                    admitida.raise_for_status()
                    url = admitida.headers["location"]
                    async with asyncio.timeout(420):
                        while True:
                            estado = (await client.get(url, headers=headers)).raise_for_status().json()
                            if estado["state"] not in ("recibida", "en_curso"):
                                break
                            await asyncio.sleep(.2)
                    if estado["state"] in ("completada", "completada_con_incidencias"):
                        resultado = (await client.get(url + "/result", headers=headers)).raise_for_status().json()
                        revision = (await client.get(url + "/review", headers=headers)).raise_for_status().json()
                        if revision["reviewedSet"]["assignments"]:
                            raise RuntimeError("La revisión inicial contiene asignaciones")
                    else:
                        fallo = estado["state"]
                        if catalogo_experimental:
                            fallo = (estado.get("issue") or {}).get("code", fallo)
                except (TimeoutError, OSError) as exc:
                    fallo = type(exc).__name__
                except HTTPStatusError as exc:
                    fallo = f"http_{exc.response.status_code}"
                finally:
                    (await client.delete("/api/session", headers=headers)).raise_for_status()
                encontrados = {item["id"]: item for item in (resultado or {}).get("fields", [])}
                puntuaciones = {}
                for campo in campos:
                    definicion = definiciones[campo]
                    ordinal = ordinales[definicion.get("variable_id", campo)]
                    incidencias = {issue["code"] for issue in (resultado or {}).get("issues", [])
                                   if issue.get("variableOrdinal") == ordinal}
                    fallida = campo not in encontrados or any(
                        code.startswith("ollama_") or code == Codigo.INFERENCIA for code in incidencias
                    )
                    formato = bool(incidencias & {Codigo.FORMATO, Codigo.CATEGORIA})
                    integridad = Codigo.PISTA_REFERENCIA in incidencias
                    puntos = puntuar(encontrados.get(campo), caso["referencia"].get(campo),
                                     fallo=fallida or formato or integridad, fecha=definicion["kind"] == "date_dmy",
                                     experimental=catalogo_experimental)
                    puntos.update(fallo_ejecucion=int(fallida), fallo_formato=int(formato),
                                  fallo_integridad=int(integridad))
                    totales[campo].update(puntos)
                    puntuaciones[campo] = dict(puntos)
                detalles.append({"caso": caso.get("id", indice), "fallo": fallo, "segundos": perf_counter() - inicio,
                                 "puntuaciones": puntuaciones, "inferencias": llamadas[desde:], "resultado": resultado})
                if guardar is not None:
                    guardar(detalles)
                print(f"Caso {indice}/{len(casos)}. {detalles[-1]['segundos']:.2f} s. "
                      f"{'Fallo ' + fallo if fallo else 'Resultado recibido'}.", flush=True)
    total = sum(totales.values(), Counter())
    agregado = {"campos": {k: resumen(v) for k, v in totales.items()}, "total": resumen(total),
                "casos": len(casos), "latencia": latencia(detalles), "incidencias": dict(Counter(
                    issue["code"] for detalle in detalles for issue in (detalle["resultado"] or {}).get("issues", [])
                ))}
    if catalogo_experimental:
        agregado["fallos_caso"] = dict(Counter(d["fallo"] for d in detalles if d["fallo"] is not None))
    return agregado, detalles


def latencia(detalles):
    def resumen_tiempos(filas):
        tiempos = [fila["segundos"] for fila in filas]
        return {"n": len(tiempos), "total_s": sum(tiempos),
                "mediana_s": median(tiempos) if tiempos else None,
                "max_s": max(tiempos, default=None)}

    llamadas = [llamada for caso in detalles for llamada in caso["inferencias"]]
    return {"casos": resumen_tiempos(detalles), "inferencias": resumen_tiempos(llamadas),
            "por_variable": {variable: resumen_tiempos([r for r in llamadas if r["variable"] == variable])
                             for variable in sorted({r["variable"] for r in llamadas})},
            "motivos_fin": dict(Counter(r["done_reason"] for r in llamadas
                                        if r.get("done_reason") in ("stop", "length")))}


def definiciones_campos(config=None):
    if config is None:
        config = json.loads(load_fixtures()[CONFIG])
    return {campo["id"]: campo for campo in config["fields"]}


async def cargar_catalogo_experimental():
    with tempfile.TemporaryDirectory() as carpeta:
        raiz = Path(carpeta)
        app = create_app(temp_root=raiz / "runs", settings_root=raiz / "prefs",
                         upload_lots=LOTES, perfil_asistido="v2")
        async with app.router.lifespan_context(app):
            return app.state.runs.upload_configuration


def seleccionar_campos(campos, disponibles):
    if len(set(campos)) != len(campos) or set(campos) - set(disponibles):
        raise ValueError("Selecciona variables disponibles sin duplicados")
    return tuple(c for c in disponibles if not campos or c in campos)


def seleccion(casos, ids=(), campos=(), *, disponibles=FIELDS):
    catalogo = {caso["id"]: caso for caso in casos}
    if not catalogo or len(catalogo) != len(casos):
        raise ValueError("Se requieren identificadores de caso únicos")
    if set(ids) - catalogo.keys():
        raise ValueError("Hay identificadores de caso desconocidos")
    return ([caso for caso in casos if not ids or caso["id"] in ids],
            seleccionar_campos(campos, disponibles))


def validar_referencia(referencia, campo):
    if referencia is None:
        return
    claves = {"positivos", "negativos", "desconocidos", "abstencion_esperada", "respaldo"}
    if not isinstance(referencia, dict) or "positivos" not in referencia or referencia.keys() - claves:
        raise ValueError("Cada referencia debe ser null o una anotación con positivos explícitos")
    tipo = campo["kind"]

    def canonico(valor):
        if tipo in CATEGORICOS and type(valor) is int and str(valor) in campo["options"]:
            return valor
        if tipo == "date_dmy":
            return fecha_dmy(valor)
        if tipo == "number" and (type(valor) is int or type(valor) is float and math.isfinite(valor)):
            return valor
        if tipo == "text" and isinstance(valor, str) and valor.strip():
            return valor
        raise ValueError("Un valor anotado es incompatible con el tipo u opciones del catálogo")

    grupos = {}
    for clave in ("positivos", "negativos", "desconocidos"):
        lista = referencia.get(clave, [])
        if not isinstance(lista, list):
            raise ValueError("Positivos, negativos y desconocidos deben ser listas")
        grupos[clave] = {canonico(valor) for valor in lista}
        if len(grupos[clave]) != len(lista):
            raise ValueError("Una referencia contiene valores repetidos")
    positivos = grupos["positivos"]
    if len(set.union(*grupos.values())) != sum(map(len, grupos.values())):
        raise ValueError("Un valor tiene etiquetas de referencia incompatibles")
    abstencion = referencia.get("abstencion_esperada", False)
    if type(abstencion) is not bool or abstencion and positivos:
        raise ValueError("La abstención esperada debe ser booleana y requiere positivos vacíos")
    respaldos = referencia.get("respaldo", [])
    if not isinstance(respaldos, list):
        raise ValueError("El respaldo debe ser una lista")
    anotados = set()
    for anotacion in respaldos:
        if not isinstance(anotacion, dict) or set(anotacion) != {"valor", "alternativas"}:
            raise ValueError("Cada respaldo requiere valor y alternativas")
        valor = canonico(anotacion["valor"])
        if valor not in positivos or valor in anotados:
            raise ValueError("Cada respaldo debe corresponder a un positivo distinto")
        anotados.add(valor)
        alternativas = anotacion["alternativas"]
        if not isinstance(alternativas, list) or not alternativas:
            raise ValueError("El respaldo requiere al menos una alternativa")
        for alternativa in alternativas:
            if not isinstance(alternativa, list) or not alternativa or any(
                not isinstance(ref, list) or len(ref) != 3 or not isinstance(ref[0], str) or not ref[0]
                or type(ref[1]) is not int or ref[1] < 1 or not isinstance(ref[2], str) or not ref[2]
                for ref in alternativa
            ):
                raise ValueError("Cada alternativa requiere ubicaciones [documento, página, bloque]")


def comparar(agregado, detalles, casos, campos, baseline):
    por_caso = {caso["id"]: caso for caso in casos}
    actual = {detalle["caso"]: detalle for detalle in detalles}
    metricas = ("tp", "fp", "fn")

    def fila(actuales, manuales, comparable):
        return {"actual": {k: actuales.get(k, 0) for k in metricas}, "manual": manuales,
                "comparable": comparable,
                "delta": {k: actuales.get(k, 0) - manuales[k] for k in metricas} if comparable else None}

    def comparable(ids, variables):
        return all(
            (ref := por_caso[id_]["referencia"].get(campo)) is not None and not ref.get("parcial")
            for id_ in ids for campo in variables
        )

    todos = set(baseline["casos"]) == set(por_caso)
    resultado = {"campos": {}, "casos": []}
    for campo in campos:
        if todos and campo in baseline["campos"]:
            resultado["campos"][campo] = fila(agregado["campos"][campo], baseline["campos"][campo],
                                               comparable(por_caso, (campo,)))
    if set(campos) == set(FIELDS):
        for id_, detalle in actual.items():
            if id_ in baseline["casos"]:
                puntos = sum((Counter(item) for item in detalle["puntuaciones"].values()), Counter())
                resultado["casos"].append({"caso": id_, **fila(puntos, baseline["casos"][id_],
                                                              comparable((id_,), campos))})
        manual = sum((Counter(baseline["casos"][id_]) for id_ in actual if id_ in baseline["casos"]), Counter())
        if set(actual) <= baseline["casos"].keys() and actual:
            resultado["total"] = fila(agregado["total"], {k: manual[k] for k in metricas},
                                       comparable(actual, campos))
    return resultado


def guardar_json(path, datos):
    archivo = tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False)
    temporal = Path(archivo.name)
    try:
        with archivo:
            json.dump(datos, archivo, ensure_ascii=False, indent=2)
            archivo.flush()
            os.fsync(archivo.fileno())
        temporal.replace(path)
    finally:
        temporal.unlink(missing_ok=True)


def cargar_progreso(salida, firma, ids, *, reanudar):
    path = salida / "progreso-privado.json"
    if not reanudar:
        guardar_json(path, {"firma": firma, "casos": []})
        return []
    progreso = json.loads(path.read_text(encoding="utf-8"))
    casos = progreso["casos"]
    if progreso["firma"] != firma or [caso["caso"] for caso in casos] != ids[:len(casos)]:
        raise ValueError("La reanudación requiere la misma selección, archivos, modelo y código")
    return casos


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifiesto")
    parser.add_argument("--salida")
    parser.add_argument("--modelo", default="qwen3.5:9b-q4_K_M")
    parser.add_argument("--caso", "--documento", action="append", default=[])
    parser.add_argument("--variable", action="append", default=[], metavar="ID")
    parser.add_argument("--catalogo-experimental", action="store_true", help="Usa el catálogo web de config/lotes con V2")
    parser.add_argument("--listar-variables", action="store_true", help="Muestra IDs, tipos y opciones sin inferir")
    parser.add_argument("--validar-manifiesto", action="store_true", help="Valida la entrada y selección sin inferir")
    parser.add_argument("--hardware", help="Descripción de CPU, RAM y GPU de la ejecución experimental")
    parser.add_argument("--reanudar", action="store_true")
    parser.add_argument("--experimento", choices=EXPERIMENTOS)
    parser.add_argument("--presupuesto-thinking", type=int)
    parser.add_argument("--consultar")
    args = parser.parse_args(argv)
    if args.consultar:
        agregado = json.loads((ruta_privada(args.consultar) / "agregado.json").read_text(encoding="utf-8"))
        # Las comparaciones por caso son privadas. La terminal muestra solo agregados.
        if "comparacion_manual" in agregado:
            agregado["comparacion_manual"].pop("casos", None)
        print(json.dumps(agregado, ensure_ascii=False, indent=2))
        return 0
    args.experimento = args.experimento or ("definiciones-v2" if args.catalogo_experimental else "baseline")
    if args.catalogo_experimental and args.experimento != "definiciones-v2":
        parser.error("El catálogo experimental requiere definiciones-v2")
    try:
        config = asyncio.run(cargar_catalogo_experimental()) if args.catalogo_experimental else None
        definiciones = definiciones_campos(config)
    except ConfigError as error:
        parser.error(str(error))
    if args.listar_variables:
        print(json.dumps([{k: campo[k] for k in ("id", "kind", "options", "absence_codes", "unit", "review_only")
                           if k in campo} for campo in definiciones.values()], ensure_ascii=False, indent=2))
        return 0
    if args.catalogo_experimental and (not args.variable or args.manifiesto is None):
        parser.error("El catálogo experimental requiere --manifiesto y al menos un --variable")
    if args.presupuesto_thinking is not None:
        limites = LimitesLLM()
        if (args.experimento != "definiciones-v1-thinking"
                or not limites.max_tokens_salida < args.presupuesto_thinking < limites.max_tokens_contexto):
            parser.error("El presupuesto alternativo requiere thinking y debe ser mayor que 2048 y menor que 8192")
    if not args.salida and not args.validar_manifiesto:
        parser.error("Indica --salida, --consultar o --validar-manifiesto")
    try:
        manifiesto = ruta_privada(args.manifiesto or "data/benchmark_issue_94/manifiesto-privado.json")
        bytes_manifiesto = manifiesto.read_bytes()
        datos = json.loads(bytes_manifiesto)
        if args.catalogo_experimental and (type(datos.get("version")) is not int or datos["version"] != 1
                                          or "baseline_manual" in datos):
            raise ValueError("El manifiesto experimental requiere version 1 y referencias propias")
        casos, campos = seleccion(datos["casos"], args.caso, args.variable, disponibles=definiciones)
        for caso in casos:
            if args.catalogo_experimental and (
                not isinstance(caso["id"], str) or not caso["id"].strip()
                or not isinstance(caso["pdfs"], list) or not isinstance(caso["referencia"], dict)
            ):
                raise ValueError("Cada caso requiere un ID de texto, una lista de PDFs y un objeto de referencias")
            caso["pdfs"] = [ruta_privada(manifiesto.parent / path) for path in caso["pdfs"]]
            if not caso["pdfs"] or any(not path.is_file() for path in caso["pdfs"]):
                raise ValueError("Cada caso seleccionado debe incluir extractos PDF existentes")
            for campo, referencia in caso["referencia"].items():
                if campo not in definiciones:
                    raise ValueError("El manifiesto contiene campos ajenos al catálogo seleccionado")
                if args.catalogo_experimental:
                    validar_referencia(referencia, definiciones[campo])
    except (OSError, KeyError, TypeError, AttributeError, json.JSONDecodeError):
        parser.error("No se pudo leer el manifiesto o su estructura es inválida")
    except ValueError as error:
        parser.error(str(error))
    huella_manifiesto = hashlib.sha256(bytes_manifiesto).hexdigest()
    if args.validar_manifiesto:
        print(json.dumps({"casos": len(casos), "variables": list(campos), "manifiesto_sha256": huella_manifiesto,
                          "catalogo": config["dictionary_ref"] if config else None}, ensure_ascii=False, indent=2))
        return 0
    salida = ruta_privada(args.salida)

    if args.reanudar:
        if not salida.is_dir():
            parser.error("La reanudación requiere un directorio de resultados existente")
    else:
        if salida.exists():
            parser.error("La ejecución requiere un directorio de resultados nuevo")
        salida.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with exclusive_root(salida):
        if not args.reanudar and (salida / "progreso-privado.json").exists():
            parser.error("El directorio ya contiene una ejecución. Usa --reanudar")
        version = _transportar("/api/version", None, 2).get("version")
        modelos = _transportar("/api/tags", None, 2).get("models", [])
        modelo = next((item for item in modelos if item.get("name") == args.modelo), None)
        if modelo is None or not modelo.get("digest"):
            parser.error("El modelo debe estar instalado localmente y tener digest")
        commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=REPO, text=True).strip()
        codigo = hashlib.sha256()
        for raiz in (REPO / "src/cu04", REPO / "src/ocr_benchmark"):
            for archivo in sorted(raiz.rglob("*.py")):
                codigo.update(archivo.read_bytes())
        codigo.update(Path(__file__).read_bytes())
        codigo.update((REPO / "tests/fixtures/onco_309_342_367.json").read_bytes())
        codigo.update((REPO / "uv.lock").read_bytes())
        ids = [caso["id"] for caso in casos]
        firma = {"commit": commit, "experimento": args.experimento, "codigo_sha256": codigo.hexdigest(), "ollama": version,
                 "presupuesto_thinking": args.presupuesto_thinking,
                 "modelo": args.modelo, "digest": modelo["digest"], "campos": list(campos), "casos": ids,
                 "manifiesto_sha256": huella_manifiesto,
                 "pdf_sha256": [[hashlib.sha256(pdf.read_bytes()).hexdigest() for pdf in caso["pdfs"]] for caso in casos]}
        if args.catalogo_experimental:
            firma.update(catalogo=config["dictionary_ref"], version_manifiesto=datos["version"],
                         hardware=args.hardware, tipos={campo: definiciones[campo]["kind"] for campo in campos})
        previos = cargar_progreso(salida, firma, ids, reanudar=args.reanudar)

        def guardar(detalles):
            guardar_json(salida / "progreso-privado.json", {"firma": firma, "casos": detalles})

        agregado, detalles = asyncio.run(evaluar(casos, args.modelo, campos=campos, previos=previos, guardar=guardar,
                                                  experimento=args.experimento,
                                                  presupuesto_thinking=args.presupuesto_thinking,
                                                  catalogo_experimental=args.catalogo_experimental,
                                                  huella_catalogo=firma.get("catalogo")))
        identidad = {k: v for k, v in firma.items() if k not in ("casos", "pdf_sha256", "campos")}
        agregado.update(identidad, variables=firma["campos"], python=sys.version.split()[0], plataforma=platform.platform(),
                        cuantizacion=modelo.get("details", {}).get("quantization_level"))
        agregado["comparacion_manual"] = comparar(agregado, detalles, casos, campos, datos.get("baseline_manual", {
            "casos": {}, "campos": {},
        }))
        # Las filas por documento solo se guardan en la salida privada.
        comparacion_privada = agregado["comparacion_manual"].pop("casos")
        guardar_json(salida / "detalle-privado.json", {"casos": detalles, "comparacion_manual": comparacion_privada})
        guardar_json(salida / "agregado.json", agregado)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
