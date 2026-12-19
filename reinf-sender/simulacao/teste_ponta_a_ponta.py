"""Teste de ponta a ponta do modo simulação: planilha de controle → gerador (app.html) → ZIP → reinf-sender.

Cada cenário gera ZIPs no ``app.html`` (o mesmo gerador que o ``efd-reinf.html`` mostra), num
Chromium sem janela, como o operador faria, e envia cada ZIP à Receita simulada etapa por etapa
(tabelas, periódicos, fechamentos), consultando os lotes até os recibos. Também confere se os
valores da planilha chegaram aos XMLs.

Cenários:

1. cada planilha sozinha, de um contribuinte novo;
2. um mês com três planilhas do mesmo contribuinte (fechamento só na última; o R-1000 repetido
   é pulado pelo sender);
3. correção depois do fechamento: ZIP de reabertura, depois a planilha de novo sem R-1000,
   enviada como retificação, e o fechamento outra vez.

Nada sai do computador: o gerador roda num servidor local em 127.0.0.1 e o reinf-sender usa
a Receita simulada (sem rede). Uso, na pasta ``reinf-sender``:

    py -m pip install -r requirements-dev.txt playwright openpyxl
    py -m playwright install chromium        (uma vez)
    py simulacao/teste_ponta_a_ponta.py [--relatorio saida.md] [--chromium caminho/do/chrome]

Sai com código 1 se algum passo terminar diferente do esperado.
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
from dataclasses import dataclass, field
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
TP_SERVICO_PADRAO = "100000001"  # Tabela 06: limpeza, conservação ou zeladoria
NATREND_PF = "10002"  # Tabela 01: trabalho sem vínculo empregatício (ex.: conselheiros)
FEDERAIS = "planilha-ficticia-federais-pj.xlsx"
INSS = "planilha-ficticia-inss.xlsx"
PF = "planilha-ficticia-retencoes-pf.xlsx"
MODELO = "planilha-ficticia-modelo-gerador.xlsx"


@dataclass
class Passo:
    descricao: str
    planilha: str | None  # None = ZIP de reabertura
    fechamento: str = "0"  # "0", "nenhum" ou "reabrir"
    incluir_r1000: bool = True
    retificar: bool = False
    resultado: dict = field(default_factory=dict)


def cenarios() -> list[tuple[str, list[Passo]]]:
    return [
        *[(f"Planilha sozinha: {nome}", [Passo("gerar e enviar", nome)]) for nome in (FEDERAIS, INSS, PF, MODELO)],
        ("Um mês com três planilhas do mesmo contribuinte", [
            Passo("Federais PJ, sem fechamento", FEDERAIS, fechamento="nenhum"),
            Passo("Retenções PF, sem fechamento (R-1000 repetido no ZIP)", PF, fechamento="nenhum"),
            Passo("INSS, com fechamento", INSS),
        ]),
        ("Correção depois do fechamento", [
            Passo("Federais PJ, envio completo", FEDERAIS),
            Passo("ZIP de reabertura do período (R-4099 fechRet=1)", None, fechamento="reabrir"),
            Passo("Federais PJ de novo, sem R-1000, como retificação, e fechamento", FEDERAIS,
                  incluir_r1000=False, retificar=True),
        ]),
    ]


# ----------------------------------------------------------------- gerador
class _Silencioso(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


class Gerador:
    """O ``app.html`` aberto num Chromium sem janela, servido de 127.0.0.1."""

    def __init__(self, chromium: str | None):
        self.servidor = http.server.ThreadingHTTPServer(
            ("127.0.0.1", 0), functools.partial(_Silencioso, directory=RAIZ_REPO)
        )
        threading.Thread(target=self.servidor.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.servidor.server_address[1]}/app.html#app=reinf&standalone=1"
        self.playwright = sync_playwright().start()
        launch = self.playwright.chromium.launch
        self.navegador = launch(executable_path=chromium) if chromium else launch()

    def fechar(self):
        self.navegador.close()
        self.playwright.stop()
        self.servidor.shutdown()

    def gerar(self, passo: Passo) -> dict:
        pagina = self.navegador.new_page(accept_downloads=True)
        try:
            pagina.goto(self.url)
            if passo.planilha:
                pagina.set_input_files("#reinf-file", str(PASTA / passo.planilha))
            pagina.fill("#reinf-cnpj", CONTRIBUINTE["cnpj"])
            pagina.fill("#reinf-razao", CONTRIBUINTE["razao"])
            pagina.fill("#reinf-cpf-ctt", CONTRIBUINTE["cpf"])
            pagina.select_option("#reinf-class-trib", CONTRIBUINTE["class_trib"])
            pagina.fill("#reinf-mes", CONTRIBUINTE["mes"])
            pagina.fill("#reinf-ano", CONTRIBUINTE["ano"])
            pagina.fill("#reinf-tp-servico", TP_SERVICO_PADRAO)
            pagina.select_option("#reinf-natrend-pf", NATREND_PF)
            pagina.select_option("#reinf-fechamento", passo.fechamento)
            pagina.set_checked("#reinf-incluir-r1000", passo.incluir_r1000)
            precheck = ""
            if passo.planilha:
                pagina.click("#reinf-precheck-btn")
                pagina.wait_for_function("document.getElementById('reinf-status').innerText.trim().length > 0")
                precheck = pagina.inner_text("#reinf-status").strip()
            pagina.wait_for_timeout(1100)  # ids dos eventos levam o segundo da geração
            try:
                with pagina.expect_download(timeout=8000) as download:
                    pagina.click("#reinf-btn")
                conteudo = Path(download.value.path()).read_bytes()
            except Exception:  # noqa: BLE001 - sem download = o gerador recusou a planilha
                conteudo = None
            return {"precheck": precheck, "status": pagina.inner_text("#reinf-status").strip(), "zip": conteudo}
        finally:
            pagina.close()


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
                    receita: simulador.ReceitaSimulada, retificar: bool) -> dict:
    cliente = ReinfCliente(cert, 2, receita_simulada=receita)
    eventos = entrada.ler_zip(io.BytesIO(conteudo_zip), nome)
    validacao = operacoes.validar(eventos, cliente)
    rodadas = []
    for _ in range(4):  # tabelas, periódicos, fechamentos (+1 de folga)
        try:
            selecionados, aviso = operacoes.selecionar_por_etapa(eventos, False, reg, retificar=retificar)
        except ValueError as exc:  # TransmissaoError: nada mais a enviar, ou envio recusado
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


def _terminou_bem(envio: dict) -> bool:
    eventos = [e for r in envio["rodadas"] for lote in r.get("lotes", []) for e in lote.get("eventos", [])]
    fim = envio["rodadas"][-1].get("fim", "")
    return (
        bool(eventos)
        and all(v["ok"] for v in envio["validacao"])
        and all(e["status"] == registro.ACEITO for e in eventos)
        and not any("erro" in r for r in envio["rodadas"])
        and ("já foram enviados antes" in fim or "Nada mais a enviar" in fim)
    )


# ---------------------------------------------------------------- relatório
def _linhas_passo(passo: Passo) -> tuple[list[str], bool]:
    r = passo.resultado
    linhas = [f"### {passo.descricao}", ""]
    if r.get("precheck"):
        linhas += ["Pré-check do gerador:", "", "```", r["precheck"], "```", ""]
    if not r.get("zip"):
        return linhas + [f"**Gerador não produziu ZIP:** {r.get('status')}", ""], False
    if passo.planilha:
        linhas += ["Valores planilha × XML:", ""]
        linhas += [f"- planilha `{c}`: {v:.2f}" for c, v in totais_planilha(PASTA / passo.planilha).items()]
        linhas += [f"- XML `{c}`: {v:.2f}" for c, v in sorted(totais_xml(r["zip"]).items())]
        linhas.append("")
    envio = r["envio"]
    linhas.append("Validação local (assinatura + XSD): " + (
        "todos OK" if all(v["ok"] for v in envio["validacao"]) else "com erros"))
    linhas += [f"- ERRO {v['erro']}" for v in envio["validacao"] if not v["ok"]]
    linhas.append("")
    for rodada in envio["rodadas"]:
        if "fim" in rodada:
            linhas.append(f"- Fim: {rodada['fim']}")
            continue
        if rodada.get("aviso"):
            linhas.append(f"- Aviso do sender: {rodada['aviso']}")
        if "erro" in rodada:
            linhas.append(f"- **Envio recusado pelo sender:** {rodada['erro']}")
            continue
        for lote in rodada["lotes"]:
            linhas.append(f"- Lote {lote['id']} ({lote['protocolo']}): {lote['status']}")
            for evento in lote.get("eventos", []):
                origem = evento["origem"].split("!")[-1]
                linhas.append(f"  - {evento['status']} {evento['tipo']} {origem} recibo={evento['recibo'] or '-'}")
                for o in evento["ocorrencias"]:
                    tipo = "aviso" if str(o.get("tipo")) == "2" else "erro"
                    linhas.append(f"    - {tipo} [{o['codigo']}] {o['descricao']}")
    linhas.append("")
    ok = _terminou_bem(envio)
    linhas += [f"Resultado do passo: {'OK' if ok else 'FALHOU'}", ""]
    return linhas, ok


def relatorio(executados: list[tuple[str, list[Passo]]]) -> tuple[str, bool]:
    linhas = ["# Teste de ponta a ponta: planilha → gerador → reinf-sender (simulação)", ""]
    resumo, tudo_ok = [], True
    for titulo, passos in executados:
        linhas += [f"## {titulo}", ""]
        ok_cenario = True
        for passo in passos:
            bloco, ok = _linhas_passo(passo)
            linhas += bloco
            ok_cenario = ok_cenario and ok
        resumo.append(f"- {'OK    ' if ok_cenario else 'FALHOU'} {titulo}")
        tudo_ok = tudo_ok and ok_cenario
    return "\n".join(["# Resumo", "", *resumo, "", *linhas]) + "\n", tudo_ok


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--relatorio", help="Grava o relatório em Markdown neste arquivo.")
    parser.add_argument("--chromium", help="Caminho de um Chromium/Chrome, se o do Playwright não estiver instalado.")
    args = parser.parse_args()

    senha = "simulacao"
    cert = CertificadoA1.de_bytes(simulador.gerar_certificado_teste(senha=senha), senha)
    executados = cenarios()
    gerador = Gerador(args.chromium)
    try:
        with tempfile.TemporaryDirectory(prefix="reinf-e2e-") as pasta:
            for n, (_, passos) in enumerate(executados):
                # Cada cenário é um contribuinte "novo": registro e Receita simulada próprios.
                reg = registro.Registro(Path(pasta) / f"cenario{n}.sqlite3")
                receita = simulador.ReceitaSimulada(Path(pasta) / f"cenario{n}.json", segundos_processamento=0)
                for m, passo in enumerate(passos):
                    passo.resultado = gerador.gerar(passo)
                    if passo.resultado["zip"]:
                        passo.resultado["envio"] = enviar_simulado(
                            passo.resultado["zip"], f"cenario{n}-passo{m}.zip", cert, reg, receita, passo.retificar
                        )
                reg.fechar()
    finally:
        gerador.fechar()
    texto, ok = relatorio(executados)
    if args.relatorio:
        Path(args.relatorio).write_text(texto, encoding="utf-8")
    print(texto)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
