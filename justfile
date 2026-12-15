# ==============================================================================
# CU-04 · Extracción y estructuración de información clínica para REDCap
# Punto de entrada unificado para desarrollo, verificación, demos y benchmarks.
# Compatible con just >= 1.21.0.
# ==============================================================================

set windows-shell := ["powershell.exe", "-NoLogo", "-Command"]

# Mantiene la caché de uv en una ruta escribible (respeta UV_CACHE_DIR si ya existe).
uv_cache_dir := env_var_or_default(
    "UV_CACHE_DIR",
    if os_family() == "windows" {
        env_var_or_default("TEMP", ".") + "\\cu04-uv-cache"
    } else {
        "/tmp/cu04-uv-cache"
    },
)
export UV_CACHE_DIR := uv_cache_dir

# Ejecución Python offline sin resincronización automática (requiere `just setup` o `just setup-py` previo).
uv_run := "uv run --locked --offline --no-sync"

# ==============================================================================
# 0. Descubrimiento y diagnóstico (ordinario · CPU · no invasivo · sin red)
# ==============================================================================

# Muestra todas las recetas disponibles ordenadas por flujo de trabajo
default:
    @{{just_executable()}} --list --unsorted

# Script portátil (solo stdlib) usado por `just doctor`. Sin comillas dobles para compatibilidad POSIX/PowerShell.
_doctor_py := '''
import ctypes, os, pathlib, platform, shutil, subprocess, sys

def run(cmd):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=2)
        out = (r.stdout or r.stderr).strip().splitlines()
        return out[0].strip() if r.returncode == 0 and out else None
    except Exception:
        return None

def ver(tool, arg='--version'):
    if not shutil.which(tool):
        return 'ausente'
    out = run([tool, arg])
    return out if out else 'ok'

def cpu_info():
    cores = os.cpu_count() or '?'
    model = ''
    if sys.platform.startswith('linux'):
        try:
            for line in pathlib.Path('/proc/cpuinfo').read_text(errors='ignore').splitlines():
                if line.lower().startswith('model name'):
                    model = line.split(':', 1)[1].strip()
                    break
        except OSError:
            pass
    elif sys.platform == 'darwin':
        model = run(['sysctl', '-n', 'machdep.cpu.brand_string']) or ''
    if not model:
        model = platform.processor() or os.environ.get('PROCESSOR_IDENTIFIER', '') or 'no detectada'
    return f'{model} ({cores} nucleos logicos)'

def ram_info():
    if sys.platform.startswith('linux'):
        try:
            vals = {}
            for line in pathlib.Path('/proc/meminfo').read_text(errors='ignore').splitlines():
                k, _, rest = line.partition(':')
                if k in ('MemTotal', 'MemAvailable'):
                    vals[k] = int(rest.strip().split()[0]) / (1024 * 1024)
            if 'MemTotal' in vals:
                total = vals['MemTotal']
                avail_val = vals.get('MemAvailable')
                avail = f'{avail_val:.1f} GiB disponibles' if avail_val is not None else 'disponible n/d'
                return f'{total:.1f} GiB total ({avail})'
        except Exception:
            pass
    elif sys.platform == 'win32':
        try:
            class MemStatus(ctypes.Structure):
                _fields_ = [
                    ('dwLength', ctypes.c_ulong), ('dwMemoryLoad', ctypes.c_ulong),
                    ('ullTotalPhys', ctypes.c_ulonglong), ('ullAvailPhys', ctypes.c_ulonglong),
                    ('ullTotalPageFile', ctypes.c_ulonglong), ('ullAvailPageFile', ctypes.c_ulonglong),
                    ('ullTotalVirtual', ctypes.c_ulonglong), ('ullAvailVirtual', ctypes.c_ulonglong),
                    ('ullAvailExtendedVirtual', ctypes.c_ulonglong),
                ]
            st = MemStatus(dwLength=ctypes.sizeof(MemStatus))
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):
                gib = 1024 ** 3
                return f'{st.ullTotalPhys / gib:.1f} GiB total ({st.ullAvailPhys / gib:.1f} GiB disponibles)'
        except Exception:
            pass
    elif sys.platform == 'darwin':
        raw = run(['sysctl', '-n', 'hw.memsize'])
        if raw and raw.isdigit():
            return f'{int(raw) / (1024 ** 3):.1f} GiB total'
    return 'no detectada'

def gpu_info():
    if not shutil.which('nvidia-smi'):
        return 'no detectada (sin nvidia-smi)'
    out = run(['nvidia-smi', '--query-gpu=name,memory.total', '--format=csv,noheader,nounits'])
    if not out:
        return 'nvidia-smi presente (sin GPU accesible)'
    parts = [p.strip() for p in out.split(',')]
    if len(parts) >= 2 and parts[1].isdigit():
        return f'{parts[0]} ({int(parts[1]) / 1024:.1f} GiB VRAM)'
    return out

print(f'SO:         {platform.system()} {platform.release()} ({platform.machine()})')
print(f'Python:     {sys.version.split()[0]}')
print(f'CPU:        {cpu_info()}')
print(f'RAM:        {ram_info()}')
print(f'GPU:        {gpu_info()}')
print('Base:       ' + ' | '.join(f'{t}: {ver(t)}' for t in ('just', 'uv', 'git', 'bun', 'node')))
print('Opcional:   ' + ' | '.join(f'{t}: {ver(t)}' for t in ('tesseract', 'ollama', 'nvidia-smi')))
entorno = (('.venv', '.venv'), ('frontend/node_modules', 'frontend/node_modules'))
print('Entorno:    ' + ' | '.join(f'{n}: ' + ('ok' if pathlib.Path(p).exists() else 'ausente') for n, p in entorno))
rutas = (('paddle-cpu', 'data/ocr_benchmark/paddle'), ('paddle-gpu', 'data/ocr_benchmark/paddle-gpu'), ('modelos-ocr', 'data/ocr_benchmark/modelos'))
print('OCR local:  ' + ' | '.join(f'{n}: ' + ('ok' if pathlib.Path(p).exists() else 'ausente') for n, p in rutas))
'''

