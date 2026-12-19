"""Cliente HTTPS (mTLS) dos webservices REST da EFD-Reinf.

Toda a comunicação parte daqui para a Receita (saída na porta 443); a Receita
nunca chama de volta. Não há servidor público, IP fixo nem porta aberta.

Endpoints (Manual do Desenvolvedor v2.8):

- envio de lote:   ``POST {base}/recepcao/lotes``
- consulta lote:   ``GET  {base}/consulta/lotes/{protocolo}``
- consulta recibo: ``GET  {base}/consulta/reciboevento/{evento}/{parametros}``

No modo simulação (``receita_simulada``) o mesmo cliente atende tudo dentro do
processo, pela ``ReceitaSimulada``: nenhuma conexão de rede é aberta.
"""

from __future__ import annotations

import ssl
from dataclasses import dataclass
from typing import TYPE_CHECKING

import requests
from requests.adapters import HTTPAdapter

from .certificado import CertificadoA1
from .retorno import RetornoInvalidoError, RetornoLote, ler_retorno_lote

if TYPE_CHECKING:
    from .simulador import ReceitaSimulada

URL_BASE = {
    1: "https://reinf.receita.economia.gov.br",  # produção
    2: "https://pre-reinf.receita.economia.gov.br",  # produção restrita (testes)
}

TIMEOUT_PADRAO = (15, 120)  # (conexão, leitura) em segundos


class _AdaptadorMtls(HTTPAdapter):
    """Adaptador HTTPS que usa um ``SSLContext`` já carregado com o certificado do cliente."""

    def __init__(self, contexto: ssl.SSLContext, **kwargs):
        self._contexto = contexto
        super().__init__(**kwargs)

    def init_poolmanager(self, *args, **kwargs):
        kwargs["ssl_context"] = self._contexto
        return super().init_poolmanager(*args, **kwargs)

    def proxy_manager_for(self, *args, **kwargs):
        kwargs["ssl_context"] = self._contexto
        return super().proxy_manager_for(*args, **kwargs)


class ReinfErroComunicacao(RuntimeError):
    """Falha de rede/TLS ou resposta HTTP inesperada."""

    def __init__(self, mensagem: str, status_http: int | None = None, corpo: bytes = b""):
        super().__init__(mensagem)
        self.status_http = status_http
        self.corpo = corpo


class ReinfCertificadoRecusado(ReinfErroComunicacao):
    """HTTP 495/496: certificado do cliente vencido, revogado ou não confiável."""


class ReinfTenteMaisTarde(ReinfErroComunicacao):
    """HTTP 429/500/503: limite de requisições ou indisponibilidade; repetir depois."""


@dataclass(frozen=True)
class RespostaHttp:
    status_http: int
    corpo: bytes
    retorno: RetornoLote | None = None


