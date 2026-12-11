"""Seleção de etapa com o registro: o mesmo ZIP pode ser enviado de novo na etapa seguinte."""

import pytest

from reinf_sender import operacoes, registro
from reinf_sender.assinatura import id_do_evento
from reinf_sender.entrada import EventoParaEnvio
from reinf_sender.transmissao import TransmissaoError


@pytest.fixture
def eventos(gerar_evento):
    tabela = EventoParaEnvio(gerar_evento(1).replace(b"evtFech", b"evtInfoContri"), "r1000.xml")
    periodico = EventoParaEnvio(gerar_evento(2).replace(b"evtFech", b"evtRetPJ"), "r4020.xml")
    fechamento = EventoParaEnvio(gerar_evento(3), "r4099.xml")
    return [fechamento, periodico, tabela]


@pytest.fixture
def reg(tmp_path):
    return registro.Registro(tmp_path / "reg.sqlite3")


def _registrar(reg, evento, status=None):
    id_evento = id_do_evento(evento.xml)
    lote = reg.criar_lote(
        ambiente=2, tp_insc="1", nr_insc="12345678", xml_enviado="<x/>",
        eventos=[{"id_evento": id_evento, "tipo": "R-0000", "xml_assinado": "<x/>",
                  "referencia_origem": evento.referencia_origem}],
    )
    if status:
        reg.atualizar_evento(lote, id_evento, status=status)


def _origens(selecionados):
    return [e.referencia_origem for e in selecionados]


def test_registro_vazio_escolhe_tabelas(eventos, reg):
    selecionados, aviso = operacoes.selecionar_por_etapa(eventos, False, reg)
    assert _origens(selecionados) == ["r1000.xml"]
    assert "já foram enviados" not in aviso


def test_mesmo_zip_avanca_para_a_etapa_seguinte(eventos, reg):
    _registrar(reg, eventos[2], registro.ACEITO)
    selecionados, aviso = operacoes.selecionar_por_etapa(eventos, False, reg)
    assert _origens(selecionados) == ["r4020.xml"]
    assert "1 evento(s) deste arquivo já foram enviados antes" in aviso

    _registrar(reg, eventos[1], registro.ACEITO)
    selecionados, _ = operacoes.selecionar_por_etapa(eventos, False, reg)
    assert _origens(selecionados) == ["r4099.xml"]


def test_nao_avanca_com_etapa_anterior_pendente(eventos, reg):
    _registrar(reg, eventos[2])  # PENDENTE
    with pytest.raises(TransmissaoError, match="aguardam a Receita"):
        operacoes.selecionar_por_etapa(eventos, False, reg)
    selecionados, _ = operacoes.selecionar_por_etapa(eventos, True, reg)
    assert _origens(selecionados) == ["r4020.xml", "r4099.xml"]


def test_avisa_rejeitado_de_etapa_anterior(eventos, reg):
    _registrar(reg, eventos[2], registro.REJEITADO)
    selecionados, aviso = operacoes.selecionar_por_etapa(eventos, False, reg)
    assert _origens(selecionados) == ["r4020.xml"]
    assert "rejeitados (r1000.xml)" in aviso


def test_tudo_ja_enviado(eventos, reg):
    for evento in eventos:
        _registrar(reg, evento, registro.ACEITO)
    with pytest.raises(TransmissaoError, match="Todos os 3 evento"):
        operacoes.selecionar_por_etapa(eventos, False, reg)


def test_xml_sem_id_segue_para_a_validacao(reg):
    sem_id = EventoParaEnvio(b"<Reinf><evtFech/></Reinf>", "x.xml")
    selecionados, _ = operacoes.selecionar_por_etapa([sem_id], False, reg)
    assert _origens(selecionados) == ["x.xml"]
