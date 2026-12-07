import base64
import http.client
import io
import json
import threading
import zipfile

import pytest

from reinf_sender import interface

from .conftest import SENHA_TESTE
from .fakes import RespostaFalsa, SessaoFalsa
from .respostas import resposta_envio


@pytest.fixture
def servidor(tmp_path):
    srv, estado = interface.criar_servidor(tmp_path)
    linha = threading.Thread(target=srv.serve_forever, daemon=True)
    linha.start()
    yield estado
    srv.shutdown()
    srv.server_close()
    estado.registro.fechar()


def _req(estado, metodo, caminho, corpo=None, *, cookie=True, host=None, origem=True, marcador=True):
    conexao = http.client.HTTPConnection(interface.HOST, estado.porta, timeout=10)
    cabecalhos = {"Host": host or f"{interface.HOST}:{estado.porta}"}
    if cookie:
        cabecalhos["Cookie"] = f"reinf_sessao={estado.cookie}"
    if metodo == "POST":
        cabecalhos["Content-Type"] = "application/json"
        if origem:
            cabecalhos["Origin"] = estado.origem
        if marcador:
            cabecalhos["X-Reinf-Sender"] = "1"
    dados = json.dumps(corpo or {}).encode() if metodo == "POST" else None
    conexao.request(metodo, caminho, body=dados, headers=cabecalhos)
    resposta = conexao.getresponse()
    conteudo = resposta.read()
    conexao.close()
    return resposta, conteudo


def _zip(*xmls):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as arquivo:
        for i, xml in enumerate(xmls):
            arquivo.writestr(f"evento{i}.xml", xml)
    return base64.b64encode(buffer.getvalue()).decode()


def test_escuta_so_no_loopback(servidor):
    assert interface.HOST == "127.0.0.1"


def test_entrada_troca_token_por_cookie(servidor):
    resposta, _ = _req(servidor, "GET", "/entrar?t=errado", cookie=False)
    assert resposta.status == 403
    resposta, _ = _req(servidor, "GET", f"/entrar?t={servidor.token_entrada}", cookie=False)
    assert resposta.status == 303
    cookie = resposta.getheader("Set-Cookie")
    assert servidor.cookie in cookie and "HttpOnly" in cookie and "SameSite=Strict" in cookie


def test_sem_cookie_nao_entra(servidor):
    assert _req(servidor, "GET", "/", cookie=False)[0].status == 401
    assert _req(servidor, "POST", "/api/estado", cookie=False)[0].status == 401


def test_host_estranho_bloqueado_dns_rebinding(servidor):
    assert _req(servidor, "GET", "/", host="evil.example:80")[0].status == 421


def test_post_de_outra_origem_bloqueado(servidor):
    assert _req(servidor, "POST", "/api/esquecer", origem=False)[0].status == 403
    assert _req(servidor, "POST", "/api/esquecer", marcador=False)[0].status == 403


def test_pagina_com_cabecalhos_de_seguranca(servidor):
    resposta, corpo = _req(servidor, "GET", "/")
    assert resposta.status == 200 and b"Envio EFD-Reinf" in corpo
    assert "script-src 'self'" in resposta.getheader("Content-Security-Policy")
    assert resposta.getheader("X-Content-Type-Options") == "nosniff"
    assert resposta.getheader("Cache-Control") == "no-store"
    assert _req(servidor, "GET", "/../reinf_sender/interface.py")[0].status == 404


def test_corpo_grande_demais(servidor):
    conexao = http.client.HTTPConnection(interface.HOST, servidor.porta, timeout=10)
    conexao.putrequest("POST", "/api/validar", skip_host=True)
    for nome, valor in {
        "Host": f"{interface.HOST}:{servidor.porta}", "Cookie": f"reinf_sessao={servidor.cookie}",
        "Origin": servidor.origem, "X-Reinf-Sender": "1", "Content-Type": "application/json",
        "Content-Length": str(interface.LIMITE_CORPO + 1),
    }.items():
        conexao.putheader(nome, valor)
    conexao.endheaders()
    assert conexao.getresponse().status == 413
    conexao.close()


def test_fluxo_certificado_validar_enviar(servidor, pfx_bytes, gerar_evento, monkeypatch):
    pfx = base64.b64encode(pfx_bytes).decode()
    resposta, corpo = _req(servidor, "POST", "/api/certificado", {"pfx": pfx, "senha": "errada"})
    assert resposta.status == 400 and "senha incorreta" in json.loads(corpo)["erro"]
    resposta, corpo = _req(servidor, "POST", "/api/certificado", {"pfx": pfx, "senha": SENHA_TESTE})
    assert resposta.status == 200 and json.loads(corpo)["certificado"]["cnpj"]

    zip_b64 = _zip(gerar_evento(1))
    resposta, corpo = _req(servidor, "POST", "/api/validar", {"zip": zip_b64, "nome": "m.zip", "ambiente": 2})
    assert resposta.status == 200
    assert json.loads(corpo)["eventos"][0]["ok"] is True

    resposta, corpo = _req(servidor, "POST", "/api/enviar", {"zip": zip_b64, "ambiente": 1})
    assert resposta.status == 400 and "PRODUCAO" in json.loads(corpo)["erro"]

    original = interface.ReinfCliente
    sessao = SessaoFalsa(RespostaFalsa(201, resposta_envio()))
    monkeypatch.setattr(interface, "ReinfCliente", lambda c, a, **kw: original(c, a, sessao=sessao))
    resposta, corpo = _req(servidor, "POST", "/api/enviar", {"zip": zip_b64, "nome": "m.zip", "ambiente": 2})
    assert resposta.status == 200
    assert json.loads(corpo)["lotes"][0]["status"] == "EM_PROCESSAMENTO"
    resposta, corpo = _req(servidor, "GET", "/api/lotes?lote=1")
    assert json.loads(corpo)["lotes"][0]["eventos"][0]["origem"] == "m.zip!evento0.xml"

    _req(servidor, "POST", "/api/esquecer")
    assert servidor.certificado is None
    resposta, _ = _req(servidor, "POST", "/api/testar", {"ambiente": 2})
    assert resposta.status == 409


def test_certificado_esquecido_por_inatividade(servidor, certificado, monkeypatch):
    servidor.certificado = certificado
    servidor.ultimo_uso -= interface.INATIVIDADE_SEGUNDOS + 1
    _, corpo = _req(servidor, "GET", "/api/estado")
    assert json.loads(corpo)["certificado"] is None


def test_zip_invalido(servidor, certificado):
    servidor.certificado = certificado
    resposta, corpo = _req(
        servidor, "POST", "/api/validar", {"zip": base64.b64encode(b"nao zip").decode(), "ambiente": 2}
    )
    assert resposta.status == 400 and "ZIP" in json.loads(corpo)["erro"]
