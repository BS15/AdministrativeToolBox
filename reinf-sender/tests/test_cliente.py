import pytest
import requests

from reinf_sender import ReinfCertificadoRecusado, ReinfCliente, ReinfErroComunicacao, ReinfTenteMaisTarde

from .fakes import RespostaFalsa, SessaoFalsa
from .respostas import resposta_envio


def test_envio_vai_para_producao_restrita_com_mtls(certificado):
    sessao = SessaoFalsa(RespostaFalsa(201, resposta_envio()))
    resposta = ReinfCliente(certificado, 2, sessao=sessao).enviar_lote(b"<Reinf/>")
    chamada = sessao.chamadas[0]
    assert chamada["metodo"] == "POST"
    assert chamada["url"] == "https://pre-reinf.receita.economia.gov.br/recepcao/lotes"
    assert chamada["headers"]["Content-Type"].startswith("application/xml")
    assert resposta.retorno.protocolo == "2.202612.1234567"


def test_consulta_e_recibo_usam_urls_do_manual(certificado):
    sessao = SessaoFalsa(RespostaFalsa(200, resposta_envio()), RespostaFalsa(404, b""))
    cliente = ReinfCliente(certificado, 1, sessao=sessao)
    cliente.consultar_lote("1.202612.99")
    cliente.consultar_recibo("R1000/1/12345678")
    assert [c["url"] for c in sessao.chamadas] == [
        "https://reinf.receita.economia.gov.br/consulta/lotes/1.202612.99",
        "https://reinf.receita.economia.gov.br/consulta/reciboevento/R1000/1/12345678",
    ]


@pytest.mark.parametrize(
    "status, erro",
    [(495, ReinfCertificadoRecusado), (496, ReinfCertificadoRecusado), (429, ReinfTenteMaisTarde),
     (503, ReinfTenteMaisTarde), (413, ReinfErroComunicacao)],
)
def test_erros_http_viram_excecoes_especificas(certificado, status, erro):
    cliente = ReinfCliente(certificado, 2, sessao=SessaoFalsa(RespostaFalsa(status)))
    with pytest.raises(erro) as info:
        cliente.enviar_lote(b"<Reinf/>")
    assert info.value.status_http == status


def test_falha_tls_explica_o_que_fazer(certificado):
    cliente = ReinfCliente(certificado, 2, sessao=SessaoFalsa(requests.exceptions.SSLError("bad")))
    with pytest.raises(ReinfErroComunicacao, match="REINF_CA_BUNDLE"):
        cliente.consultar_lote("2.1.1")


def test_ambiente_invalido(certificado):
    with pytest.raises(ValueError):
        ReinfCliente(certificado, 3)
