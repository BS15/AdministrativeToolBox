import json

import pytest

from reinf_sender import ReinfCliente, id_do_evento, registro
from reinf_sender.transmissao import (
    EventoParaEnvio,
    TransmissaoError,
    consultar_lote,
    consultar_lotes_pendentes,
    transmitir_eventos,
)

from .conftest import CNPJ_TESTE
from .fakes import RespostaFalsa, SessaoFalsa
from .respostas import resposta_consulta, resposta_envio


@pytest.fixture
def reg(tmp_path):
    r = registro.Registro(tmp_path / "registro.sqlite3")
    yield r
    r.fechar()


def _cliente(certificado, *respostas, ambiente=2):
    return ReinfCliente(certificado, ambiente, sessao=SessaoFalsa(*respostas))


def _transmitir(cliente, reg, eventos, **kwargs):
    return transmitir_eventos(eventos, cliente=cliente, reg=reg, tp_insc="1", nr_insc=CNPJ_TESTE[:8], **kwargs)


def test_fluxo_completo_envio_e_consulta(certificado, gerar_evento, reg):
    eventos = [EventoParaEnvio(gerar_evento(1), "a.xml"), EventoParaEnvio(gerar_evento(2), "b.xml")]
    ids = [id_do_evento(e.xml) for e in eventos]
    cliente = _cliente(
        certificado,
        RespostaFalsa(201, resposta_envio()),
        RespostaFalsa(200, resposta_consulta([(ids[0], 0, "1-00-1", False), (ids[1], 1, "", True)], cd=3)),
    )

    (lote_id,) = _transmitir(cliente, reg, eventos)
    lote = reg.lote(lote_id)
    assert lote["status"] == registro.EM_PROCESSAMENTO
    assert lote["protocolo"] == "2.202612.1234567"
    assert lote["xml_enviado"].count("<Signature xmlns=") == 2
    assert {e["tipo"] for e in reg.eventos(lote_id)} == {"R-4099"}

    consultar_lote(lote_id, cliente, reg)
    assert reg.lote(lote_id)["status"] == registro.PROCESSADO_COM_OCORRENCIAS
    aceito, rejeitado = reg.evento(ids[0]), reg.evento(ids[1])
    assert aceito["status"] == registro.ACEITO and aceito["recibo"] == "1-00-1"
    assert rejeitado["status"] == registro.REJEITADO
    assert json.loads(rejeitado["ocorrencias"])[0]["codigo"] == "MS1050"
    assert rejeitado["referencia_origem"] == "b.xml"


def test_recusa_na_recepcao_fica_registrada(certificado, gerar_evento, reg):
    cliente = _cliente(certificado, RespostaFalsa(422, resposta_envio(protocolo="", cd=7, desc="Lote inválido")))
    (lote_id,) = _transmitir(cliente, reg, [EventoParaEnvio(gerar_evento())])
    assert reg.lote(lote_id)["status"] == registro.RECUSADO
    assert reg.lote(lote_id)["cd_resposta"] == 7


def test_falha_de_comunicacao_nao_perde_o_lote(certificado, gerar_evento, reg):
    (lote_id,) = _transmitir(_cliente(certificado, RespostaFalsa(503)), reg, [EventoParaEnvio(gerar_evento())])
    assert reg.lote(lote_id)["status"] == registro.FALHA_COMUNICACAO
    assert len(reg.eventos(lote_id)) == 1


def test_evento_de_teste_nao_vai_para_producao(certificado, gerar_evento, reg):
    with pytest.raises(TransmissaoError, match="tpAmb=2"):
        _transmitir(_cliente(certificado, ambiente=1), reg, [EventoParaEnvio(gerar_evento(tp_amb="2"))],
                    confirmar_producao=True)


def test_producao_exige_confirmacao(certificado, gerar_evento, reg):
    with pytest.raises(TransmissaoError, match="confirmação"):
        _transmitir(_cliente(certificado, ambiente=1), reg, [EventoParaEnvio(gerar_evento(tp_amb="1"))])
    assert reg.lotes() == []


def test_xsd_invalido_aponta_o_arquivo(certificado, gerar_evento, reg):
    ruim = gerar_evento().replace(b"<fechRet>0</fechRet>", b"<fechRet>9</fechRet>")
    with pytest.raises(TransmissaoError, match="planilha.xml"):
        _transmitir(_cliente(certificado), reg, [EventoParaEnvio(ruim, "planilha.xml")])
    assert reg.lotes() == []


def test_mesmo_evento_nao_e_enviado_duas_vezes(certificado, gerar_evento, reg):
    evento = EventoParaEnvio(gerar_evento())
    _transmitir(_cliente(certificado, RespostaFalsa(201, resposta_envio())), reg, [evento])
    with pytest.raises(TransmissaoError, match="já enviados"):
        _transmitir(_cliente(certificado), reg, [evento])


def test_consulta_pendentes_ignora_outro_ambiente(certificado, gerar_evento, reg):
    _transmitir(_cliente(certificado, RespostaFalsa(201, resposta_envio())), reg, [EventoParaEnvio(gerar_evento())])
    assert consultar_lotes_pendentes(_cliente(certificado, ambiente=1), reg) == []
