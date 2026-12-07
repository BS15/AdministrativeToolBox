import zipfile

import pytest

from reinf_sender import __main__ as cli
from reinf_sender import entrada

from .conftest import CNPJ_TESTE, SENHA_TESTE
from .fakes import RespostaFalsa, SessaoFalsa
from .respostas import resposta_envio


@pytest.fixture
def ambiente_cli(tmp_path, pfx_bytes, monkeypatch):
    caminho = tmp_path / "a1.pfx"
    caminho.write_bytes(pfx_bytes)
    monkeypatch.setenv("REINF_CERT_PATH", str(caminho))
    monkeypatch.setenv("REINF_CERT_SENHA", SENHA_TESTE)
    monkeypatch.delenv("REINF_TP_AMB", raising=False)
    monkeypatch.setenv("REINF_PASTA_DADOS", str(tmp_path / "dados"))
    monkeypatch.chdir(tmp_path)
    return tmp_path


@pytest.fixture
def zip_eventos(ambiente_cli, gerar_evento):
    caminho = ambiente_cli / "efd_reinf.zip"
    with zipfile.ZipFile(caminho, "w") as arquivo:
        arquivo.writestr("R-4099_fechamento.xml", gerar_evento(9))
        arquivo.writestr("leia-me.txt", "ignorado")
    return caminho


def test_certificado(ambiente_cli, capsys):
    assert cli.main(["certificado"]) == 0
    assert CNPJ_TESTE in capsys.readouterr().out


def test_validar_nao_envia(zip_eventos, capsys):
    assert cli.main(["validar", str(zip_eventos)]) == 0
    saida = capsys.readouterr().out
    assert "OK    R-4099" in saida and "Nada foi enviado" in saida


def test_enviar_e_listar(zip_eventos, monkeypatch, capsys):
    sessao = SessaoFalsa(RespostaFalsa(201, resposta_envio()))
    original = cli.ReinfCliente
    monkeypatch.setattr(cli, "ReinfCliente", lambda cert, amb, **kw: original(cert, amb, sessao=sessao))
    assert cli.main(["enviar", str(zip_eventos)]) == 0
    assert sessao.chamadas[0]["url"].startswith("https://pre-reinf.")
    assert cli.main(["listar", "--lote", "1"]) == 0
    saida = capsys.readouterr().out
    assert "EM_PROCESSAMENTO" in saida and "efd_reinf.zip!R-4099_fechamento.xml" in saida


def test_producao_exige_flag(zip_eventos, capsys):
    assert cli.main(["enviar", str(zip_eventos), "--ambiente", "1"]) == 2
    assert "--confirmar-producao" in capsys.readouterr().err


def test_senha_errada(ambiente_cli, monkeypatch, capsys):
    monkeypatch.setenv("REINF_CERT_SENHA", "errada")
    assert cli.main(["certificado"]) == 2
    assert "senha incorreta" in capsys.readouterr().err


def test_etapas_tabela_periodico_fechamento(gerar_evento):
    fechamento = entrada.EventoParaEnvio(gerar_evento(1), "r4099.xml")
    periodico = entrada.EventoParaEnvio(gerar_evento(2).replace(b"evtFech", b"evtRetPJ"), "r4020.xml")
    tabela = entrada.EventoParaEnvio(gerar_evento(3).replace(b"evtFech", b"evtInfoContri"), "r1000.xml")
    ordenados = entrada.ordenar_por_etapa([fechamento, periodico, tabela])
    assert [e.referencia_origem for e in ordenados] == ["r1000.xml", "r4020.xml", "r4099.xml"]
    assert entrada.contribuinte(ordenados) == ("1", CNPJ_TESTE[:8])


def test_envia_so_a_primeira_etapa_sem_tudo(ambiente_cli, gerar_evento, capsys):
    pasta = ambiente_cli / "eventos"
    pasta.mkdir()
    (pasta / "a_fechamento.xml").write_bytes(gerar_evento(1))
    (pasta / "b_r1000.xml").write_bytes(gerar_evento(2).replace(b"evtFech", b"evtInfoContri"))
    args = cli.criar_parser().parse_args(["validar", str(pasta)])
    selecionados = cli._eventos_selecionados(args)
    assert [e.referencia_origem for e in selecionados] == ["b_r1000.xml"]
    assert "ficam para depois" in capsys.readouterr().out
    args = cli.criar_parser().parse_args(["validar", str(pasta), "--tudo"])
    assert len(cli._eventos_selecionados(args)) == 2
