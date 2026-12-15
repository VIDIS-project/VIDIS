"""Proceso de inferencia aislado. Solo recibe PNG en memoria y usa modelos locales."""

import base64
import hashlib
import importlib.metadata
import json
import os
import socket
import sys
from pathlib import Path

MODELS = {
    "pp-ocrv6": ("PP-OCRv6_small_det", "PP-OCRv6_small_rec"),
    "paddleocr-vl": ("PP-DocLayoutV3", "PaddleOCR-VL-1.6-0.9B"),
}


def detect_device(paddle, requested):
    if requested == "cpu":
        return "cpu"
    try:
        available = paddle.is_compiled_with_cuda() and paddle.device.cuda.device_count() > 0
    except Exception:
        available = False
    if requested == "gpu" and not available:
        raise RuntimeError("CUDA")
    return "gpu:0" if available else "cpu"


def model_fingerprint(directory):
    digest = hashlib.sha256()
    for file in sorted(directory.rglob("*")):
        relative = file.relative_to(directory)
        if not file.is_file() or any(part.startswith(".") for part in relative.parts):
            continue
        if file.suffix in {".md", ".py", ""}:
            continue
        with file.open("rb") as contents:
            digest.update(relative.as_posix().encode("utf-8") + b"\0")
            digest.update(hashlib.file_digest(contents, "sha256").digest())
    return digest.hexdigest()


