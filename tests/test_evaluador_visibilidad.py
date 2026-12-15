"""Pruebas unitarias sintéticas para el evaluador trivaluado de visibilidad e incorporación (R1–R11).

Cubre los casos de la issue #31:
- CA37: casilla 2 falsa (negación explícita quimioterapia) + líneas desconocido → visibilidad incumplida
- CA38: solo cirugía marcada (casilla 1), casilla 2 indeterminada + líneas desconocido → no_evaluable
- CA25/CA27: material_presente = 1 → visibilidad cumplida, incorporación separada
"""

import unittest
from src.cu04.evaluador_visibilidad import (
    EstadoEvaluacion,
    ValorCampo,
    evaluar_visibilidad,
    evaluar_incorporacion,
    evaluar_condicion_r,
    EXPRESIONES_R,
)


class TestEvaluadorVisibilidad(unittest.TestCase):
    """Pruebas para el evaluador trivaluado de condiciones R1-R11."""

    def setUp(self):
        """Configuración común para las pruebas."""
        # Valores base para los campos de R3-R6
        self.valores_base = {
            'tipo_de_tratamiento1': ValorCampo(
                campo_id='tipo_de_tratamiento1',
                tipo='checkbox',
                valor={
                    '1': True,   # Cirugía marcada
                    '2': None,   # Quimioterapia indeterminada (no mencionada)
                    '3': False,  # Radioterapia no marcada
                    '4': False,  # Inmunoterapia no marcada
                },
                opciones={'1': 'Cirugía', '2': 'Quimioterapia', '3': 'Radioterapia', '4': 'Inmunoterapia'},
            ),
            'lineas_de_quimioterapia_re': ValorCampo(
                campo_id='lineas_de_quimioterapia_re',
                tipo='number',
                valor=None,  # Desconocido
            ),
        }

    # ===== CASOS DE LA ISSUE #31 =====

    def test_ca37_casilla_falsa_lineas_desconocido_visibilidad_incumplida(self):
        """CA37: Casilla 2 (quimioterapia) acreditada como FALSA + líneas desconocido → visibilidad incumplida.
        
        Expresión R5: [tipo_de_tratamiento1(2)] = '1' and [lineas_de_quimioterapia_re] >= '2'
        - Primera parte: casilla 2 = '1' → FALSA (negación explícita)
        - Segunda parte: líneas >= 2 → NO_EVALUABLE (desconocido)
        - AND con una parte falsa → INCUMPLIDA (cortocircuito)
        """
        valores = {
            **self.valores_base,
            'tipo_de_tratamiento1': ValorCampo(
                campo_id='tipo_de_tratamiento1',
                tipo='checkbox',
                valor={
                    '1': True,   # Cirugía marcada
                    '2': False,  # Quimioterapia NO marcada (negación explícita documentada)
                    '3': False,
                    '4': False,
                },
                opciones={'1': 'Cirugía', '2': 'Quimioterapia', '3': 'Radioterapia', '4': 'Inmunoterapia'},
            ),
            'lineas_de_quimioterapia_re': ValorCampo(
                campo_id='lineas_de_quimioterapia_re',
                tipo='number',
                valor=None,  # Desconocido
            ),
        }
        
        resultado = evaluar_visibilidad(EXPRESIONES_R['R5'], valores)
        
        self.assertEqual(resultado.estado, EstadoEvaluacion.INCUMPLEIDA)
        self.assertIn('casilla 2', resultado.motivo.lower())
        self.assertIn('falsa', resultado.motivo.lower())
        # Verificar que se conserva el dato de líneas desconocido
        self.assertIn('partes', resultado.valores_usados)
        partes = resultado.valores_usados['partes']
        self.assertEqual(len(partes), 2)
        # Primera parte debe ser incumplida
        self.assertEqual(partes[0].get('estado_casilla'), 'no_marcada')
        # Segunda parte debe ser no_evaluable
        self.assertEqual(partes[1].get('valor_actual'), None)

    def test_ca38_solo_cirugia_casilla_indeterminada_visibilidad_no_evaluable(self):
        """CA38: Solo cirugía marcada (casilla 1), casilla 2 indeterminada + líneas desconocido → no_evaluable.
        
        Expresión R5: [tipo_de_tratamiento1(2)] = '1' and [lineas_de_quimioterapia_re] >= '2'
        - Primera parte: casilla 2 = '1' → NO_EVALUABLE (indeterminada, no mencionada)
        - Segunda parte: líneas >= 2 → NO_EVALUABLE (desconocido)
        - AND sin parte falsa pero con desconocidas → NO_EVALUABLE
        """
        valores = self.valores_base  # casilla 2 = None (indeterminada)
        
        resultado = evaluar_visibilidad(EXPRESIONES_R['R5'], valores)
        
        self.assertEqual(resultado.estado, EstadoEvaluacion.NO_EVALUABLE)
        self.assertIn('no evaluable', resultado.motivo.lower())
        # Verificar que ambas partes son no_evaluable
        partes = resultado.valores_usados['partes']
        self.assertEqual(len(partes), 2)
        self.assertEqual(partes[0].get('estado'), 'indeterminada')
        self.assertEqual(partes[1].get('valor_actual'), None)

    def test_ca25_material_presente_visibilidad_cumplida_incorporacion_separada(self):
        """CA25: material_presente = 1 → visibilidad cumplida, incorporación se evalúa por separado.
        
        Expresión R2 (análoga): [mutaci_n_germinal_identifi] = '1'
        Simulamos: [material_presente] = '1'
        """
        valores = {
            'material_presente': ValorCampo(
                campo_id='material_presente',
                tipo='yesno',
                valor='1',  # Sí
            ),
        }
        
        # Visibilidad
        resultado_vis = evaluar_visibilidad("[material_presente] = '1'", valores)
        self.assertEqual(resultado_vis.estado, EstadoEvaluacion.CUMPLIDA)
        
        # Incorporación SIN regla adicional → no_evaluable (pendiente)
        resultado_inc = evaluar_incorporacion("[material_presente] = '1'", valores, regla_incorporacion=None)
        self.assertEqual(resultado_inc.estado, EstadoEvaluacion.NO_EVALUABLE)
        self.assertIn('falta regla', resultado_inc.motivo.lower())

    def test_ca27_checkbox_visibilidad_cumplida_incorporacion_parcial_pendiente(self):
        """CA27: material_presente = 1 (visibilidad cumplida), usos_material checkbox con opciones parciales.
        
        Visibilidad: [material_presente] = '1' → CUMPLIDA
        Incorporación: requiere regla explícita para selección parcial
        """
        valores = {
            'material_presente': ValorCampo(
                campo_id='material_presente',
                tipo='yesno',
                valor='1',
            ),
            'usos_material': ValorCampo(
                campo_id='usos_material',
                tipo='checkbox',
                valor={
                    '2': True,   # Registro marcado
                    '6': True,   # Revisión marcado
                    '8': None,   # Archivo indeterminado
                },
                opciones={'2': 'Registro', '6': 'Revisión', '8': 'Archivo'},
            ),
        }
        
        # Visibilidad cumplida
        resultado_vis = evaluar_visibilidad("[material_presente] = '1'", valores)
        self.assertEqual(resultado_vis.estado, EstadoEvaluacion.CUMPLIDA)
        
        # Incorporación con regla que exige selección completa → no_evaluable por opción 8 indeterminada
        resultado_inc = evaluar_incorporacion(
            "[material_presente] = '1'",
            valores,
            regla_incorporacion="[usos_material(2)] = '1' and [usos_material(6)] = '1' and [usos_material(8)] = '1'"
        )
        self.assertEqual(resultado_inc.estado, EstadoEvaluacion.NO_EVALUABLE)
        self.assertIn('no evaluable', resultado_inc.motivo.lower())
        self.assertIn('usos_material(8)', resultado_inc.motivo)

    # ===== PRUEBAS ADICIONALES DE LÓGICA TRIVALUADA =====

    def test_and_cortocircuito_parte_falsa(self):
        """AND: una parte falsa hace toda la expresión falsa aunque otra sea desconocida."""
        valores = {
            'campo_a': ValorCampo(campo_id='campo_a', tipo='yesno', valor='0'),  # Falso
            'campo_b': ValorCampo(campo_id='campo_b', tipo='number', valor=None),  # Desconocido
        }
        
        resultado = evaluar_visibilidad("[campo_a] = '1' and [campo_b] >= '2'", valores)
        self.assertEqual(resultado.estado, EstadoEvaluacion.INCUMPLEIDA)
        self.assertIn('falsa', resultado.motivo.lower())

    def test_and_todas_cumplidas(self):
        """AND: todas las partes verdaderas → expresión verdadera."""
        valores = {
            'campo_a': ValorCampo(campo_id='campo_a', tipo='yesno', valor='1'),
            'campo_b': ValorCampo(campo_id='campo_b', tipo='number', valor=5),
        }
        
        resultado = evaluar_visibilidad("[campo_a] = '1' and [campo_b] >= '2'", valores)
        self.assertEqual(resultado.estado, EstadoEvaluacion.CUMPLIDA)

    def test_and_sin_falsas_con_desconocidas(self):
        """AND: ninguna parte falsa pero alguna desconocida → no_evaluable."""
        valores = {
            'campo_a': ValorCampo(campo_id='campo_a', tipo='yesno', valor='1'),  # Verdadero
            'campo_b': ValorCampo(campo_id='campo_b', tipo='number', valor=None),  # Desconocido
        }
        
        resultado = evaluar_visibilidad("[campo_a] = '1' and [campo_b] >= '2'", valores)
        self.assertEqual(resultado.estado, EstadoEvaluacion.NO_EVALUABLE)

    def test_checkbox_opcion_marcada_no_descarta_otras(self):
        """Checkbox: marcar una opción no descarta otras no mencionadas."""
        valores = {
            'tratamiento': ValorCampo(
                campo_id='tratamiento',
                tipo='checkbox',
                valor={
                    '1': True,   # Cirugía marcada
                    '2': None,   # Quimioterapia NO mencionada (indeterminada, no falsa)
                    '3': False,  # Radioterapia explícitamente no marcada
                },
                opciones={'1': 'Cirugía', '2': 'Quimioterapia', '3': 'Radioterapia'},
            ),
        }
        
        # Casilla 1 marcada → cumplida
        r1 = evaluar_visibilidad("[tratamiento(1)] = '1'", valores)
        self.assertEqual(r1.estado, EstadoEvaluacion.CUMPLIDA)
        
        # Casilla 2 indeterminada → no_evaluable (NO falsa)
        r2 = evaluar_visibilidad("[tratamiento(2)] = '1'", valores)
        self.assertEqual(r2.estado, EstadoEvaluacion.NO_EVALUABLE)
        self.assertIn('indeterminada', r2.motivo.lower())
        
        # Casilla 3 no marcada → incumplida (se espera '1' pero está en False)
        r3 = evaluar_visibilidad("[tratamiento(3)] = '1'", valores)
        self.assertEqual(r3.estado, EstadoEvaluacion.INCUMPLEIDA)
        
        # Casilla 3 se espera '0' → cumplida (está en False)
        r3b = evaluar_visibilidad("[tratamiento(3)] = '0'", valores)
        self.assertEqual(r3b.estado, EstadoEvaluacion.CUMPLIDA)

    def test_comparacion_numerica_valores_validos(self):
        """Comparaciones numéricas con valores válidos."""
        valores = {
            'lineas': ValorCampo(campo_id='lineas', tipo='number', valor=3),
        }
        
        self.assertEqual(evaluar_visibilidad("[lineas] >= '2'", valores).estado, EstadoEvaluacion.CUMPLIDA)
        self.assertEqual(evaluar_visibilidad("[lineas] >= '5'", valores).estado, EstadoEvaluacion.INCUMPLEIDA)
        self.assertEqual(evaluar_visibilidad("[lineas] < '5'", valores).estado, EstadoEvaluacion.CUMPLIDA)
        self.assertEqual(evaluar_visibilidad("[lineas] > '3'", valores).estado, EstadoEvaluacion.INCUMPLEIDA)
        self.assertEqual(evaluar_visibilidad("[lineas] <= '3'", valores).estado, EstadoEvaluacion.CUMPLIDA)

    def test_comparacion_numerica_valor_desconocido(self):
        """Comparación numérica con valor desconocido → no_evaluable."""
        valores = {
            'lineas': ValorCampo(campo_id='lineas', tipo='number', valor=None),
        }
        
        resultado = evaluar_visibilidad("[lineas] >= '2'", valores)
        self.assertEqual(resultado.estado, EstadoEvaluacion.NO_EVALUABLE)
        self.assertIn('sin valor numérico', resultado.motivo.lower())

    def test_comparacion_numerica_valor_no_numerico(self):
        """Comparación con valor no numérico → no_evaluable."""
        valores = {
            'lineas': ValorCampo(campo_id='lineas', tipo='text', valor='varias'),
        }
        
        resultado = evaluar_visibilidad("[lineas] >= '2'", valores)
        self.assertEqual(resultado.estado, EstadoEvaluacion.NO_EVALUABLE)
        self.assertIn('no numéricos', resultado.motivo.lower())

    def test_igualdad_simple(self):
        """Igualdad simple [campo] = 'valor'."""
        valores = {
            'tipo_tumor': ValorCampo(campo_id='tipo_tumor', tipo='dropdown', valor='1'),
        }
        
        self.assertEqual(evaluar_visibilidad("[tipo_tumor] = '1'", valores).estado, EstadoEvaluacion.CUMPLIDA)
        self.assertEqual(evaluar_visibilidad("[tipo_tumor] = '2'", valores).estado, EstadoEvaluacion.INCUMPLEIDA)
        self.assertEqual(evaluar_visibilidad("[tipo_tumor] != '2'", valores).estado, EstadoEvaluacion.CUMPLIDA)

    def test_campo_no_disponible(self):
        """Campo no disponible en valores → no_evaluable."""
        valores = {}
        
        resultado = evaluar_visibilidad("[campo_inexistente] = '1'", valores)
        self.assertEqual(resultado.estado, EstadoEvaluacion.NO_EVALUABLE)
        self.assertIn('no disponible', resultado.motivo.lower())

    def test_expresion_malformada(self):
        """Expresión malformada → no_evaluable sin excepción."""
        valores = {'campo': ValorCampo(campo_id='campo', tipo='yesno', valor='1')}
        
        resultado = evaluar_visibilidad("expresion invalida sin corchetes", valores)
        self.assertEqual(resultado.estado, EstadoEvaluacion.NO_EVALUABLE)
        self.assertIn('error', resultado.motivo.lower())

    def test_sintaxis_no_soportada_o_parcial_nunca_produce_un_resultado(self):
        valores = {"a": ValorCampo("a", "yesno", 0), "b": ValorCampo("b", "yesno", 1)}
        for expresion in (
            "[a] = '0' or [b] = '0'",
            "[a] = '0' texto sobrante",
            "[a] = '1' and [b] == '1'",
            "[a] = '1' and [b] >= 'varias'",
            "[a] = '1' and [b] >= 'NaN'",
            "[a] = '1' and [b] >= '1_2'",
        ):
            with self.subTest(expresion=expresion):
                resultado = evaluar_visibilidad(expresion, valores)
                self.assertEqual(resultado.estado, EstadoEvaluacion.NO_EVALUABLE)
                self.assertEqual(resultado.expresion_original, expresion)

    def test_casilla_de_campo_desconocido_conserva_referencia(self):
        resultado = evaluar_visibilidad("[ausente(2)] = '1'", {})
        self.assertEqual(resultado.estado, EstadoEvaluacion.NO_EVALUABLE)
        self.assertEqual(resultado.valores_usados["campo"], "ausente")
        self.assertEqual(resultado.valores_usados["casilla"], "2")

    def test_comparar_checkbox_sin_codigo_de_opcion_no_es_evaluable(self):
        valores = {"casillas": ValorCampo("casillas", "checkbox", {"1": True, "2": None}),
                   "a": ValorCampo("a", "yesno", 0)}
        for expresion in ("[casillas] != '0'", "[a] = '1' and [casillas] != '0'"):
            with self.subTest(expresion=expresion):
                resultado = evaluar_visibilidad(expresion, valores)
                self.assertEqual(resultado.estado, EstadoEvaluacion.NO_EVALUABLE)

    def test_repetir_un_operando_preparado_evaluado_en_ambas_clausulas(self):
        """Dos cláusulas pueden consultar el mismo valor preparado."""
        valores = {
            'campo_a': ValorCampo(campo_id='campo_a', tipo='yesno', valor='1'),
        }
        
        resultado = evaluar_visibilidad("[campo_a] = '1' and [campo_a] = '0'", valores)
        self.assertEqual(resultado.estado, EstadoEvaluacion.INCUMPLEIDA)  # Segunda parte es falsa

    # ===== PRUEBAS DE SEPARACIÓN VISIBILIDAD/INCORPORACIÓN =====

    def test_visibilidad_cumplida_no_implica_incorporacion(self):
        """Visibilidad cumplida NO implica incorporación automática."""
        valores = {
            'campo_a': ValorCampo(campo_id='campo_a', tipo='yesno', valor='1'),
        }
        
        visibilidad = evaluar_visibilidad("[campo_a] = '1'", valores)
        incorporacion = evaluar_incorporacion("[campo_a] = '1'", valores, regla_incorporacion=None)
        
        self.assertEqual(visibilidad.estado, EstadoEvaluacion.CUMPLIDA)
        self.assertEqual(incorporacion.estado, EstadoEvaluacion.NO_EVALUABLE)
        self.assertIn('falta regla', incorporacion.motivo.lower())

    def test_incorporacion_incumplida_aunque_visibilidad_cumplida(self):
        """La regla de incorporación determina su propio desenlace."""
        valores = {
            'campo_a': ValorCampo(campo_id='campo_a', tipo='yesno', valor='1'),
            'campo_b': ValorCampo(campo_id='campo_b', tipo='yesno', valor='0'),  # Falso
        }
        
        # Visibilidad cumplida, pero regla de incorporación incumplida
        resultado = evaluar_incorporacion(
            "[campo_a] = '1'",
            valores,
            regla_incorporacion="[campo_b] = '1'"
        )
        self.assertEqual(resultado.estado, EstadoEvaluacion.INCUMPLEIDA)
        self.assertIn('incumplida', resultado.motivo.lower())

    def test_incorporacion_cumplida_con_visibilidad_incumplida_o_desconocida(self):
        """Una regla de incorporación verdadera es independiente de la visibilidad."""
        valores = {
            'campo_a': ValorCampo(campo_id='campo_a', tipo='yesno', valor='0'),  # Falso
        }
        for condicion in ("[campo_a] = '1'", "[ausente] = '1'"):
            with self.subTest(condicion=condicion):
                resultado = evaluar_incorporacion(condicion, valores, regla_incorporacion="[campo_a] = '0'")
                self.assertEqual(resultado.estado, EstadoEvaluacion.CUMPLIDA)
                self.assertEqual(resultado.valores_usados["campo"], "campo_a")

    # ===== PRUEBAS DE EVALUAR_CONDICION_R =====

    def test_evaluar_r3_solo_casilla_quimioterapia(self):
        """R3: Solo casilla quimioterapia marcada."""
        valores = {
            'tipo_de_tratamiento1': ValorCampo(
                campo_id='tipo_de_tratamiento1',
                tipo='checkbox',
                valor={'2': True},
                opciones={'1': 'Cirugía', '2': 'Quimioterapia'},
            ),
        }
        
        vis, inc = evaluar_condicion_r('R3', valores)
        self.assertEqual(vis.estado, EstadoEvaluacion.CUMPLIDA)
        self.assertEqual(inc.estado, EstadoEvaluacion.NO_EVALUABLE)  # Sin regla incorporación

    def test_evaluar_r4_con_lineas_conocidas(self):
        """R4: Quimioterapia marcada Y líneas >= 1."""
        valores = {
            'tipo_de_tratamiento1': ValorCampo(
                campo_id='tipo_de_tratamiento1',
                tipo='checkbox',
                valor={'2': True},
                opciones={'1': 'Cirugía', '2': 'Quimioterapia'},
            ),
            'lineas_de_quimioterapia_re': ValorCampo(
                campo_id='lineas_de_quimioterapia_re',
                tipo='number',
                valor=2,
            ),
        }
        
        vis, inc = evaluar_condicion_r('R4', valores)
        self.assertEqual(vis.estado, EstadoEvaluacion.CUMPLIDA)
        self.assertEqual(inc.estado, EstadoEvaluacion.NO_EVALUABLE)

    def test_evaluar_r5_ca37_negacion_explicita(self):
        """R5 con negación explícita de quimioterapia (CA37)."""
        valores = {
            'tipo_de_tratamiento1': ValorCampo(
                campo_id='tipo_de_tratamiento1',
                tipo='checkbox',
                valor={'1': True, '2': False},  # Cirugía sí, Quimioterapia NO
                opciones={'1': 'Cirugía', '2': 'Quimioterapia'},
            ),
            'lineas_de_quimioterapia_re': ValorCampo(
                campo_id='lineas_de_quimioterapia_re',
                tipo='number',
                valor=None,
            ),
        }
        
        vis, inc = evaluar_condicion_r('R5', valores)
        self.assertEqual(vis.estado, EstadoEvaluacion.INCUMPLEIDA)
        self.assertIn('no_marcada', str(vis.valores_usados).lower())

    def test_evaluar_r5_ca38_indeterminada(self):
        """R5 con quimioterapia indeterminada (CA38)."""
        valores = {
            'tipo_de_tratamiento1': ValorCampo(
                campo_id='tipo_de_tratamiento1',
                tipo='checkbox',
                valor={'1': True, '2': None},  # Cirugía sí, Quimioterapia indeterminada
                opciones={'1': 'Cirugía', '2': 'Quimioterapia'},
            ),
            'lineas_de_quimioterapia_re': ValorCampo(
                campo_id='lineas_de_quimioterapia_re',
                tipo='number',
                valor=None,
            ),
        }
        
        vis, inc = evaluar_condicion_r('R5', valores)
        self.assertEqual(vis.estado, EstadoEvaluacion.NO_EVALUABLE)
        self.assertIn('indeterminada', str(vis.valores_usados).lower())

    def test_evaluar_r7_quimioterapia_completada_no(self):
        """R7: quimioterapia_completada = 0 (No)."""
        valores = {
            'quimioterapia_completada': ValorCampo(
                campo_id='quimioterapia_completada',
                tipo='yesno',
                valor='0',
            ),
        }
        
        vis, inc = evaluar_condicion_r('R7', valores)
        self.assertEqual(vis.estado, EstadoEvaluacion.CUMPLIDA)

    def test_evaluar_r8_motivo_otros(self):
        """R8: motivo_fin_quimioterapia = 777 (Otros)."""
        valores = {
            'motivo_fin_quimioterapia': ValorCampo(
                campo_id='motivo_fin_quimioterapia',
                tipo='dropdown',
                valor='777',
            ),
        }
        
        vis, inc = evaluar_condicion_r('R8', valores)
        self.assertEqual(vis.estado, EstadoEvaluacion.CUMPLIDA)

    def test_referencia_r_desconocida_lanza_error(self):
        """Referencia R desconocida lanza ErrorEvaluacion."""
        with self.assertRaises(Exception) as ctx:
            evaluar_condicion_r('R99', {})
        self.assertIn('desconocida', str(ctx.exception).lower())


if __name__ == '__main__':
    unittest.main()