# Comprueba hardware, herramientas y estado local sin instalar ni descargar nada (requiere uv y un Python disponible)
doctor:
    @uv run --no-project --offline --no-python-downloads python -c "{{_doctor_py}}"

# ==============================================================================
# 1. Preparación del entorno (ordinario · CPU · puede requerir red)
# ==============================================================================

# [Red] Sincroniza dependencias de Python (uv) y del frontend (bun)
setup: setup-py setup-web

# [Red] Sincroniza únicamente el entorno Python bloqueado por uv.lock
setup-py:
    uv sync --locked

# [Red] Instala únicamente las dependencias del frontend bloqueadas por bun.lock
setup-web:
    bun install --cwd frontend --frozen-lockfile

# ==============================================================================
# 2. Pruebas y verificación (ordinario · CPU · offline tras setup · solo sintético)
# ==============================================================================

# Ejecuta la suite principal de pruebas Python (tests/) sin acceso a red
test:
    {{uv_run}} python -m unittest discover -s tests -v

# Ejecuta un módulo, clase o prueba Python concreta (ej: just test-one tests.test_cu04_digital)
test-one target:
    {{uv_run}} python -m unittest "{{target}}" -v

# Ejecuta las tres suites de contratos de experiments/formato_intermedio_poc/
test-contratos:
    {{uv_run}} python -m unittest \
      experiments.formato_intermedio_poc.test_contrato \
      experiments.formato_intermedio_poc.cli_rcp.test_contrato \
      experiments.formato_intermedio_poc.salida_rcp.test_contrato -v

# Ejecuta pruebas unitarias (vitest) y comprobación de tipos (tsc) del frontend
test-web:
    bun run --cwd frontend test
    bun run --cwd frontend typecheck

# Comprueba espacios sobrantes y marcadores de conflicto en Git
diff-check:
    git diff --check

