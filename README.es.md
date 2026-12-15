# VIDIS — Extracción de información clínica para investigación

VIDIS (CU-04) ayuda al personal investigador a convertir documentos clínicos en datos estructurados para estudios. La aplicación local ingiere PDF y notas de un paciente declarado, propone valores con evidencia de origen, los mapea al catálogo de variables REDCap y permite revisarlos antes de exportar un CSV local.

**Proyecto académico · Grado en Inteligencia Artificial, Universidade de Santiago de Compostela · Caso de uso de IDIS-FPGMX.** VIDIS es un prototipo de investigación, no un producto validado clínicamente ni una implantación institucional.

## Funcionalidades

- Ingesta de PDF digitales, escaneados e híbridos, además de notas pegadas.
- OCR y extracción estructurada asistida con Ollama local o reglas deterministas.
- Mapeo y validación frente al catálogo de variables REDCap incluido.
- Evidencia de origen con documento, página y localización textual.
- Visor PDF integrado y revisión: aceptar, corregir, rechazar o dejar pendiente.
- Exportación local a CSV de los datos de investigación revisados.
- Backend Python, frontend React/TypeScript, tests y dependencias bloqueadas.

## Arquitectura

```mermaid
flowchart TB
    SRC["PDF y notas"] --> DOC["DOC · Validar y leer<br/>texto digital u OCR"]
    DOC -->|"Contrato documental: bloques, procedencia, cobertura e incidencias"| CLI["CLI · Extraer candidatos<br/>con reglas locales u Ollama"]
    VAR["Variables clínicas seleccionadas"] --> CLI
    CLI -->|"Contrato clínico: candidatos, cobertura de búsqueda, refs. de evidencia"| RCP["RCP · Mapear y validar<br/>con catálogo REDCap"]
    CAT["Definiciones de campo y reglas"] --> RCP
    DOC -.->|"Resolver evidencia en el original"| RCP
    RCP -->|"Campos preparados y motivos pendientes"| REV["REV · Revisión humana<br/>consultar origen y decidir"]
    REV --> CSV["CSV local revisado"]
    RCP -.->|"Existe módulo INC; integración real no validada"| INC["INC · Incorporación institucional"]
```

DOC entrega a CLI los bloques documentales con su procedencia. CLI devuelve candidatos, cobertura de búsqueda y referencias de evidencia; no toma la decisión final sobre los datos del estudio. RCP mapea los candidatos usando el catálogo seleccionado y conserva los enlaces a sus fuentes. La persona revisora consulta el original y acepta, corrige, rechaza o deja pendiente cada propuesta. El CSV se exporta después de revisar. El módulo INC existe, pero no se ha validado una integración institucional real.

Consulta la [arquitectura y los contratos](ARCHITECTURE.md) y el [índice de documentación técnica](docs/README.md).

## Ejecutar VIDIS localmente

Requisitos: `just`, `uv`, Python 3.13 o superior, Bun y Node.js 24. Instala las dependencias fijadas:

```bash
just setup
```

Para inferencia local con un LLM, inicia Ollama con la nube desactivada. Usa dos terminales:

```bash
# Terminal 1
OLLAMA_NO_CLOUD=1 OLLAMA_HOST=127.0.0.1:11434 OLLAMA_NUM_PARALLEL=1 ollama serve
```

```bash
# Terminal 2, desde la raíz del repositorio
curl -fsS http://127.0.0.1:11434/api/status  # cloud.disabled debería ser true
ollama pull qwen2.5:1.5b                    # la primera descarga requiere red
CU04_OLLAMA_TIMEOUT=240 just web-lotes
```

