"""Verificación del corpus versionado antes de ensamblar solicitudes de inferencia."""

import json
from os.path import abspath
from dataclasses import asdict, dataclass, field
from hashlib import sha256
from pathlib import Path

from .contracts.documental import EntradaDocumental
from .motor_extraccion import EntradaMotor

_FIXTURES = Path(__file__).resolve().parents[2] / "tests" / "fixtures"


def huella(datos: object) -> str:
    return sha256(json.dumps(datos, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


class ErrorProcedenciaSintetica(ValueError):
    """La solicitud no está habilitada para el corpus controlado."""


def acreditar_catalogo(documental: EntradaDocumental) -> str | None:
    """Expide la huella únicamente para una entrega versionada del arnés."""
    digest = huella(documental.model_dump(mode="json"))
    return digest if digest in _CATALOGO else None


@dataclass(frozen=True)
class FixtureLocal:
    """Autorización del servidor para la copia privada de una fixture conocida."""

    nombre: str
    contenido: bytes = field(repr=False)

    def __post_init__(self):
        if self.nombre not in _PDF or sha256(self.contenido).hexdigest() != _PDF[self.nombre][0]:
            raise ErrorProcedenciaSintetica("Fixture local no acreditada")

    def autoriza(self, entrada: EntradaMotor) -> bool:
        return (huella(entrada.entrada.model_dump(mode="json")) == _PDF[self.nombre][1]
                and all(huella(asdict(variable)) in _DEFINICIONES for variable in entrada.variables))


def procedencia_acreditada(entrada: EntradaMotor) -> bool:
    documental = entrada.entrada
    try:
        if entrada.origen_pdf:
            if len(entrada.origen_pdf) != 1:
                return False
            origen, = entrada.origen_pdf
            archivo, derivado = _PDF[origen.name]
            autorizado = _FIXTURES / origen.name
            if (Path(abspath(origen)) != autorizado or origen.resolve(strict=True) != autorizado
                    or huella(documental.model_dump(mode="json")) != derivado):
                return False
            with autorizado.open("rb") as fuente:
                if sha256(fuente.read(1024 * 1024 + 1)).hexdigest() != archivo:
                    return False
        else:
            huella_catalogo = acreditar_catalogo(documental)
            if huella_catalogo is None or huella_catalogo != entrada.huella_catalogo:
                return False

        return all(huella(asdict(variable)) in _DEFINICIONES for variable in entrada.variables)
    except (OSError, KeyError, TypeError, ValueError, RuntimeError):
        return False


# SHA-256 de los bytes y de la entrega DOC-001 de las fixtures del piloto.
_PDF = {
    "onco_digital_consulta.pdf": (
        "70bacf5eb91c95e945019349d2041ac5e234b97f1c1269b215ef50353bbb250e",
        "9432032e95141b06ebde25ab29dd772c57ecfc968043602f5effe5a6ff13d4d5",
    ),
    "onco_digital_seguimiento.pdf": (
        "b62bb9942f7f3cde080435efc3bd8f5fdb8883fbdcaab24b612b2015cc87da06",
        "eda933b82d52da066b5daf0f36c8765b9feeb325a9a626ea8d676ee5cc50f97c",
    ),
}

# Entregas documentales exactas de los casos S1–S12 de #30.
_CATALOGO = {
    "d80ab437363cc9e91e8852e042688185d3f9d469805f7665ee618e58880c552f",  # DEV70_observaciones
    "664087828ee64034051bbc003c3335d72355350cb35ae2fa60f419bb9978f181",  # DEV70_ambito
    "c1ac374f27e61082853d3de6c1b80d8c23fe7ee8d097e7d00db8be334368593a",  # DEV70_plan
    "10fffe7b64be776c6fbcd40230030a03b2e449c2ad235dfcb02409e672232a64",  # CA01_afirmacion_simple
    "a54e34a806f9d3c6e56752437d8844a319def3b29734f40666a65bf04f9e43be",  # CA02_negacion_explicita
    "36b952ba054ea167c09e3a2a6c9e111d1c221f16343e69084888294f0f8d2866",  # CA03_hipotesis_no_se_descarta
    "b53d8924ccffc39bd3517dede5ea96123bc653ae7346ca156913146d18cc6d95",  # CA03_sospecha_pendiente_estudio
    "40071bcb8be2c5589a9bdc9354e973dc16169aed97413d530f23d5eef921bb66",  # CA04_antecedente_y_negacion_actual
    "7097e2b734931f4414e4f61832e787398da7ac45105bc068c3eaa26aa76014b6",  # CA05_mencion_familiar
    "f913daeafadbbb66e663a406877940fbffb14f981e5fbb141d53571e04669b9f",  # CA06_casilla_sin_marcar
    "84f208485e4974f4525934abad08da47c881b059668f2c8f6656d3d9b790b7dc",  # CA07_casilla_indeterminada
    "a95c6322914d8cc7cf27d16bdada163d7aa0c99904ee4ff85f79c08f84aad977",  # CA08_repeticion_mismo_hecho
    "ccf82019db963ffb77964a5e74d66abb58a241849b105d2f99f02849c6e5cbc8",  # CA09_contradiccion_misma_fecha
    "c213a98831758bbcecfe7c957fafee30b4f147e68eb4288bf71f40e6ee515b29",  # CA10_fecha_hecho_vs_fecha_documento
    "3d3836f89c30489243659d8445cdf2f2d96096d303a3bf12c08dc76eb52f10cd",  # CA11_gamma_dos_fechas_sin_regla
    "3ff996fa926807e33aaf98ad4663cdb2ca88ed1d8f1edc2ec51217fd3e747de2",  # CA12_ambito_temporal_explicito
    "e60f9c410726f14c89c92f56f171cb82a8e48e3acea2d4f9bac9968d825e3c69",  # CA13_ausencia_vs_negacion
    "71873f643f5ae2b6a3067565bfc78d1ac6388dd10aaafef4e32e2f22750e8740",  # CA14_cobertura_limitada_pagina_error
    "4dc6574cb326c5b651aec405afc7a7fd7b39049851292fa7fb24ddbe47a74d5b",  # CA15_paginas_sin_texto_region_ilegible
    "8fb0f767330b8a47785e73cb85d3b8768c3699977c7f9be0fbdd1391f7deb3eb",  # CA16_evidencia_entre_documentos
    "83ce23c259d1e4a8b3542b8536b18516e03dfbb21fbc7167675399861793635c",  # CA17_alcance_seleccion
    "22b21aa5fc9ae57da28e36c9dc9530d77792970d76dc7b0ec045615963bb5817",  # CA18_temporalidad_tratamiento
    "df1c492f0ea637b0a29bff16dba1ac2c24a1d4095ae4739a5bc945a7b5c595e8",  # CA19_abreviatura_resuelta
    "91744ea75689b7e2b3fcfd79815933a4d4b55169fc41c036076e6c1765dd3876",  # CA19_abreviatura_sin_resolver
    "ac7d08891ea1874938cdcca08f0e390e15d8332243aaee830b91da6d038a92f3",  # CA20_relacion_incierta
    "1946b4f42f884e22c58671978f842dc5bdb477b5ee7f58d7bb980fffad496a86",  # CA21_seleccion_vacia_def_insuficiente
    "87c04c025cb637f92e5583e3d303f03ee977127e376d7431edb6dd2b95bb6f11",  # CA22_bloqueo_etapa
    "605a469c8e5f94ab6a3d92d714873859254a701950b043dd22155fdd29071cb0",  # CA23_busqueda_interrumpida
    "49eb800a7d7dfc9ae06cd9f53de08f4b015e66c39a04f3c14e9cd9de20b15e90",  # CA24_region_ilegible_con_etiqueta
    "19a35f7571c1c97edd38b5363308edfdb177145923a142400b8c13ee91cab4fe",  # CA25_sin_seleccion_variables
}

# Definiciones de piloto y arnés. Evitan adjuntar texto libre en los criterios.
_DEFINICIONES = {
    "66f425c41d8e920db1b5eaf730d470473490e3c83b16db947a6013db0aad0e24",  # Gamma tipado
    "cc6c91823c31b9093341679cb3c4706db1f62e66cf7907e01231492dac392551",  # Gamma con ámbito CA12
    "48c39c00b57a700126f674d0c5cf4c2d88e4ef5e692de2444bd74222c68546b9",  # Ómicron
    "e0ee322eaaab0d96fd7e4f7659dc7c5f5f835fb7109f566a9562419f1d3c09f4",  # Ómicron con ámbito
    "14b548e675ed77f3282a2ed23b6453649484d06b6dd6bf352179eaaf015aeb81",  # Kappa
    "2ca769d698d4495f21fa0b7b41325c1a4ea8b99351c4d0b2f9d0b04cda2bc5a1",
    "3b25ac26e53958207a44c6e2dfc3ac4cdcca5422c27db8772d8c92501135de2d",
    "5cdce357b6120e5cc325a4945930b548c9fe9b8d59644d2a6e6ffb0339b7c934",
    "7faa3c47c7681a77370f94e6fea457914d7552583fdbc406612e1153e1a51740",
    "948510c2cfc09cc938cf485a23cdae901672657e3b214ef9bf1282270e4bafd3",
    "b044844955416e8a47897c33eac742a7c05dfec12a21bbc20d653961023ff04b",
    "d255dc29d23f0372110efea52e2653ef8e42aeb735f4946c724605160bbf62d8",
    "f092277327a358d0496adeba02bcb4d6932722a09b7d2c05dde403fd6876557f",
}
