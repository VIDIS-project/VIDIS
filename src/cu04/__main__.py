"""Comando local del primer recorrido CU-04."""

import argparse
import json
import sys
from pathlib import Path

from .orquestacion import ejecutar


ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data"


def main(argv=None):
    parser = argparse.ArgumentParser(description="Recorrido local DOC-001 → CLI-001 → RCP-001")
    parser.add_argument("command", choices=("run",))
    parser.add_argument("--pdf", type=Path, action="append", default=[], help="Archivo PDF (puede repetirse)")
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--single-patient", action="store_true", default=None,
                        help="Declaración de paciente único (requerida)")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    if not args.out.resolve().is_relative_to(DATA.resolve()):
        parser.error("La salida debe quedar bajo data/")
    recorrido = ejecutar(args.pdf, args.config, args.single_patient)
    paquete = recorrido.paquete_local()
    try:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(paquete, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    except OSError:
        parser.exit(2, "No se pudo guardar el paquete local.\n")

    if recorrido.primer_impedimento():
        for etapa, desenlace in recorrido.resumen.items():
            if desenlace.estado != "ejecutada":
                print(f"{etapa} {desenlace.estado} ({desenlace.codigo}). {desenlace.motivo}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
