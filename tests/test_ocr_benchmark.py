import csv
import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pymupdf

from demo.ocr_benchmark.fixtures import create_fixtures
from src.ocr_benchmark.annotate import Editor, read_annotations, save_annotations, selection_box
from src.ocr_benchmark.config import FULL_PAGE, ROOT, Cell, ConfigError, Document, Region, load_config, load_regions
from src.ocr_benchmark.engines import checkbox
from src.ocr_benchmark.metrics import combined_scores, score, text_scores
from src.ocr_benchmark.pdf import Block, EngineError, Extraction, digital, open_pdf, render
from src.ocr_benchmark.report import export, same_regions
from src.ocr_benchmark.runner import build_jobs, run, system_metadata


class FixtureTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.workspace = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.workspace.cleanup)
        cls.root = Path(cls.workspace.name)
        cls.inputs = cls.root / "fixtures"
        create_fixtures(cls.inputs)
        cls.settings = load_config(ROOT / "demo/ocr_benchmark/sintetico.json", cls.inputs)
        cls.annotations = cls.inputs / "anotaciones.json"
        cls.regions = load_regions(cls.annotations, cls.settings.documents)

    def test_pdf_visibility_and_characters(self):
        with open_pdf(self.inputs / "digital.pdf") as pdf:
            result = digital(pdf[0], FULL_PAGE, ())
            self.assertNotIn("CUBIERTO", result.text)
            self.assertTrue(result.warnings)
            region = next(item for item in self.regions if item.key == "caracteres")
            self.assertEqual(score(region, result)["cer"], 0)
            self.assertTrue(all(block.source == "pymupdf" for block in result.blocks))

    def test_invisible_ocr_layer(self):
        with pymupdf.open() as pdf:
            page = pdf.new_page()
            page.insert_text((30, 80), "Visible")
            page.insert_text((30, 120), "Invisible", render_mode=3)
            self.assertEqual(digital(page, FULL_PAGE, ()).text, "Visible")

    def test_render_rotated_crop_and_mask(self):
        with pymupdf.open() as pdf:
            page = pdf.new_page(width=300, height=200)
            page.draw_rect((30, 30, 90, 55), fill=(0, 0, 0), width=0)
            page.set_rotation(90)
            box = (0.70, 0.095, 0.86, 0.31)
            masked = (0.72, 0.099, 0.853, 0.301)
            original = render(page, box, 144)
            self.assertEqual(min(original.pixmap.samples), 0)
            self.assertGreater(original.page_bbox((0, 0, 5, 5))[0], 0.69)
            cleaned = render(page, box, 144, (masked,))
            self.assertEqual(min(cleaned.pixmap.samples), 255)

    def test_checkbox_states_and_abstention(self):
        with open_pdf(self.inputs / "formulario.pdf") as pdf:
            for region in (item for item in self.regions if item.kind == "casilla"):
                result = checkbox(pdf[0], region.bbox, (), 300)
                self.assertEqual(result.checkbox, region.checkbox)
            self.assertEqual(checkbox(pdf[0], (0.02, 0.02, .07, .07), (), 300).checkbox,
                             "indeterminada")

    def test_annotations_reject_editorial_fragments_and_excluded_overlap(self):
        document = json.loads(self.annotations.read_text(encoding="utf-8"))
        document["regions"][0]["text"] = "TEXTO [DUDOSO: fragmento]"
        path = self.root / "invalido.json"
        path.write_text(json.dumps(document), encoding="utf-8")
        with self.assertRaises(ConfigError):
            load_regions(path, self.settings.documents)
        document["regions"][0]["text"] = "TEXTO"
        document["regions"][1]["bbox"] = document["regions"][0]["bbox"]
        path.write_text(json.dumps(document), encoding="utf-8")
        with self.assertRaises(ConfigError):
            load_regions(path, self.settings.documents)

    def test_editor_selection_matches_page_at_two_resolutions(self):
        with open_pdf(self.inputs / "digital.pdf") as pdf:
            page = pdf[0]
            for dpi in (72, 144):
                raster = render(page, FULL_PAGE, dpi)
                scale = dpi / 72
                self.assertEqual(selection_box(raster, (360 * scale, 240 * scale),
                                                (0, 0)),
                                 [0, 0, round(360 / page.rect.width, 6),
                                  round(240 / page.rect.height, 6)])

    def test_editor_saves_regions_for_benchmark_and_keeps_existing_json_on_errors(self):
        path = self.root / "editor.json"
        initial = read_annotations(path)
        updated = read_annotations(self.annotations)
        save_annotations(path, initial, updated, self.settings.documents)
        self.assertEqual(load_regions(path, self.settings.documents), self.regions)
        invalid = updated | {"regions": [updated["regions"][0] | {"text": "[ILEGIBLE]"}]}
        with self.assertRaises(ConfigError):
            save_annotations(path, updated, invalid, self.settings.documents)
        with self.assertRaises(ConfigError):
            save_annotations(path, initial, updated, self.settings.documents)
        self.assertEqual(read_annotations(path), updated)

    def editor_with_annotations(self, selection):
        editor = Editor.__new__(Editor)
        editor.path = self.root / f"{self.id().rsplit('.', 1)[-1]}.json"
        editor.path.write_bytes(self.annotations.read_bytes())
        editor.data = read_annotations(editor.path)
        editor.documents = self.settings.documents
        editor.doc = next(doc for doc in editor.documents if doc.key == "formulario")
        editor.page_number = 1
        editor.index, editor.box, editor.cells = None, None, []
        editor.root = object()
        for name in ("regions", "canvas", "notice", "kind", "status", "reason", "checkbox",
                     "transcript", "messagebox", "refresh_fields", "outline"):
            setattr(editor, name, Mock())
        editor.kind.get.return_value = editor.doc.kind
        editor.messagebox.askyesno.return_value = True
        editor.regions.curselection.return_value = selection
        editor.refresh_list()
        editor.regions.reset_mock()
        return editor

    def test_editor_deletes_only_the_selected_region_and_redraws(self):
        editor = self.editor_with_annotations((0,))
        editor.load()
        editor.outline.reset_mock()
        editor.regions.curselection.return_value = (1,)
        original = editor.data
        expected = [entry for entry in original["regions"] if entry["id"] != "prestamo"]

        editor.delete()

        editor.messagebox.askyesno.assert_called_once_with(
            "Eliminar ROI", "¿Eliminar la ROI prestamo?", default="no", parent=editor.root)
        self.assertEqual(read_annotations(editor.path), original | {"regions": expected})
        remaining_on_page = [entry for entry in expected if entry["document"] == editor.doc.key]
        self.assertEqual(
            [call.args[1] for call in editor.regions.insert.call_args_list],
            [f"{entry['id']} · {entry['kind']} · {entry['status']}" for entry in remaining_on_page])
        editor.canvas.delete.assert_called_with("box")
        self.assertEqual([call.args[0] for call in editor.outline.call_args_list],
                         [entry["bbox"] for entry in remaining_on_page])
        self.assertIsNone(editor.index)
        self.assertIsNone(editor.box)
        editor.regions.selection_clear.assert_called_once()

    def test_editor_cancels_deletion_without_changing_file(self):
        editor = self.editor_with_annotations((0,))
        editor.messagebox.askyesno.return_value = False
        before = editor.path.read_bytes()
        editor.delete()
        editor.messagebox.askyesno.assert_called_once()
        self.assertEqual(editor.path.read_bytes(), before)
        editor.regions.delete.assert_not_called()

    def test_editor_delete_without_selection_does_not_use_loaded_region(self):
        editor = self.editor_with_annotations((0,))
        editor.load()
        editor.regions.curselection.return_value = ()
        before = editor.path.read_bytes()
        editor.delete()
        editor.messagebox.askyesno.assert_not_called()
        editor.notice.set.assert_called_with("Selecciona una ROI de la lista para eliminarla.")
        self.assertEqual(editor.path.read_bytes(), before)

    def test_editor_delete_preserves_concurrent_changes(self):
        editor = self.editor_with_annotations((1,))
        original = editor.data
        entries = original["regions"].copy()
        entries[0] = entries[0] | {"text": "Actualización sintética"}
        save_annotations(editor.path, original, original | {"regions": entries}, editor.documents)
        concurrent = editor.path.read_bytes()

        editor.delete()

        self.assertEqual(editor.path.read_bytes(), concurrent)
        self.assertIs(editor.data, original)
        self.assertIn("El JSON cambió en otra sesión", editor.messagebox.showerror.call_args.args[1])
        editor.regions.delete.assert_not_called()

    def test_editor_can_create_and_edit_regions_after_deletion(self):
        editor = self.editor_with_annotations((0,))
        editor.delete()
        editor.box = [0.1, 0.1, 0.2, 0.2]
        editor.status.get.return_value = "validada"
        editor.transcript.get.return_value = "Nueva región sintética"
        editor.save()
        saved = load_regions(editor.path, editor.documents)[-1]
        self.assertEqual(saved.text, "Nueva región sintética")

        editor.regions.curselection.return_value = (len(editor.indices) - 1,)
        editor.load()
        editor.transcript.get.return_value = "Región sintética editada"
        editor.save()
        edited = load_regions(editor.path, editor.documents)
        self.assertEqual(len(edited), len(self.regions))
        self.assertEqual(edited[-1], replace(saved, text="Región sintética editada"))

    def test_transcript_accepts_unicode_keysyms_and_dead_acute_without_duplicate_input(self):
        editor = Editor.__new__(Editor)
        editor.transcript = Mock()
        editor.pending_dead_key = None
        event = lambda keysym, char="", state=0: SimpleNamespace(keysym=keysym, char=char, state=state)

        self.assertEqual(editor.on_transcript_key(event("ñ")), "break")
        editor.transcript.insert.assert_called_with("insert", "ñ")
        self.assertEqual(editor.on_transcript_key(event("ª")), "break")
        editor.transcript.insert.assert_called_with("insert", "ª")
        self.assertEqual(editor.on_transcript_key(event("dead_acute")), "break")
        self.assertEqual(editor.on_transcript_key(event("o", "o")), "break")
        editor.transcript.insert.assert_called_with("insert", "ó")
        self.assertIsNone(editor.on_transcript_key(event("ó", "ó")))
        self.assertIsNone(editor.on_transcript_key(event("v", "", 4)))

        phrase = "Peña, revisión en la 3ª planta. ¿A las 10:45?"
        doc = self.settings.documents[0]
        path = self.root / "unicode-reabierto.json"
        empty = {"version": 1, "regions": []}
        updated = {"version": 1, "regions": [{
            "document": doc.key, "page": 1, "id": "texto-es", "kind": "texto",
            "status": "validada", "bbox": [0.1, 0.1, 0.8, 0.2], "text": phrase,
        }]}
        save_annotations(path, empty, updated, (doc,))
        self.assertEqual(read_annotations(path)["regions"][0]["text"], phrase)
        self.assertEqual(load_regions(path, (doc,))[0].text, phrase)

    def test_ilegible_review_reopens_without_text_and_remains_visible_to_ocr(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            pdf_path = base / "sintetico.pdf"
            with pymupdf.open() as pdf:
                page = pdf.new_page(width=600, height=800)
                page.insert_text((72, 100), "REVISION VISIBLE", fontsize=18)
                page.insert_text((72, 240), "ZONA TAPADA", fontsize=18)
                pdf.save(pdf_path)
            doc = Document("sintetico", "D01", pdf_path, "digital", (1,))
            path = base / "anotaciones.json"
            empty = {"version": 1, "regions": []}
            initial = {"version": 1, "regions": [{
                "document": doc.key, "page": 1, "id": "tapada", "kind": "texto",
                "status": "excluida", "reason": "tapada", "bbox": [0.10, 0.27, 0.50, 0.34],
            }]}
            save_annotations(path, empty, initial, (doc,))

            editor = Editor.__new__(Editor)
            editor.path, editor.data, editor.documents = path, initial, (doc,)
            editor.doc, editor.page_number = doc, 1
            editor.index, editor.box, editor.cells = None, [0.10, 0.08, 0.50, 0.16], []
            editor.indices = [0]
            editor.root = object()
            for name in ("kind", "status", "reason", "checkbox", "transcript", "notice",
                         "messagebox", "refresh_list", "draw_boxes"):
                setattr(editor, name, Mock())
            editor.kind.get.return_value = "texto"
            editor.status.get.return_value = "Ilegible · revisar"
            editor.reason.get.return_value = "ilegible"
            editor.save()

            saved = read_annotations(path)
            self.assertEqual(len(saved["regions"]), 2)
            review = saved["regions"][1]
            self.assertEqual(review["status"], "ilegible_revisar")
            self.assertEqual(review["reason"], "ilegible")
            self.assertEqual(review["bbox"], [0.10, 0.08, 0.50, 0.16])
            self.assertNotIn("text", review)
            self.assertEqual(load_regions(path, (doc,))[1].reason, "ilegible")

            reopened = Editor.__new__(Editor)
            reopened.data = read_annotations(path)
            reopened.doc, reopened.page_number = doc, 1
            reopened.indices, reopened.index = [0, 1], None
            for name in ("regions", "kind", "status", "reason", "checkbox", "transcript",
                         "refresh_fields", "draw_boxes", "notice"):
                setattr(reopened, name, Mock())
            reopened.regions.curselection.return_value = (1,)
            reopened.load()
            reopened.status.set.assert_called_with("Ilegible · revisar")
            reopened.reason.set.assert_called_with("ilegible")
            self.assertEqual(reopened.box, review["bbox"])

            regions = load_regions(path, (doc,))
            jobs = build_jobs((doc,), regions, None)
            raw_path = base / "extracciones.jsonl"
            options = SimpleNamespace(engines=("pymupdf",), repeats=1, timeout=5)
            with raw_path.open("w", encoding="utf-8") as raw:
                _, rows = run(self.settings, jobs, options, raw)
            self.assertEqual([row["status"] for row in rows], ["EJECUTADO", "EXCLUIDA", "EJECUTADO"])
            self.assertEqual(rows[-1]["reference"], "ilegible_revisar")
            self.assertNotIn("page_projection", rows[0])
            self.assertNotIn("cer", rows[-1])
            self.assertNotIn("wer", rows[-1])
            self.assertEqual(len([row for row in rows if "cer" in row]), 0)
            raw = [json.loads(line) for line in raw_path.read_text(encoding="utf-8").splitlines()]
            self.assertEqual(len(raw), 2)
            self.assertIn("REVISION VISIBLE", raw[0]["text"])
            self.assertIn("REVISION VISIBLE", raw[1]["text"])
            self.assertNotIn("ZONA TAPADA", raw[0]["text"])

    def test_page_without_annotations_exports_preliminary_report(self):
        jobs = build_jobs(self.settings.documents[:1], [], None)
        with tempfile.TemporaryDirectory() as path:
            output = Path(path)
            options = SimpleNamespace(engines=("pymupdf", "pp-ocrv6"), repeats=2,
                                      timeout=10, init_timeout=10, device="cpu", vl_device=None,
                                      paddle_python=None, models=Path(path))
            motors, records = run(self.settings, jobs, options, None)
            export(output, self.settings, jobs, motors, records, options, system_metadata())
            report = (output / "conclusiones.md").read_text(encoding="utf-8")
            self.assertIn("Métricas de precisión pendientes", report)
            self.assertIn("NO EJECUTADO", report)
            self.assertNotIn("Índice sintético", report)
            self.assertNotIn("digital.pdf", report)
            with (output / "metricas.csv").open(encoding="utf-8") as source:
                self.assertEqual(len(list(csv.DictReader(source))), 2)
            self.assertNotIn("cer", records[0])
            self.assertEqual(len(records[0]["seconds"]), 2)

    def test_annotation_is_only_scored_on_its_region(self):
        jobs = build_jobs(self.settings.documents[:1], self.regions, None)
        with tempfile.TemporaryDirectory() as path:
            options = SimpleNamespace(engines=("pymupdf",), repeats=1, timeout=5)
            raw = Path(path) / "raw.jsonl"
            with raw.open("w", encoding="utf-8") as output:
                _, records = run(self.settings, jobs, options, output)
            self.assertIsNone(records[0]["region"])
            self.assertNotIn("cer", records[0])
            self.assertEqual(records[1]["cer"], 0)
            self.assertEqual(records[2]["status"], "EXCLUIDA")
            self.assertNotIn("CUBIERTO", raw.read_text(encoding="utf-8"))

    def test_pending_checkboxes_are_not_classified(self):
        validated = next(region for region in self.regions if region.kind == "casilla")
        pending = replace(validated, status="pendiente", checkbox=None)
        jobs = build_jobs(self.settings.documents, [pending], [pending.key])
        options = SimpleNamespace(engines=("casillas",), repeats=1, timeout=5)
        _, rows = run(self.settings, jobs, options, None)
        self.assertEqual(rows[0]["status"], "NO EJECUTADO")
        self.assertNotIn("checkbox_decided", rows[0])

    def test_missing_pdf_uses_safe_diagnostic(self):
        with self.assertRaisesRegex(EngineError, "^PDF ausente$"):
            open_pdf(self.root / "nombre-privado.pdf")

    def test_failed_document_does_not_erase_valid_document(self):
        jobs = build_jobs(self.settings.documents[:2], [], None)
        options = SimpleNamespace(engines=("pymupdf",), repeats=1, timeout=5)
        with patch("src.ocr_benchmark.runner.open_pdf", side_effect=[
            EngineError("PDF dañado"), open_pdf(jobs[1].document.path),
        ]):
            _, rows = run(self.settings, jobs, options, None)
        self.assertEqual([row["status"] for row in rows], ["ERROR", "EJECUTADO"])


class MetricTest(unittest.TestCase):
    def test_error_rates_and_micro_average(self):
        self.assertEqual(text_scores("Cafe\u0301\n  12", "Café 12")["cer"], 0)
        self.assertEqual(text_scores("á", "ab")["cer"], 2)
        self.assertEqual(text_scores("a b", "a")["wer"], .5)
        self.assertEqual(combined_scores([text_scores("a", ""), text_scores("abcd", "abcd")]),
                         (.2, .5))

    def test_pairing_intersects_exact_documents_and_regions(self):
        common = {"document": "D01", "document_kind": "impreso", "page": 1,
                  "status": "EJECUTADO", "reference": "validada", "kind": "impreso",
                  "blocks": 1, "located_blocks": 1, "route": "ocr", "median_seconds": 1}
        rows = [common | {"engine": engine, "region": region} | text_scores("a", text)
                for engine, region, text in [
                    ("primero", "R001", "a"), ("primero", "R002", "z"),
                    ("segundo", "R002", "a"), ("segundo", "R003", "z"),
                ]]
        first, second = same_regions(rows, "impreso", "primero", "segundo")
        self.assertEqual(first["text_regions"], 1)
        self.assertEqual((first["cer"], second["cer"]), (1, 0))

    def test_table_scores_positions_and_does_not_assign_multi_cell_lines(self):
        left, right = (0, 0, .5, 1), (.5, 0, 1, 1)
        region = Region("x", 1, "table", "R001", "tabla", FULL_PAGE, "validada",
                        cells=(Cell(1, 1, left, "A"), Cell(1, 2, right, "B")))
        prediction = Extraction((Block("B", left, "tesseract"), Block("A", right, "tesseract"),
                                 Block("A B", FULL_PAGE, "tesseract")))
        result = score(region, prediction)
        self.assertEqual(result["cells_exact"], 0)
        self.assertEqual(result["unassigned_blocks"], 1)
        self.assertNotIn("cer", result)
        native = Block("<table><tr><td>A</td><td>B</td></tr></table>", FULL_PAGE,
                       "paddleocr-vl", label="table")
        result = score(region, Extraction((native,)))
        self.assertTrue(result["table_shape_exact"])
        self.assertEqual(result["cells_exact"], 2)

    def test_checkbox_abstention_is_accounted_for(self):
        region = Region("x", 1, "box", "R001", "casilla", FULL_PAGE, "validada",
                        checkbox="sin_marcar")
        result = score(region, Extraction(checkbox="indeterminada"))
        self.assertEqual(result, {"checkbox_decided": False, "checkbox_correct": False})


class FullPageAndControlsTest(unittest.TestCase):
    def setUp(self):
        self.workspace = tempfile.TemporaryDirectory()
        self.addCleanup(self.workspace.cleanup)
        self.root = Path(self.workspace.name)
        self.inputs = self.root / "inputs"
        self.inputs.mkdir()
        self.pdf_path = self.inputs / "formulario_hostil.pdf"
        self._build_hostile_form_pdf(self.pdf_path)
        config_path = self.root / "config.json"
        config_path.write_text(json.dumps({
            "version": 1,
            "dataset": "sintetico",
            "dpi": 300,
            "cpu_threads": 2,
            "tesseract": {"languages": "spa+eng", "page_psm": 3, "region_psm": 6},
            "documents": [{"id": "hostil", "file": "formulario_hostil.pdf", "kind": "formulario", "pages": [1]}],
        }), encoding="utf-8")
        annotations_path = self.root / "annotations.json"
        annotations_path.write_text(json.dumps({
            "version": 1,
            "regions": [
                {
                    "document": "hostil", "page": 1, "id": "codigo", "kind": "formulario",
                    "bbox": [0.10, 0.22, 0.28, 0.36], "status": "validada", "text": "C20",
                },
                {
                    "document": "hostil", "page": 1, "id": "estadio", "kind": "formulario",
                    "bbox": [0.34, 0.22, 0.68, 0.36], "status": "validada", "text": "Estadio II",
                },
            ],
        }), encoding="utf-8")
        self.settings = load_config(config_path, self.inputs)
        self.regions = load_regions(annotations_path, self.settings.documents)

    @staticmethod
    def _build_hostile_form_pdf(destination: Path):
        width, height = 420, 320
        with pymupdf.open() as drawing, pymupdf.open() as pdf:
            source = drawing.new_page(width=width, height=height)
            source.insert_font(fontname="fixture", fontbuffer=pymupdf.Font("helv").buffer)
            source.insert_text((46, 48), "INFORME SINTETICO", fontsize=15, fontname="fixture")
            # Recuadros con borde vertical próximo al texto corto y segunda columna vecina
            source.draw_rect(pymupdf.Rect(46, 74, 114, 110), color=(0, 0, 0), width=1.5)
            source.insert_text((50, 98), "C20", fontsize=17, fontname="fixture")
            source.draw_rect(pymupdf.Rect(146, 74, 280, 110), color=(0, 0, 0), width=1.5)
            source.insert_text((154, 98), "Estadio II", fontsize=17, fontname="fixture")
            pix = source.get_pixmap(dpi=240)
            page = pdf.new_page(width=width, height=height)
            page.insert_image(page.rect, stream=pix.tobytes("png"))
            pdf.save(destination)

    def test_full_page_projection_exposes_clipping_and_column_fusion_hidden_by_crops(self):
        jobs = build_jobs(self.settings.documents, self.regions, None)
        # En FULL_PAGE el detector se come la 'C' ("20") y fusiona un bloque transversal;
        # en recortes aislados ambos campos salen perfectos ("C20" y "Estadio II").
        responses = [
            Extraction(route="ocr"),  # calentamiento
            Extraction((
                Block("20", (0.12, 0.24, 0.24, 0.34), "fake", "1.1"),
                Block("C20 Estadio II", (0.11, 0.24, 0.65, 0.34), "fake", "1.2"),
            ), route="ocr"),
            Extraction((Block("C20", (0.12, 0.24, 0.24, 0.34), "fake", "1.1"),), route="ocr"),
            Extraction((Block("Estadio II", (0.36, 0.24, 0.64, 0.34), "fake", "1.1"),), route="ocr"),
        ]
        fake_engine = SimpleNamespace(extract=Mock(side_effect=responses), metadata={"device": "cpu"}, close=lambda: None)
        options = SimpleNamespace(engines=("tesseract",), repeats=1, timeout=5, init_timeout=5,
                                  device="cpu", vl_device=None)
        with patch("src.ocr_benchmark.runner.basic_engine", return_value=fake_engine):
            motors, rows = run(self.settings, jobs, options, None)

        page_row, code_row, stage_row = rows
        self.assertIsNone(page_row["region"])
        self.assertNotIn("cer", page_row)
        # El recorte aislado da 0 % de error, pero la proyección de página completa detecta el fallo
        self.assertEqual(code_row["cer"], 0)
        self.assertGreater(code_row["page_cer"], 0)
        self.assertEqual(code_row["page_partial_blocks"], 1)
        self.assertEqual(stage_row["cer"], 0)
        self.assertEqual(stage_row["page_cer"], 1.0)
        self.assertEqual(stage_row["page_partial_blocks"], 1)

        with tempfile.TemporaryDirectory() as out_dir:
            output = Path(out_dir)
            export(output, self.settings, jobs, motors, rows, options, system_metadata())
            saved = json.loads((output / "metricas.json").read_text(encoding="utf-8"))
            summary = saved["summary"]["tesseract"]
            self.assertEqual(summary["cer"], 0)
            self.assertGreater(summary["page_cer"], 0)
            self.assertEqual(summary["page_text_regions"], 2)
            self.assertEqual(summary["page_partial_blocks"], 2)
            markdown = (output / "conclusiones.md").read_text(encoding="utf-8")
            self.assertIn("Proyección desde página completa", markdown)
            self.assertNotIn("Estadio II", markdown)

    def test_page_only_mode_scores_regions_from_single_full_page_pass(self):
        from src.ocr_benchmark.__main__ import setup_parser

        args = setup_parser().parse_args(["run", "--page-only"])
        self.assertTrue(args.page_only)
        jobs = build_jobs(self.settings.documents, self.regions, None, page_only=True)
        self.assertEqual(len(jobs), 1)
        self.assertIsNone(jobs[0].region)
        full_page_extraction = Extraction((
            Block("C20", (0.12, 0.24, 0.24, 0.34), "fake", "1.1"),
            Block("Estadio", (0.36, 0.24, 0.50, 0.34), "fake", "1.2"),
            Block("II", (0.52, 0.24, 0.62, 0.34), "fake", "1.2"),
        ), route="ocr")
        fake_engine = SimpleNamespace(
            extract=Mock(side_effect=[Extraction(route="ocr"), full_page_extraction]),
            metadata={"device": "cpu"}, close=lambda: None,
        )
        options = SimpleNamespace(engines=("tesseract",), repeats=1, timeout=5, init_timeout=5,
                                  device="cpu", vl_device=None)
        with patch("src.ocr_benchmark.runner.basic_engine", return_value=fake_engine):
            motors, rows = run(self.settings, jobs, options, None)
        self.assertEqual(fake_engine.extract.call_count, 2)
        with tempfile.TemporaryDirectory() as out_dir:
            output = Path(out_dir)
            export(output, self.settings, jobs, motors, rows, options, system_metadata())
            saved = json.loads((output / "metricas.json").read_text(encoding="utf-8"))
            summary = saved["summary"]["tesseract"]
            self.assertEqual(summary["page_text_regions"], 2)
            self.assertEqual(summary["page_cer"], 0)
            self.assertEqual(summary["page_wer"], 0)

    def test_detector_and_cpu_controls_load_from_config_cli_and_paddle_worker(self):
        from src.ocr_benchmark.__main__ import read_settings, setup_parser
        from src.ocr_benchmark import paddle_worker

        custom = self.root / "custom_config.json"
        custom.write_text(json.dumps({
            "version": 1,
            "dataset": "sintetico",
            "dpi": 240,
            "cpu_threads": 4,
            "tesseract": {"languages": "spa+eng", "page_psm": 11, "region_psm": 6},
            "paddle": {"mkldnn": True, "det_unclip_ratio": 1.9, "det_limit_side_len": 1280},
            "documents": [{"id": "hostil", "file": "formulario_hostil.pdf", "kind": "formulario", "pages": [1]}],
        }), encoding="utf-8")
        loaded = load_config(custom, self.inputs)
        self.assertTrue(loaded.paddle_mkldnn)
        self.assertEqual(loaded.paddle_det_unclip_ratio, 1.9)
        self.assertEqual(loaded.paddle_det_limit_side_len, 1280)

        args = setup_parser().parse_args([
            "run", "--config", str(custom), "--input-dir", str(self.inputs),
            "--dpi", "200", "--page-psm", "4", "--det-unclip-ratio", "2.1",
            "--det-limit-side-len", "960", "--no-mkldnn",
        ])
        with patch("src.ocr_benchmark.__main__.local_path", side_effect=lambda p, *_: Path(p).resolve()):
            overridden, _ = read_settings(args)
        self.assertEqual(overridden.dpi, 200)
        self.assertEqual(overridden.tesseract_page_psm, 4)
        self.assertEqual(overridden.paddle_det_unclip_ratio, 2.1)
        self.assertEqual(overridden.paddle_det_limit_side_len, 960)
        self.assertFalse(overridden.paddle_mkldnn)

        model_root = self.root / "models"
        for name in ("PP-OCRv6_small_det", "PP-OCRv6_small_rec"):
            target = model_root / "official_models" / name
            target.mkdir(parents=True)
            (target / "inference.pdiparams").write_bytes(b"sintetico")
        fake_paddle = SimpleNamespace(is_compiled_with_cuda=lambda: False, seed=lambda _: None, __version__="3.3.1")
        fake_ocr_cls = Mock(return_value="pipeline")
        fake_paddleocr_mod = SimpleNamespace(PaddleOCR=fake_ocr_cls, PaddleOCRVL=Mock())
        with patch.dict("sys.modules", {"paddle": fake_paddle, "paddleocr": fake_paddleocr_mod}):
            _, meta = paddle_worker.initialize(
                "pp-ocrv6", "cpu", 4, model_root,
                mkldnn=True, det_unclip_ratio=2.0, det_limit_side_len=1280,
            )
        kwargs = fake_ocr_cls.call_args.kwargs
        self.assertTrue(kwargs["enable_mkldnn"])
        self.assertEqual(kwargs["text_det_unclip_ratio"], 2.0)
        self.assertEqual(kwargs["text_det_limit_side_len"], 1280)
        self.assertEqual(kwargs["text_det_limit_type"], "max")
        self.assertTrue(meta["mkldnn"])
        self.assertEqual(meta["det_unclip_ratio"], 2.0)
        self.assertEqual(meta["det_limit_side_len"], 1280)

    def test_rejects_incompatible_cli_flags_and_out_of_range_detector_values(self):
        from src.ocr_benchmark.__main__ import benchmark, read_settings, setup_parser

        with self.assertRaises(ConfigError):
            benchmark(setup_parser().parse_args(["run", "--region", "codigo", "--page-only"]))
        for bad_args in (
            ["run", "--dpi", "50"],
            ["run", "--page-psm", "99"],
            ["run", "--det-unclip-ratio", "0.1"],
            ["run", "--det-limit-side-len", "100"],
        ):
            args = setup_parser().parse_args(bad_args + ["--config", str(self.root / "config.json"),
                                                         "--input-dir", str(self.inputs)])
            with patch("src.ocr_benchmark.__main__.local_path", side_effect=lambda p, *_: Path(p).resolve()):
                with self.assertRaises(ConfigError):
                    read_settings(args)

    def test_hostile_boxed_short_code_pdf_recovers_full_page_with_tesseract_when_available(self):
        import os
        import shutil
        from src.ocr_benchmark.engines import basic_engine
        from src.ocr_benchmark.metrics import project_regions

        env_patch = {}
        if shutil.which("tesseract") is None:
            local_root = ROOT / "data" / "ocr_benchmark" / "tesseract" / "root"
            local_bin = local_root / "usr" / "bin" / "tesseract"
            if not local_bin.is_file():
                self.skipTest("Tesseract no disponible en este entorno")
            env_patch = {
                "PATH": f"{local_bin.parent}:{os.environ.get('PATH', '')}",
                "LD_LIBRARY_PATH": str(local_root / "usr" / "lib" / "x86_64-linux-gnu"),
                "TESSDATA_PREFIX": str(local_root / "usr" / "share" / "tesseract-ocr" / "5" / "tessdata"),
            }
        with patch.dict("os.environ", env_patch):
            with open_pdf(self.pdf_path) as pdf:
                engine = basic_engine("tesseract", replace(self.settings, tesseract_page_psm=3), 30)
                extraction = engine.extract(pdf[0], FULL_PAGE, (), "pagina")
                self.assertTrue(all(block.text.strip() for block in extraction.blocks))
                projected = project_regions(self.regions, extraction)
                self.assertEqual(projected["codigo"]["page_cer"], 0)
                self.assertEqual(projected["estadio"]["page_cer"], 0)
                self.assertEqual(projected["codigo"]["page_partial_blocks"], 0)
                self.assertEqual(projected["estadio"]["page_partial_blocks"], 0)

    def test_case_and_doc_flags_filter_multi_sample_configs_and_resolve_symlink_base(self):
        from src.ocr_benchmark.__main__ import benchmark, setup_parser
        from src.ocr_benchmark.config import local_path

        second_pdf = self.inputs / "segundo.pdf"
        second_pdf.write_bytes(self.pdf_path.read_bytes())
        multi_cfg = self.root / "muestras.json"
        multi_cfg.write_text(json.dumps({
            "version": 1,
            "dataset": "sintetico",
            "dpi": 300,
            "cpu_threads": 2,
            "tesseract": {"languages": "spa+eng", "page_psm": 3, "region_psm": 6},
            "documents": [
                {"id": "alta_4_5", "case": "M1", "file": "formulario_hostil.pdf", "kind": "formulario", "pages": [1]},
                {"id": "radio_172", "case": "M1", "file": "segundo.pdf", "kind": "formulario", "pages": [1]},
                {"id": "consulta_m2", "case": "M2", "file": "segundo.pdf", "kind": "formulario", "pages": [1]},
            ],
        }), encoding="utf-8")
        loaded = load_config(multi_cfg, self.inputs)
        self.assertEqual([d.case for d in loaded.documents], ["M1", "M1", "M2"])

        ann_args = setup_parser().parse_args(["annotate", "--doc", "alta_4_5", "--page", "1"])
        self.assertEqual(ann_args.document, "alta_4_5")

        prev_args = setup_parser().parse_args(["preview", "--doc", "alta_4_5"])
        self.assertEqual(prev_args.document, "alta_4_5")

        run_args = setup_parser().parse_args([
            "run", "--config", str(multi_cfg), "--input-dir", str(self.inputs),
            "--case", "M1", "--doc", "radio_172", "--engine", "pymupdf", "--run-name", "test-m1-filter",
        ])
        out_root = self.root / "resultados"
        with patch("src.ocr_benchmark.__main__.RESULTS", out_root), \
             patch("src.ocr_benchmark.__main__.ROOT", self.root), \
             patch("src.ocr_benchmark.__main__.local_path", side_effect=lambda p, *_: Path(p).resolve()):
            self.assertEqual(benchmark(run_args), 0)
        saved = json.loads((out_root / "test-m1-filter" / "metricas.json").read_text(encoding="utf-8"))
        self.assertEqual([d["id"] for d in saved["documents"]], ["D02"])

        bad_case = setup_parser().parse_args([
            "run", "--config", str(multi_cfg), "--input-dir", str(self.inputs), "--case", "M5",
        ])
        with patch("src.ocr_benchmark.__main__.local_path", side_effect=lambda p, *_: Path(p).resolve()):
            with self.assertRaises(ConfigError):
                benchmark(bad_case)

        symlink_base = self.root / "enlace_inputs"
        symlink_base.symlink_to(self.inputs)
        self.assertEqual(local_path(symlink_base / "segundo.pdf", symlink_base), second_pdf.resolve())

    def test_docs_lists_sample_crops_and_rejects_missing_or_mislabeled_sample(self):
        from contextlib import redirect_stdout
        from io import StringIO

        from src.ocr_benchmark.__main__ import main

        sample = self.root / "M1.json"
        sample.write_text(json.dumps({
            "version": 1,
            "dataset": "sintetico",
            "dpi": 300,
            "cpu_threads": 2,
            "tesseract": {"languages": "spa+eng", "page_psm": 3, "region_psm": 6},
            "documents": [{"id": "alta_4_5", "case": "M1", "file": "formulario_hostil.pdf",
                           "kind": "formulario", "pages": [1, 2]}],
        }), encoding="utf-8")
        command = ["docs", "--config", str(sample), "--input-dir", str(self.inputs)]
        output = StringIO()
        with patch("src.ocr_benchmark.__main__.local_path", side_effect=lambda p, *_: Path(p).resolve()), \
             redirect_stdout(output):
            self.assertEqual(main(command), 0)
        self.assertIn("alta_4_5", output.getvalue())
        self.assertIn("pages=1,2", output.getvalue())
        self.assertNotIn("formulario_hostil.pdf", output.getvalue())

        missing = ["docs", "--config", str(self.root / "M2.json"), "--input-dir", str(self.inputs)]
        output = StringIO()
        with patch("src.ocr_benchmark.__main__.local_path", side_effect=lambda p, *_: Path(p).resolve()), \
             redirect_stdout(output):
            self.assertEqual(main(missing), 2)
        self.assertIn("M2 no está configurada", output.getvalue())

        wrong_sample = self.root / "M2.json"
        wrong_sample.write_text(sample.read_text(encoding="utf-8"), encoding="utf-8")
        output = StringIO()
        with patch("src.ocr_benchmark.__main__.local_path", side_effect=lambda p, *_: Path(p).resolve()), \
             redirect_stdout(output):
            self.assertEqual(main(missing), 2)
        self.assertIn("M2", output.getvalue())
        self.assertIn("M1", output.getvalue())
