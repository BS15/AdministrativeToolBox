"""Interface local no navegador.

Um servidor HTTP mínimo (biblioteca padrão do Python) atende **só em
127.0.0.1**, numa porta aleatória, e abre o navegador nele. Nada fica
acessível pela rede. Proteções:

- endereço de escuta 127.0.0.1 (nunca 0.0.0.0); cabeçalho ``Host`` conferido
  (bloqueia DNS rebinding);
- porta aberta em modo exclusivo (Windows: ``SO_EXCLUSIVEADDRUSE``), para
  nenhum outro processo se ligar à mesma porta e interceptar o navegador;
- sessão: o navegador entra por um link com token aleatório (256 bits), trocado
  por um cookie ``HttpOnly; SameSite=Strict`` e por uma chave de API entregue no
  fragmento da URL (``/#chave``), que a página guarda no ``sessionStorage``.
  Cookies não separam portas (RFC 6265, 8.5): outro programa escutando em
  127.0.0.1 numa outra porta poderia receber o cookie. Por isso toda chamada à
  API exige também a chave no cabeçalho ``X-Reinf-Sender``, que fica isolada
  na origem exata (esquema, host e porta) desta interface;
- chamadas que alteram algo exigem POST com ``Origin`` igual ao próprio
  endereço (outro site aberto no navegador não consegue chamar a API);
- ``Content-Security-Policy`` restrita (sem scripts externos, sem inline,
  sem frames), ``no-store`` e ``nosniff``;
- corpo das requisições limitado; arquivos estáticos de uma lista fixa;
- o certificado (.pfx) e a senha ficam só na memória deste processo e são
  esquecidos ao clicar em "Esquecer", após 30 minutos sem uso (verificado a
  cada 30 segundos por uma linha de execução própria), ou ao fechar.

Modo simulação (``ambiente: "S"``): o cliente fala só com a ``ReceitaSimulada``
dentro do processo (sem rede) e os lotes vão para um registro separado.
"""

from __future__ import annotations

import base64
import binascii
import http.server
import io
import json
import logging
import secrets
import socket
import threading
import time
import webbrowser
from http import HTTPStatus
from importlib import resources
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from . import __version__, entrada, operacoes, registro, simulador, valores
from .certificado import CertificadoA1, CertificadoInvalidoError
from .cliente import ReinfCliente, ReinfErroComunicacao
from .transmissao import TransmissaoError

logger = logging.getLogger(__name__)

HOST = "127.0.0.1"
LIMITE_CORPO = 40 * 1024 * 1024  # ZIP em base64 + folga
LIMITE_PFX = 64 * 1024
INATIVIDADE_SEGUNDOS = 30 * 60
INTERVALO_VIGIA_SEGUNDOS = 30
CONFIRMACAO_PRODUCAO = "PRODUCAO"
SIMULACAO = "S"
ESTATICOS = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/estilo.css": ("estilo.css", "text/css; charset=utf-8"),
}
MENSAGEM_SEM_CHAVE = "Sessão inválida nesta aba. Abra o reinf-sender pelo link mostrado na janela do programa."
CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; "
    "form-action 'none'; frame-ancestors 'none'; base-uri 'none'"
)


class ErroApi(Exception):
    def __init__(self, mensagem: str, status: HTTPStatus = HTTPStatus.BAD_REQUEST):
        super().__init__(mensagem)
        self.status = status