# Verificación rápida solo de Python (tests, contratos y git diff --check)
check-py: test test-contratos diff-check

# Verificación completa del frontend (tests, tipos, compilaciones y git diff --check)
check-web: test-web web-build demo-build diff-check

# Verificación completa recomendada antes de abrir PR (Python, contratos, frontend y diff)
check: test test-contratos test-web web-build demo-build diff-check

# ==============================================================================
# 3. Aplicación web y demo independiente (ordinario · CPU · offline tras setup)
# ==============================================================================

# Arranca el backend FastAPI del piloto en http://127.0.0.1:8000
web-api:
    {{uv_run}} python -m src.cu04.web

# Arranca Vite en modo desarrollo en http://127.0.0.1:5173 (requiere just web-api)
web-dev:
    bun run --cwd frontend dev

# Compila el frontend integrado en frontend/dist/
web-build:
    bun run --cwd frontend build

# Compila el frontend y arranca FastAPI sirviendo la aplicación en http://127.0.0.1:8000
web-serve: web-build web-api

# Compila y arranca el piloto con un doble sintético de texto pegado en 127.0.0.1:8000
demo-texto: web-build
    {{uv_run}} python -m tests.manual_texto_pegado

# Compila y arranca la colección sintética con doble local en 127.0.0.1:5173
demo-coleccion port="5173": web-build
    {{uv_run}} python -m tests.manual_coleccion --port {{port}}

# Arranca la demo independiente en modo desarrollo sin backend
demo:
    bun run --cwd frontend dev:demo

# Compila la demo independiente en frontend/dist-demo/
demo-build:
    bun run --cwd frontend build:demo

# Previsualiza la demo compilada (frontend/dist-demo/) en 127.0.0.1
demo-preview:
    bun run --cwd frontend preview:demo

# [Experimental · Ollama local] Compila y arranca con los lotes y la ingesta híbrida
web-lotes $dir="config/lotes": web-build
    {{uv_run}} python -c "import os, pathlib, runpy; os.environ['CU04_UPLOAD_LOTS'] = str(pathlib.Path(os.environ['dir']).resolve()); runpy.run_module('src.cu04.web', run_name='__main__')" --modo hibrido

# ==============================================================================
# 4. Recorridos sintéticos del pipeline CU-04 (DOC-001 -> CLI-001 -> RCP-001)
# ==============================================================================

# Ejecuta el recorrido digital sintético con seguimiento explícito
cu04-seguimiento:
    {{uv_run}} python -m src.cu04 run --pdf tests/fixtures/onco_digital_seguimiento.pdf --config tests/fixtures/onco_309_342_367.json --single-patient --out data/cu04/seguimiento.json

# Ejecuta el recorrido digital sintético con consulta genérica
cu04-consulta:
    {{uv_run}} python -m src.cu04 run --pdf tests/fixtures/onco_digital_consulta.pdf --config tests/fixtures/onco_309_342_367.json --single-patient --out data/cu04/consulta.json

# [Opcional · OCR local] Ejecuta el recorrido escaneado sintético con seguimiento explícito
cu04-escaneado-seguimiento:
    {{uv_run}} python -m src.cu04 run --pdf tests/fixtures/onco_escaneado_seguimiento.pdf --config tests/fixtures/onco_309_342_367.json --single-patient --out data/cu04/escaneado-seguimiento.json

# [Opcional · OCR local] Ejecuta el recorrido escaneado sintético con consulta genérica
cu04-escaneado-consulta:
    {{uv_run}} python -m src.cu04 run --pdf tests/fixtures/onco_escaneado_consulta.pdf --config tests/fixtures/onco_309_342_367.json --single-patient --out data/cu04/escaneado-consulta.json

# ==============================================================================
# 5. Evaluación clínica sintética S1–S12 (arnés #30 / #70)
# ==============================================================================

# Ejecuta el arnés sintético S1–S12 con MotorReglas en CPU (pasa --salida data/... para fijar destino)
eval-reglas conjunto="regresion" *flags="":
    {{uv_run}} python -m experiments.extraccion_clinica_poc.benchmark_ollama \
      --conjunto "{{conjunto}}" --modelo reglas {{flags}}

