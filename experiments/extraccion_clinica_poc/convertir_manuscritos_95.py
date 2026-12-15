"""Adapta el lote cegado original de la auditoría a los índices de #95."""

import argparse
import hashlib
import os
import re
import tempfile
from pathlib import Path

from . import benchmark_vlm_95 as vlm
from .benchmark_web_94 import guardar_json, ruta_privada

EVALUABLES = {"confirmada", "corregida"}
ESTADOS = EVALUABLES | {"pendiente", "ilegible"}
TAREAS = {"recortes": "task_a_crops", "paginas": "task_b_full_pages"}


def indexar(filas, clave):
    resultado = {clave(f): f for f in filas}
    if len(resultado) != len(filas):
        raise ValueError("Identificadores duplicados en el lote")
    return resultado


def adaptar(indice, referencias, auditoria, paddle):
    if indice["version"] != 1 or referencias["version"] != 1:
        raise ValueError("Versión del lote cegado incompatible")
    ciegos = {tipo: indexar(indice[clave], lambda f: f["id"]) for tipo, clave in TAREAS.items()}
    regiones = indexar(referencias["regions"], lambda f: f["id"])
    paginas = indexar(referencias["pages"], lambda f: f["id"])
    archivo = indexar(auditoria["regions"], lambda f: (f["alias"], f["page"], f["id"]))
    if (len(regiones), len(paginas), len(archivo)) != (21, 14, 21):
        raise ValueError("Se esperaban 21 regiones y 14 páginas")
    if ciegos["recortes"].keys() != regiones.keys() or ciegos["paginas"].keys() != paginas.keys():
        raise ValueError("Los índices de imagen y la clave privada no coinciden")
    if ciegos["recortes"].keys() & ciegos["paginas"].keys():
        raise ValueError("Un ID opaco aparece en las dos condiciones")

    for tipo, entradas in ciegos.items():
        for id_, entrada in entradas.items():
            if not re.fullmatch(r"[a-f0-9]{24}", id_) or entrada["file"] != f"{tipo}/{id_}.png":
                raise ValueError("El lote contiene una ruta de imagen que no cumple el formato cegado")

    por_pagina = {}
    for id_, pagina in paginas.items():
        alias, numero = pagina["alias"], pagina["original_page"]
        if not re.fullmatch(r"[A-Za-z0-9_-]+", alias) or type(numero) is not int or numero < 1:
            raise ValueError("Identidad de página inválida")
        archivada = vlm.leer(ruta_privada(paddle / f"{alias}-p{numero}.json"))
        if (archivada["alias"], archivada["page"]) != (alias, numero):
            raise ValueError("La detección archivada de Paddle corresponde a otra página")
        deteccion = archivada["full_page"]
        cajas = [b["page_bbox"] for b in deteccion["blocks"]]
        if any(not vlm.caja_valida(caja) for caja in cajas):
            raise ValueError("La detección archivada contiene cajas inválidas")
        por_pagina[id_] = {"id": id_, "regiones": [], "paddle_cajas": cajas,
                           "paddle_pagina_ms": deteccion["time_ms"]}

    vistos = set()
    evaluables = 0
    for id_, region in regiones.items():
        clave = (region["alias"], region["original_page"], region["region_id"])
        archivada = archivo[clave]
        id_pagina = region["page_id"]
        pagina = paginas[id_pagina]
        texto, estado, caja = region["human_best_reading"], region["review_status"], region["bbox"]
        if (clave in vistos or clave[:2] != (pagina["alias"], pagina["original_page"])
                or (texto, estado, caja) != (archivada["proposed"], archivada["review"], archivada["bbox"])
                or estado not in ESTADOS or not vlm.caja_valida(caja)):
            raise ValueError("La anotación cegada y la auditoría archivada no coinciden")
        vistos.add(clave)
        evaluable = estado in EVALUABLES
        if evaluable != archivada["scoreable"] or (evaluable and not texto.strip()):
            raise ValueError("La referencia evaluable no coincide con la auditoría")
        evaluables += evaluable
        por_pagina[id_pagina]["regiones"].append({
            "recorte": id_, "caja": caja, "estado": estado, "texto": texto,
            "etiqueta": None, "etiqueta_auditoria": archivada["label"],
            "paddle_recorte": archivada["paddle_crop_text"],
            "paddle_pagina": archivada["paddle_benchmark_assigned"],
            "paddle_recorte_ms": archivada["crop_ms"],
        })
    if (vistos != archivo.keys() or any(not p["regiones"] for p in por_pagina.values())
            or evaluables != 17 or auditoria["summary"]["scoreable"] != evaluables):
        raise ValueError("La conversión no conserva las 17 referencias evaluables")
    return ciegos, {"paginas": list(por_pagina.values())}


def convertir(origen, salida):
    origen, salida = ruta_privada(origen), ruta_privada(salida)
    auditoria = origen / "auditoria-20261206"
    blindado = auditoria / "vlm-blindado"
    entradas = blindado / "inputs"
    indice = vlm.leer(ruta_privada(entradas / "lote-modelo.json"))
    referencias = vlm.leer(ruta_privada(blindado / "referencias-privadas.json"))
    archivo = vlm.leer(ruta_privada(auditoria / "resultados-por-caso.json"))
    ciegos, clave = adaptar(indice, referencias, archivo, origen / "salidas/paddle-mismo-render")
    huellas = {"recortes": {r["id"]: r["crop_sha256"] for r in referencias["regions"]},
               "paginas": {p["id"]: p["sha256"] for p in referencias["pages"]}}
    if salida.exists():
        raise ValueError("Indica un directorio de salida nuevo")
    salida.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=salida.parent) as tmp:
        preparado = Path(tmp) / "lote"
        raiz_entradas = preparado / "entradas"
        clave_dir = preparado / "privado"
        clave_dir.mkdir(mode=0o700, parents=True)
        for tipo, items in ciegos.items():
            (raiz_entradas / tipo).mkdir(mode=0o700, parents=True)
            imagenes = []
            for id_, item in items.items():
                relativo = item["file"]
                contenido = ruta_privada(entradas / relativo).read_bytes()
                if hashlib.sha256(contenido).hexdigest() != huellas[tipo][id_]:
                    raise ValueError("Una imagen no coincide con su huella archivada")
                with (raiz_entradas / relativo).open("xb") as imagen:
                    imagen.write(contenido)
                (raiz_entradas / relativo).chmod(0o600)
                imagenes.append({"id": id_, "archivo": relativo})
            guardar_json(raiz_entradas / f"indices-{tipo}-95.json", {"imagenes": imagenes})
        guardar_json(clave_dir / "clave-95-privada.json", clave)
        preparado.chmod(0o700)
        raiz_entradas.chmod(0o700)
        preparado.rename(salida)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--origen", type=Path, required=True)
    parser.add_argument("--salida", type=Path, required=True)
    args = parser.parse_args(argv)
    os.umask(0o077)
    try:
        convertir(args.origen, args.salida)
    except (OSError, KeyError, TypeError, ValueError):
        parser.exit(2, "Conversión cancelada. Revisa la estructura, las huellas y el directorio de salida.\n")
    print("Conversión validada: 21 regiones, 14 páginas, 17 referencias evaluables.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
