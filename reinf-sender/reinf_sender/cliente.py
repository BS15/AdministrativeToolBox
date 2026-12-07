"""Cliente HTTPS (mTLS) dos webservices REST da EFD-Reinf.

Toda a comunicação parte daqui para a Receita (saída na porta 443); a Receita
nunca chama de volta. Não há servidor público, IP fixo nem porta aberta.

Endpoints (Manual do Desenvolvedor v2.8):

- envio de lote:   ``POST {base}/recepcao/lotes``
- consulta lote:   ``GET  {base}/consulta/lotes/{protocolo}``
- consulta recibo: ``GET  {base}/consulta/reciboevento/{evento}/{parametros}``
"""

from __future__ import annotations

from dataclasses import dataclass

import requests

from .certificado import CertificadoA1
from .retorno import RetornoInvalidoError, RetornoLote, ler_retorno_lote

URL_BASE = {
    1: "https://reinf.receita.economia.gov.br",  # produção
    2: "https://pre-reinf.receita.economia.gov.br",  # produção restrita (testes)
}

TIMEOUT_PADRAO = (15, 120)  # (conexão, leitura) em segundos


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
    """Cliente para um ambiente (1 = produção, 2 = produção restrita)."""

    def __init__(
        self,
        certificado: CertificadoA1,
        ambiente: int | str = 2,
        *,
        ca_bundle: str | None = None,
        timeout: tuple[int, int] = TIMEOUT_PADRAO,
        sessao: requests.Session | None = None,
    ):
        ambiente = int(ambiente)
        if ambiente not in URL_BASE:
            raise ValueError("Ambiente deve ser 1 (produção) ou 2 (produção restrita).")
        self.certificado = certificado
        self.ambiente = ambiente
        self.url_base = URL_BASE[ambiente]
        self.verify: str | bool = ca_bundle or True
        self.timeout = timeout
        self.sessao = sessao or requests.Session()
        self.sessao.headers.setdefault("User-Agent", "reinf-envio/1.0")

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
        with self.certificado.arquivos_pem_temporarios() as (cert, chave):
            try:
                return self.sessao.request(
                    metodo, url, cert=(cert, chave), verify=self.verify, timeout=self.timeout, **kwargs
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