Abre `http://127.0.0.1:8000`, selecciona el modelo Ollama local en Ajustes y guarda. Para una prueba rápida, carga [`01_informe_alta_ficticio.pdf`](examples/clinical-demo/01_informe_alta_ficticio.pdf) y pega [`03_nota_ficticia.txt`](examples/clinical-demo/03_nota_ficticia.txt). Declara un paciente, selecciona dos o tres campos disponibles, ejecuta la extracción, consulta la evidencia en el original, revisa las propuestas y exporta el CSV revisado. El modelo puede abstenerse. Consulta la [guía completa del MVP híbrido](frontend/README.md#demostración-del-mvp-híbrido).

Para recorrer OCR, añade [`02_seguimiento_oncologia_escaneado_ficticio.pdf`](examples/clinical-demo/02_seguimiento_oncologia_escaneado_ficticio.pdf). Es un escaneo rasterizado sin capa de texto y requiere recursos OCR instalados localmente. El README de los ejemplos incluye una referencia manual para los documentos ficticios; no son salidas del modelo ni un conjunto de evaluación.

`just demo-coleccion` es una simulación determinista con un doble de pruebas; no ofrece una respuesta real del LLM. Ejecuta `just check` para las comprobaciones existentes del proyecto.

## Experimentos históricos

Estos resultados históricos de muestras pequeñas son exploratorios y no demuestran validez clínica. La cobertura del catálogo, el rendimiento de extracción y la validación clínica son medidas distintas.

| Trabajo | Resultado agregado histórico |
|---|---|
| Implementación del catálogo | 66 campos seleccionables entre 77 entradas: 64 de 75 filas prioritarias y dos campos auxiliares. |
| Baseline OCR M1 | 11 páginas de un paciente; CER en 41 recortes: 7,00 % PP-OCRv6 small y 16,12 % Tesseract. |
| Extracción asistida #94 | 11 documentos, 3 campos: precisión 57,6 %, exhaustividad 82,6 %, F1 67,9 %. |
| Catálogo sintético #164 | 25 PDF, 10 variables, 43 de 250 pares evaluables: precisión 55,6 %, exhaustividad 100 %, F1 71,4 %. |
| Modelo visual #95 | Los mismos 11 documentos de #94: F1 VLM 63,5 % frente a F1 67,9 % OCR + LLM. |

Las evaluaciones tuvieron muestras pequeñas, referencias incompletas y dificultades con manuscritos, fechas y episodios. En el ensayo sintético, 13 de 20 aciertos reunieron todo el respaldo requerido. Estas cifras no demuestran generalización al catálogo ni una reducción medida del trabajo de investigación. Cada candidato requiere revisión humana. Consulta el [resumen de resultados agregados](docs/RESULTS_SUMMARY.md); se excluyen informes por fila y evidencia individual.

## Ejemplos, privacidad y publicación

La colección de `examples/clinical-demo/` se redactó desde cero y se autorizó para publicación. La aplicación está diseñada para funcionar localmente; la guía de Ollama desactiva la inferencia en la nube, pero esto no constituye una garantía absoluta de privacidad. Cada usuario debe verificar el endpoint local, la configuración, los recursos OCR y el tratamiento de los archivos de entrada y salida. VIDIS no se conecta a IANUS ni a una instancia institucional real de REDCap.

Ceres confirmó la publicación del código fuente, la arquitectura, el diccionario de variables REDCap y los resultados experimentales agregados. El equipo posee los derechos de explotación del proyecto. Se excluyen documentos clínicos reales, evidencia individual, capturas, vídeo histórico y la presentación pendiente de autorización. El [informe de privacidad y publicación](docs/PORTFOLIO_PRIVACY.md) y el inventario de archivos describen esta distribución con historial limpio.

## Equipo

**Lucas Andrea Martínez Calveiro · Martín Rodríguez Penedo · Santiago Pereira Olmeda · Carlos Rodríguez Pérez** — autores del proyecto, con la misma relevancia.

Proyecto académico del Grado en Inteligencia Artificial de la USC, en el contexto de un caso de uso de IDIS-FPGMX. Esta atribución no implica que los autores sean empleados de IDIS ni que la aplicación esté validada para uso clínico.
