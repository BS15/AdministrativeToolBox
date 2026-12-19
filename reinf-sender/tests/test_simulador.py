"""Modo simulação: certificado de teste, Receita simulada e o fluxo completo sem rede."""

import base64
import json
import threading
import zipfile
from datetime import UTC, datetime

import pytest
import requests

from reinf_sender import (
    CertificadoA1,
    ReinfCliente,
    assinar_evento,
    gerar_id_evento,
    interface,
    montar_lote,
    registro,
    simulador,
)
from reinf_sender import __main__ as cli
from reinf_sender.assinatura import AssinaturaError, verificar_assinatura
from reinf_sender.transmissao import EventoParaEnvio, consultar_lotes_pendentes, transmitir_eventos

from .test_interface import _req, _zip

CNPJ = simulador.CNPJ_FICTICIO
RAIZ = CNPJ[:8]
NS = "http://www.reinf.esocial.gov.br/schemas/{}/v2_01_02"
MOMENTO = datetime(2026, 12, 19, 10, 0, 0, tzinfo=UTC)


def _id(seq):
    return gerar_id_evento(1, CNPJ, MOMENTO, seq)


def r1000(seq=1, ini_valid="2026-11", nr_insc=RAIZ):
    return (
        f'<Reinf xmlns="{NS.format("evtInfoContribuinte")}"><evtInfoContri id="{_id(seq)}">'
        f"<ideEvento><tpAmb>2</tpAmb><procEmi>1</procEmi><verProc>1.0</verProc></ideEvento>"
        f"<ideContri><tpInsc>1</tpInsc><nrInsc>{nr_insc}</nrInsc></ideContri>"
        f"<infoContri><inclusao><idePeriodo><iniValid>{ini_valid}</iniValid></idePeriodo><infoCadastro>"
        f"<classTrib>85</classTrib><indEscrituracao>1</indEscrituracao><indDesoneracao>0</indDesoneracao>"
        f"<indAcordoIsenMulta>0</indAcordoIsenMulta><contato><nmCtt>CONTATO FICTICIO</nmCtt>"
        f"<cpfCtt>11144477735</cpfCtt></contato></infoCadastro></inclusao></infoContri>"
        f"</evtInfoContri></Reinf>"
    ).encode()


def r4020(seq=2, cnpj_benef="90000001000129", dt_fg="2026-11-05", nr_insc=RAIZ):
    return (
        f'<Reinf xmlns="{NS.format("evt4020PagtoBeneficiarioPJ")}"><evtRetPJ id="{_id(seq)}">'
        f"<ideEvento><indRetif>1</indRetif><perApur>2026-11</perApur><tpAmb>2</tpAmb><procEmi>1</procEmi>"
        f"<verProc>1.0</verProc></ideEvento><ideContri><tpInsc>1</tpInsc><nrInsc>{nr_insc}</nrInsc></ideContri>"
        f"<ideEstab><tpInscEstab>1</tpInscEstab><nrInscEstab>{CNPJ}</nrInscEstab><ideBenef>"
        f"<cnpjBenef>{cnpj_benef}</cnpjBenef><idePgto><natRend>17003</natRend><infoPgto><dtFG>{dt_fg}</dtFG>"
        f"<vlrBruto>1000,00</vlrBruto><retencoes><vlrBaseIR>1000,00</vlrBaseIR><vlrIR>12,00</vlrIR></retencoes>"
        f"</infoPgto></idePgto></ideBenef></ideEstab></evtRetPJ></Reinf>"
    ).encode()


def r4099(seq=3, fech_ret="0", nr_insc=RAIZ):
    return (
        f'<Reinf xmlns="{NS.format("evt4099FechamentoDirf")}"><evtFech id="{_id(seq)}">'
        f"<ideEvento><perApur>2026-11</perApur><tpAmb>2</tpAmb><procEmi>1</procEmi><verProc>1.0</verProc>"
        f"</ideEvento><ideContri><tpInsc>1</tpInsc><nrInsc>{nr_insc}</nrInsc></ideContri>"
        f"<infoFech><fechRet>{fech_ret}</fechRet></infoFech></evtFech></Reinf>"
    ).encode()


