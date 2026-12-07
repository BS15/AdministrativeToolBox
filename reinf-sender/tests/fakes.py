"""Sessão HTTP falsa: registra as chamadas e devolve respostas programadas."""

import os


class RespostaFalsa:
    def __init__(self, status_code, content=b""):
        self.status_code = status_code
        self.content = content


class SessaoFalsa:
    def __init__(self, *respostas):
        self.respostas = list(respostas)
        self.chamadas = []
        self.headers = {}

    def request(self, metodo, url, **kwargs):
        cert, chave = kwargs["cert"]
        # O cliente precisa entregar caminhos reais, que existem durante a chamada.
        assert os.path.exists(cert) and os.path.exists(chave)
        self.chamadas.append({"metodo": metodo, "url": url, **kwargs})
        resposta = self.respostas.pop(0)
        if isinstance(resposta, Exception):
            raise resposta
        return resposta
