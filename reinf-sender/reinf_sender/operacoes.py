"""Operações de alto nível compartilhadas pela linha de comando e pela interface local.

Cada função devolve dados simples (dicts/listas) para exibição; quem chama
decide como mostrar.
"""

from __future__ import annotations

import json

from lxml import etree

from . import entrada, registro
from .assinatura import AssinaturaError, id_do_evento
from .certificado import CertificadoA1
from .cliente import ReinfCliente
from .transmissao import EventoParaEnvio, TransmissaoError, consultar_lote, consultar_lotes_pendentes, preparar
from .transmissao import transmitir_eventos as _transmitir

NOMES_AMBIENTE = {1: "PRODUÇÃO", 2: "produção restrita (testes)"}
NOME_SIMULACAO = "SIMULAÇÃO (Receita simulada neste computador; nada é enviado)"


def nome_ambiente(cliente: ReinfCliente) -> str:
    return NOME_SIMULACAO if cliente.simulacao else NOMES_AMBIENTE[cliente.ambiente]


def _aceitos_por_chave(reg: registro.Registro) -> dict[str, str]:
    """``chave_negocio`` → recibo de cada evento já aceito pela Receita (o mais recente vale)."""
    aceitos = {}
    for linha in reg.eventos():
        if linha["status"] == registro.ACEITO and linha["recibo"]:
            chave = entrada.chave_negocio(linha["xml_assinado"].encode("utf-8"))
            if chave:
                aceitos[chave] = linha["recibo"]
    return aceitos


def _ja_aceitos(
    eventos: list[EventoParaEnvio], reg: registro.Registro, retificar: bool
) -> tuple[list[EventoParaEnvio], list[str]]:
    """Tira R-1000 de inclusão já aceito; transforma em retificação (ou recusa) evento periódico que já tem recibo."""
    aceitos = _aceitos_por_chave(reg)
    if not aceitos:
        return eventos, []
    resultado, avisos, pendentes = [], [], []
    for evento in eventos:
        chave = entrada.chave_negocio(evento.xml)
        recibo = aceitos.get(chave) if chave else None
        if recibo is None:
            resultado.append(evento)
        elif chave.startswith("R-1000|"):
            avisos.append(f"R-1000 do contribuinte já aceito antes (recibo {recibo}); não foi reenviado.")
        elif entrada.indicativo_retificacao(evento.xml) == "2":
            resultado.append(evento)
        elif retificar:
            xml = entrada.como_retificacao(evento.xml, recibo)
            resultado.append(EventoParaEnvio(xml, f"{evento.referencia_origem} (retifica o recibo {recibo})"))
        else:
            pendentes.append(f"{evento.referencia_origem} (recibo {recibo})")
    if pendentes:
        raise TransmissaoError(
            f"{len(pendentes)} evento(s) já foram aceitos antes para o mesmo beneficiário e período: "
            f"{', '.join(pendentes[:5])}. Para corrigir, envie como retificação (opção Retificar: indRetif=2 "
            "com o recibo original). Se o período já foi fechado, envie antes o ZIP de reabertura."
        )
    retificados = sum("(retifica o recibo" in e.referencia_origem for e in resultado)
    if retificados:
        avisos.append(f"{retificados} evento(s) vão como retificação do recibo aceito antes.")
    return resultado, avisos


def selecionar_por_etapa(
    eventos: list[EventoParaEnvio],
    tudo: bool,
    reg: registro.Registro | None = None,
    *,
    retificar: bool = False,
    fechar_com_rejeicoes: bool = False,
) -> tuple[list[EventoParaEnvio], str]:
    """Ordena por etapa; sem ``tudo``, fica só com a primeira etapa presente. Devolve (eventos, aviso).

    Com ``reg``, ignora os eventos já registrados, para que o mesmo ZIP possa ser enviado de novo
    na etapa seguinte; tira o R-1000 de inclusão se um já foi aceito; e trata evento periódico que já
    tem recibo (mesmo beneficiário e período): com ``retificar`` vira retificação, senão é recusado.
    Sem ``tudo``, recusa avançar enquanto um evento de etapa anterior ainda estiver aguardando o
    processamento da Receita, e recusa os fechamentos se algum evento periódico deste arquivo foi
    rejeitado (salvo ``fechar_com_rejeicoes``).
    """
    if not eventos:
        raise TransmissaoError("Nenhum .xml encontrado.")
    eventos = entrada.ordenar_por_etapa(eventos)
    avisos = []
    ja_enviados: list[tuple[EventoParaEnvio, str]] = []
    if reg is not None:
        novos = []
        for evento in eventos:
            linha = reg.evento(_id_ou_vazio(evento))
            if linha is None:
                novos.append(evento)
            else:
                ja_enviados.append((evento, linha["status"]))
        if not novos:
            raise TransmissaoError(
                f"Todos os {len(eventos)} evento(s) deste arquivo já foram enviados antes. "
                "Consulte os lotes para ver os recibos."
            )
        if ja_enviados:
            avisos.append(f"{len(ja_enviados)} evento(s) deste arquivo já foram enviados antes e foram ignorados.")
        eventos, avisos_aceitos = _ja_aceitos(novos, reg, retificar)
        avisos.extend(avisos_aceitos)
        if not eventos:
            raise TransmissaoError(" ".join(avisos) + " Nada mais a enviar deste arquivo.")
    if tudo:
        return eventos, " ".join(avisos)
    primeira = entrada.etapa(eventos[0])
    anteriores = [(e, status) for e, status in ja_enviados if entrada.etapa(e) < primeira]
    pendentes = [e.referencia_origem for e, status in anteriores if status == registro.PENDENTE]
    if pendentes:
        raise TransmissaoError(
            f"{len(pendentes)} evento(s) de etapa anterior ainda aguardam a Receita ({', '.join(pendentes[:5])}). "
            "Consulte os lotes em processamento e envie esta etapa depois que forem aceitos."
        )
    rejeitados = [e.referencia_origem for e, status in anteriores if status == registro.REJEITADO]
    periodicos_rejeitados = [
        e.referencia_origem for e, status in anteriores if status == registro.REJEITADO and entrada.etapa(e) == 1
    ]
    if primeira == 2 and periodicos_rejeitados and not fechar_com_rejeicoes:
        raise TransmissaoError(
            f"{len(periodicos_rejeitados)} evento(s) periódico(s) deste arquivo foram rejeitados "
            f"({', '.join(periodicos_rejeitados[:5])}). Fechar agora deixaria o período incompleto: corrija, "
            "gere um novo ZIP e envie, ou confirme o fechamento mesmo assim (opção Fechar mesmo com rejeições)."
        )
    if rejeitados:
        avisos.append(
            f"Atenção: {len(rejeitados)} evento(s) de etapa anterior foram rejeitados ({', '.join(rejeitados[:5])})."
        )
    agora = [e for e in eventos if entrada.etapa(e) == primeira]
    depois = len(eventos) - len(agora)
    if depois:
        avisos.append(
            f"Nesta rodada: {entrada.NOMES_ETAPA[primeira]} ({len(agora)}). {depois} evento(s) das etapas "
            "seguintes ficam para depois que estes forem aceitos (consulte e repita o envio), "
            "ou escolha enviar tudo de uma vez."
        )
    return agora, " ".join(avisos)


