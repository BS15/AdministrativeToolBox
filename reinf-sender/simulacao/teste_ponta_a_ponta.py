"""Teste de ponta a ponta do modo simulação: planilha de controle → gerador (app.html) → ZIP → reinf-sender.

Etapas, para cada planilha fictícia desta pasta:

1. abre o ``app.html`` (o mesmo gerador que o ``efd-reinf.html`` mostra) num Chromium sem janela,
   roda o pré-check e gera o ZIP, como o operador faria;
2. confere se os valores da planilha chegaram aos XMLs (valor tributável, retenções);
3. assina, valida no XSD e envia cada etapa (tabelas, periódicos, fechamentos) à Receita
   simulada, consultando os lotes até os recibos;
4. gera o mesmo ZIP de novo e reenvia, como num segundo mês com o mesmo R-1000.

Nada sai do computador: o gerador roda num servidor local em 127.0.0.1 e o reinf-sender usa
a Receita simulada (sem rede). Uso, na pasta ``reinf-sender``:

    py -m pip install -r requirements-dev.txt playwright openpyxl
    py -m playwright install chromium        (uma vez)
    py simulacao/teste_ponta_a_ponta.py [--relatorio saida.md] [--chromium caminho/do/chrome]

Sai com código 1 se alguma etapa falhar ou algum evento for rejeitado: é o resultado esperado
enquanto houver erros no gerador; o relatório diz quais.
"""

from __future__ import annotations

import argparse
import functools
import http.server
import io
import re
import sys
import tempfile
import threading
import zipfile
from decimal import Decimal
from pathlib import Path

PASTA = Path(__file__).resolve().parent
RAIZ_REPO = PASTA.parent.parent
sys.path.insert(0, str(PASTA.parent))

from openpyxl import load_workbook  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402

from reinf_sender import CertificadoA1, ReinfCliente, entrada, operacoes, registro, simulador  # noqa: E402

CONTRIBUINTE = {"cnpj": simulador.CNPJ_FICTICIO, "razao": "CONSELHO FICTICIO DE TESTE", "cpf": "11144477735",
                "class_trib": "85", "mes": "11", "ano": "2026"}
PLANILHAS = [
    "planilha-ficticia-federais-pj.xlsx",  # leiaute do Gui: Federais PJ (R-4020)
    "planilha-ficticia-inss.xlsx",  # leiaute do Gui: INSS (R-2010)
    "planilha-ficticia-retencoes-pf.xlsx",  # leiaute do Gui: Retenções PF (R-4010)
    "planilha-ficticia-modelo-gerador.xlsx",  # modelo do próprio gerador: R-2010/R-2099 e R-4020/R-4099
]


# ----------------------------------------------------------------- gerador
class _Silencioso(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def gerar_zips(planilhas: list[Path], chromium: str | None, repeticoes: int = 1) -> dict:
    """Roda o gerador no navegador; devolve {planilha: {"precheck", "status", "zips": [bytes...]}}."""
    servidor = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(_Silencioso, directory=RAIZ_REPO))
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{servidor.server_address[1]}/app.html#app=reinf&standalone=1"
    resultado = {}
    try:
        with sync_playwright() as p:
            navegador = p.chromium.launch(executable_path=chromium) if chromium else p.chromium.launch()
            for planilha in planilhas:
                pagina = navegador.new_page(accept_downloads=True)
                pagina.goto(url)
                pagina.set_input_files("#reinf-file", str(planilha))
                pagina.fill("#reinf-cnpj", CONTRIBUINTE["cnpj"])
                pagina.fill("#reinf-razao", CONTRIBUINTE["razao"])
                pagina.fill("#reinf-cpf-ctt", CONTRIBUINTE["cpf"])
                pagina.select_option("#reinf-class-trib", CONTRIBUINTE["class_trib"])
                pagina.fill("#reinf-mes", CONTRIBUINTE["mes"])
                pagina.fill("#reinf-ano", CONTRIBUINTE["ano"])
                pagina.click("#reinf-precheck-btn")
                pagina.wait_for_function("document.getElementById('reinf-status').innerText.trim().length > 0")
                item = {"precheck": pagina.inner_text("#reinf-status").strip(), "zips": [], "status": ""}
                for _ in range(repeticoes):
                    pagina.wait_for_timeout(1100)  # ids dos eventos levam o segundo da geração
                    try:
                        with pagina.expect_download(timeout=8000) as download:
                            pagina.click("#reinf-btn")
                        item["zips"].append(Path(download.value.path()).read_bytes())
                    except Exception:  # noqa: BLE001 - sem download = o gerador recusou a planilha
                        break
                    finally:
                        item["status"] = pagina.inner_text("#reinf-status").strip()
                resultado[planilha.name] = item
                pagina.close()
            navegador.close()
    finally:
        servidor.shutdown()
    return resultado


