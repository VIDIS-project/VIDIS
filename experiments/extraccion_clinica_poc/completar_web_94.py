"""Completa el corpus #94 reutilizando casos con la misma firma experimental."""

import argparse
import hashlib
import json
import subprocess
from collections import Counter
from pathlib import Path

from . import benchmark_web_94 as web


def leer(path):
    return json.loads(path.read_text(encoding="utf-8"))


def firma_sin_seleccion(firma):
    return {k: v for k, v in firma.items() if k not in ("casos", "pdf_sha256")}


def verificar_progreso(progreso, firma_actual, pdfs):
    firma = progreso["firma"]
    if firma_sin_seleccion(firma) != firma_actual:
        raise ValueError("El progreso no comparte código, manifiesto, modelo y configuración")
    ids = firma["casos"]
    if len(set(ids)) != len(ids) or set(ids) - pdfs.keys() or [pdfs[id_] for id_ in ids] != firma["pdf_sha256"]:
        raise ValueError("El progreso tiene documentos distintos del manifiesto")
    casos = progreso["casos"]
    if [caso["caso"] for caso in casos] != ids[:len(casos)]:
        raise ValueError("El progreso contiene casos duplicados o ajenos a la selección")
    return casos


def codigo_sha256():
    codigo = hashlib.sha256()
    for raiz in (web.REPO / "src/cu04", web.REPO / "src/ocr_benchmark"):
        for archivo in sorted(raiz.rglob("*.py")):
            codigo.update(archivo.read_bytes())
    codigo.update(Path(web.__file__).read_bytes())
    codigo.update((web.REPO / "tests/fixtures/onco_309_342_367.json").read_bytes())
    codigo.update((web.REPO / "uv.lock").read_bytes())
    return codigo.hexdigest()


def recalcular(detalles, casos):
    referencia = {caso["id"]: caso["referencia"] for caso in casos}
    totales = {campo: Counter() for campo in web.FIELDS}
    revisados = []
    incidencias = Counter()
    for detalle in detalles:
        resultado = detalle["resultado"] or {}
        propuestas = {campo["id"]: campo for campo in resultado.get("fields", [])}
        incidencias.update(issue["code"] for issue in resultado.get("issues", []))
        puntuaciones = {}
        for campo in web.FIELDS:
            previos = detalle["puntuaciones"][campo]
            fallos = {nombre: valor for nombre, valor in previos.items() if nombre.startswith("fallo_")}
            puntos = web.puntuar(propuestas.get(campo), referencia[detalle["caso"]].get(campo),
                                 fallo=any(fallos.values()), fecha=campo == web.FIELDS[2])
            puntos.update(fallos)
            totales[campo].update(puntos)
            puntuaciones[campo] = dict(puntos)
        revisados.append({**detalle, "puntuaciones": puntuaciones})
    agregado = {
        "campos": {campo: web.resumen(puntos) for campo, puntos in totales.items()},
        "total": web.resumen(sum(totales.values(), Counter())),
        "casos": len(revisados), "incidencias": dict(incidencias), "latencia": web.latencia(revisados),
    }
    return agregado, revisados


