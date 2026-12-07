"""Montagem do envelope de lote assíncrono (``envioLoteEventosAssincrono/v1_00_00``).

```
<Reinf xmlns="http://www.reinf.esocial.gov.br/schemas/envioLoteEventosAssincrono/v1_00_00">
  <envioLoteEventos>
    <ideContribuinte><tpInsc/><nrInsc/></ideContribuinte>
    <eventos>
      <evento Id="ID..."><Reinf xmlns="...evento...">...<Signature/></Reinf></evento>
      ... até 50
    </eventos>
  </envioLoteEventos>
</Reinf>
```

Os eventos entram já assinados e não são reformatados. O corpo enviado tem
uma única declaração ``<?xml?>`` (exigência do manual).
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from lxml import etree

from . import esquemas
from .assinatura import DS_NS

NS_ENVIO_LOTE = "http://www.reinf.esocial.gov.br/schemas/envioLoteEventosAssincrono/v1_00_00"
MAX_EVENTOS_POR_LOTE = 50  # Limite do XSD e do manual v2.8 (provisório segundo a Receita).


class LoteError(ValueError):
    """Eventos ou contribuinte inadequados para compor o lote."""


@dataclass(frozen=True)
class LoteMontado:
    xml: bytes
    ids_eventos: tuple[str, ...]


def _parser() -> etree.XMLParser:
    # Sem remove_blank_text: o evento assinado precisa chegar byte a byte como foi assinado.
    return etree.XMLParser(resolve_entities=False, no_network=True)


def _evento_assinado(xml_evento: bytes) -> tuple[str, etree._Element]:
    raiz = etree.fromstring(xml_evento, _parser())
    if etree.QName(raiz).localname != "Reinf":
        raise LoteError("Cada evento deve ter a raiz <Reinf>.")
    if raiz.find(f"{{{DS_NS}}}Signature") is None:
        raise LoteError("Evento sem assinatura: assine antes de montar o lote.")
    for filho in raiz:
        if isinstance(filho.tag, str) and filho.get("id"):
            return filho.get("id"), raiz
    raise LoteError("Evento sem atributo 'id'.")


def montar_lote(tp_insc: str | int, nr_insc: str, eventos_assinados: Sequence[bytes]) -> LoteMontado:
    """Monta e valida (XSD) um lote com até 50 eventos assinados."""
    if not eventos_assinados:
        raise LoteError("Lote vazio.")
    if len(eventos_assinados) > MAX_EVENTOS_POR_LOTE:
        raise LoteError(f"Um lote aceita no máximo {MAX_EVENTOS_POR_LOTE} eventos.")

    raiz = etree.Element(f"{{{NS_ENVIO_LOTE}}}Reinf", nsmap={None: NS_ENVIO_LOTE})
    envio = etree.SubElement(raiz, f"{{{NS_ENVIO_LOTE}}}envioLoteEventos")
    ide = etree.SubElement(envio, f"{{{NS_ENVIO_LOTE}}}ideContribuinte")
    etree.SubElement(ide, f"{{{NS_ENVIO_LOTE}}}tpInsc").text = str(tp_insc)
    etree.SubElement(ide, f"{{{NS_ENVIO_LOTE}}}nrInsc").text = str(nr_insc)
    eventos = etree.SubElement(envio, f"{{{NS_ENVIO_LOTE}}}eventos")

    ids: list[str] = []
    for xml_evento in eventos_assinados:
        id_evento, raiz_evento = _evento_assinado(xml_evento)
        if id_evento in ids:
            raise LoteError(f"Evento repetido no lote: {id_evento}")
        ids.append(id_evento)
        etree.SubElement(eventos, f"{{{NS_ENVIO_LOTE}}}evento", Id=id_evento).append(raiz_evento)

    esquemas.validar(raiz)
    xml = etree.tostring(raiz, encoding="UTF-8", xml_declaration=True)
    return LoteMontado(xml=xml, ids_eventos=tuple(ids))


def dividir_em_lotes(
    tp_insc: str | int,
    nr_insc: str,
    eventos_assinados: Iterable[bytes],
    tamanho: int = MAX_EVENTOS_POR_LOTE,
) -> list[LoteMontado]:
    """Divide os eventos na ordem recebida em lotes de até ``tamanho`` eventos."""
    if not 1 <= tamanho <= MAX_EVENTOS_POR_LOTE:
        raise LoteError(f"Tamanho de lote deve estar entre 1 e {MAX_EVENTOS_POR_LOTE}.")
    eventos = list(eventos_assinados)
    return [montar_lote(tp_insc, nr_insc, eventos[i : i + tamanho]) for i in range(0, len(eventos), tamanho)]
