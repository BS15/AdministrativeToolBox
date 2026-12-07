"""Leitura dos XMLs de evento a enviar: arquivos .xml, pastas ou o ZIP gerado pelo ``efd-reinf.html``."""

from __future__ import annotations

import zipfile
import zlib
from pathlib import Path

from lxml import etree

from .transmissao import EventoParaEnvio

LIMITE_ARQUIVO = 5 * 1024 * 1024  # um evento não passa disso; protege contra ZIP malicioso
LIMITE_ARQUIVOS_ZIP = 5000
LIMITE_TOTAL_ZIP = 200 * 1024 * 1024

# Ordem de envio. Cada etapa só deve ir depois que a anterior for aceita:
# 0 = tabelas (R-1000, R-1050, R-1070), 1 = eventos periódicos, 2 = fechamentos (R-2099, R-4099).
ELEMENTOS_TABELA = {"evtInfoContri", "evtTabLig", "evtTabProcesso"}
ELEMENTOS_FECHAMENTO = {"evtFechaEvPer", "evtFech"}
NOMES_ETAPA = {0: "tabelas (R-1000/R-1050/R-1070)", 1: "eventos periódicos", 2: "fechamentos (R-2099/R-4099)"}


def ler_zip(origem, nome: str) -> list[EventoParaEnvio]:
    """Lê os .xml de um ZIP (caminho ou arquivo aberto), com limites contra ZIP malicioso."""
    eventos = []
    try:
        arquivo_zip = zipfile.ZipFile(origem)
    except zipfile.BadZipFile as exc:
        raise ValueError(f"{nome}: não é um arquivo ZIP válido.") from exc
    with arquivo_zip:
        infos = [i for i in arquivo_zip.infolist() if not i.is_dir() and i.filename.lower().endswith(".xml")]
        if len(infos) > LIMITE_ARQUIVOS_ZIP:
            raise ValueError(f"{nome}: arquivos demais no ZIP ({len(infos)}).")
        if sum(i.file_size for i in infos) > LIMITE_TOTAL_ZIP:
            raise ValueError(f"{nome}: conteúdo descompactado grande demais.")
        for info in sorted(infos, key=lambda i: i.filename):
            if info.file_size > LIMITE_ARQUIVO:
                raise ValueError(f"{nome}!{info.filename}: arquivo grande demais para um evento.")
            try:
                with arquivo_zip.open(info) as arquivo:
                    conteudo = arquivo.read(LIMITE_ARQUIVO + 1)  # não confia no tamanho declarado
            except (zipfile.BadZipFile, zlib.error, EOFError, RuntimeError, NotImplementedError) as exc:
                # CRC errado, dados truncados, ZIP com senha ou compressão não suportada.
                raise ValueError(f"{nome}!{info.filename}: não foi possível ler ({exc}).") from exc
            if len(conteudo) > LIMITE_ARQUIVO:
                raise ValueError(f"{nome}!{info.filename}: arquivo grande demais para um evento.")
            eventos.append(EventoParaEnvio(conteudo, f"{nome}!{info.filename}"))
    return eventos


def ler_eventos(caminhos: list[str | Path]) -> list[EventoParaEnvio]:
    """Lê .xml, pastas (todos os .xml dentro) e .zip, na ordem dada e por nome dentro de cada pasta/zip."""
    eventos: list[EventoParaEnvio] = []
    for bruto in caminhos:
        caminho = Path(bruto)
        if caminho.is_dir():
            for arquivo in sorted(caminho.glob("*.xml")):
                eventos.append(EventoParaEnvio(arquivo.read_bytes(), arquivo.name))
        elif caminho.suffix.lower() == ".zip":
            eventos.extend(ler_zip(caminho, caminho.name))
        elif caminho.suffix.lower() == ".xml":
            eventos.append(EventoParaEnvio(caminho.read_bytes(), caminho.name))
        else:
            raise ValueError(f"Entrada não suportada: {caminho} (use .xml, .zip ou uma pasta).")
    return eventos


def _parser() -> etree.XMLParser:
    return etree.XMLParser(resolve_entities=False, no_network=True)


def _elemento_evento(evento: EventoParaEnvio) -> etree._Element | None:
    try:
        raiz = etree.fromstring(evento.xml, _parser())
    except etree.XMLSyntaxError:
        return None
    return next((filho for filho in raiz if isinstance(filho.tag, str)), None)


def etapa(evento: EventoParaEnvio) -> int:
    elemento = _elemento_evento(evento)
    nome = etree.QName(elemento).localname if elemento is not None else ""
    if nome in ELEMENTOS_TABELA:
        return 0
    if nome in ELEMENTOS_FECHAMENTO:
        return 2
    return 1


def eh_fechamento(evento: EventoParaEnvio) -> bool:
    return etapa(evento) == 2


def ordenar_por_etapa(eventos: list[EventoParaEnvio]) -> list[EventoParaEnvio]:
    """Tabelas primeiro, fechamentos por último; a ordem de leitura vale dentro de cada etapa."""
    return sorted(eventos, key=etapa)  # sorted é estável


def contribuinte(eventos: list[EventoParaEnvio]) -> tuple[str, str]:
    """``(tpInsc, nrInsc)`` de ``ideContri``, que precisa ser o mesmo em todos os eventos do lote."""
    encontrados = set()
    for evento in eventos:
        elemento = _elemento_evento(evento)
        ide = None if elemento is None else next(
            (f for f in elemento if isinstance(f.tag, str) and etree.QName(f).localname == "ideContri"), None
        )
        if ide is None:
            raise ValueError(f"{evento.referencia_origem}: evento sem <ideContri>.")
        valores = {etree.QName(f).localname: (f.text or "").strip() for f in ide if isinstance(f.tag, str)}
        encontrados.add((valores.get("tpInsc", ""), valores.get("nrInsc", "")))
    if len(encontrados) != 1:
        raise ValueError(f"Eventos de contribuintes diferentes no mesmo envio: {sorted(encontrados)}")
    return encontrados.pop()