# [Opcional · GPU / Ollama local] Ejecuta el benchmark sintético S1–S12 indicando modelo (ej: just eval-llm <modelo> desarrollo)
eval-llm modelo conjunto="desarrollo" *flags="":
    {{uv_run}} python -m experiments.extraccion_clinica_poc.benchmark_ollama \
      --conjunto "{{conjunto}}" --modelo "{{modelo}}" {{flags}}

# Consulta agregado.json de una ejecución previa del benchmark sin lanzar inferencia
eval-consultar dir:
    {{uv_run}} python -m experiments.extraccion_clinica_poc.benchmark_ollama --consultar "{{dir}}"

# ==============================================================================
# 6. Benchmark OCR (opcional · Linux/WSL · Tesseract / Paddle local)
# ==============================================================================

# [Opcional · OCR] Genera fixtures sintéticas del benchmark OCR en un directorio nuevo bajo data/
ocr-fixtures out="data/ocr_benchmark/demo_sintetica":
    {{uv_run}} python -m demo.ocr_benchmark.fixtures --out "{{out}}"

# [Opcional · Red · OCR] Descarga pesos públicos de Paddle en data/ocr_benchmark/modelos/
ocr-preparar-modelos engine="pp-ocrv6" *flags="":
    uv run --locked --no-sync python -m src.ocr_benchmark prepare-models --engine "{{engine}}" {{flags}}

# [Opcional · OCR] Lista los extractos y páginas configurados en una muestra clínica (M1–M5)
ocr-docs muestra="M1":
    @{{uv_run}} python -m src.ocr_benchmark docs \
      --config "data/ocr_benchmark/{{muestra}}.json" \
      --input-dir data/documentos/evaluacion

# [Opcional · OCR] Abre el anotador gráfico sobre un extracto (ej: just ocr-anotar alta_4_5 1 M1)
ocr-anotar doc page="1" muestra="M1":
    {{uv_run}} python -m src.ocr_benchmark annotate \
      --config "data/ocr_benchmark/{{muestra}}.json" \
      --input-dir data/documentos/evaluacion \
      --annotations "data/ocr_benchmark/{{muestra}}-regions.json" \
      --doc "{{doc}}" --page "{{page}}"

# [Opcional · OCR] Genera cuadrícula PDF y recortes PNG de una página (ej: just ocr-vista alta_4_5 1 M1)
ocr-vista doc page="1" muestra="M1":
    {{uv_run}} python -m src.ocr_benchmark preview \
      --config "data/ocr_benchmark/{{muestra}}.json" \
      --input-dir data/documentos/evaluacion \
      --annotations "data/ocr_benchmark/{{muestra}}-regions.json" \
      --doc "{{doc}}" --page "{{page}}" --step 5 --crops

# [Opcional · OCR] Retira cajas en estado 'pendiente' de una muestra conservando validadas y excluidas
ocr-limpiar-pendientes $muestra="M1":
    @{{uv_run}} python -c "import json, os, pathlib; m = os.environ['muestra']; p = pathlib.Path('data/ocr_benchmark') / f'{m}-regions.json'; d = json.loads(p.read_text(encoding='utf-8')); n = len(d['regions']); d['regions'] = [r for r in d['regions'] if r.get('status') != 'pendiente']; p.write_text(json.dumps(d, ensure_ascii=False, indent=2) + '\n', encoding='utf-8'); rem = n - len(d['regions']); act = len(d['regions']); print(f'{m}: eliminadas {rem} ROI pendientes; quedan {act} ROI activas.')"