class ReinfCliente:
    """Cliente para um ambiente (1 = produção, 2 = produção restrita) ou para a Receita simulada."""

    def __init__(
        self,
        certificado: CertificadoA1,
        ambiente: int | str = 2,
        *,
        ca_bundle: str | None = None,
        timeout: tuple[int, int] = TIMEOUT_PADRAO,
        sessao: requests.Session | None = None,
        receita_simulada: ReceitaSimulada | None = None,
    ):
        ambiente = int(ambiente)
        if ambiente not in URL_BASE:
            raise ValueError("Ambiente deve ser 1 (produção) ou 2 (produção restrita).")
        self.certificado = certificado
        self.ambiente = ambiente
        self.simulacao = receita_simulada is not None
        self.verify: str | bool = ca_bundle or True
        self.timeout = timeout
        if self.simulacao:
            from .simulador import URL_SIMULACAO, sessao_simulada

            if ambiente != 2:
                raise ValueError("O modo simulação usa só eventos de teste (tpAmb=2).")
            self.url_base = URL_SIMULACAO
            self.sessao = sessao_simulada(receita_simulada)
            self.sessao.headers.setdefault("User-Agent", "reinf-sender/1.0 (simulacao)")
            return
        if certificado.eh_teste:
            raise ValueError(
                "Este é o certificado de TESTE do modo simulação: a Receita não o aceita. "
                "Use o modo simulação ou carregue o certificado A1 do órgão."
            )
        self.url_base = URL_BASE[ambiente]
        if sessao is None:
            sessao = requests.Session()
            # Só os dois hosts oficiais recebem o certificado; qualquer outro destino usaria
            # o adaptador padrão, sem certificado de cliente.
            sessao.mount(self.url_base + "/", _AdaptadorMtls(certificado.contexto_ssl(ca_bundle)))
        self.sessao = sessao
        self.sessao.headers.setdefault("User-Agent", "reinf-sender/1.0")

    # --------------------------------------------------------------- operações
    def enviar_lote(self, xml_lote: bytes) -> RespostaHttp:
        """Envia um lote. 201 = recebido (ver ``retorno.protocolo``); 422 = recusado (ver ocorrências)."""
        resposta = self._requisitar(
            "POST",
            f"{self.url_base}/recepcao/lotes",
            data=xml_lote,
            headers={"Content-Type": "application/xml; charset=utf-8"},
        )
        return self._interpretar(resposta, esperados=(201, 422))

    def consultar_lote(self, protocolo: str) -> RespostaHttp:
        """Consulta o processamento de um lote pelo protocolo devolvido no envio."""
        resposta = self._requisitar("GET", f"{self.url_base}/consulta/lotes/{protocolo}")
        return self._interpretar(resposta, esperados=(200, 404, 422))

    def consultar_recibo(self, caminho: str) -> RespostaHttp:
        """Consulta de recibos, ex. ``R1000/1/12345678`` (Swagger em pre-reinf ``/consulta/swagger``)."""
        resposta = self._requisitar("GET", f"{self.url_base}/consulta/reciboevento/{caminho.strip('/')}")
        self._levantar_se_erro(resposta, esperados=(200, 404, 422))
        return RespostaHttp(status_http=resposta.status_code, corpo=resposta.content)

    # ----------------------------------------------------------------- interno
    def _requisitar(self, metodo: str, url: str, **kwargs) -> requests.Response:
        if not url.startswith(self.url_base + "/"):  # defesa: nunca falar com outro host
            raise ReinfErroComunicacao(f"Destino fora dos endereços da Receita: {url}")
        try:
            return self.sessao.request(
                metodo, url, verify=self.verify, timeout=self.timeout, allow_redirects=False, **kwargs
            )
        except requests.exceptions.SSLError as exc:
            raise ReinfErroComunicacao(
                "Falha TLS ao conectar à Receita. Verifique o certificado A1 e, se o erro for de "
                f"confiança no servidor, configure REINF_CA_BUNDLE com a cadeia ICP-Brasil. Detalhe: {exc}"
            ) from exc
        except requests.exceptions.RequestException as exc:
            raise ReinfErroComunicacao(f"Falha de rede ao conectar à Receita: {exc}") from exc

    @staticmethod
    def _levantar_se_erro(resposta: requests.Response, esperados: tuple[int, ...]) -> None:
        status = resposta.status_code
        if status in esperados:
            return
        if status in (495, 496):
            raise ReinfCertificadoRecusado(
                f"Receita recusou o certificado (HTTP {status}): vencido, revogado ou não aceito.",
                status,
                resposta.content,
            )
        if status in (429, 500, 503):
            raise ReinfTenteMaisTarde(
                f"Receita pediu para tentar mais tarde (HTTP {status}).", status, resposta.content
            )
        raise ReinfErroComunicacao(f"Resposta HTTP inesperada da Receita: {status}.", status, resposta.content)

    def _interpretar(self, resposta: requests.Response, esperados: tuple[int, ...]) -> RespostaHttp:
        self._levantar_se_erro(resposta, esperados)
        retorno = None
        if resposta.content:
            try:
                retorno = ler_retorno_lote(resposta.content)
            except RetornoInvalidoError:
                retorno = None
        return RespostaHttp(status_http=resposta.status_code, corpo=resposta.content, retorno=retorno)
