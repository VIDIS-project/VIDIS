# VIDIS — colección de demostración completamente ficticia

Caso DEMO-VIDIS-021. Los documentos se redactaron desde cero. El centro, identificadores, fechas, antecedentes y evolución son ficticios. El formato imita un informe clínico genérico; no contiene logotipos, nombres de pacientes ni profesionales reales. No usar con fines clínicos.

## Archivos
- `01_informe_alta_ficticio.pdf`: informe de alta digital de dos páginas, con texto seleccionable.
- `02_seguimiento_oncologia_escaneado_ficticio.pdf`: informe complementario de una página, rasterizado a 200 ppp, sin capa de texto, para OCR.
- `03_nota_ficticia.txt`: nota que se puede pegar en VIDIS; contiene el código OpenLis.

## Recorrido propuesto
1. Cargar el PDF digital y pegar la nota. Declarar paciente único.
2. Para una prueba rápida seleccionar solo Tipo tumor (309) y Código OpenLis (2). Añadir Localización tumor (310), Edad diagnóstico (308) o Sexo (39) si el equipo lo permite.
3. Para demostrar OCR incorporar el PDF escaneado y seleccionar ECOG (341) y, si están disponibles, los campos de tratamiento y seguimiento. Verificar el soporte en el documento correcto.
4. Revisar evidencias, confirmar o corregir, previsualizar y exportar el CSV. No importar en REDCap real.

## Referencia manual de valores (no son predicciones del sistema)

| Campo | Valor esperado | Fuente |
|---|---|---|
| Código OpenLis (2) | DEMO-VIDIS-021 | Nota |
| Sexo (39) | Mujer | Alta, p. 1 |
| Edad diagnóstico (308) | 61 | Alta, p. 1 |
| Tipo tumor (309) | Sólido | Alta, p. 1 y 2; seguimiento |
| Localización tumor (310) | Colon | Alta, p. 1 y 2; seguimiento |
| ECOG (341) | 1 | Seguimiento |
| Tipo de tratamiento (342) | Cirugía y quimioterapia | Seguimiento; alta solo confirma cirugía en ese momento |
| Líneas de quimioterapia recibidas (362) | 1 | Seguimiento |
| Línea QT 1 (363) | CAPOX | Seguimiento |
| Ciclos QT 1 (364) | 4 | Seguimiento |
| Inicio QT línea 1 (365) | 03/03/2025 | Seguimiento |
| Fecha último seguimiento línea 1 (367) | 29/05/2025 | Seguimiento |
| Quimioterapia completada (391) | Sí | Seguimiento |
| Fecha progresión línea 1 (366) | Sin fecha documentada | Seguimiento |
| Código FPGMX (3) | No documentado | Nota |

La selección de campos disponibles y su codificación final deben cotejarse con el catálogo de VIDIS. La fecha de diagnóstico, cirugía y alta no debe convertirse en fecha de inicio de quimioterapia. Una mención a un tratamiento pendiente no equivale a tratamiento recibido. Los campos ausentes deben quedar sin propuesta o pendientes según el comportamiento del sistema, no inventarse. Esta colección es una demo funcional y no una evaluación clínica ni estadística. No se ha ejecutado VIDIS con estos documentos en el entorno de creación.
