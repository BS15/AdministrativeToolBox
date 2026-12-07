"""Respostas da Receita no formato do retornoLoteEventosAssincrono-v1_00_00.xsd, para os testes."""

NS = "http://www.reinf.esocial.gov.br/schemas/retornoLoteEventosAssincrono/v1_00_00"
NS_R9005 = "http://www.reinf.esocial.gov.br/schemas/evtRet/v2_01_02"


def resposta_envio(protocolo="2.202612.1234567", cd=1, desc="Lote recebido com sucesso.", ocorrencias=""):
    recepcao = (
        f"<dadosRecepcaoLote><dhRecepcao>2026-12-07T10:00:00</dhRecepcao>"
        f"<versaoAplicativoRecepcao>1.0</versaoAplicativoRecepcao><protocoloEnvio>{protocolo}</protocoloEnvio>"
        f"</dadosRecepcaoLote>"
        if protocolo
        else ""
    )
    return (
        f'<?xml version="1.0" encoding="UTF-8"?><Reinf xmlns="{NS}"><retornoLoteEventosAssincrono>'
        f"<ideContribuinte><tpInsc>1</tpInsc><nrInsc>12345678</nrInsc></ideContribuinte>"
        f"<status><cdResposta>{cd}</cdResposta><descResposta>{desc}</descResposta>{ocorrencias}</status>"
        f"{recepcao}</retornoLoteEventosAssincrono></Reinf>"
    ).encode()


def _retorno_evento(id_evento, cd_retorno, recibo, ocorrencia):
    regs = (
        "<regOcorrs><tpOcorr>1</tpOcorr><localErroAviso>/Reinf/evtFech/ideContri</localErroAviso>"
        "<codResp>MS1050</codResp><dscResp>Contribuinte sem R-1000 vigente.</dscResp></regOcorrs>"
        if ocorrencia
        else ""
    )
    return (
        f'<evento Id="{id_evento}"><retornoEvento><Reinf xmlns="{NS_R9005}"><evtRet id="R{id_evento[1:]}">'
        f"<ideContri><tpInsc>1</tpInsc><nrInsc>12345678</nrInsc></ideContri>"
        f"<ideRecRetorno><ideStatus><cdRetorno>{cd_retorno}</cdRetorno>"
        f"<descRetorno>{'ERRO' if cd_retorno else 'SUCESSO'}</descRetorno>{regs}</ideStatus></ideRecRetorno>"
        f"<infoRecEv><nrRecArqBase>{recibo}</nrRecArqBase><nrProtLote>2.202612.1234567</nrProtLote>"
        f"<dhRecepcao>2026-12-07T10:00:00</dhRecepcao><dhProcess>2026-12-07T10:01:00</dhProcess>"
        f"<tpEv>R-4099</tpEv><idEv>{id_evento}</idEv><hash>abc123</hash></infoRecEv>"
        f"</evtRet></Reinf></retornoEvento></evento>"
    )


def resposta_consulta(eventos, cd=2, desc="Lote processado."):
    """``eventos``: lista de (id_evento, cd_retorno, recibo, com_ocorrencia)."""
    corpo = "".join(_retorno_evento(*evento) for evento in eventos)
    return (
        f'<?xml version="1.0" encoding="UTF-8"?><Reinf xmlns="{NS}"><retornoLoteEventosAssincrono>'
        f"<ideContribuinte><tpInsc>1</tpInsc><nrInsc>12345678</nrInsc></ideContribuinte>"
        f"<status><cdResposta>{cd}</cdResposta><descResposta>{desc}</descResposta></status>"
        f"<retornoEventos>{corpo}</retornoEventos></retornoLoteEventosAssincrono></Reinf>"
    ).encode()