def initialize(engine, requested, threads, root, *, mkldnn=False,
               det_unclip_ratio=1.5, det_limit_side_len=None):
    import paddle
    from paddleocr import PaddleOCR, PaddleOCRVL

    device = detect_device(paddle, requested)
    if device.startswith("gpu"):
        paddle.device.set_device(device)
    paddle.seed(0)
    model_names = MODELS[engine]
    paths = [root / "official_models" / name.replace("-0.9B", "") for name in model_names]
    if not all(path.is_dir() and any(path.iterdir()) for path in paths):
        raise FileNotFoundError("modelos")
    options = {
        "device": device,
        "cpu_threads": threads,
        "enable_mkldnn": mkldnn,
        "use_doc_orientation_classify": False,
        "use_doc_unwarping": False,
    }
    if engine == "pp-ocrv6":
        det_limits = (
            {"text_det_limit_side_len": det_limit_side_len, "text_det_limit_type": "max"}
            if det_limit_side_len is not None else {}
        )
        pipeline = PaddleOCR(
            text_detection_model_name=model_names[0],
            text_recognition_model_name=model_names[1],
            text_detection_model_dir=str(paths[0]),
            text_recognition_model_dir=str(paths[1]),
            use_textline_orientation=False,
            text_rec_score_thresh=0.0,
            text_det_unclip_ratio=det_unclip_ratio,
            **det_limits,
            **options,
        )
    else:
        pipeline = PaddleOCRVL(
            pipeline_version="v1.6",
            layout_detection_model_name=model_names[0],
            layout_detection_model_dir=str(paths[0]),
            vl_rec_model_name=model_names[1],
            vl_rec_model_dir=str(paths[1]),
            use_layout_detection=True,
            use_chart_recognition=False,
            **options,
        )
    versions = {}
    for name in ("paddleocr", "paddlex", "protobuf", "sentencepiece", "opencv-contrib-python", "numpy"):
        try:
            versions[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            continue
    if device.startswith("gpu"):
        versions["cuda"] = paddle.version.cuda()
    fingerprints = dict(zip(model_names, map(model_fingerprint, paths), strict=True))
    return pipeline, {"device": device, "modelos": model_names, "paddle": paddle.__version__,
                      "model_sha256": fingerprints, "python": sys.version.split()[0],
                      "mkldnn": mkldnn, "det_unclip_ratio": det_unclip_ratio,
                      "det_limit_side_len": det_limit_side_len, **versions}


def recognize(engine, pipeline, payload):
    import cv2
    import numpy as np

    image = cv2.imdecode(np.frombuffer(base64.b64decode(payload["png"]), dtype=np.uint8),
                         cv2.IMREAD_COLOR)
    if engine == "pp-ocrv6":
        [result] = pipeline.predict(image)
        return [{"text": text, "bbox": [int(value) for value in box], "label": None}
                for text, box in zip(result["rec_texts"], result["rec_boxes"], strict=True)]
    options = {"use_layout_detection": False, "prompt_label": "table"} if payload["table"] else {}
    [result] = pipeline.predict(image, use_chart_recognition=False, format_block_content=False,
                                layout_shape_mode="rect", **options)
    return [{"text": item["block_content"], "bbox": [float(n) for n in item["block_bbox"]],
             "label": item["block_label"]}
            for item in result.json["res"]["parsing_res_list"] if item["block_content"]]


def serve(engine, device, threads, model_root, mkldnn=False,
          det_unclip_ratio=1.5, det_limit_side_len=None):
    # Bibliotecas nativas también escriben en stdout. Solo el protocolo usa este descriptor.
    protocol = os.fdopen(os.dup(sys.stdout.fileno()), "w", encoding="utf-8", buffering=1)
    with open(os.devnull, "w") as sink:
        os.dup2(sink.fileno(), sys.stdout.fileno())

    def send(data):
        print(json.dumps(data, ensure_ascii=True, allow_nan=False), file=protocol, flush=True)

    if engine == "pp-ocrv6":
        for name in MODELS[engine]:
            model = model_root / "official_models" / name
            if not ((model / "inference.yml").is_file() and (model / "inference.pdiparams").is_file()
                    and any((model / f"inference.{ext}").is_file() for ext in ("json", "pdmodel"))):
                send({"error": "Faltan archivos de los pesos locales de PP-OCRv6 small"})
                return

    try:
        pipeline, metadata = initialize(
            engine, device, threads, model_root,
            mkldnn=mkldnn, det_unclip_ratio=det_unclip_ratio,
            det_limit_side_len=det_limit_side_len,
        )
    except ImportError:
        send({"error": "Faltan dependencias compatibles de PaddleOCR o PaddlePaddle"})
        return
    except FileNotFoundError:
        send({"error": "Faltan los pesos locales del modelo"})
        return
    except Exception as exc:
        message = str(exc).lower()
        if exc.args == ("CUDA",):
            reason = "CUDA no está disponible en el entorno Paddle"
        elif "out of memory" in message or "resourceexhausted" in message:
            reason = "Memoria insuficiente al inicializar Paddle"
        elif "protobuf gencode/runtime" in message:
            reason = "Versiones incompatibles de Protobuf y SentencePiece"
        else:
            reason = "Paddle no pudo inicializar el modelo local"
        send({"error": reason})
        return
    send({"metadata": metadata})
    for line in sys.stdin:
        try:
            blocks = recognize(engine, pipeline, json.loads(line))
            peak_mib = None
            if metadata["device"].startswith("gpu"):
                import paddle
                peak = getattr(paddle.device.cuda, "max_memory_allocated", None)
                if peak is not None:
                    try:
                        peak_mib = peak() / (1024 * 1024)
                    except Exception:
                        pass
            send({"blocks": blocks, "gpu_allocator_peak_mib": peak_mib})
        except Exception as exc:
            message = str(exc).lower()
            if "out of memory" in message or "resourceexhausted" in message:
                send({"error": "Memoria insuficiente durante la inferencia Paddle", "fatal": True})
                return
            send({"error": "Error durante la inferencia local de Paddle"})


def main():
    mode, engine, root, *options = sys.argv[1:]
    os.environ["PADDLE_PDX_CACHE_HOME"] = root
    os.environ["PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK"] = "True"
    if mode == "prepare":
        from paddlex.inference.utils.official_models import official_models
        for model in MODELS[engine]:
            official_models.get_model_path(model)
        return
    # La preparación explícita usa red. El proceso de inferencia recibe solo pesos locales.
    def deny_network(event, args):
        if event in ("socket.connect", "socket.sendto") and args[0].family in (socket.AF_INET, socket.AF_INET6):
            raise PermissionError("Inferencia Paddle sin red")
        if event in ("socket.getaddrinfo", "socket.gethostbyname", "socket.gethostbyaddr"):
            raise PermissionError("Inferencia Paddle sin red")

    sys.addaudithook(deny_network)
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    os.environ["FLAGS_cudnn_deterministic"] = "1"
    mkldnn = len(options) > 2 and options[2] == "1"
    unclip = float(options[3]) if len(options) > 3 else 1.5
    limit_side = None if len(options) <= 4 or options[4] == "none" else int(options[4])
    serve(engine, options[0], int(options[1]), Path(root),
          mkldnn=mkldnn, det_unclip_ratio=unclip, det_limit_side_len=limit_side)


if __name__ == "__main__":
    main()
