# VIDIS — Extracción de información clínica para investigación

![Python](https://img.shields.io/badge/Python-3776AB?style=for-the-badge&logo=python&logoColor=white) ![FastAPI](https://img.shields.io/badge/FastAPI-009688?style=for-the-badge&logo=fastapi&logoColor=white) ![Pydantic](https://img.shields.io/badge/Pydantic-E92063?style=for-the-badge&logo=pydantic&logoColor=white) ![PaddleOCR](https://img.shields.io/badge/PaddleOCR-2B67D1?style=for-the-badge) ![Ollama](https://img.shields.io/badge/Ollama-111111?style=for-the-badge&logo=ollama&logoColor=white)<br>
![React](https://img.shields.io/badge/React-149ECA?style=for-the-badge&logo=react&logoColor=white) ![TypeScript](https://img.shields.io/badge/TypeScript-3178C6?style=for-the-badge&logo=typescript&logoColor=white) ![Bun](https://img.shields.io/badge/Bun-8C6A43?style=for-the-badge&logo=bun&logoColor=white) ![REDCap](https://img.shields.io/badge/REDCap-7D2D40?style=for-the-badge) ![AGPL-3.0](https://img.shields.io/badge/License-AGPL--3.0-A42E2B?style=for-the-badge)

[English](README.md) · Español

VIDIS (CU-04) ayuda al personal investigador a convertir documentos clínicos en datos estructurados para estudios. La aplicación local ingiere PDF y notas de un paciente declarado, propone valores con evidencia de origen, los mapea al catálogo de variables REDCap y permite revisarlos antes de exportar un CSV local.

**Proyecto académico · Grado en Inteligencia Artificial, Universidade de Santiago de Compostela · Caso de uso de IDIS-FPGMX.** VIDIS es un prototipo de investigación, no un producto validado clínicamente ni una implantación institucional.

## Demostraciones en vídeo

Ambas grabaciones utilizan la colección clínica ficticia de demostración.

### Demo 1 — Extracción clínica y revisión de evidencias (2:42)

<p align="center">
  <a href="docs/assets/vidis-demo-1.mp4?raw=true"><img src="docs/assets/vidis-demo-1.jpg" alt="Extracción y revisión en VIDIS de un informe de alta ficticio" width="720"></a><br>
  <a href="docs/assets/vidis-demo-1.mp4?raw=true">▶ Ver / descargar demo 1 (MP4)</a>
</p>

### Demo 2 — Revisión y corrección de variables oncológicas (3:28)

<p align="center">
  <a href="docs/assets/vidis-demo-2.mp4?raw=true"><img src="docs/assets/vidis-demo-2.jpg" alt="Revisión en VIDIS de variables extraídas de un seguimiento oncológico ficticio" width="720"></a><br>
  <a href="docs/assets/vidis-demo-2.mp4?raw=true">▶ Ver / descargar demo 2 (MP4)</a>
</p>

## Funcionalidades

- Ingesta de PDF digitales, escaneados e híbridos, además de notas pegadas.
- OCR y extracción estructurada asistida con Ollama local o reglas deterministas.
- Mapeo y validación frente al catálogo de variables REDCap incluido.
- Evidencia de origen con documento, página y localización textual.
- Visor PDF integrado y revisión: aceptar, corregir, rechazar o dejar pendiente.
- Exportación local a CSV de los datos de investigación revisados.
- Backend Python, frontend React/TypeScript, tests y dependencias bloqueadas.

## Tecnologías

| Tecnología | Uso en este repositorio |
|---|---|
| Python, FastAPI, Pydantic | Backend, API local y contratos validados. |
| PyMuPDF | Lectura de texto digital y manejo de PDF. |
| PaddleOCR, Tesseract | Rutas OCR locales opcionales; motores y pesos se instalan por separado. |
| Ollama | LLM local opcional mediante HTTP local; la aplicación no necesita inferencia en la nube. |
| React, TypeScript, Vite | Aplicación web y compilación de producción. |
| Bun | Instalación bloqueada de dependencias y scripts del frontend. |
| uv | Entorno y dependencias Python bloqueadas. |
| Vitest, unittest | El frontend usa Vitest; las pruebas Python usan `unittest`. |

## Arquitectura

```mermaid
flowchart TB
    DOC["DOC-001<br/>Ingesta documental<br/>PDF · notas · OCR"]
    CLI["CLI-001<br/>Extracción clínica<br/>Candidatos · cobertura · evidencias"]
    RCP["RCP-001<br/>Preparación REDCap<br/>Mapeo y validación"]
    REV["REV-001<br/>Revisión humana<br/>Obligatoria · coteja fuente"]
    CSV["Exportación CSV local<br/>Datos revisados"]
    INC["INC-001<br/>REDCap institucional<br/>No validado"]

    DOC -->|"Contrato documental"| CLI
    CLI -->|"Contrato clínico"| RCP
    RCP -->|"Contrato de preparación"| REV
    REV -->|"Valores revisados"| CSV
    REV -.->|"Ruta opcional · no validada"| INC
```

DOC entrega a CLI los bloques documentales con su procedencia, según el [contrato documental](src/cu04/contracts/documental.py). CLI devuelve candidatos, cobertura de búsqueda y referencias de evidencia, según el [contrato clínico](src/cu04/contracts/clinico.py); no toma la decisión final sobre los datos del estudio. RCP mapea los candidatos usando el catálogo seleccionado y conserva la cadena de evidencias, según el [contrato de preparación](src/cu04/contracts/preparacion.py). La persona revisora consulta el original y acepta, corrige, rechaza o deja pendiente cada propuesta. Solo después de revisar puede exportarse un CSV local o seguirse la ruta opcional INC. El módulo INC existe, pero no se ha validado una integración institucional real. Consulta la [arquitectura y trazabilidad](ARCHITECTURE.md#trazabilidad-y-acceso-a-evidencias).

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

Para una prueba rápida, selecciona **Código OpenLis (2)**, **Sexo (39)** y **Edad diagnóstico (308)**. Los tres campos están disponibles en la configuración diagnóstica incluida y tienen valores de referencia en el README de la colección ficticia. Carga [`01_informe_alta_ficticio.pdf`](examples/clinical-demo/01_informe_alta_ficticio.pdf) y pega [`03_nota_ficticia.txt`](examples/clinical-demo/03_nota_ficticia.txt). Esos valores son referencias manuales, no salidas del modelo ni un conjunto de evaluación. Para recorrer OCR, añade [`02_seguimiento_oncologia_escaneado_ficticio.pdf`](examples/clinical-demo/02_seguimiento_oncologia_escaneado_ficticio.pdf). Es un escaneo rasterizado sin capa de texto y requiere recursos OCR instalados localmente.

`just demo-coleccion` es una simulación determinista con un doble de pruebas; no ofrece una respuesta real del LLM. Ejecuta `just check` para las comprobaciones existentes del proyecto.

## Comparativas experimentales

Las gráficas representan los mismos resultados agregados históricos de la tabla; no son experimentos nuevos. La comparación OCR usa 11 páginas de un paciente y 41 recortes de texto. La comparación de extracción usa los mismos 11 documentos y 3 campos, con referencias incompletas. Estas muestras pequeñas no demuestran validez clínica ni rendimiento general.

![Comparación histórica de tasa de error de caracteres: Tesseract y PP-OCRv6 small](docs/assets/ocr-cer-comparison.svg)

![Comparación histórica de F1 de extracción: OCR más LLM y VLM](docs/assets/model-f1-comparison.svg)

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

Ceres confirmó la publicación del código fuente, la arquitectura, el diccionario de variables REDCap y los resultados experimentales agregados. El equipo posee los derechos de explotación del proyecto. Se excluyen documentos clínicos reales, evidencia individual, capturas históricas, vídeo histórico y la presentación pendiente de autorización. El [informe de privacidad y publicación](docs/PORTFOLIO_PRIVACY.md) y el [inventario de archivos](docs/PUBLICATION_INVENTORY.md) describen esta distribución con historial limpio, preparada desde el [repositorio académico original](https://github.com/lucasmtnz23/cu04-extraccion-clinica).

## Licencia y derechos sobre los datos

El código de software propio del equipo se distribuye bajo **GNU AGPL-3.0-only**; consulta [`LICENSE`](LICENSE). Esta licencia de código no relicencia software ni recursos de terceros, el diccionario REDCap, los datasets/resultados experimentales ni los ejemplos clínicos ficticios. Sus avisos y permisos de publicación son independientes; consulta los [avisos de terceros](docs/THIRD_PARTY_NOTICES.md) y el [informe de privacidad](docs/PORTFOLIO_PRIVACY.md).

## Equipo

**[Lucas Andrea Martínez Calveiro](https://github.com/lucasmtnz23) · [Martín Rodríguez Penedo](https://github.com/marrtinpenedo) · [Santiago Pereira Olmeda](https://github.com/santipereeira) · [Carlos Rodríguez Pérez](https://github.com/carlosrodriguezperez)** — autores del proyecto, con la misma relevancia.

Proyecto académico del Grado en Inteligencia Artificial de la USC, en el contexto de un caso de uso de IDIS-FPGMX. Esta atribución no implica que los autores sean empleados de IDIS ni que la aplicación esté validada para uso clínico.