def _id_ou_vazio(evento: EventoParaEnvio) -> str:
    """``id`` do evento ainda não assinado; vazio se o XML não tiver (o erro aparece na validação)."""
    try:
        return id_do_evento(evento.xml)
    except (AssinaturaError, etree.XMLSyntaxError):
        return ""


def validar(eventos: list[EventoParaEnvio], cliente: ReinfCliente) -> list[dict]:
    resultado = []
    for evento in eventos:
        try:
            preparado = preparar(evento, cliente)
            resultado.append(
                {"ok": True, "tipo": preparado.tipo, "id_evento": preparado.id_evento,
                 "origem": evento.referencia_origem, "erro": ""}
            )
        except (TransmissaoError, ValueError) as exc:
            resultado.append({"ok": False, "tipo": "", "id_evento": "", "origem": evento.referencia_origem,
                              "erro": str(exc)})
    return resultado


def enviar(
    eventos: list[EventoParaEnvio],
    cliente: ReinfCliente,
    reg: registro.Registro,
    *,
    confirmar_producao: bool,
    tamanho_lote: int = 50,
) -> list[int]:
    try:
        tp_insc, nr_insc = entrada.contribuinte(eventos)
    except ValueError as exc:
        raise TransmissaoError(str(exc)) from exc
    return _transmitir(
        eventos, cliente=cliente, reg=reg, tp_insc=tp_insc, nr_insc=nr_insc,
        confirmar_producao=confirmar_producao, tamanho_lote=tamanho_lote,
    )


def consultar(cliente: ReinfCliente, reg: registro.Registro, lote_id: int | None = None) -> list[int]:
    if lote_id:
        consultar_lote(lote_id, cliente, reg)
        return [lote_id]
    return consultar_lotes_pendentes(cliente, reg)


def testar_conexao(cliente: ReinfCliente, cert: CertificadoA1, nr_insc: str | None = None) -> dict:
    nr_insc = nr_insc or (cert.cnpj or "")[:8]
    if not nr_insc:
        raise TransmissaoError("Certificado sem CNPJ (e-CPF?): informe a inscrição a consultar.")
    tp_insc = "1" if len(nr_insc) in (8, 14) else "2"
    resposta = cliente.consultar_recibo(f"R1000/{tp_insc}/{nr_insc}")
    return {
        "url": cliente.url_base,
        "ambiente": cliente.ambiente,
        "simulacao": cliente.simulacao,
        "status_http": resposta.status_http,
        "corpo": resposta.corpo.decode("utf-8", errors="replace").strip()[:4000],
    }


def lote_como_dict(lote, reg: registro.Registro | None = None, com_eventos: bool = False) -> dict:
    dados = {
        "id": lote["id"],
        "ambiente": lote["ambiente"],
        "status": lote["status"],
        "protocolo": lote["protocolo"],
        "cd_resposta": lote["cd_resposta"],
        "descricao": lote["desc_resposta"],
        "ocorrencias": json.loads(lote["ocorrencias"] or "[]"),
        "criado_em": lote["criado_em"],
        "enviado_em": lote["enviado_em"],
        "consultado_em": lote["consultado_em"],
    }
    if com_eventos and reg is not None:
        dados["eventos"] = [
            {
                "id_evento": e["id_evento"],
                "tipo": e["tipo"],
                "status": e["status"],
                "recibo": e["recibo"],
                "origem": e["referencia_origem"],
                "ocorrencias": json.loads(e["ocorrencias"] or "[]"),
            }
            for e in reg.eventos(lote["id"])
        ]
    return dados
