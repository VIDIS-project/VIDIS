# CU-04 · Variables marcadas en el libro de códigos de REDCap

Transcripción visual de `REDCAP .pdf`. El adjunto contiene 18 páginas físicas de un libro de códigos numerado hasta 59. Las páginas físicas 4 y 5 repiten la misma hoja impresa. Se usa el número de fila como referencia estable. Los nombres técnicos se transcriben tal como se leen y deben cotejarse con el diccionario de datos exportado antes de usarlos como claves de importación.

## Campos de entrada con resaltado claro

Se verificaron **75 filas de entrada distintas** en el escaneo anotado. La página impresa 5 aparece en las páginas físicas 4 y 5: cada fila se cuenta una sola vez. La página indicada es la **página física del escaneo**. Las 75 filas constituyen la selección priorizada por Ceres. El selector web muestra el inventario y habilita 309, 342 y 367 con definiciones sintéticas del piloto. Los identificadores y las expresiones impresos se cotejaron con `redcap-codes-book.pdf`, disponible localmente; antes de una importación debe comprobarse la versión vigente del diccionario exportado.

Los nombres técnicos y las etiquetas de las 75 filas se cotejaron con el libro legible y se conservan incluso sus erratas impresas. La columna de opciones remite a la tabla inferior cuando el campo admite códigos. «Texto», «número» y «fecha» no tienen opciones enumeradas en el libro. Cada referencia R contiene la expresión completa y sus dependencias; donde no existe R se consigna literalmente la falta de regla visible.

