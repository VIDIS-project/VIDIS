"""Protocolo local con tiempo límite y liberación de la GPU entre motores."""

import base64
import json
import queue
import subprocess
import threading
from time import monotonic
from pathlib import Path

from .engines import Engine
from .pdf import Block, EngineError, Extraction, render

WORKER = Path(__file__).with_name("paddle_worker.py")


def paddle_engine(name, settings, device, python, models, timeout, init_timeout, *, check_active=None) -> Engine:
    if check_active is not None:
        check_active()
    if python is None or not python.is_file():
        raise EngineError("Entorno opcional de Paddle no configurado")
    try:
        limit_arg = "none" if settings.paddle_det_limit_side_len is None else str(settings.paddle_det_limit_side_len)
        process = subprocess.Popen(
            [str(python.absolute()), str(WORKER), "serve", name, str(models.absolute()),
             device, str(settings.cpu_threads), "1" if settings.paddle_mkldnn else "0",
             str(settings.paddle_det_unclip_ratio), limit_arg],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, encoding="utf-8",
        )
    except OSError:
        raise EngineError("No se pudo iniciar el intérprete de Paddle") from None

    responses = queue.Queue()

    def read():
        try:
            for line in process.stdout:
                responses.put(line)
        except (OSError, UnicodeError):
            pass
        finally:
            responses.put(None)

    reader = threading.Thread(target=read, daemon=True)
    reader.start()
    sender = None

    def close():
        if process.poll() is None:
            process.kill()
        process.wait()
        reader.join()
        if sender is not None:
            sender.join()
        process.stdin.close()
        process.stdout.close()

    def receive(seconds):
        deadline = monotonic() + seconds
        while True:
            if check_active is not None:
                check_active()
            remaining = deadline - monotonic()
            if remaining <= 0:
                raise EngineError("Tiempo límite del proceso Paddle superado", fatal=True)
            try:
                line = responses.get(timeout=min(remaining, 0.1) if check_active else remaining)
                break
            except queue.Empty:
                continue
        if check_active is not None:
            check_active()
        if line is None:
            raise EngineError("El proceso Paddle terminó inesperadamente", fatal=True)
        try:
            payload = json.loads(line)
            if not isinstance(payload, dict):
                raise ValueError
        except ValueError:
            raise EngineError("Respuesta inválida del proceso Paddle", fatal=True) from None
        if payload.get("error"):
            raise EngineError(payload["error"], fatal=payload.get("fatal", False))
        return payload

    try:
        metadata = receive(init_timeout).get("metadata")
        if not isinstance(metadata, dict):
            raise EngineError("Respuesta de inicio inválida del proceso Paddle", fatal=True)
    except BaseException:
        close()
        raise

    def extract(page, box, exclusions, kind):
        nonlocal sender
        if check_active is not None:
            check_active()
        raster = render(page, box, settings.dpi, exclusions)
        png = base64.b64encode(raster.png()).decode("ascii")

        def send():
            try:
                process.stdin.write(json.dumps({"png": png, "table": kind == "tabla"}) + "\n")
                process.stdin.flush()
            except OSError:
                responses.put(None)

        if check_active is not None:
            check_active()
        sender = threading.Thread(target=send, daemon=True)
        sender.start()
        result = receive(timeout)
        sender.join()
        metadata["gpu_allocator_peak_mib"] = result.get("gpu_allocator_peak_mib")
        try:
            blocks = tuple(Block(item["text"], raster.page_bbox(item["bbox"]), name,
                                 label=item["label"], localized=raster.contains_bbox(item["bbox"]))
                           for item in result["blocks"] if item["text"].strip())
        except (KeyError, TypeError, ValueError, AttributeError):
            raise EngineError("Bloques inválidos del proceso Paddle", fatal=True) from None
        route = "ocr_tabla" if kind == "tabla" and name == "paddleocr-vl" else "ocr"
        return Extraction(blocks, route=route)

    return Engine(extract, metadata, close)