# [Opcional · OCR · Linux/WSL] Ejecuta Tesseract (página completa + ROI) sobre M1–M5
ocr-tesseract muestra="M1" *flags="":
    #!/usr/bin/env bash
    set -euo pipefail
    if [ -x "data/ocr_benchmark/tesseract/root/usr/bin/tesseract" ]; then
      export PATH="$PWD/data/ocr_benchmark/tesseract/root/usr/bin:$PATH"
      export LD_LIBRARY_PATH="$PWD/data/ocr_benchmark/tesseract/root/usr/lib/x86_64-linux-gnu${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
      export TESSDATA_PREFIX="$PWD/data/ocr_benchmark/tesseract/root/usr/share/tesseract-ocr/5/tessdata"
    fi
    {{uv_run}} python -m src.ocr_benchmark run \
      --config "data/ocr_benchmark/{{muestra}}.json" \
      --input-dir data/documentos/evaluacion \
      --annotations "data/ocr_benchmark/{{muestra}}-regions.json" \
      --case "{{muestra}}" --engine tesseract {{flags}}

# [Opcional · OCR · CPU] Ejecuta PP-OCRv6 small en CPU sobre M1–M5
ocr-paddle muestra="M1" *flags="":
    {{uv_run}} python -m src.ocr_benchmark run \
      --config "data/ocr_benchmark/{{muestra}}.json" \
      --input-dir data/documentos/evaluacion \
      --annotations "data/ocr_benchmark/{{muestra}}-regions.json" \
      --case "{{muestra}}" --engine pp-ocrv6 --device cpu \
      --paddle-python data/ocr_benchmark/paddle/bin/python \
      --models data/ocr_benchmark/modelos \
      --det-limit-side-len 960 --det-unclip-ratio 1.8 \
      --timeout 180 --init-timeout 180 {{flags}}

# [Opcional · OCR · Linux/WSL] Pasada rápida solo de página completa (--page-only) con Tesseract y PP-OCRv6
ocr-rapido muestra="M1" *flags="":
    {{just_executable()}} ocr-comparar "{{muestra}}" --page-only {{flags}}

# [Opcional · OCR · Linux/WSL] Comparativa completa (página completa + recortes ROI) con Tesseract y PP-OCRv6
ocr-comparar muestra="M1" *flags="":
    #!/usr/bin/env bash
    set -euo pipefail
    if [ -x "data/ocr_benchmark/tesseract/root/usr/bin/tesseract" ]; then
      export PATH="$PWD/data/ocr_benchmark/tesseract/root/usr/bin:$PATH"
      export LD_LIBRARY_PATH="$PWD/data/ocr_benchmark/tesseract/root/usr/lib/x86_64-linux-gnu${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
      export TESSDATA_PREFIX="$PWD/data/ocr_benchmark/tesseract/root/usr/share/tesseract-ocr/5/tessdata"
    fi
    {{uv_run}} python -m src.ocr_benchmark run \
      --config "data/ocr_benchmark/{{muestra}}.json" \
      --input-dir data/documentos/evaluacion \
      --annotations "data/ocr_benchmark/{{muestra}}-regions.json" \
      --case "{{muestra}}" --engine tesseract --engine pp-ocrv6 --device cpu \
      --paddle-python data/ocr_benchmark/paddle/bin/python \
      --models data/ocr_benchmark/modelos \
      --det-limit-side-len 960 --det-unclip-ratio 1.8 \
      --timeout 180 --init-timeout 180 {{flags}}

# Evalúa el benchmark web #94 o consulta los agregados de una ejecución.
benchmark-clinico $salida $modo="ejecutar" $casos="" $variables="" $modelo="qwen3.5:9b-q4_K_M" $experimento="definiciones-v2":
    {{uv_run}} python -c "import os; from experiments.extraccion_clinica_poc.benchmark_web_94 import main; modo=os.environ['modo']; assert modo in ('ejecutar','reanudar','consultar'), 'Modo desconocido'; base=['--consultar',os.environ['salida']] if modo == 'consultar' else ['--salida',os.environ['salida'],'--modelo',os.environ['modelo'],'--experimento',os.environ['experimento']]+(['--reanudar'] if modo == 'reanudar' else [])+[item for flag,key in (('--caso','casos'),('--variable','variables')) for value in os.environ[key].split(',') if value for item in (flag,value)]; raise SystemExit(main(base))"