class Estado:
    """Estado do processo: certificado em memória, registro e credenciais de sessão."""

    def __init__(self, pasta_dados: str | Path | None, ca_bundle: str | None = None):
        self.token_entrada = secrets.token_urlsafe(32)
        self.cookie = secrets.token_urlsafe(32)
        self.chave_api = secrets.token_urlsafe(32)
        self.encerrar = threading.Event()
        self.caminho_registro = registro.caminho_padrao(pasta_dados)
        self.registro = registro.Registro(self.caminho_registro)
        self.caminho_registro_simulacao = registro.caminho_padrao(pasta_dados, simulacao=True)
        self._registro_simulacao: registro.Registro | None = None
        self._receita: simulador.ReceitaSimulada | None = None
        self.ca_bundle = ca_bundle
        self.certificado: CertificadoA1 | None = None
        self.ultimo_uso = time.monotonic()
        self.trava = threading.Lock()
        self.porta = 0

    @property
    def origem(self) -> str:
        return f"http://{HOST}:{self.porta}"

    def esquecer_se_ocioso(self) -> None:
        if self.certificado and time.monotonic() - self.ultimo_uso > INATIVIDADE_SEGUNDOS:
            self.certificado = None
            logger.info("Certificado esquecido após %s minutos sem uso.", INATIVIDADE_SEGUNDOS // 60)

    def vigiar_inatividade(self, intervalo: float = INTERVALO_VIGIA_SEGUNDOS) -> None:
        """Esquece o certificado ocioso mesmo que ninguém mais use a interface."""
        while not self.encerrar.wait(intervalo):
            with self.trava:
                self.esquecer_se_ocioso()

    @property
    def registro_simulacao(self) -> registro.Registro:
        if self._registro_simulacao is None:
            self._registro_simulacao = registro.Registro(self.caminho_registro_simulacao)
        return self._registro_simulacao

    @property
    def receita(self) -> simulador.ReceitaSimulada:
        if self._receita is None:
            self._receita = simulador.ReceitaSimulada(
                simulador.caminho_estado_receita(self.caminho_registro_simulacao)
            )
        return self._receita

    def registro_de(self, modo: int | str) -> registro.Registro:
        return self.registro_simulacao if modo == SIMULACAO else self.registro

    def cliente(self, modo: int | str) -> ReinfCliente:
        if self.certificado is None:
            raise ErroApi("Carregue o certificado primeiro.", HTTPStatus.CONFLICT)
        if modo == SIMULACAO:
            return ReinfCliente(self.certificado, 2, receita_simulada=self.receita)
        return ReinfCliente(self.certificado, modo, ca_bundle=self.ca_bundle)

    def fechar(self) -> None:
        self.registro.fechar()
        if self._registro_simulacao is not None:
            self._registro_simulacao.fechar()


# ------------------------------------------------------------------ API
def _ambiente(dados: dict) -> int | str:
    """1 (produção), 2 (produção restrita) ou ``"S"`` (simulação)."""
    if str(dados.get("ambiente", "")).strip().upper() == SIMULACAO:
        return SIMULACAO
    try:
        ambiente = int(dados.get("ambiente", 2))
    except (TypeError, ValueError) as exc:
        raise ErroApi("Ambiente inválido.") from exc
    if ambiente not in (1, 2):
        raise ErroApi("Ambiente inválido.")
    return ambiente


def _b64(dados: dict, campo: str, limite: int) -> bytes:
    try:
        conteudo = base64.b64decode(str(dados.get(campo, "")), validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ErroApi("Arquivo corrompido no envio.") from exc
    if not conteudo:
        raise ErroApi("Arquivo vazio.")
    if len(conteudo) > limite:
        raise ErroApi("Arquivo grande demais.")
    return conteudo


def _eventos(estado: Estado, dados: dict):
    nome = Path(str(dados.get("nome") or "eventos.zip")).name
    conteudo = _b64(dados, "zip", LIMITE_CORPO)
    reg = estado.registro_de(_ambiente(dados))
    try:
        eventos = entrada.ler_zip(io.BytesIO(conteudo), nome)
        return operacoes.selecionar_por_etapa(
            eventos, bool(dados.get("tudo")), reg,
            retificar=bool(dados.get("retificar")), fechar_com_rejeicoes=bool(dados.get("fechar_com_rejeicoes")),
        )
    except (ValueError, TransmissaoError) as exc:
        raise ErroApi(str(exc)) from exc


def api_estado(estado: Estado, _dados: dict) -> dict:
    return {
        "versao": __version__,
        "certificado": estado.certificado.resumo() if estado.certificado else None,
        "registro": str(estado.caminho_registro),
        "registro_simulacao": str(estado.caminho_registro_simulacao),
    }


def api_certificado(estado: Estado, dados: dict) -> dict:
    pfx = _b64(dados, "pfx", LIMITE_PFX)
    try:
        cert = CertificadoA1.de_bytes(pfx, str(dados.get("senha", "")))
    except CertificadoInvalidoError as exc:
        raise ErroApi(str(exc)) from exc
    if not cert.esta_valido():
        raise ErroApi(f"Certificado fora da validade ({cert.valido_ate:%d/%m/%Y}).")
    estado.certificado = cert
    return {"certificado": cert.resumo()}


def api_certificado_teste(estado: Estado, _dados: dict) -> dict:
    """Gera e carrega na memória um certificado autoassinado de teste (só serve no modo simulação)."""
    senha = secrets.token_urlsafe(16)
    estado.certificado = CertificadoA1.de_bytes(simulador.gerar_certificado_teste(senha=senha), senha)
    return {"certificado": estado.certificado.resumo()}


def api_esquecer(estado: Estado, _dados: dict) -> dict:
    estado.certificado = None
    return {"certificado": None}


def api_testar(estado: Estado, dados: dict) -> dict:
    cliente = estado.cliente(_ambiente(dados))
    nr_insc = "".join(ch for ch in str(dados.get("nr_insc") or "") if ch.isalnum()).upper()
    return operacoes.testar_conexao(cliente, estado.certificado, nr_insc or None)


def api_validar(estado: Estado, dados: dict) -> dict:
    eventos, aviso = _eventos(estado, dados)
    return {
        "aviso": aviso,
        "eventos": operacoes.validar(eventos, estado.cliente(_ambiente(dados))),
        "valores": valores.conferencia((e.xml, e.referencia_origem) for e in eventos),
    }


def api_enviar(estado: Estado, dados: dict) -> dict:
    ambiente = _ambiente(dados)
    confirmado = str(dados.get("confirmacao", "")).strip().upper() == CONFIRMACAO_PRODUCAO
    if ambiente == 1 and not confirmado:
        raise ErroApi(f"Para enviar à PRODUÇÃO digite {CONFIRMACAO_PRODUCAO} na confirmação.")
    eventos, aviso = _eventos(estado, dados)
    reg = estado.registro_de(ambiente)
    ids = operacoes.enviar(eventos, estado.cliente(ambiente), reg, confirmar_producao=confirmado)
    return {"aviso": aviso, "simulacao": ambiente == SIMULACAO,
            "lotes": [operacoes.lote_como_dict(reg.lote(i)) for i in ids]}


def api_consultar(estado: Estado, dados: dict) -> dict:
    ambiente = _ambiente(dados)
    reg = estado.registro_de(ambiente)
    lote_id = dados.get("lote")
    ids = operacoes.consultar(estado.cliente(ambiente), reg, int(lote_id) if lote_id else None)
    return {"lotes": [operacoes.lote_como_dict(reg.lote(i), reg, True) for i in ids]}


def api_lotes(estado: Estado, dados: dict) -> dict:
    reg = estado.registro_de(_ambiente(dados))
    if dados.get("lote"):
        lote = reg.lote(int(dados["lote"]))
        if lote is None:
            raise ErroApi("Lote não encontrado.", HTTPStatus.NOT_FOUND)
        return {"lotes": [operacoes.lote_como_dict(lote, reg, True)]}
    return {"lotes": [operacoes.lote_como_dict(lote) for lote in reversed(reg.lotes())]}


def api_comprovante(estado: Estado, dados: dict) -> dict:
    """Recibos e valores de um lote, para o comprovante imprimível."""
    ambiente = _ambiente(dados)
    reg = estado.registro_de(ambiente)
    try:
        lote = reg.lote(int(dados.get("lote")))
    except (TypeError, ValueError) as exc:
        raise ErroApi("Lote inválido.") from exc
    if lote is None:
        raise ErroApi("Lote não encontrado.", HTTPStatus.NOT_FOUND)
    return valores.comprovante(lote, reg.eventos(lote["id"]), simulacao=ambiente == SIMULACAO)


ROTAS = {
    "/api/estado": api_estado,
    "/api/certificado": api_certificado,
    "/api/certificado-teste": api_certificado_teste,
    "/api/esquecer": api_esquecer,
    "/api/testar": api_testar,
    "/api/validar": api_validar,
    "/api/enviar": api_enviar,
    "/api/consultar": api_consultar,
    "/api/lotes": api_lotes,
    "/api/comprovante": api_comprovante,
}
ROTAS_LEITURA = {"/api/estado", "/api/lotes", "/api/comprovante"}


# --------------------------------------------------------------- servidor
def _igual(recebido: str, esperado: str) -> bool:
    """Comparação em tempo constante; aceita qualquer texto vindo do cliente (sem erro 500)."""
    return secrets.compare_digest(recebido.encode("utf-8", "surrogateescape"), esperado.encode())


def criar_handler(estado: Estado):
    class Handler(http.server.BaseHTTPRequestHandler):
        server_version = "reinf-sender"
        sys_version = ""

        def log_message(self, formato, *args):  # sem corpo, sem cookies, sem senhas no log
            logger.info("%s %s", self.command, urlsplit(self.path).path)

        # ---------------------------------------------------------- utilidades
        def _cabecalhos_seguranca(self) -> None:
            self.send_header("Content-Security-Policy", CSP)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Cross-Origin-Resource-Policy", "same-origin")

        def _responder(self, status: HTTPStatus, corpo: bytes, tipo: str, extras: dict | None = None) -> None:
            self.send_response(status)
            self.send_header("Content-Type", tipo)
            self.send_header("Content-Length", str(len(corpo)))
            self._cabecalhos_seguranca()
            for nome, valor in (extras or {}).items():
                self.send_header(nome, valor)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(corpo)

        def _json(self, status: HTTPStatus, dados: dict) -> None:
            self._responder(status, json.dumps(dados, ensure_ascii=False).encode(), "application/json; charset=utf-8")

        def _host_valido(self) -> bool:
            return self.headers.get("Host", "") == f"{HOST}:{estado.porta}"

        def _sessao_valida(self) -> bool:
            for parte in self.headers.get("Cookie", "").split(";"):
                nome, _, valor = parte.strip().partition("=")
                if nome == "reinf_sessao" and _igual(valor, estado.cookie):
                    return True
            return False

        def _chave_api_valida(self) -> bool:
            return _igual(self.headers.get("X-Reinf-Sender", ""), estado.chave_api)

        # -------------------------------------------------------------- GET
        def do_GET(self):
            if not self._host_valido():
                return self._responder(HTTPStatus.MISDIRECTED_REQUEST, b"", "text/plain")
            url = urlsplit(self.path)
            if url.path == "/entrar":
                token = parse_qs(url.query).get("t", [""])[0]
                if not _igual(token, estado.token_entrada):
                    return self._responder(HTTPStatus.FORBIDDEN, "Link inválido.".encode(), "text/plain; charset=utf-8")
                cookie = f"reinf_sessao={estado.cookie}; HttpOnly; SameSite=Strict; Path=/"
                # A chave de API vai no fragmento: não é enviada ao servidor de novo nem a outras portas.
                extras = {"Location": f"/#{estado.chave_api}", "Set-Cookie": cookie}
                return self._responder(HTTPStatus.SEE_OTHER, b"", "text/plain", extras)
            if not self._sessao_valida():
                mensagem = "Sessão inválida. Feche esta aba e abra o reinf-sender de novo.".encode()
                return self._responder(HTTPStatus.UNAUTHORIZED, mensagem, "text/plain; charset=utf-8")
            if url.path in ESTATICOS:
                arquivo, tipo = ESTATICOS[url.path]
                corpo = resources.files("reinf_sender").joinpath("web", arquivo).read_bytes()
                return self._responder(HTTPStatus.OK, corpo, tipo)
            if url.path in ROTAS_LEITURA:
                if not self._chave_api_valida():
                    return self._json(HTTPStatus.FORBIDDEN, {"erro": MENSAGEM_SEM_CHAVE})
                dados = {chave: lista[0] for chave, lista in parse_qs(url.query).items()}
                return self._executar(url.path, dados)
            return self._responder(HTTPStatus.NOT_FOUND, b"", "text/plain")

        # ------------------------------------------------------------- POST
        def do_POST(self):
            if not self._host_valido():
                return self._responder(HTTPStatus.MISDIRECTED_REQUEST, b"", "text/plain")
            if not self._sessao_valida():
                return self._json(HTTPStatus.UNAUTHORIZED, {"erro": "Sessão inválida."})
            if not self._chave_api_valida() or self.headers.get("Origin") != estado.origem:
                return self._json(HTTPStatus.FORBIDDEN, {"erro": MENSAGEM_SEM_CHAVE})
            caminho = urlsplit(self.path).path
            if caminho not in ROTAS:
                return self._json(HTTPStatus.NOT_FOUND, {"erro": "Rota inexistente."})
            try:
                tamanho = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                tamanho = -1
            if not 0 <= tamanho <= LIMITE_CORPO:
                return self._json(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {"erro": "Envio grande demais."})
            if not self.headers.get("Content-Type", "").startswith("application/json"):
                return self._json(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, {"erro": "Use JSON."})
            try:
                dados = json.loads(self.rfile.read(tamanho) or b"{}")
            except json.JSONDecodeError:
                return self._json(HTTPStatus.BAD_REQUEST, {"erro": "JSON inválido."})
            if not isinstance(dados, dict):
                return self._json(HTTPStatus.BAD_REQUEST, {"erro": "JSON inválido."})
            return self._executar(caminho, dados)

        def do_HEAD(self):
            return self._responder(HTTPStatus.METHOD_NOT_ALLOWED, b"", "text/plain")

        def _executar(self, caminho: str, dados: dict) -> None:
            with estado.trava:
                estado.esquecer_se_ocioso()
                estado.ultimo_uso = time.monotonic()
                try:
                    resultado = ROTAS[caminho](estado, dados)
                except ErroApi as exc:
                    return self._json(exc.status, {"erro": str(exc)})
                except (TransmissaoError, ReinfErroComunicacao, ValueError) as exc:
                    return self._json(HTTPStatus.UNPROCESSABLE_ENTITY, {"erro": str(exc)})
                except Exception:
                    logger.exception("Erro inesperado em %s", caminho)
                    mensagem = "Erro inesperado; veja a janela do programa."
                    return self._json(HTTPStatus.INTERNAL_SERVER_ERROR, {"erro": mensagem})
            return self._json(HTTPStatus.OK, resultado)

    return Handler


class ServidorLocal(http.server.ThreadingHTTPServer):
    """Servidor só de loopback, com a porta em uso exclusivo.

    ``HTTPServer`` liga ``SO_REUSEADDR`` por padrão; no Windows isso não protege a
    porta. ``SO_EXCLUSIVEADDRUSE`` impede que outro processo se ligue a ela.
    """

    allow_reuse_address = False
    daemon_threads = True

    def server_bind(self):
        exclusivo = getattr(socket, "SO_EXCLUSIVEADDRUSE", None)
        if exclusivo is not None:
            self.socket.setsockopt(socket.SOL_SOCKET, exclusivo, 1)
        super().server_bind()


def criar_servidor(pasta_dados=None, ca_bundle=None) -> tuple[ServidorLocal, Estado]:
    estado = Estado(pasta_dados, ca_bundle)
    servidor = ServidorLocal((HOST, 0), criar_handler(estado))
    estado.porta = servidor.server_address[1]
    threading.Thread(target=estado.vigiar_inatividade, name="vigia-certificado", daemon=True).start()
    return servidor, estado


def iniciar(pasta_dados=None, abrir_navegador: bool = True) -> None:
    import os

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    servidor, estado = criar_servidor(pasta_dados, os.environ.get("REINF_CA_BUNDLE") or None)
    link = f"{estado.origem}/entrar?t={estado.token_entrada}"
    print(f"reinf-sender {__version__}", flush=True)
    print(f"Interface aberta só neste computador: {estado.origem}")
    print(f"Registro de envios: {estado.caminho_registro}")
    print("Se o navegador não abrir, copie este link (é pessoal, não compartilhe):")
    print(link)
    print("Para encerrar, feche esta janela (ou Ctrl+C).", flush=True)
    if abrir_navegador:
        webbrowser.open(link)
    try:
        servidor.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        estado.encerrar.set()
        estado.certificado = None
        servidor.server_close()
        estado.fechar()