@pytest.fixture(scope="module")
def cert_teste():
    return CertificadoA1.de_bytes(simulador.gerar_certificado_teste(senha="x"), "x")


@pytest.fixture
def receita(tmp_path):
    return simulador.ReceitaSimulada(tmp_path / "receita.json", segundos_processamento=0)


@pytest.fixture
def reg(tmp_path):
    r = registro.Registro(tmp_path / "sim.sqlite3")
    yield r
    r.fechar()


def _enviar_e_consultar(eventos, cert, receita, reg, nr_insc=RAIZ):
    cliente = ReinfCliente(cert, 2, receita_simulada=receita)
    transmitir_eventos([EventoParaEnvio(x, f"ev{i}") for i, x in enumerate(eventos)],
                       cliente=cliente, reg=reg, tp_insc="1", nr_insc=nr_insc)
    consultar_lotes_pendentes(cliente, reg)
    return {e["referencia_origem"]: e for e in reg.eventos()}


# ------------------------------------------------------------------ certificado
def test_certificado_de_teste_tem_marca_e_cnpj(cert_teste):
    assert cert_teste.eh_teste and cert_teste.cnpj == CNPJ and cert_teste.esta_valido()
    assert cert_teste.resumo()["teste"] is True


def test_certificado_comum_nao_e_teste(certificado):
    assert not certificado.eh_teste


@pytest.mark.parametrize("ambiente", [1, 2])
def test_cliente_real_recusa_certificado_de_teste(cert_teste, ambiente):
    with pytest.raises(ValueError, match="TESTE"):
        ReinfCliente(cert_teste, ambiente)


# ------------------------------------------------------------------ isolamento
def test_cliente_simulado_nao_tem_rota_para_a_rede(cert_teste, receita):
    cliente = ReinfCliente(cert_teste, 2, receita_simulada=receita)
    assert cliente.simulacao and cliente.url_base.endswith(".invalid")
    assert all(isinstance(a, simulador.AdaptadorSimulado) for a in cliente.sessao.adapters.values())
    assert cliente.sessao.trust_env is False
    # Mesmo uma URL real cai no adaptador simulado, que a recusa sem abrir conexão.
    with pytest.raises(ValueError, match="só atende"):
        cliente.sessao.get("https://pre-reinf.receita.economia.gov.br/consulta/lotes/1")


def test_simulacao_so_com_eventos_de_teste(cert_teste, receita):
    with pytest.raises(ValueError, match="tpAmb=2"):
        ReinfCliente(cert_teste, 1, receita_simulada=receita)


def test_nenhum_socket_e_aberto(cert_teste, receita, reg, monkeypatch):
    import socket

    def proibido(*_a, **_k):
        raise AssertionError("o modo simulação tentou abrir conexão de rede")

    monkeypatch.setattr(socket, "create_connection", proibido)
    monkeypatch.setattr(socket.socket, "connect", proibido)
    eventos = _enviar_e_consultar([r1000()], cert_teste, receita, reg)
    assert eventos["ev0"]["status"] == registro.ACEITO


# ------------------------------------------------------------------ assinatura
def test_verificar_assinatura_detecta_alteracao(cert_teste):
    from lxml import etree

    assinado = assinar_evento(r4099(), cert_teste)
    verificar_assinatura(etree.fromstring(assinado))
    lote = etree.fromstring(montar_lote(1, RAIZ, [assinado]).xml)
    verificar_assinatura(lote.find(".//{*}evento/{*}Reinf"))  # dentro do envelope também confere
    with pytest.raises(AssinaturaError, match="DigestValue"):
        verificar_assinatura(etree.fromstring(assinado.replace(b"<fechRet>0", b"<fechRet>1")))


def test_receita_rejeita_evento_alterado_depois_de_assinado(cert_teste, receita):
    assinado = assinar_evento(r1000(), cert_teste).replace(b"CONTATO FICTICIO", b"CONTATO ALTERADO")
    status, _ = receita.atender("POST", simulador.URL_SIMULACAO + "/recepcao/lotes",
                                montar_lote(1, RAIZ, [assinado]).xml)
    assert status == 201
    protocolo = next(iter(receita.estado["lotes"]))
    _, corpo = receita.atender("GET", f"{simulador.URL_SIMULACAO}/consulta/lotes/{protocolo}", None)
    assert b"SIM-ASSINATURA" in corpo and b"<cdResposta>3</cdResposta>" in corpo


