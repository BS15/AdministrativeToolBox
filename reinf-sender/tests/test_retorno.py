import pytest

from reinf_sender import esquemas, ler_retorno_lote
from reinf_sender.retorno import RetornoInvalidoError

from .respostas import resposta_consulta, resposta_envio

ID_OK = "ID1123456780001992026120710000000001"
ID_ERRO = "ID1123456780001992026120710000000002"


def test_respostas_de_teste_seguem_o_xsd_oficial():
    esquemas.validar(resposta_envio())
    esquemas.validar(resposta_consulta([(ID_OK, 0, "1-00-1234-2612-1", False)]))


def test_le_protocolo_do_envio():
    retorno = ler_retorno_lote(resposta_envio())
    assert retorno.em_processamento
    assert retorno.protocolo == "2.202612.1234567"


def test_le_recusa_com_ocorrencias():
    ocorrencias = (
        "<ocorrencias><ocorrencia><codigo>MS0030</codigo><descricao>Assinatura inválida.</descricao>"
        "<tipo>1</tipo><localizacao>/Reinf</localizacao></ocorrencia></ocorrencias>"
    )
    retorno = ler_retorno_lote(resposta_envio(protocolo="", cd=7, desc="Lote não recebido.", ocorrencias=ocorrencias))
    assert retorno.cd_resposta == 7
    assert retorno.protocolo is None
    assert retorno.ocorrencias[0].codigo == "MS0030"


def test_le_recibos_e_ocorrencias_por_evento():
    retorno = ler_retorno_lote(
        resposta_consulta([(ID_OK, 0, "1-00-1234-2612-1", False), (ID_ERRO, 1, "", True)], cd=3)
    )
    assert retorno.processado
    aceito, rejeitado = retorno.eventos
    assert aceito.aceito and aceito.recibo == "1-00-1234-2612-1" and aceito.tipo_evento == "R-4099"
    assert not rejeitado.aceito
    assert rejeitado.ocorrencias[0].codigo == "MS1050"
    assert b"evtRet" in aceito.xml


@pytest.mark.parametrize("corpo", [b"nao e xml", b"<Reinf/>"])
def test_resposta_invalida(corpo):
    with pytest.raises(RetornoInvalidoError):
        ler_retorno_lote(corpo)
