"""Teste de fumaça do executável gerado: roda o .exe de verdade com um certificado de teste.

Uso: python empacotar/teste_fumaca.py dist/reinf-sender.exe
"""

import os
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tests.fabrica import SENHA_TESTE, _gerar_pfx, evento_r4099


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

        # Modo simulação: certificado de teste gerado pelo .exe, envio e consulta à Receita simulada (sem rede).
        teste = Path(pasta, "simulacao.pfx")
        sim = {**ambiente, "REINF_CERT_SENHA": "simulacao", "REINF_CERT_PATH": str(teste)}
        passos = [["gerar-certificado-teste", "--saida", str(teste)], ["enviar", str(arquivo_zip), "--simulacao"],
                  ["consultar", "--simulacao"]]
        saidas = []
        for passo in passos:
            if passo[0] == "consultar":
                time.sleep(4)  # a Receita simulada "processa" o lote em alguns segundos
            r = subprocess.run([executavel, *passo], capture_output=True, text=True, env=sim, timeout=120, check=False)
            print(r.stdout, r.stderr)
            saidas.append(r.stdout)
            if r.returncode != 0:
                raise SystemExit(f"Teste de fumaça falhou no modo simulação: {' '.join(passo)}")
        if "SIMULAÇÃO" not in saidas[1] or "Lote 1: PROCESSADO" not in saidas[2]:
            raise SystemExit("Teste de fumaça falhou: o envio simulado não foi processado.")
    print("Teste de fumaça OK.")


if __name__ == "__main__":
    main(sys.argv[1])