def test_lote_malformado_nao_e_recebido(receita):
    status, corpo = receita.atender("POST", simulador.URL_SIMULACAO + "/recepcao/lotes", b"<nao-e-lote/>")
    assert status == 422 and b"<cdResposta>7</cdResposta>" in corpo


# ------------------------------------------------------------------ regras
def test_fluxo_completo_aceito(cert_teste, receita, reg):
    eventos = _enviar_e_consultar([r1000(), r4020(), r4099()], cert_teste, receita, reg)
    assert {e["status"] for e in eventos.values()} == {registro.ACEITO}
    assert all(simulador.MARCA_RECIBO in e["recibo"] for e in eventos.values())
    assert reg.lotes()[0]["status"] == registro.PROCESSADO


def test_periodico_sem_r1000_vigente(cert_teste, receita, reg):
    eventos = _enviar_e_consultar([r1000(ini_valid="2026-12"), r4020()], cert_teste, receita, reg)
    assert eventos["ev0"]["status"] == registro.ACEITO
    assert eventos["ev1"]["status"] == registro.REJEITADO
    assert "SIM-R1000" in eventos["ev1"]["ocorrencias"] and "2026-12" in eventos["ev1"]["ocorrencias"]


def test_fechret_1_e_reabertura(cert_teste, receita, reg):
    eventos = _enviar_e_consultar([r1000(), r4099(fech_ret="1")], cert_teste, receita, reg)
    assert eventos["ev1"]["status"] == registro.REJEITADO and "SIM-REABERTURA" in eventos["ev1"]["ocorrencias"]


def test_periodo_fechado_e_duplicado(cert_teste, receita, reg):
    _enviar_e_consultar([r1000(), r4020(), r4099()], cert_teste, receita, reg)
    eventos = _enviar_e_consultar([r4020(seq=10)], cert_teste, receita, reg)
    assert "SIM-FECHADO" in eventos["ev0"]["ocorrencias"]
    _enviar_e_consultar([r4099(seq=11, fech_ret="1")], cert_teste, receita, reg)  # reabre
    eventos = _enviar_e_consultar([r4020(seq=12), r1000(seq=13)], cert_teste, receita, reg)
    rejeitados = [e for e in eventos.values() if e["id_evento"] in (_id(12), _id(13))]
    ocorrencias = " ".join(e["ocorrencias"] for e in rejeitados)
    assert "SIM-DUPLICADO" in ocorrencias and "SIM-R1000-EXISTE" in ocorrencias


def test_dtfg_fora_do_periodo(cert_teste, receita, reg):
    eventos = _enviar_e_consultar([r1000(), r4020(dt_fg="2026-10-30")], cert_teste, receita, reg)
    assert "SIM-DTFG" in eventos["ev1"]["ocorrencias"]


def test_nrinsc_14_digitos_vira_aviso(cert_teste, receita, reg):
    eventos = _enviar_e_consultar([r1000(nr_insc=CNPJ)], cert_teste, receita, reg, nr_insc=CNPJ)
    assert eventos["ev0"]["status"] == registro.ACEITO and "SIM-NRINSC" in eventos["ev0"]["ocorrencias"]


def test_lote_em_processamento_antes_do_prazo(cert_teste, tmp_path, reg):
    agora = [1000.0]
    receita = simulador.ReceitaSimulada(None, segundos_processamento=5, relogio=lambda: agora[0])
    cliente = ReinfCliente(cert_teste, 2, receita_simulada=receita)
    transmitir_eventos([EventoParaEnvio(r1000(), "r1000")], cliente=cliente, reg=reg, tp_insc="1", nr_insc=RAIZ)
    consultar_lotes_pendentes(cliente, reg)
    assert reg.lotes()[0]["status"] == registro.EM_PROCESSAMENTO
    agora[0] += 5
    consultar_lotes_pendentes(cliente, reg)
    assert reg.lotes()[0]["status"] == registro.PROCESSADO


