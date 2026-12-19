"""Conferência de valores antes do envio e comprovante depois."""

import json

from reinf_sender import __main__ as cli
from reinf_sender import valores

from .test_interface import _req, _zip
from .test_simulador import NS, _id, _post, cli_simulacao, r1000, r4020, r4099, servidor_sim  # noqa: F401

RAIZ = "11222333"


def r2010(bruto="1000,00", base="1000,00", ret="110,00", nfs=("1000,00",)):
    notas = "".join(
        f"<nfs><serie>1</serie><numDocto>{i}</numDocto><dtEmissaoNF>2026-11-05</dtEmissaoNF>"
        f"<vlrBruto>{v}</vlrBruto></nfs>" for i, v in enumerate(nfs, 1)
    )
    return (
        f'<Reinf xmlns="{NS.format("evtTomadorServicos")}"><evtServTom id="{_id(5)}">'
        f"<ideEvento><indRetif>1</indRetif><perApur>2026-11</perApur><tpAmb>2</tpAmb></ideEvento>"
        f"<ideContri><tpInsc>1</tpInsc><nrInsc>{RAIZ}</nrInsc></ideContri><infoServTom><ideEstabObra>"
        f"<idePrestServ><cnpjPrestador>90000002000100</cnpjPrestador><vlrTotalBruto>{bruto}</vlrTotalBruto>"
        f"<vlrTotalBaseRet>{base}</vlrTotalBaseRet><vlrTotalRetPrinc>{ret}</vlrTotalRetPrinc>{notas}"
        f"</idePrestServ></ideEstabObra></infoServTom></evtServTom></Reinf>"
    ).encode()


def r4010(bruto="300,00", isento="300,00"):
    return (
        f'<Reinf xmlns="{NS.format("evt4010PagtoBeneficiarioPF")}"><evtRetPF id="{_id(6)}">'
        f"<ideEvento><indRetif>2</indRetif><nrRecibo>1-99-9999-2611-1</nrRecibo><perApur>2026-11</perApur>"
        f"</ideEvento><ideBenef><cpfBenef>90000001152</cpfBenef><nmBenef>FULANO FICTICIO</nmBenef><idePgto>"
        f"<natRend>10002</natRend><infoPgto><dtFG>2026-11-05</dtFG><vlrRendBruto>{bruto}</vlrRendBruto>"
        f"<rendIsento><tpIsencao>2</tpIsencao><vlrIsento>{isento}</vlrIsento></rendIsento>"
        f"</infoPgto></idePgto></ideBenef></evtRetPF></Reinf>"
    ).encode()


def test_resumo_r4020():
    r = valores.resumo_evento(r4020(), "ev")
    assert r["tipo"] == "R-4020" and r["beneficiario"] == "90000001000129" and r["per_apur"] == "2026-11"
    assert r["valores"]["vlrBruto"] == "1000.00" and r["valores"]["vlrIR"] == "12.00"
    assert r["valores"]["vlrAgreg"] == "0" and r["avisos"] == [] and not r["retificacao"]


def test_eventos_sem_valores_ficam_de_fora():
    assert valores.resumo_evento(r1000()) is None and valores.resumo_evento(r4099()) is None
    assert valores.resumo_evento(b"<nao-fecha") is None


def test_r2010_confere_soma_das_notas_e_aliquota():
    assert valores.resumo_evento(r2010())["avisos"] == []
    assert valores.resumo_evento(r2010(ret="35,00"))["avisos"] == []  # 3,5% com CPRB
    avisos = valores.resumo_evento(r2010(nfs=("600,00", "300,00"), ret="50,00"))["avisos"]
    assert any("soma das notas" in a for a in avisos) and any("11%" in a for a in avisos)


def test_retencao_maior_que_base_e_isento_maior_que_bruto():
    assert any("maior que a base inss" in a.lower() for a in valores.resumo_evento(r2010(ret="2000,00"))["avisos"])
    r = valores.resumo_evento(r4010(isento="400,00"))
    assert r["retificacao"] and r["nome"] == "FULANO FICTICIO"
    assert any("isento maior" in a.lower() for a in r["avisos"])


def test_conferencia_soma_por_tipo_e_periodo():
    c = valores.conferencia([(r4020(), "a"), (r4020(cnpj_benef="90000003000162"), "b"), (r2010(), "c"),
                             (r1000(), "d")])
    assert [e["tipo"] for e in c["eventos"]] == ["R-2010", "R-4020", "R-4020"]
    total_pj = next(t for t in c["totais"] if t["tipo"] == "R-4020")
    assert total_pj["eventos"] == 2 and total_pj["valores"]["vlrBruto"] == "2000.00"
    assert total_pj["valores"]["vlrIR"] == "24.00" and c["avisos"] == 0
    assert c["campos"]["R-4020"][0] == {"campo": "vlrBruto", "rotulo": "Valor bruto"}


def test_formatar_brl():
    assert valores.formatar_brl("1234567.5") == "1.234.567,50" and valores.formatar_brl("0") == "0,00"


def test_cli_validar_mostra_totais(cli_simulacao, capsys):  # noqa: F811
    assert cli.main(["validar", "efd.zip", "--simulacao", "--tudo"]) == 0
    saida = capsys.readouterr().out
    assert "Conferência de valores" in saida
    assert "R-4020 2026-11 90000001000129: Valor bruto 1.000,00; Base IR 1.000,00; IR 12,00" in saida
    assert "TOTAL R-4020 2026-11 (1 evento(s))" in saida and "Nada foi enviado" in saida


def test_interface_validar_e_comprovante(servidor_sim):  # noqa: F811
    _post(servidor_sim, "/api/certificado-teste")
    corpo = {"ambiente": "S", "nome": "efd.zip", "zip": _zip(r1000(), r4020(), r4099()), "tudo": True}
    status, dados = _post(servidor_sim, "/api/validar", corpo)
    assert status == 200 and dados["valores"]["totais"][0]["valores"]["vlrIR"] == "12.00"
    _, enviado = _post(servidor_sim, "/api/enviar", corpo)
    lote = enviado["lotes"][0]["id"]
    _post(servidor_sim, "/api/consultar", {"ambiente": "S"})
    resposta, conteudo = _req(servidor_sim, "GET", f"/api/comprovante?lote={lote}&ambiente=S")
    comp = json.loads(conteudo)
    assert resposta.status == 200 and comp["simulacao"] and comp["contribuinte"]["nr_insc"] == RAIZ
    pj = next(e for e in comp["eventos"] if e["tipo"] == "R-4020")
    assert pj["recibo"].count("-99-9999-") == 1 and pj["processado_em"] and pj["valores"]["vlrIR"] == "12.00"
    assert comp["totais"][0]["valores"]["vlrBruto"] == "1000.00"
    assert {e["tipo"] for e in comp["eventos"]} >= {"R-1000", "R-4099"}
    # lote de outro ambiente ou inexistente
    assert _req(servidor_sim, "GET", f"/api/comprovante?lote={lote}&ambiente=2")[0].status == 404
    assert _req(servidor_sim, "GET", "/api/comprovante?lote=x&ambiente=S")[0].status == 400