# ------------------------------------------------------------ fidelidade
def _decimal(texto: str) -> Decimal:
    return Decimal(texto.replace(".", "").replace(",", ".")) if texto else Decimal(0)


def totais_xml(conteudo_zip: bytes) -> dict[str, Decimal]:
    totais: dict[str, Decimal] = {}
    with zipfile.ZipFile(io.BytesIO(conteudo_zip)) as arquivo:
        for nome in arquivo.namelist():
            for campo, valor in re.findall(r"<(vlr\w+)>([^<]*)</\1>", arquivo.read(nome).decode("utf-8")):
                totais[campo] = totais.get(campo, Decimal(0)) + _decimal(valor)
    return totais


def totais_planilha(planilha: Path) -> dict[str, Decimal]:
    aba = load_workbook(planilha, data_only=True).active
    linhas = list(aba.iter_rows(values_only=True))
    cabecalho = [str(c or "") for c in linhas[0]]
    totais = {}
    for indice, nome in enumerate(cabecalho):
        valores = [linha[indice] for linha in linhas[1:] if isinstance(linha[indice], (int, float))]
        if nome.lower().startswith(("valor", "retenção")) and valores:
            totais[nome] = sum((Decimal(str(v)) for v in valores), Decimal(0))
    return totais


# ------------------------------------------------------------- reinf-sender
def enviar_simulado(conteudo_zip: bytes, nome: str, cert: CertificadoA1, reg: registro.Registro,
                    receita: simulador.ReceitaSimulada) -> dict:
    cliente = ReinfCliente(cert, 2, receita_simulada=receita)
    eventos = entrada.ler_zip(io.BytesIO(conteudo_zip), nome)
    validacao = operacoes.validar(eventos, cliente)
    rodadas = []
    for _ in range(4):  # tabelas, periódicos, fechamentos (+1 de folga)
        try:
            selecionados, aviso = operacoes.selecionar_por_etapa(eventos, False, reg)
        except ValueError as exc:  # TransmissaoError: nada mais a enviar
            rodadas.append({"fim": str(exc)})
            break
        try:
            lotes = operacoes.enviar(selecionados, cliente, reg, confirmar_producao=False)
        except ValueError as exc:
            rodadas.append({"aviso": aviso, "erro": str(exc)})
            break
        operacoes.consultar(cliente, reg)
        rodadas.append({"aviso": aviso, "lotes": [operacoes.lote_como_dict(reg.lote(i), reg, True) for i in lotes]})
    return {"validacao": validacao, "rodadas": rodadas}