def test_estado_persiste_entre_execucoes(cert_teste, tmp_path, reg):
    caminho = tmp_path / "receita.json"
    _enviar_e_consultar([r1000()], cert_teste, simulador.ReceitaSimulada(caminho, segundos_processamento=0), reg)
    assert RAIZ in json.loads(caminho.read_text(encoding="utf-8"))["contribuintes"]
    outra = simulador.ReceitaSimulada(caminho, segundos_processamento=0)
    eventos = _enviar_e_consultar([r4020()], cert_teste, outra, reg)
    assert eventos["ev0"]["status"] == registro.ACEITO


def test_consulta_de_recibos(cert_teste, receita, reg):
    _enviar_e_consultar([r1000()], cert_teste, receita, reg)
    resposta = ReinfCliente(cert_teste, 2, receita_simulada=receita).consultar_recibo(f"R1000/1/{RAIZ}")
    assert resposta.status_http == 200 and b"<quantidade>1</quantidade>" in resposta.corpo


# ------------------------------------------------------------------ linha de comando
@pytest.fixture
def cli_simulacao(tmp_path, monkeypatch):
    monkeypatch.setenv("REINF_PASTA_DADOS", str(tmp_path / "dados"))
    monkeypatch.delenv("REINF_CERT_SENHA", raising=False)
    monkeypatch.delenv("REINF_TP_AMB", raising=False)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(simulador, "SEGUNDOS_PROCESSAMENTO", 0)
    assert cli.main(["gerar-certificado-teste", "--saida", "teste.pfx"]) == 0
    monkeypatch.setenv("REINF_CERT_PATH", str(tmp_path / "teste.pfx"))
    monkeypatch.setenv("REINF_CERT_SENHA", simulador.SENHA_TESTE_PADRAO)
    with zipfile.ZipFile(tmp_path / "efd.zip", "w") as arquivo:
        for nome, xml in (("R-1000.xml", r1000()), ("R4020.xml", r4020()), ("R4099.xml", r4099())):
            arquivo.writestr(nome, xml)
    return tmp_path


def test_cli_simulacao_ponta_a_ponta(cli_simulacao, capsys):
    assert cli.main(["gerar-certificado-teste", "--saida", "teste.pfx"]) == 2  # não sobrescreve
    assert cli.main(["enviar", "efd.zip"]) == 2  # sem --simulacao: certificado de teste recusado
    for _ in range(3):  # tabelas, periódicos, fechamentos
        assert cli.main(["enviar", "efd.zip", "--simulacao"]) == 0
        assert cli.main(["consultar", "--simulacao"]) == 0
    saida = capsys.readouterr().out
    assert saida.count("ACEITO") == 3 and "REJEITADO" not in saida
    assert (cli_simulacao / "dados" / registro.ARQUIVO_SIMULACAO).is_file()
    assert cli.main(["listar"]) == 0
    assert "Registro vazio." in capsys.readouterr().out  # o registro real não foi tocado


def test_cli_simulacao_recusa_producao(cli_simulacao):
    assert cli.main(["enviar", "efd.zip", "--simulacao", "--ambiente", "1", "--confirmar-producao"]) == 2


# ------------------------------------------------------------------ interface
@pytest.fixture
def servidor_sim(tmp_path, monkeypatch):
    monkeypatch.setattr(simulador, "SEGUNDOS_PROCESSAMENTO", 0)
    srv, estado = interface.criar_servidor(tmp_path)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield estado
    estado.encerrar.set()
    srv.shutdown()
    srv.server_close()
    estado.fechar()


def _post(estado, caminho, corpo=None):
    resposta, conteudo = _req(estado, "POST", caminho, corpo)
    return resposta.status, json.loads(conteudo)


