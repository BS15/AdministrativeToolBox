import pytest
from lxml import etree
from signxml import SignatureConfiguration, SignatureMethod, XMLVerifier
from signxml.exceptions import InvalidDigest, InvalidSignature

from reinf_sender import AssinaturaError, assinar_evento, esquemas, id_do_evento, montar_lote
from reinf_sender.assinatura import ALG_C14N, ALG_RSA_SHA256, DS_NS

from .conftest import CNPJ_TESTE


def _verificar(xml: bytes, certificado):
    config = SignatureConfiguration(signature_methods=frozenset({SignatureMethod.RSA_SHA256}))
    return XMLVerifier().verify(
        xml, x509_cert=certificado.certificado_pem().decode(), expect_config=config, id_attribute="id"
    )


def test_assinatura_valida_no_xsd_oficial(certificado, gerar_evento):
    assinado = assinar_evento(gerar_evento(), certificado)
    raiz = esquemas.validar(assinado)  # xmldsig-core-schema da Receita fixa os algoritmos
    assinatura = raiz[-1]
    assert assinatura.tag == f"{{{DS_NS}}}Signature"
    assert assinatura.find(f".//{{{DS_NS}}}CanonicalizationMethod").get("Algorithm") == ALG_C14N
    assert assinatura.find(f".//{{{DS_NS}}}SignatureMethod").get("Algorithm") == ALG_RSA_SHA256
    assert assinatura.find(f".//{{{DS_NS}}}Reference").get("URI") == f"#{id_do_evento(assinado)}"
    assert not assinado.startswith(b"<?xml")


def test_assinatura_confere_em_verificador_independente(certificado, gerar_evento):
    assinado = assinar_evento(gerar_evento(), certificado)
    resultado = _verificar(assinado, certificado)
    assert etree.QName(resultado.signed_xml).localname == "evtFech"


def test_formatacao_de_entrada_nao_muda_o_digest(certificado, gerar_evento):
    compacto = gerar_evento()
    indentado = etree.tostring(etree.fromstring(compacto), pretty_print=True)
    a = etree.fromstring(assinar_evento(compacto, certificado))
    b = etree.fromstring(assinar_evento(indentado, certificado))
    digest = f".//{{{DS_NS}}}DigestValue"
    assert a.find(digest).text == b.find(digest).text


def test_adulteracao_quebra_a_assinatura(certificado, gerar_evento):
    assinado = assinar_evento(gerar_evento(), certificado)
    adulterado = assinado.replace(b"<fechRet>0</fechRet>", b"<fechRet>1</fechRet>")
    with pytest.raises((InvalidDigest, InvalidSignature)):
        _verificar(adulterado, certificado)


def test_assinatura_continua_valida_dentro_do_lote(certificado, gerar_evento):
    lote = montar_lote(1, CNPJ_TESTE[:8], [assinar_evento(gerar_evento(), certificado)])
    raiz = etree.fromstring(lote.xml)
    evento = raiz.find(".//{*}evento")[0]
    _verificar(etree.tostring(evento), certificado)


@pytest.mark.parametrize(
    "xml, mensagem",
    [
        (b"<Outro/>", "raiz"),
        (b'<Reinf xmlns="urn:x"><evt/></Reinf>', "id"),
        (b'<Reinf xmlns="urn:x"><a id="1"/><b id="2"/></Reinf>', "exatamente um"),
        (b"<Reinf", "malformado"),
    ],
)
def test_recusa_evento_fora_do_formato(certificado, xml, mensagem):
    with pytest.raises(AssinaturaError, match=mensagem):
        assinar_evento(xml, certificado)


def test_nao_assina_duas_vezes(certificado, gerar_evento):
    with pytest.raises(AssinaturaError, match="já está assinado"):
        assinar_evento(assinar_evento(gerar_evento(), certificado), certificado)