# ---------------------------------------------------------------- relatório
def relatorio(planilhas: list[Path], gerados: dict, envios: dict) -> tuple[str, bool]:
    linhas = ["# Teste de ponta a ponta: planilha → gerador → reinf-sender (simulação)", ""]
    ok = True
    for planilha in planilhas:
        item = gerados[planilha.name]
        linhas += [f"## {planilha.name}", "", "**Pré-check do gerador:**", "", "```", item["precheck"], "```", ""]
        if not item["zips"]:
            ok = False
            linhas += [f"**Gerador não produziu ZIP:** {item['status']}", ""]
            continue
        linhas += ["**Valores planilha × XML:**", ""]
        for campo, valor in totais_planilha(planilha).items():
            linhas.append(f"- planilha `{campo}`: {valor:.2f}")
        for campo, valor in sorted(totais_xml(item["zips"][0]).items()):
            linhas.append(f"- XML `{campo}`: {valor:.2f}")
        linhas.append("")
        for rodada_n, envio in enumerate(envios[planilha.name], start=1):
            titulo = "primeiro envio" if rodada_n == 1 else "mesma planilha gerada e reenviada (ex.: após correção)"
            linhas += [f"### Envio simulado: {titulo}", "", "Validação local (assinatura + XSD):", ""]
            for v in envio["validacao"]:
                detalhe = v["origem"] if v["ok"] else v["erro"]
                linhas.append(f"- {'OK  ' if v['ok'] else 'ERRO'} {v['tipo'] or ''} {detalhe}")
                ok = ok and v["ok"]
            linhas.append("")
            for rodada in envio["rodadas"]:
                if "fim" in rodada:
                    linhas.append(f"- Fim: {rodada['fim']}")
                    continue
                if rodada.get("aviso"):
                    linhas.append(f"- Aviso do sender: {rodada['aviso']}")
                if "erro" in rodada:
                    ok = False
                    linhas.append(f"- **Envio recusado pelo sender:** {rodada['erro']}")
                    continue
                for lote in rodada["lotes"]:
                    linhas.append(f"- Lote {lote['id']} ({lote['protocolo']}): {lote['status']}")
                    for evento in lote.get("eventos", []):
                        ok = ok and evento["status"] == registro.ACEITO
                        linhas.append(f"  - {evento['status']} {evento['tipo']} {evento['origem'].split('!')[-1]} "
                                      f"recibo={evento['recibo'] or '-'}")
                        for o in evento["ocorrencias"]:
                            tipo = "aviso" if str(o.get("tipo")) == "2" else "erro"
                            linhas.append(f"    - {tipo} [{o['codigo']}] {o['descricao']}")
            linhas.append("")
    linhas.append(f"**Resultado:** {'tudo aceito' if ok else 'há falhas (ver acima)'}")
    return "\n".join(linhas) + "\n", ok


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--relatorio", help="Grava o relatório em Markdown neste arquivo.")
    parser.add_argument("--chromium", help="Caminho de um Chromium/Chrome, se o do Playwright não estiver instalado.")
    args = parser.parse_args()

    planilhas = [PASTA / nome for nome in PLANILHAS]
    gerados = gerar_zips(planilhas, args.chromium, repeticoes=2)
    senha = "simulacao"
    cert = CertificadoA1.de_bytes(simulador.gerar_certificado_teste(senha=senha), senha)
    envios = {}
    with tempfile.TemporaryDirectory(prefix="reinf-e2e-") as pasta:
        for planilha in planilhas:
            item = gerados[planilha.name]
            if not item["zips"]:
                continue
            # Um contribuinte "novo" na Receita simulada para cada planilha; os dois envios compartilham o estado.
            base = Path(pasta) / planilha.stem
            reg = registro.Registro(base.with_suffix(".sqlite3"))
            receita = simulador.ReceitaSimulada(base.with_suffix(".json"), segundos_processamento=0)
            envios[planilha.name] = [
                enviar_simulado(conteudo, f"{planilha.stem}-{n}.zip", cert, reg, receita)
                for n, conteudo in enumerate(item["zips"], start=1)
            ]
            reg.fechar()
    texto, ok = relatorio(planilhas, gerados, envios)
    if args.relatorio:
        Path(args.relatorio).write_text(texto, encoding="utf-8")
    print(texto)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