def test_interface_simulacao(servidor_sim):
    status, dados = _post(servidor_sim, "/api/certificado-teste")
    assert status == 200 and dados["certificado"]["teste"]
    assert _post(servidor_sim, "/api/testar", {"ambiente": 2})[0] == 422  # teste não vai à Receita real
    status, dados = _post(servidor_sim, "/api/testar", {"ambiente": "S"})
    assert status == 200 and dados["simulacao"] and dados["url"] == simulador.URL_SIMULACAO
    corpo = {"ambiente": "S", "nome": "efd.zip", "zip": _zip(r1000(), r4020(), r4099()), "tudo": True}
    status, dados = _post(servidor_sim, "/api/enviar", corpo)
    assert status == 200 and dados["simulacao"] and dados["lotes"][0]["status"] == "EM_PROCESSAMENTO"
    status, dados = _post(servidor_sim, "/api/consultar", {"ambiente": "S"})
    assert {e["status"] for e in dados["lotes"][0]["eventos"]} == {"ACEITO"}
    _, real = _req(servidor_sim, "GET", "/api/lotes")
    _, sim = _req(servidor_sim, "GET", "/api/lotes?ambiente=S")
    assert json.loads(real)["lotes"] == [] and len(json.loads(sim)["lotes"]) == 1


def test_adaptador_simulado_monta_resposta(receita):
    sessao = simulador.sessao_simulada(receita)
    resposta = sessao.get(simulador.URL_SIMULACAO + "/consulta/lotes/inexistente")
    assert isinstance(resposta, requests.Response) and resposta.status_code == 404
    assert base64.b64encode(resposta.content)  # corpo XML presente


# ------------------------------------------------------------------ reenvio, retificação e fechamento
def _rodada(eventos, cert, receita, reg, **opcoes):
    """Seleciona a próxima etapa como a CLI/interface, envia e consulta."""
    from reinf_sender import operacoes

    cliente = ReinfCliente(cert, 2, receita_simulada=receita)
    selecionados, aviso = operacoes.selecionar_por_etapa(
        [EventoParaEnvio(x, f"ev{i}") for i, x in enumerate(eventos)], False, reg, **opcoes
    )
    operacoes.enviar(selecionados, cliente, reg, confirmar_producao=False)
    operacoes.consultar(cliente, reg)
    return selecionados, aviso


def test_id_completa_inscricao_com_zeros_a_direita():
    assert gerar_id_evento(1, RAIZ, MOMENTO, 1) == f"ID1{RAIZ}000000{MOMENTO:%Y%m%d%H%M%S}00001"


def test_r1000_ja_aceito_nao_e_reenviado(cert_teste, receita, reg):
    _rodada([r1000()], cert_teste, receita, reg)
    selecionados, aviso = _rodada([r1000(seq=20), r4020(seq=21)], cert_teste, receita, reg)
    assert [e.referencia_origem for e in selecionados] == ["ev1"] and "R-1000" in aviso


def test_evento_ja_aceito_exige_retificacao(cert_teste, receita, reg):
    from reinf_sender.transmissao import TransmissaoError

    _rodada([r1000(), r4020()], cert_teste, receita, reg)  # etapa 0
    _rodada([r1000(), r4020()], cert_teste, receita, reg)  # etapa 1
    with pytest.raises(TransmissaoError, match="retificação"):
        _rodada([r4020(seq=30)], cert_teste, receita, reg)
    selecionados, aviso = _rodada([r4020(seq=30)], cert_teste, receita, reg, retificar=True)
    recibo_original = reg.evento(_id(2))["recibo"]
    assert f"<indRetif>2</indRetif><nrRecibo>{recibo_original}</nrRecibo>".encode() in selecionados[0].xml
    evento = reg.evento(_id(30))
    assert evento["status"] == registro.ACEITO and "retificação" in aviso


def test_fechamento_bloqueado_com_periodico_rejeitado(cert_teste, receita, reg):
    from reinf_sender.transmissao import TransmissaoError

    eventos = [r1000(), r4020(dt_fg="2026-10-01"), r4099()]  # dtFG fora do período: R-4020 rejeitado
    _rodada(eventos, cert_teste, receita, reg)
    _rodada(eventos, cert_teste, receita, reg)
    assert reg.evento(_id(2))["status"] == registro.REJEITADO
    with pytest.raises(TransmissaoError, match="incompleto"):
        _rodada(eventos, cert_teste, receita, reg)
    _rodada(eventos, cert_teste, receita, reg, fechar_com_rejeicoes=True)
    assert reg.evento(_id(3))["status"] == registro.ACEITO
