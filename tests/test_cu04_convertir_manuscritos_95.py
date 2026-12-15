import json
import hashlib
import tempfile
import unittest
from pathlib import Path

from experiments.extraccion_clinica_poc import convertir_manuscritos_95 as conversor


class ConverterTest(unittest.TestCase):
    def test_salida_ciega_conserva_referencias_y_paddle(self):
        with tempfile.TemporaryDirectory() as tmp:
            raiz = Path(tmp)
            referencias = []
            resultados = []
            paginas = []
            indice = {"version": 1, "task_a_crops": [], "task_b_full_pages": []}
            for i in range(21):
                id_ = f"{i:024x}"
                pagina = f"{i % 14 + 256:024x}"
                caja = [.1, .2, .5, .6]
                estado = "confirmada" if i < 17 else "pendiente"
                indice["task_a_crops"].append({"id": id_, "file": f"recortes/{id_}.png"})
                referencias.append({"id": id_, "page_id": pagina, "alias": "privado",
                                    "original_page": i % 14 + 1, "region_id": str(i),
                                    "bbox": caja, "review_status": estado, "human_best_reading": "Texto ficticio",
                                    "crop_sha256": "a" * 64})
                resultados.append({"alias": "privado", "page": i % 14 + 1, "id": str(i),
                                   "bbox": caja, "review": estado, "scoreable": i < 17,
                                   "label": "Etiqueta de auditoría", "reference": "Lectura provisional",
                                   "proposed": "Texto ficticio", "paddle_crop_text": "Texto ficticio",
                                   "paddle_benchmark_assigned": "", "crop_ms": 8})
                if i < 14:
                    paginas.append({"id": pagina, "alias": "privado", "original_page": i+1, "sha256": "b" * 64})
                    indice["task_b_full_pages"].append({"id": pagina, "file": f"paginas/{pagina}.png"})
            (raiz / "archivos").mkdir()
            for p in paginas:
                (raiz / "archivos" / f"privado-p{p['original_page']}.json").write_text(json.dumps({
                    "alias": "privado", "page": p["original_page"],
                    "full_page": {"time_ms": 10, "blocks": [{"page_bbox": [.1, .2, .5, .6]}]},
                }))
            ciegos, clave = conversor.adaptar(indice, {"version": 1, "regions": referencias, "pages": paginas},
                                             {"summary": {"scoreable": 17}, "regions": resultados}, raiz / "archivos")
            self.assertEqual(len(ciegos["recortes"]), 21)
            self.assertEqual(len(ciegos["paginas"]), 14)
            self.assertNotIn("privado", json.dumps(ciegos))
            primera = clave["paginas"][0]
            self.assertEqual(primera["regiones"][0]["texto"], "Texto ficticio")
            self.assertEqual(primera["regiones"][0]["paddle_recorte"], "Texto ficticio")
            self.assertEqual(primera["regiones"][0]["paddle_pagina"], "")
            self.assertEqual(primera["paddle_cajas"], [[.1, .2, .5, .6]])

            auditoria = raiz / "auditoria-20261206"
            entradas = auditoria / "vlm-blindado/inputs"
            datos = b"Bytes ficticios de una imagen"
            huella = hashlib.sha256(datos).hexdigest()
            for tipo, clave_indice in conversor.TAREAS.items():
                (entradas / tipo).mkdir(parents=True)
                for item in indice[clave_indice]:
                    (entradas / item["file"]).write_bytes(datos)
            for item in referencias:
                item["crop_sha256"] = huella
            for item in paginas:
                item["sha256"] = huella
            (entradas / "lote-modelo.json").write_text(json.dumps(indice))
            clave_original = entradas.parent / "referencias-privadas.json"
            clave_original.write_text(json.dumps({"version": 1, "regions": referencias, "pages": paginas}))
            original = clave_original.read_bytes()
            (auditoria / "resultados-por-caso.json").write_text(json.dumps(
                {"summary": {"scoreable": 17}, "regions": resultados}))
            (raiz / "salidas").mkdir()
            (raiz / "archivos").rename(raiz / "salidas/paddle-mismo-render")
            salida = raiz / "nuevo"
            conversor.convertir(raiz, salida)
            recibidos = json.loads((salida / "entradas/indices-recortes-95.json").read_text())["imagenes"]
            self.assertEqual(len(recibidos), 21)
            self.assertTrue(all(set(i) == {"id", "archivo"} for i in recibidos))
            self.assertEqual((salida / "entradas" / recibidos[0]["archivo"]).read_bytes(), datos)
            self.assertEqual(clave_original.read_bytes(), original)
            self.assertFalse((salida / "entradas/clave-95-privada.json").exists())
            with self.assertRaisesRegex(ValueError, "salida nuevo"):
                conversor.convertir(raiz, salida)
            (entradas / indice["task_a_crops"][0]["file"]).write_bytes(b"distintos")
            with self.assertRaisesRegex(ValueError, "huella archivada"):
                conversor.convertir(raiz, raiz / "alterado")
            self.assertFalse((raiz / "alterado").exists())