def combinar_guardados(previo, restante, casos, manifiesto_sha256):
    firma = firma_sin_seleccion(previo["firma"])
    if firma["manifiesto_sha256"] != manifiesto_sha256:
        raise ValueError("El manifiesto no coincide con las ejecuciones guardadas")
    catalogo = {caso["id"]: caso for caso in casos}
    pdfs = {}
    for progreso in (previo, restante):
        origen = progreso["firma"]
        for id_, huellas in zip(origen["casos"], origen["pdf_sha256"], strict=True):
            if id_ in pdfs or id_ not in catalogo or len(huellas) != len(catalogo[id_]["pdfs"]):
                raise ValueError("La selección guardada tiene documentos repetidos o ajenos al manifiesto")
            pdfs[id_] = huellas
    reutilizados = verificar_progreso(previo, firma, pdfs)
    nuevos = verificar_progreso(restante, firma, pdfs)
    if {caso["caso"] for caso in reutilizados + nuevos} != catalogo.keys():
        raise ValueError("Los resultados guardados no cubren todos los casos")
    return firma, pdfs, reutilizados, nuevos


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifiesto", default="data/benchmark_issue_94/manifiesto-privado.json")
    parser.add_argument("--reutilizar", required=True)
    parser.add_argument("--salida", required=True)
    parser.add_argument("--restantes", required=True)
    parser.add_argument("--solo-guardados", action="store_true", help="Combina los dos tramos sin consultar Ollama")
    args = parser.parse_args()
    manifiesto, origen, salida, restantes = (
        web.ruta_privada(path) for path in (args.manifiesto, args.reutilizar, args.salida, args.restantes)
    )
    if salida.exists() or len({origen, salida, restantes}) != 3:
        parser.error("Indica un directorio final nuevo y un directorio independiente para los casos restantes")
    datos = leer(manifiesto)
    casos, _ = web.seleccion(datos["casos"])
    previo = leer(origen / "progreso-privado.json")
    anterior = previo["firma"]
    if anterior["experimento"] != "definiciones-v2" or tuple(anterior["campos"]) != web.FIELDS:
        parser.error("La ejecución de origen debe contener las tres variables con definiciones-v2")
    if args.solo_guardados:
        firma, pdfs, reutilizados, nuevos = combinar_guardados(
            previo, leer(restantes / "progreso-privado.json"), casos,
            hashlib.sha256(manifiesto.read_bytes()).hexdigest(),
        )
    else:
        pdfs = {caso["id"]: [hashlib.sha256(web.ruta_privada(manifiesto.parent / path).read_bytes()).hexdigest()
                             for path in caso["pdfs"]] for caso in casos}
        modelo = anterior["modelo"]
        modelos = web._transportar("/api/tags", None, 2).get("models", [])
        digest = next((item.get("digest") for item in modelos if item.get("name") == modelo), None)
        if not digest:
            parser.error("El modelo de la ejecución de origen debe estar instalado localmente")
        firma = {
            "commit": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=web.REPO, text=True).strip(),
            "experimento": "definiciones-v2", "codigo_sha256": codigo_sha256(),
            "ollama": web._transportar("/api/version", None, 2).get("version"), "presupuesto_thinking": None,
            "modelo": modelo, "digest": digest, "campos": list(web.FIELDS),
            "manifiesto_sha256": hashlib.sha256(manifiesto.read_bytes()).hexdigest(),
        }
        reutilizados = verificar_progreso(previo, firma, pdfs)
        ids_reutilizados = {caso["caso"] for caso in reutilizados}
        pendientes = [caso["id"] for caso in casos if caso["id"] not in ids_reutilizados]
        nuevos = []
        if pendientes:
            argv = ["--manifiesto", str(manifiesto), "--salida", str(restantes), "--modelo", modelo,
                    "--experimento", "definiciones-v2", *[arg for id_ in pendientes for arg in ("--caso", id_)]]
            if restantes.exists():
                argv.append("--reanudar")
            web.main(argv)
            nuevos = verificar_progreso(leer(restantes / "progreso-privado.json"), firma, pdfs)
            if [caso["caso"] for caso in nuevos] != pendientes:
                raise ValueError("La ejecución restante todavía no cubre todos los casos pendientes")
    reunidos = {caso["caso"]: caso for caso in (*reutilizados, *nuevos)}
    agregado, detalles = recalcular([reunidos[caso["id"]] for caso in casos], casos)
    identidad = {k: v for k, v in firma.items() if k != "campos"}
    agregado.update(identidad, variables=firma["campos"],
                    casos_reutilizados=len(reutilizados), casos_nuevos=len(nuevos))
    agregado["comparacion_manual"] = web.comparar(agregado, detalles, casos, web.FIELDS, datos["baseline_manual"])
    comparacion_privada = agregado["comparacion_manual"].pop("casos")
    salida.mkdir(mode=0o700)
    web.guardar_json(salida / "agregado.json", agregado)
    web.guardar_json(salida / "detalle-privado.json", {"casos": detalles, "comparacion_manual": comparacion_privada})
    ids = [caso["id"] for caso in casos]
    web.guardar_json(salida / "progreso-privado.json", {
        "firma": {**firma, "casos": ids, "pdf_sha256": [pdfs[id_] for id_ in ids]}, "casos": detalles,
    })
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
