"""Los bytes admitidos por #45 sobreviven a un checkout con las opciones de Git de Windows."""

import hashlib
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DIGESTS = {
    "onco_309_342_367.json": "6c2dcdbeca0c08f5b23d0e2e371e625e05b9a68947a9de20ab94fc3d97a8877e",
    "onco_digital_consulta.pdf": "70bacf5eb91c95e945019349d2041ac5e234b97f1c1269b215ef50353bbb250e",
    "onco_digital_seguimiento.pdf": "b62bb9942f7f3cde080435efc3bd8f5fdb8883fbdcaab24b612b2015cc87da06",
    "onco_escaneado_consulta.pdf": "7d92dde4aa50ca81ef7b16aee6f248963a181fffa2a12c09ff103b86f2a03a1e",
    "onco_escaneado_seguimiento.pdf": "750891c5adbf3183cd2c9aea59a56402437a047a23a48afc4eabf36bb6661703",
}


@unittest.skipUnless(shutil.which("git"), "La regresión de checkout requiere Git")
class FixtureCheckoutTest(unittest.TestCase):
    def test_hashes_in_fresh_checkouts_with_and_without_autocrlf(self):
        for autocrlf in ("true", "false", "input"):
            with self.subTest(autocrlf=autocrlf), tempfile.TemporaryDirectory() as temporary:
                working = Path(temporary)
                fixture_dir = working / "tests" / "fixtures"
                fixture_dir.mkdir(parents=True)
                attributes = ROOT / ".gitattributes"
                if attributes.is_file():
                    shutil.copyfile(attributes, working / attributes.name)
                for name in DIGESTS:
                    (fixture_dir / name).write_bytes((ROOT / "tests" / "fixtures" / name).read_bytes())

                def git(*args):
                    subprocess.run(["git", "-c", f"core.autocrlf={autocrlf}", "-c", "core.eol=crlf",
                                    "-c", "core.safecrlf=false", *args], cwd=working, check=True,
                                   capture_output=True)

                git("init", "--quiet")
                git("add", ".")
                for name in DIGESTS:
                    (fixture_dir / name).unlink()
                git("checkout-index", "--all", "--force")
                for name, digest in DIGESTS.items():
                    self.assertEqual(hashlib.sha256((fixture_dir / name).read_bytes()).hexdigest(), digest, name)
