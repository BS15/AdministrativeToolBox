"""Teste de fumaça do executável gerado: roda o .exe de verdade com um certificado de teste.

Uso: python empacotar/teste_fumaca.py dist/reinf-sender.exe
"""

import os
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tests.conftest import SENHA_TESTE, _gerar_pfx, evento_r4099


def main(executavel: str) -> None:
    with tempfile.TemporaryDirectory() as pasta:
        pfx = Path(pasta, "teste.pfx")
        pfx.write_bytes(_gerar_pfx())
        arquivo_zip = Path(pasta, "eventos.zip")
        with zipfile.ZipFile(arquivo_zip, "w") as z:
            z.writestr("R4099.xml", evento_r4099(1))
        ambiente = {**os.environ, "REINF_CERT_SENHA": SENHA_TESTE, "REINF_PASTA_DADOS": pasta}
        versao = subprocess.run([executavel, "--version"], capture_output=True, text=True, check=True)
        print(versao.stdout.strip())
        validar = subprocess.run(
            [executavel, "validar", str(arquivo_zip), "--certificado", str(pfx)],
            capture_output=True, text=True, env=ambiente, timeout=120, check=False,
        )
        print(validar.stdout, validar.stderr)
        if validar.returncode != 0 or "OK    R-4099" not in validar.stdout:
            raise SystemExit("Teste de fumaça falhou: o executável não assinou/validou o evento de teste.")
    print("Teste de fumaça OK.")


if __name__ == "__main__":
    main(sys.argv[1])
