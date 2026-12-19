"""Assinatura XMLDSig dos eventos da EFD-Reinf.

Perfil exigido pelo Manual de Orientação ao Desenvolvedor (v2.8, Aug/2026) e
fixado pelo ``xmldsig-core-schema.xsd`` publicado pela Receita:

- assinatura *enveloped*, ``<Signature>`` como último filho da raiz ``<Reinf>``
  do evento, depois do elemento do evento (``evtInfoContri``, ``evtFech``...);
- ``Reference URI="#<id do evento>"``;
- transforms: enveloped-signature + C14N 1.0 inclusiva (20010315), sem comentários;
- digest SHA-256, assinatura RSA-SHA256;
- ``KeyInfo`` apenas com o ``X509Certificate`` do titular (EndCertOnly).

Depois de assinado, o XML não pode ser reformatado (indentação muda o digest).
"""

from __future__ import annotations

import base64
import hashlib

from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPublicKey
from lxml import etree

from .certificado import CertificadoA1

DS_NS = "http://www.w3.org/2000/09/xmldsig#"
ALG_C14N = "http://www.w3.org/TR/2001/REC-xml-c14n-20010315"
ALG_RSA_SHA256 = "http://www.w3.org/2001/04/xmldsig-more#rsa-sha256"
ALG_SHA256 = "http://www.w3.org/2001/04/xmlenc#sha256"
ALG_ENVELOPED = "http://www.w3.org/2000/09/xmldsig#enveloped-signature"


class AssinaturaError(ValueError):
    """XML do evento fora do formato esperado para assinatura."""


def _parser() -> etree.XMLParser:
    # Sem rede, sem entidades externas; espaços entre tags descartados para que o
    # digest não dependa da formatação de quem gerou o XML.
    return etree.XMLParser(remove_blank_text=True, resolve_entities=False, no_network=True)


def _c14n(elemento: etree._Element) -> bytes:
    """C14N 1.0 inclusiva do elemento, como se ele fosse o documento inteiro.

    O elemento é serializado (o lxml leva junto as declarações de namespace em
    escopo) e relido antes da canonicalização. Canonicalizar a subárvore no
    lugar faz o libxml2 emitir ``xmlns=""`` espúrios em alguns filhos quando a
    raiz tem outro namespace padrão, e a assinatura deixa de conferir em
    verificadores conformes.
    """
    isolado = etree.fromstring(etree.tostring(elemento), _parser())
    return etree.tostring(isolado, method="c14n", exclusive=False, with_comments=False)


def _ds(pai: etree._Element, nome: str, **atributos) -> etree._Element:
    return etree.SubElement(pai, f"{{{DS_NS}}}{nome}", **atributos)


def assinar_evento(xml_evento: bytes | str, certificado: CertificadoA1) -> bytes:
    """Assina um evento ``<Reinf><evtXXX id="ID..."/></Reinf>`` e devolve os bytes, sem declaração XML."""
    if isinstance(xml_evento, str):
        xml_evento = xml_evento.encode("utf-8")
    try:
        raiz = etree.fromstring(xml_evento, _parser())
    except etree.XMLSyntaxError as exc:
        raise AssinaturaError(f"XML do evento malformado: {exc}") from exc

    if etree.QName(raiz).localname != "Reinf":
        raise AssinaturaError("A raiz do evento deve ser <Reinf>.")
    if raiz.find(f"{{{DS_NS}}}Signature") is not None:
        raise AssinaturaError("O evento já está assinado.")
    filhos = [filho for filho in raiz if isinstance(filho.tag, str)]
    if len(filhos) != 1:
        raise AssinaturaError("A raiz <Reinf> deve conter exatamente um elemento de evento.")
    evento = filhos[0]
    id_evento = evento.get("id")
    if not id_evento:
        raise AssinaturaError("O elemento do evento não tem o atributo 'id'.")

    digest = base64.b64encode(hashlib.sha256(_c14n(evento)).digest()).decode()

    assinatura = etree.SubElement(raiz, f"{{{DS_NS}}}Signature", nsmap={None: DS_NS})
    signed_info = _ds(assinatura, "SignedInfo")
    _ds(signed_info, "CanonicalizationMethod", Algorithm=ALG_C14N)
    _ds(signed_info, "SignatureMethod", Algorithm=ALG_RSA_SHA256)
    referencia = _ds(signed_info, "Reference", URI=f"#{id_evento}")
    transforms = _ds(referencia, "Transforms")
    _ds(transforms, "Transform", Algorithm=ALG_ENVELOPED)
    _ds(transforms, "Transform", Algorithm=ALG_C14N)
    _ds(referencia, "DigestMethod", Algorithm=ALG_SHA256)
    _ds(referencia, "DigestValue").text = digest

    valor = certificado.chave.sign(_c14n(signed_info), padding.PKCS1v15(), hashes.SHA256())
    _ds(assinatura, "SignatureValue").text = base64.b64encode(valor).decode()
    key_info = _ds(assinatura, "KeyInfo")
    x509_data = _ds(key_info, "X509Data")
    _ds(x509_data, "X509Certificate").text = certificado.certificado_der_base64()

    return etree.tostring(raiz, encoding="utf-8", xml_declaration=False)


