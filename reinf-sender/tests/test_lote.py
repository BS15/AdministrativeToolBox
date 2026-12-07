import pytest
from lxml import etree

from reinf_sender import LoteError, assinar_evento, dividir_em_lotes, esquemas, montar_lote
from reinf_sender.lote import NS_ENVIO_LOTE

from .conftest import CNPJ_TESTE


@pytest.fixture
def assinados(certificado, gerar_evento):
    def _gerar(quantidade):
        return [assinar_evento(gerar_evento(seq), certificado) for seq in range(1, quantidade + 1)]

    return _gerar


def test_lote_valido_no_xsd_com_uma_declaracao(assinados):
    lote = montar_lote(1, CNPJ_TESTE[:8], assinados(3))
    assert lote.xml.count(b"<?xml") == 1
    raiz = esquemas.validar(lote.xml)
    assert etree.QName(raiz).namespace == NS_ENVIO_LOTE
    ids = [evento.get("Id") for evento in raiz.iter(f"{{{NS_ENVIO_LOTE}}}evento")]
    assert ids == list(lote.ids_eventos)
    assert len(set(ids)) == 3


def test_divide_em_lotes_de_50(assinados):
    lotes = dividir_em_lotes(1, CNPJ_TESTE[:8], assinados(120))
    assert [len(lote.ids_eventos) for lote in lotes] == [50, 50, 20]


def test_recusa_mais_de_50_eventos(assinados):
    with pytest.raises(LoteError, match="no máximo 50"):
        montar_lote(1, CNPJ_TESTE[:8], assinados(51))


def test_recusa_evento_sem_assinatura(gerar_evento):
    with pytest.raises(LoteError, match="sem assinatura"):
        montar_lote(1, CNPJ_TESTE[:8], [gerar_evento()])


def test_recusa_evento_repetido(assinados):
    evento = assinados(1)[0]
    with pytest.raises(LoteError, match="repetido"):
        montar_lote(1, CNPJ_TESTE[:8], [evento, evento])


def test_xsd_recusa_inscricao_invalida(assinados):
    with pytest.raises(esquemas.XmlInvalidoError):
        montar_lote(1, "123", assinados(1))


def test_xsd_recusa_namespace_antigo_de_evento():
    antigo = b'<Reinf xmlns="http://www.reinf.esocial.gov.br/schemas/evtServTom/v2_01_01"/>'
    with pytest.raises(esquemas.EsquemaNaoEncontradoError):
        esquemas.validar(antigo)


def test_tipo_do_evento_pelo_namespace():
    ns = "http://www.reinf.esocial.gov.br/schemas/evt4099FechamentoDirf/v2_01_02"
    assert esquemas.tipo_do_namespace(ns) == "R-4099"
    assert esquemas.tipo_do_namespace(NS_ENVIO_LOTE) == ""