| Página PDF | Formulario | Fila | Nombre en el escaneo | Etiqueta | Tipo/opciones | Visibilidad |
| --- | --- | ---: | --- | --- | --- | --- |
| 1 | Información General | 2 | `c_digo_openlis` | Código OpenLis | Texto libre | sin condición visible en el escaneo |
| 1 | Información General | 3 | `c_digo_fpgmx1` | Código FPGMX | Texto libre | sin condición visible en el escaneo |
| 2 | Información General | 13 | `c_digo_ceic` | Código CEIC | Texto libre | [R1](#condiciones-de-visibilidad-y-dependencias) |
| 3 | Información General | 21 | `utilizado_en` | Utilizado en | [O1](#opciones-y-códigos) | [R1](#condiciones-de-visibilidad-y-dependencias) |
| 3 | Diagnóstico | 27 | `entrada_por_diagn_stico` | Entrada por vía asistencial | [O2](#opciones-y-códigos) | sin condición visible en el escaneo |
| 4–5 | Diagnóstico | 33 | `mutaci_n_germinal_identifi` | Mutación germinal identificada | [O2](#opciones-y-códigos) | sin condición visible en el escaneo |
| 4–5 | Diagnóstico | 34 | `gen_es` | Gen(es) | [O3](#opciones-y-códigos) | [R2](#condiciones-de-visibilidad-y-dependencias) |
| 6 | Datos Sociodemográficos | 39 | `sexo` | Sexo | [O4](#opciones-y-códigos) | sin condición visible en el escaneo |
| 7 | Datos Tumorales | 308 | `edad_diagn_stico` | Edad diagnóstico | Texto libre | sin condición visible en el escaneo |
| 7 | Datos Tumorales | 309 | `tipo_tumor1` | Tipo tumor | [O5](#opciones-y-códigos) | sin condición visible en el escaneo |
| 8 | Datos Tumorales | 310 | `localizaci_n_tumor` | Localización tumor | [O6](#opciones-y-códigos) | sin condición visible en el escaneo |
| 9 | Tratamiento del Tumor | 339 | `localizaci_n_tumor12` | Localización tumor | [O7](#opciones-y-códigos) | sin condición visible en el escaneo |
| 9 | Tratamiento del Tumor | 341 | `ecog` | ECOG | [O8](#opciones-y-códigos) | sin condición visible en el escaneo |
| 9 | Tratamiento del Tumor | 342 | `tipo_de_tratamiento1` | Tipo de tratamiento | [O9](#opciones-y-códigos) | sin condición visible en el escaneo |
| 10 | Tratamiento del Tumor | 361 | `porp_sito_de_la_quimiotera` | Porpósito de la quimioterapia | [O10](#opciones-y-códigos) | [R3](#condiciones-de-visibilidad-y-dependencias) |
| 10 | Tratamiento del Tumor | 362 | `lineas_de_quimioterapia_re` | Lineas de quimioterapia recibidas | Texto (number) | [R3](#condiciones-de-visibilidad-y-dependencias) |
| 10 | Tratamiento del Tumor | 363 | `linea_qt_1` | Linea QT 1 | Texto libre | [R4](#condiciones-de-visibilidad-y-dependencias) |
| 10 | Tratamiento del Tumor | 364 | `ciclos_qt_1` | Ciclos QT 1 | Texto libre | [R4](#condiciones-de-visibilidad-y-dependencias) |
| 10 | Tratamiento del Tumor | 365 | `inicio_qt_linea_1` | Inicio QT linea 1 | Texto (date_dmy) | [R4](#condiciones-de-visibilidad-y-dependencias) |
| 10 | Tratamiento del Tumor | 366 | `fecha_progresion_linea_1` | Fecha progresion linea 1 | Texto (date_dmy) | [R4](#condiciones-de-visibilidad-y-dependencias) |
| 10 | Tratamiento del Tumor | 367 | `fecha_ultimo_seguimiento_l` | Fecha último seguimiento línea 1 | Texto (date_dmy) | sin condición visible en el escaneo |
| 10 | Tratamiento del Tumor | 368 | `dosis` | Dosis línea 1 | Texto libre | [R4](#condiciones-de-visibilidad-y-dependencias) |
| 10 | Tratamiento del Tumor | 369 | `linea_qt_2` | Linea QT 2 | Texto libre | [R5](#condiciones-de-visibilidad-y-dependencias) |
| 11 | Tratamiento del Tumor | 370 | `ciclos_qt_2` | Ciclos QT 2 | Texto libre | [R5](#condiciones-de-visibilidad-y-dependencias) |
| 11 | Tratamiento del Tumor | 371 | `inicio_qt_linea_2` | Inicio QT linea 2 | Texto (date_dmy) | [R5](#condiciones-de-visibilidad-y-dependencias) |
| 11 | Tratamiento del Tumor | 372 | `fecha_progresion_linea_2` | Fecha progresion linea 2 | Texto (date_dmy) | [R5](#condiciones-de-visibilidad-y-dependencias) |
| 11 | Tratamiento del Tumor | 373 | `fecha_ultimo_seguimiento_l_2` | Fecha último seguimiento línea 2 | Texto (date_dmy) | [R5](#condiciones-de-visibilidad-y-dependencias) |
| 11 | Tratamiento del Tumor | 374 | `dosis2` | Dosis línea 2 | Texto libre | [R5](#condiciones-de-visibilidad-y-dependencias) |
| 11 | Tratamiento del Tumor | 375 | `linea_qt_3` | Linea QT 3 | Texto libre | [R6](#condiciones-de-visibilidad-y-dependencias) |
| 11 | Tratamiento del Tumor | 376 | `ciclos_qt_3` | Ciclos QT 3 | Texto libre | [R6](#condiciones-de-visibilidad-y-dependencias) |
| 11 | Tratamiento del Tumor | 377 | `inicio_qt_linea_3` | Inicio QT linea 3 | Texto (date_dmy) | [R6](#condiciones-de-visibilidad-y-dependencias) |
| 11 | Tratamiento del Tumor | 378 | `fecha_progresion_linea_3` | Fecha progresion linea 3 | Texto (date_dmy) | [R6](#condiciones-de-visibilidad-y-dependencias) |
| 11 | Tratamiento del Tumor | 379 | `fecha_ultimo_seguimiento_l_3` | Fecha último seguimiento línea 3 | Texto (date_dmy) | [R6](#condiciones-de-visibilidad-y-dependencias) |
| 11 | Tratamiento del Tumor | 380 | `dosis3` | Dosis línea 3 | Texto libre | [R6](#condiciones-de-visibilidad-y-dependencias) |
| 12 | Tratamiento del Tumor | 391 | `quimioterapia_completada` | Quimioterapia completada | [O2](#opciones-y-códigos) | sin condición visible en el escaneo |
| 12 | Tratamiento del Tumor | 392 | `motivo_fin_quimioterapia` | Motivo fin quimioterapia | [O11](#opciones-y-códigos) | [R7](#condiciones-de-visibilidad-y-dependencias) |
| 12 | Tratamiento del Tumor | 393 | `especifique_motivo_fin_qui` | Especifique motivo fin quimioterapia | Texto libre | [R8](#condiciones-de-visibilidad-y-dependencias) |
| 13 | Tratamiento del Tumor | 405 | `recist` | Recist | [O12](#opciones-y-códigos) | sin condición visible en el escaneo |
| 13 | Tratamiento del Tumor | 406 | `evolucion_cancer` | Evolución cáncer | [O13](#opciones-y-códigos) | sin condición visible en el escaneo |
| 14 | Efectos Adversos QT | 422 | `l_nea_de_tratamiento_1` | Línea de tratamiento | Texto libre | sin condición visible en el escaneo |
| 14 | Efectos Adversos QT | 423 | `ciclo_n_mero` | Ciclo de tratamiento número | Texto (number) | sin condición visible en el escaneo |
| 14 | Efectos Adversos QT | 424 | `dosis_recibida_por_ciclo` | Dosis recibida por ciclo | Texto (number) | sin condición visible en el escaneo |
| 14 | Efectos Adversos QT | 425 | `reducci_n_dosis` | Reducción dosis | [O2](#opciones-y-códigos) | sin condición visible en el escaneo |
| 14 | Efectos Adversos QT | 426 | `ciclo_reducci_n_dosis` | Ciclo reducción dosis | Texto libre | [R9](#condiciones-de-visibilidad-y-dependencias) |
| 14 | Efectos Adversos QT | 427 | `porcentaje_reducci_n_de_do` | Porcentaje/cantidad reducción de dosis | Texto libre | [R9](#condiciones-de-visibilidad-y-dependencias) |
| 14 | Efectos Adversos QT | 428 | `aumento_dosis` | Aumento dosis | [O2](#opciones-y-códigos) | sin condición visible en el escaneo |
| 15 | Efectos Adversos QT | 429 | `ciclo_aumento_dosis` | Ciclo aumento dosis | Texto libre | [R10](#condiciones-de-visibilidad-y-dependencias) |
| 15 | Efectos Adversos QT | 430 | `porcentaje_cantidad_aument` | Porcentaje/cantidad aumento dosis | Texto libre | [R10](#condiciones-de-visibilidad-y-dependencias) |
| 15 | Efectos Adversos QT | 431 | `retraso_en_la_dosis` | Retraso en la dosis | [O2](#opciones-y-códigos) | sin condición visible en el escaneo |
| 15 | Efectos Adversos QT | 432 | `especificar_retraso_en_la` | Especificar retraso en la dosis | Texto libre | [R11](#condiciones-de-visibilidad-y-dependencias) |
| 15 | Efectos Adversos QT | 433 | `grado_ctcae_anemia` | Grado CTCAE Anemia | [O14](#opciones-y-códigos) | sin condición visible en el escaneo |
| 15 | Efectos Adversos QT | 434 | `recuento_hemoglobina` | Recuento Hemoglobina | Texto (number) | sin condición visible en el escaneo |
| 15 | Efectos Adversos QT | 435 | `grado_ctcae_leucopenia` | Grado CTCAE Leucopenia | [O14](#opciones-y-códigos) | sin condición visible en el escaneo |
| 15 | Efectos Adversos QT | 436 | `recuento_leucocitos` | Recuento Leucocitos | Texto (number) | sin condición visible en el escaneo |
| 15 | Efectos Adversos QT | 437 | `grado_ctcae_neutrofilos` | Grado CTCAE Neutrofilos | [O14](#opciones-y-códigos) | sin condición visible en el escaneo |
| 15 | Efectos Adversos QT | 438 | `recuento_neutrofilos` | Recuento Neutrofilos | Texto (number) | sin condición visible en el escaneo |
| 16 | Efectos Adversos QT | 439 | `grado_ctcae_trombocitopenia` | Grado CTCAE Trombocitopenia | [O14](#opciones-y-códigos) | sin condición visible en el escaneo |
| 16 | Efectos Adversos QT | 441 | `grado_ctcae_nauseas` | Grado CTCAE Nauseas | [O14](#opciones-y-códigos) | sin condición visible en el escaneo |
| 16 | Efectos Adversos QT | 442 | `grado_ctcae_v_mitos` | Grado CTCAE Vómitos | [O14](#opciones-y-códigos) | sin condición visible en el escaneo |
| 16 | Efectos Adversos QT | 443 | `grado_ctcae_mucositis` | Grado CTCAE Mucositis | [O14](#opciones-y-códigos) | sin condición visible en el escaneo |
| 16 | Efectos Adversos QT | 444 | `grado_ctcae_diarrea` | Grado CTCAE Diarrea | [O14](#opciones-y-códigos) | sin condición visible en el escaneo |
| 17 | Efectos Adversos QT | 445 | `grado_ctcae_neuropat_a` | Grado CTCAE Neuropatía | [O14](#opciones-y-códigos) | sin condición visible en el escaneo |
| 17 | Efectos Adversos QT | 446 | `grado_ctcae_neutropenia` | Grado CTCAE Neutropenia | [O14](#opciones-y-códigos) | sin condición visible en el escaneo |
| 17 | Efectos Adversos QT | 448 | `grado_ctcae_s_ndrome_mano` | Grado CTCAE Síndrome mano-pie | [O14](#opciones-y-códigos) | sin condición visible en el escaneo |
| 17 | Efectos Adversos QT | 449 | `grado_ctcae_alopecia` | Grado CTCAE Alopecia | [O14](#opciones-y-códigos) | sin condición visible en el escaneo |
| 17 | Efectos Adversos QT | 451 | `otros_efectos_secundarios` | Otros efectos secundarios | Texto libre | sin condición visible en el escaneo |
| 17 | Efectos Adversos QT | 452 | `grado_ctcae` | Grado CTCAE | Texto libre | sin condición visible en el escaneo |
| 18 | PGx Fluoropirimidinas | 455 | `genotipo_dpyd_1` | Genotipo DPYD 1 | Texto libre | sin condición visible en el escaneo |
| 18 | PGx Fluoropirimidinas | 456 | `genotipo_dpyd_2` | Genotipo DPYD 2 | Texto libre | sin condición visible en el escaneo |
| 18 | PGx Fluoropirimidinas | 457 | `genotipo_dpyd_3` | Genotipo DPYD 3 | Texto libre | sin condición visible en el escaneo |
| 18 | PGx Fluoropirimidinas | 458 | `genotipo_dpyd_4` | Genotipo DPYD 4 | Texto libre | sin condición visible en el escaneo |
| 18 | PGx Fluoropirimidinas | 459 | `fenotipo_dpyd` | Fenotipo DPYD | Texto libre | sin condición visible en el escaneo |
| 18 | PGx Fluoropirimidinas | 460 | `fenotipo_dpyd_uracil` | Fenotipo DPYD uracil | Texto libre | sin condición visible en el escaneo |
| 18 | PGx Fluoropirimidinas | 461 | `fenotipo_dpyd_ratio_uracil` | Fenotipo DPYD ratio uracilo/dihidroU | Texto libre | sin condición visible en el escaneo |
| 18 | PGx Fluoropirimidinas | 462 | `fenotipo_concentracion_far` | Fenotipo concentración fármaco | Texto libre | sin condición visible en el escaneo |

## Opciones y códigos

«Única» corresponde a `yesno`, `radio` o `dropdown`; «múltiple» a `checkbox`. En casillas, `campo___código` es la opción de salida y `[campo(código)] = '1'` pregunta si esa casilla está marcada; el `1` no es el código de la opción. Las etiquetas se transcriben del libro, aunque contengan grafías irregulares.

| Ref. | Filas | Selección y opciones impresas |
| --- | --- | --- |
| O1 | 21 | Múltiple (`checkbox`): 1 = Enfoque integral y traslacional del diagnóstico del TEA. Una aproximación genética y funcional; 2 = Whole genome sequencing evaluation as a first-tier test for autism spectrum disorder: retrospective and prospective assessment; 3 = IMPaCT-Genómica; 4 = IMPaCT-Data; 5 = Consorcio ASC; 6 = Consorcio PGC; 7 = COALESCE; 8 = ColoMARK; 9 = Illumina; 10 = PM21 Mara; 777 = Otros (especificar). |
| O2 | 27, 33, 391, 425, 428, 431 | Única (`yesno`): 1 = Sí; 0 = No. |
| O3 | 34 | Múltiple (`checkbox`): 0 = APC; 1 = POLE; 2 = POLD1; 3 = MUTYH; 4 = MTHL1; 5 = MBD4; 6 = Biallelic MMR; 7 = STK11; 8 = BMPR1A; 9 = SMAD4; 10 = PTEN; 11 = RNF43; 12 = GREM1; 13 = BRCA1; 14 = BRCA2; 15 = ATM; 16 = PALB2; 17 = RAD51C; 18 = RAD51D; 19 = BRIP1; 20 = BMPR2; 21 = CDH1; 777 = Otros (especificar). |
| O4 | 39 | Única (`radio`): 1 = Hombre; 2 = Mujer. |
| O5 | 309 | Única (`dropdown`): 1 = Sólido; 2 = Leucemia; 3 = Linfoma. |
| O6 | 310 | Única (`radio`): 1 = Colon; 2 = Mama; 3 = Páncreas; 4 = Cabeza y cuello; 5 = Pulmón; 6 = Gástrico; 7 = Intestino delgado; 8 = Endometrio; 9 = Ovario; 10 = Próstata; 11 = Tracto urinario; 12 = Tiroides; 13 = Cerebro; 14 = Melanoma; 15 = Piel; **16 = Sarcoma**; 777 = Otros (especificar). |
| O7 | 339 | Única (`dropdown`): 1 = Colon; 2 = mama; 3 = páncreas; 4 = cabeza y cuello; 5 = pulmón; 6 = gástrico; 7 = intestino delgado; 8 = endometrio; 9 = ovario; 10 = próstata; 11 = tracto urinario; 12 = tiroides; 13 = cerebro; 14 = melanoma; **15 = piel; 777 = Otros (especificar)**. No figura 16 = Sarcoma en esta fila. |
| O8 | 341 | Única (`radio`): 0 = 0; 1 = 1; 2 = 2; 3 = 3; 4 = 4; 5 = 5. |
| O9 | 342 | Múltiple (`checkbox`): 1 = Cirugía; **2 = Quimioterapia**; 3 = Radioterapia; 4 = Inmunoterapia. |
| O10 | 361 | Múltiple (`checkbox`): 1 = Curativo; 2 = Adyuvante; 3 = Neoadyuvante; 4 = Paliativo. |
| O11 | 392 | Única (`dropdown`): 0 = Exitus; 1 = Toxicidad; 777 = Otros (especificar). |
| O12 | 405 | Única (`dropdown`): 1 = Complete response; 2 = Partial response; 3 = Stable disease; 4 = Progressive disease. |
| O13 | 406 | Múltiple (`checkbox`): 1 = Recidiva; 2 = Progresión. |
| O14 | 433, 435, 437, 439, 441–446, 448–449 | Única (`dropdown`): 1 = 1; 2 = 2; 3 = 3; 4 = 4; 5 = 5; 555 = No disponible. El uso de 555 ante un dato ausente se decide por campo; el código no autoriza a asignarlo automáticamente. |

## Condiciones de visibilidad y dependencias

Las expresiones siguientes conservan la grafía de los nombres técnicos, el índice de casilla, el operador, las comillas y los umbrales impresos. Los saltos de línea de la maqueta se unen sin cambiar la expresión. «Mostrar el archivo SOLO si» es la lógica de visibilidad del libro; por sí sola no determina la regla de incorporación a REDCap.

| Ref. | Filas prioritarias | Expresión REDCap impresa | Campos de los que depende |
| --- | --- | --- | --- |
| R1 | 13, 21 | `[entrada_por_proyecto_de_in] = '1'` | `entrada_por_proyecto_de_in` (fila 6, sin resaltado propio). |
| R2 | 34 | `[mutaci_n_germinal_identifi] = '1'` | `mutaci_n_germinal_identifi` (fila 33, prioritaria). |
| R3 | 361–362 | `[tipo_de_tratamiento1(2)] = '1'` | Casilla 2, Quimioterapia, de `tipo_de_tratamiento1` (fila 342, prioritaria). |
| R4 | 363–366, 368 | `[tipo_de_tratamiento1(2)] = '1' and [lineas_de_quimioterapia_re] >= '1'` | `tipo_de_tratamiento1` (342, casilla 2) y `lineas_de_quimioterapia_re` (362). **La fila 367 no comparte esta regla impresa.** |
| R5 | 369–374 | `[tipo_de_tratamiento1(2)] = '1' and [lineas_de_quimioterapia_re] >= '2'` | `tipo_de_tratamiento1` (342, casilla 2) y `lineas_de_quimioterapia_re` (362). |
| R6 | 375–380 | `[tipo_de_tratamiento1(2)] = '1' and [lineas_de_quimioterapia_re] >= '3'` | `tipo_de_tratamiento1` (342, casilla 2) y `lineas_de_quimioterapia_re` (362). |
| R7 | 392 | `[quimioterapia_completada] = '0'` | `quimioterapia_completada` (391, prioritaria): 0 = No. |
| R8 | 393 | `[motivo_fin_quimioterapia] = '777'` | `motivo_fin_quimioterapia` (392, prioritaria): 777 = Otros (especificar). |
| R9 | 426–427 | `[reducci_n_dosis] = '1'` | `reducci_n_dosis` (425, prioritaria). |
| R10 | 429–430 | `[aumento_dosis] = '1'` | `aumento_dosis` (428, prioritaria). |
| R11 | 432 | `[retraso_en_la_dosis] = '1'` | `retraso_en_la_dosis` (431, prioritaria). |

La fila **367** (`fecha_ultimo_seguimiento_l`) está entre las filas de la primera línea, pero en el libro **no se imprime condición de visibilidad**: queda «sin condición visible en el escaneo», sin completar R4 por analogía. La fila 391 tampoco tiene una condición visible; la 392 se abre cuando la quimioterapia completada vale 0 = No y la 393 cuando el motivo vale 777 = Otros.

**Decisión del equipo para la fila 367:** CLI-001 solo propone una fecha para «Fecha último seguimiento línea 1» cuando la evidencia permite vincularla al último seguimiento de la primera línea de quimioterapia. Es un criterio de correspondencia clínica, independiente de la visibilidad de REDCap. Una mención explícita a ese seguimiento basta aunque se desconozca el número total de líneas; acredita al menos una línea, pero no determina el total ni autoriza a asignar `1` a `lineas_de_quimioterapia_re`.

La fila 362 imprime además `@DEFAULT = '0'`. Es una anotación del campo, no evidencia de que un paciente haya recibido cero líneas ni una autorización para completar datos ausentes.

No se encontró una expresión de condición ilegible entre las 75 filas prioritarias cotejadas con el libro de códigos legible. La referencia cruzada aparentemente incoherente de la fila 340 se conserva abajo. Si el diccionario vigente difiere, habrá que verificarlo antes de automatizar reglas.

## Dependencias y elementos fuera del recuento

| Página física | Fila | Tipo | Opciones y condición impresas / relación |
| --- | ---: | --- | --- |
| 1 | 6 | Dependencia sin resaltado propio, `entrada_por_proyecto_de_in` (`yesno`) | 1 = Sí; 0 = No. Abre las filas prioritarias 13 y 21 mediante R1. |
| 3 | 22 | Dependencia sin resaltado propio, `especifica_otro_uso` (`text`) | `[utilizado_en(777)] = '1'`: se abre al marcar 777 = Otros (especificar) en la fila 21. La flecha manuscrita «FOCUS» apunta a esa opción; no es una opción impresa ni un valor fijo validado. |
| 8 | 311 | Dependencia sin resaltado propio, `especifica_localizaci_n_de` (`text`) | `[localizaci_n_tumor] = '777'`: texto para Otros de la fila 310. |
| 8 | 312 | Dependencia sin resaltado propio, `sublocalizaci_n` (`radio`) | `[localizaci_n_tumor] = '1'`: 1 = Ciego; 2 = Ascendente; 3 = Transverso; 4 = Descendiente; 5 = Sigma; 6 = Recto; 7 = Distal; 8 = Proximal; 777 = Otros (especificar). |
| 8 | 313 | Dependencia sin resaltado propio, `especifica_sublocalizaci_n` (`notes`) | `[sublocalizaci_n] = '777'`: texto de Otros de la fila 312. |
| 8 | 314 | Dependencia sin resaltado propio, `sublocalizaci_n_2` (`radio`) | `[localizaci_n_tumor] = '4'`: 1 = Laringe; 2 = Faringe; 3 = Hipofaringe; 4 = Cavidad oral; 5 = Nasofaringe; 777 = Otros (especificar). |
| 8 | 315 | Dependencia sin resaltado propio, `especifica_sublocalizaci_n_2` (`text`) | `[sublocalizaci_n_2] = '777'`: texto de Otros de la fila 314. |
| 9 | 340 | Dependencia sin resaltado propio, `especifica_localizaci_n2` (`text`) | La condición **impresa** es `[localizaci_n_tumor11] = '777'`, mientras que la fila 339 se llama `localizaci_n_tumor12`. Se conserva la referencia aparentemente incoherente; no se sustituye por `localizaci_n_tumor12`. `localizaci_n_tumor11` sí existe en el libro completo: fila 495 del formulario Antecedentes Personales de Cáncer (página 47 del libro legible), fuera de la selección prioritaria y del recorte anotado. La referencia de la 340 es, por tanto, cruzada con otro formulario y distinta de la 339; confirmar si esa dependencia es la pretendida antes de aplicarla. |
| 47 del libro legible; fuera del escaneo anotado | 493 | Dependencia indirecta, `antecedentes_personales_de_3` (`yesno`) | 1 = Sí; 0 = No. Abre la fila 495; no se suma a la selección prioritaria. |
| 47 del libro legible; fuera del escaneo anotado | 495 | Dependencia sin resaltado propio, `localizaci_n_tumor11` (`dropdown`), formulario Antecedentes Personales de Cáncer | Incluye 777 = Otros (especificar). Es la referencia literal de la condición de la fila 340; su propio despliegue depende de `[antecedentes_personales_de_3] = '1'` (fila 493, `yesno`). |
| 10 | 360 | Rótulo descriptivo `quimioterapia` | Se muestra si `[tipo_de_tratamiento1(2)] = '1'`; no admite un valor de entrada. |
| 17 | 450 | Rótulo descriptivo `ciclos` | Compone etiquetas y referencias de otros campos; no admite un valor de entrada. |
| 18 | 454 | Estado de formulario `efectos_adversos_qt_complete` | 0 = Incomplete; 1 = Unverified; 2 = Complete. La atribución del estado depende del flujo de revisión por acordar. |
| 18 | 463 | Estado de formulario `pgx_fluoropirimidinas_complete` | 0 = Incomplete; 1 = Unverified; 2 = Complete. No se asigna por terminar la preparación. |
| 16 | 440 | Sin resaltado claro, `recuento_trombocitos` (`text (number)`) | No se suma a las 75 filas prioritarias. |
| 17 | 448 | Resaltado tenue pero visible, `grado_ctcae_s_ndrome_mano` (`dropdown`) | Se incluye entre las 75 filas prioritarias. |
| 17 | 447 | Marca dudosa, `recuento_neutropenia` (`text (number)`) | Solo hay un trazo naranja marginal, sin cubrir el nombre. No se suma; Ceres debe confirmar si se pretendía priorizar. |

## Anotaciones y límites de interpretación

- **CEIC, fila 13 (página física 2).** La anotación manuscrita dice literalmente «Siempre va a ser 2022/487». El campo solo se ve con R1. Antes de fijar ese valor deben confirmarse el estudio y su vigencia; el libro también contiene un cálculo de texto condicionado por `protocolo_entrada` con otros valores.
- **FOCUS, filas 21–22 (página física 3).** Una flecha manuscrita «FOCUS» apunta a `utilizado_en___777`, «Otros (especificar)». La fila 22 se abre con `[utilizado_en(777)] = '1'`. Hace falta confirmar si «FOCUS» se introduciría en el texto de la 22, si aplica a todos los registros del alcance y quién lo valida.
- **Vía asistencial, fila 27 (página física 3).** El «Sí» aparece rodeado y se lee «siempre». Esto no demuestra que todos los registros deban recibir 1; confirmar el alcance antes de convertir la nota en regla.
- **Código FPGMX, fila 3 (página física 1).** La nota manuscrita dice «si ≠ código OpenLis». **Regla de cumplimentación del estudio:** cuando ambos códigos están documentados y coinciden, se conserva OpenLis en `c_digo_openlis` (fila 2) y se omite `c_digo_fpgmx1` por duplicidad. Cuando ambos están documentados y son distintos, se consigna cada código en su campo. Si solo se conoce OpenLis, `c_digo_fpgmx1` queda sin dato y no se presume coincidencia. Esta regla de cumplimentación no es una condición de visibilidad: la fila 3 permanece «sin condición visible en el escaneo».
- **Genotipo DPYD, filas 455–458.** Las etiquetas «Genotipo DPYD 1–4» no identifican qué variante ocupa cada posición. Esa correspondencia requiere una fuente del estudio antes de definir la extracción.

## Evidencia local y decisiones pendientes

En `data/documentos/` se localizaron el escaneo anotado `REDCAP .pdf`, el libro legible `redcap-codes-book.pdf` y **tres** fichas `ProyectoPGx_*.pdf` ya cumplimentadas. Estas últimas muestran la disposición esperada de los formularios; para usarlas en evaluación hace falta establecer qué documentos de origen corresponden a cada ficha y verificar qué evidencia respalda cada valor. No se incorpora a Git ningún registro, identificador, valor o fragmento clínico de ellas. El diccionario exportado en CSV y su versión vigente siguen por obtener para validar claves, opciones y el carácter intencional de la dependencia cruzada de la fila 340.

**Propuesta del equipo:** distinguir «no consta tras una búsqueda completa», «negación documentada», «no aplica» y «pendiente de revisión». La falta de mención no equivale a «No». Si falta el valor necesario para evaluar una condición, la aplicabilidad queda pendiente de determinar. `555 = No disponible` solo se usará mediante una regla confirmada para el campo concreto. La revisión intermedia mostraría cada propuesta junto a su evidencia: archivo, página y fragmento para PDF; bloque, posición y fragmento para texto pegado. Ceres valoró favorablemente esa presentación. El diseño del equipo exige revisión humana antes de cualquier envío por API o generación de CSV de destino. El rol autorizado y el procedimiento de revisión e incorporación siguen pendientes de acuerdo con la entidad. [REV-001](revision-resultados.md) · [INC-001](incorporacion-redcap.md) La combinación de PDF y texto en una entrada es propuesta del equipo.