def verificar_assinatura(raiz: etree._Element) -> x509.Certificate:
    """Confere a assinatura de um evento ``<Reinf>`` assinado no perfil acima; devolve o certificado do signatário.

    Recalcula o digest do elemento referenciado e verifica ``SignatureValue`` com a chave
    pública do ``X509Certificate``. Não confere a cadeia ICP-Brasil (o modo simulação aceita
    certificado autoassinado). Levanta ``AssinaturaError`` se algo não conferir.
    """
    assinatura = raiz.find(f"{{{DS_NS}}}Signature")
    if assinatura is None:
        raise AssinaturaError("Evento sem assinatura.")
    signed_info = assinatura.find(f"{{{DS_NS}}}SignedInfo")
    referencia = signed_info.find(f"{{{DS_NS}}}Reference") if signed_info is not None else None
    valor = assinatura.findtext(f"{{{DS_NS}}}SignatureValue")
    certificado_b64 = assinatura.findtext(f".//{{{DS_NS}}}X509Certificate")
    if referencia is None or not valor or not certificado_b64:
        raise AssinaturaError("Assinatura incompleta (SignedInfo, Reference, SignatureValue ou X509Certificate).")
    id_evento = (referencia.get("URI") or "").lstrip("#")
    alvos = [f for f in raiz if isinstance(f.tag, str) and f.get("id") and f is not assinatura]
    if len(alvos) != 1 or alvos[0].get("id") != id_evento:
        raise AssinaturaError("Reference URI não aponta para o elemento do evento.")
    digest = base64.b64encode(hashlib.sha256(_c14n(alvos[0])).digest()).decode()
    if digest != (referencia.findtext(f"{{{DS_NS}}}DigestValue") or "").strip():
        raise AssinaturaError("DigestValue não confere: o evento foi alterado depois de assinado.")
    try:
        certificado = x509.load_der_x509_certificate(base64.b64decode("".join(certificado_b64.split())))
        chave = certificado.public_key()
        if not isinstance(chave, RSAPublicKey):
            raise AssinaturaError("Certificado do signatário sem chave RSA.")
        chave.verify(base64.b64decode("".join(valor.split())), _c14n(signed_info), padding.PKCS1v15(), hashes.SHA256())
    except InvalidSignature as exc:
        raise AssinaturaError("SignatureValue não confere com o certificado do signatário.") from exc
    except ValueError as exc:
        raise AssinaturaError(f"Assinatura ilegível: {exc}") from exc
    return certificado


def id_do_evento(xml_evento: bytes | str) -> str:
    """Lê o atributo ``id`` do elemento do evento (filho da raiz ``<Reinf>``)."""
    if isinstance(xml_evento, str):
        xml_evento = xml_evento.encode("utf-8")
    raiz = etree.fromstring(xml_evento, _parser())
    for filho in raiz:
        if isinstance(filho.tag, str) and filho.get("id"):
            return filho.get("id")
    raise AssinaturaError("Evento sem atributo 'id'.")
