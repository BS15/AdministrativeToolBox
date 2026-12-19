"""Modo simulação: certificado de teste e uma Receita simulada, sem nenhuma conexão de rede.

Serve para testar o fluxo inteiro (ZIP → assinatura → XSD → lote → envio → consulta →
recibos) e para demonstrá-lo sem um certificado ICP-Brasil. Garantias:

- o cliente simulado fala com ``URL_SIMULACAO``, num domínio ``.invalid`` (RFC 6761,
  nunca resolve em DNS), e a sessão HTTP só tem o adaptador desta classe montado
  para esse endereço: a "requisição" é atendida dentro do próprio processo, sem socket;
- o certificado de teste leva a marca ``MARCA_TESTE`` no campo O do titular, e o
  ``ReinfCliente`` real (produção restrita ou produção) recusa esse certificado;
- os lotes simulados vão para um registro separado (``reinf-simulacao.sqlite3``), para
  nunca se misturarem aos recibos reais nem bloquearem o reenvio real de um evento.

O que a Receita simulada confere: assinatura de cada evento (digest e RSA-SHA256), XSD
do lote e dos eventos, ``tpAmb``, contribuinte do evento igual ao do lote, R-1000
vigente no período, evento repetido para o mesmo beneficiário/período, período já
fechado, ``fechRet`` do R-4099 e ``dtFG`` dentro do período. As demais regras de
negócio da Receita (centenas) não são reproduzidas: só a produção restrita as prova.
Códigos de ocorrência começam com ``SIM-`` para não serem confundidos com os da Receita, e os
recibos fictícios têm ``-99-9999-`` no meio (``N-99-9999-AAMM-N``), no formato que o XSD exige.
"""

from __future__ import annotations

import contextlib
import json
import os
import tempfile
import threading
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit
from xml.sax.saxutils import escape

import requests
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.x509.oid import NameOID
from lxml import etree

from . import esquemas
from .assinatura import AssinaturaError, verificar_assinatura
from .certificado import MARCA_TESTE, OID_ICP_CNPJ

URL_SIMULACAO = "https://receita-simulada.reinf-sender.invalid"
HOST_SIMULACAO = urlsplit(URL_SIMULACAO).hostname
CNPJ_FICTICIO = "11222333000181"  # CNPJ de exemplo, com dígitos verificadores válidos
SENHA_TESTE_PADRAO = "simulacao"
NS_RETORNO = "http://www.reinf.esocial.gov.br/schemas/retornoLoteEventosAssincrono/v1_00_00"
NS_TOTAL = {
    "2": "http://www.reinf.esocial.gov.br/schemas/evtTotal/v2_01_02",  # R-9001 (série 1000/2000)
    "4": "http://www.reinf.esocial.gov.br/schemas/evtRet/v2_01_02",  # R-9005 (série 4000)
}
MARCA_RECIBO = "-99-9999-"
SEGUNDOS_PROCESSAMENTO = 3  # a Receita processa o lote de forma assíncrona; aqui, alguns segundos
CHAVES_BENEFICIARIO = ("cnpjBenef", "cpfBenef", "cnpjPrestador", "cnpjTomador", "nrInscEstab")


# ---------------------------------------------------------------- certificado
def gerar_certificado_teste(
    cnpj: str = CNPJ_FICTICIO, senha: str = SENHA_TESTE_PADRAO, validade_dias: int = 365
) -> bytes:
    """.pfx autoassinado (RSA 2048) com o CNPJ no subjectAltName, como um e-CNPJ, e a marca de teste.

    Só serve no modo simulação: a Receita recusaria a conexão, e o ``ReinfCliente`` real nem tenta.
    """
    cnpj = "".join(ch for ch in cnpj if ch.isalnum()).upper()
    if len(cnpj) != 14:
        raise ValueError("CNPJ do certificado de teste deve ter 14 posições.")
    chave = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    nome = x509.Name(
        [
            x509.NameAttribute(NameOID.COUNTRY_NAME, "BR"),
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, MARCA_TESTE),
            x509.NameAttribute(NameOID.ORGANIZATIONAL_UNIT_NAME, "CERTIFICADO DE TESTE - SEM VALOR LEGAL"),
            x509.NameAttribute(NameOID.COMMON_NAME, f"CONTRIBUINTE FICTICIO SIMULACAO:{cnpj}"),
        ]
    )
    agora = datetime.now(UTC)
    other_name = x509.OtherName(OID_ICP_CNPJ, bytes([0x13, len(cnpj)]) + cnpj.encode())
    certificado = (
        x509.CertificateBuilder()
        .subject_name(nome)
        .issuer_name(nome)
        .public_key(chave.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(agora - timedelta(days=1))
        .not_valid_after(agora + timedelta(days=validade_dias))
        .add_extension(x509.SubjectAlternativeName([other_name]), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .sign(chave, hashes.SHA256())
    )
    return pkcs12.serialize_key_and_certificates(
        b"reinf-sender-simulacao", chave, certificado, None,
        serialization.BestAvailableEncryption(senha.encode()),
    )


# ------------------------------------------------------------ XML auxiliares
def _parser() -> etree.XMLParser:
    return etree.XMLParser(resolve_entities=False, no_network=True)


def _local(elemento) -> str:
    return etree.QName(elemento).localname if isinstance(elemento.tag, str) else ""


def _achar(elemento, nome: str):
    for item in elemento.iter():
        if _local(item) == nome:
            return item
    return None


def _texto(elemento, nome: str) -> str:
    alvo = _achar(elemento, nome) if elemento is not None else None
    return (alvo.text or "").strip() if alvo is not None else ""


@dataclass
class _Ocorrencia:
    codigo: str
    descricao: str
    localizacao: str = ""
    aviso: bool = False


class _Rejeicao(Exception):
    def __init__(self, ocorrencia: _Ocorrencia):
        super().__init__(ocorrencia.descricao)
        self.ocorrencia = ocorrencia


def _erro(codigo: str, descricao: str, localizacao: str = "") -> _Rejeicao:
    return _Rejeicao(_Ocorrencia(f"SIM-{codigo}", descricao, localizacao))


# ------------------------------------------------------------ Receita simulada
class ReceitaSimulada:
    """Imita os webservices REST da EFD-Reinf (recepção e consulta de lotes, consulta de recibos).

    O estado (contribuintes, períodos fechados, lotes, recibos) fica em memória e, com
    ``caminho_estado``, num arquivo JSON, para que ``enviar`` e ``consultar`` possam rodar
    em execuções diferentes da linha de comando.
    """

    def __init__(self, caminho_estado: str | os.PathLike | None = None, *,
                 segundos_processamento: float | None = None, relogio=time.time):
        self.caminho_estado = Path(caminho_estado) if caminho_estado else None
        self.segundos_processamento = (
            SEGUNDOS_PROCESSAMENTO if segundos_processamento is None else segundos_processamento
        )
        self.relogio = relogio
        self.trava = threading.Lock()
        self.estado = self._carregar()

    # ------------------------------------------------------------ persistência
    def _carregar(self) -> dict:
        vazio = {"seq_protocolo": 0, "seq_recibo": 0, "lotes": {}, "contribuintes": {}, "fechados": [],
                 "eventos": {}, "chaves": {}}
        if self.caminho_estado and self.caminho_estado.is_file():
            vazio.update(json.loads(self.caminho_estado.read_text(encoding="utf-8")))
        return vazio

    def _salvar(self) -> None:
        if not self.caminho_estado:
            return
        self.caminho_estado.parent.mkdir(parents=True, exist_ok=True)
        fd, temporario = tempfile.mkstemp(dir=self.caminho_estado.parent, prefix=".receita-", suffix=".json")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as arquivo:
                json.dump(self.estado, arquivo, ensure_ascii=False)
            os.replace(temporario, self.caminho_estado)
        finally:
            with contextlib.suppress(FileNotFoundError):
                os.remove(temporario)

    # ------------------------------------------------------------------ HTTP
    def atender(self, metodo: str, url: str, corpo: bytes | None) -> tuple[int, bytes]:
        partes = urlsplit(url)
        if partes.scheme != "https" or partes.hostname != HOST_SIMULACAO:
            raise ValueError(f"Receita simulada só atende {URL_SIMULACAO}, não {url}.")
        caminho = partes.path.rstrip("/")
        with self.trava:
            if metodo == "POST" and caminho == "/recepcao/lotes":
                return self._receber_lote(corpo or b"")
            if metodo == "GET" and caminho.startswith("/consulta/lotes/"):
                return self._consultar_lote(caminho.rsplit("/", 1)[1])
            if metodo == "GET" and caminho.startswith("/consulta/reciboevento/"):
                return self._consultar_recibos(caminho.split("/consulta/reciboevento/", 1)[1])
        return 404, b""

    def _agora(self) -> datetime:
        return datetime.fromtimestamp(self.relogio(), UTC)

    def _resposta_lote(self, cd: int, descricao: str, *, tp_insc="", nr_insc="", protocolo="",
                       ocorrencias: list[_Ocorrencia] = (), eventos: str = "") -> bytes:
        bloco_ocorr = ""
        if ocorrencias:
            itens = "".join(
                f"<ocorrencia><tipo>{2 if o.aviso else 1}</tipo><localizacao>{escape(o.localizacao)}</localizacao>"
                f"<codigo>{escape(o.codigo)}</codigo><descricao>{escape(o.descricao)}</descricao></ocorrencia>"
                for o in ocorrencias
            )
            bloco_ocorr = f"<ocorrencias>{itens}</ocorrencias>"
        recepcao = (
            f"<dadosRecepcaoLote><dhRecepcao>{self._agora():%Y-%m-%dT%H:%M:%S}</dhRecepcao>"
            f"<versaoAplicativoRecepcao>SIMULACAO</versaoAplicativoRecepcao>"
            f"<protocoloEnvio>{protocolo}</protocoloEnvio></dadosRecepcaoLote>"
            if protocolo else ""
        )
        retorno = f"<retornoEventos>{eventos}</retornoEventos>" if eventos else ""
        return (
            f'<?xml version="1.0" encoding="UTF-8"?><Reinf xmlns="{NS_RETORNO}"><retornoLoteEventosAssincrono>'
            f"<ideContribuinte><tpInsc>{escape(tp_insc)}</tpInsc><nrInsc>{escape(nr_insc)}</nrInsc></ideContribuinte>"
            f"<status><cdResposta>{cd}</cdResposta><descResposta>{escape(descricao)}</descResposta>{bloco_ocorr}"
            f"</status>{recepcao}{retorno}</retornoLoteEventosAssincrono></Reinf>"
        ).encode("utf-8")

    def _receber_lote(self, corpo: bytes) -> tuple[int, bytes]:
        try:
            raiz = etree.fromstring(corpo, _parser())
            esquemas.validar(raiz)
        except etree.XMLSyntaxError as exc:
            ocorr = _Ocorrencia("SIM-LOTE-XML", f"Lote não é um XML bem formado: {exc}")
            return 422, self._resposta_lote(7, "Lote não recebido (SIMULAÇÃO).", ocorrencias=[ocorr])
        except (esquemas.XmlInvalidoError, esquemas.EsquemaNaoEncontradoError) as exc:
            ocorr = _Ocorrencia("SIM-LOTE-XSD", f"Lote fora do leiaute: {str(exc)[:500]}")
            return 422, self._resposta_lote(7, "Lote não recebido (SIMULAÇÃO).", ocorrencias=[ocorr])
        tp_insc, nr_insc = _texto(raiz, "tpInsc"), _texto(raiz, "nrInsc")
        eventos = [
            etree.tostring(item, encoding="unicode")
            for item in raiz.iter()
            if _local(item) == "evento" and item.get("Id")
        ]
        agora = self._agora()
        self.estado["seq_protocolo"] += 1
        protocolo = f"2.{agora:%Y%m}.{self.estado['seq_protocolo']:07d}"
        self.estado["lotes"][protocolo] = {
            "recebido_em": self.relogio(), "tp_insc": tp_insc, "nr_insc": nr_insc, "eventos": eventos,
            "resultado": None,
        }
        self._salvar()
        return 201, self._resposta_lote(
            1, "Lote recebido com sucesso (SIMULAÇÃO).", tp_insc=tp_insc, nr_insc=nr_insc, protocolo=protocolo
        )

    def _consultar_lote(self, protocolo: str) -> tuple[int, bytes]:
        lote = self.estado["lotes"].get(protocolo)
        if lote is None:
            ocorr = _Ocorrencia("SIM-PROTOCOLO", f"Protocolo {protocolo} não encontrado na Receita simulada.")
            return 404, self._resposta_lote(9, "Lote não encontrado (SIMULAÇÃO).", ocorrencias=[ocorr])
        if lote["resultado"] is None:
            if self.relogio() - lote["recebido_em"] < self.segundos_processamento:
                return 200, self._resposta_lote(
                    1, "Lote em processamento (SIMULAÇÃO). Consulte de novo em alguns segundos.",
                    tp_insc=lote["tp_insc"], nr_insc=lote["nr_insc"],
                )
            lote["resultado"] = self._processar(protocolo, lote)
            self._salvar()
        resultado = lote["resultado"]
        cd = 2 if resultado["todos_aceitos"] else 3
        descricao = "Lote processado com sucesso (SIMULAÇÃO)." if cd == 2 else (
            "Lote processado com ocorrências (SIMULAÇÃO)."
        )
        return 200, self._resposta_lote(
            cd, descricao, tp_insc=lote["tp_insc"], nr_insc=lote["nr_insc"], eventos=resultado["xml"]
        )

    def _consultar_recibos(self, parametros: str) -> tuple[int, bytes]:
        partes = [p for p in parametros.split("/") if p]
        evento = partes[0] if partes else ""
        nr_insc = partes[-1] if len(partes) >= 3 else ""
        recibos = [
            e for e in self.estado["eventos"].values()
            if e["tipo"].replace("-", "") == evento.upper().replace("-", "") and e["raiz"] == nr_insc[:8]
        ]
        itens = "".join(f"<recibo><nrRecibo>{e['recibo']}</nrRecibo><idEvento>{e['id']}</idEvento></recibo>"
                        for e in recibos)
        corpo = (
            f'<?xml version="1.0" encoding="UTF-8"?><retornoRecibosSimulados ambiente="SIMULACAO">'
            f"<consulta>{escape(parametros)}</consulta><quantidade>{len(recibos)}</quantidade>{itens}"
            f"</retornoRecibosSimulados>"
        )
        return 200, corpo.encode("utf-8")

    # ------------------------------------------------------------ processamento
    def _processar(self, protocolo: str, lote: dict) -> dict:
        pedacos, todos = [], True
        for xml_evento in lote["eventos"]:
            evento = etree.fromstring(xml_evento.encode("utf-8"), _parser())
            id_evento = evento.get("Id", "")
            raiz = next((f for f in evento if _local(f) == "Reinf"), None)
            ocorrencias: list[_Ocorrencia] = []
            tipo, recibo = "", ""
            try:
                if raiz is None:
                    raise _erro("ESTRUTURA", "Evento sem <Reinf>.")
                tipo = esquemas.tipo_do_namespace(etree.QName(raiz).namespace or "")
                ocorrencias = self._regras(raiz, tipo, lote)
                recibo = self._aceitar(raiz, tipo, id_evento, protocolo)
            except _Rejeicao as rej:
                ocorrencias.append(rej.ocorrencia)
            aceito = bool(recibo)
            todos = todos and aceito
            pedacos.append(self._xml_retorno_evento(id_evento, tipo, aceito, recibo, ocorrencias, lote, protocolo))
        return {"todos_aceitos": todos, "xml": "".join(pedacos)}

    def _regras(self, raiz, tipo: str, lote: dict) -> list[_Ocorrencia]:
        """Confere o evento; levanta ``_Rejeicao`` no primeiro erro e devolve os avisos."""
        avisos: list[_Ocorrencia] = []
        try:
            verificar_assinatura(raiz)
        except AssinaturaError as exc:
            raise _erro("ASSINATURA", f"Assinatura inválida: {exc}", "/Reinf/Signature") from exc
        try:
            esquemas.validar(etree.fromstring(etree.tostring(raiz), _parser()))
        except (esquemas.XmlInvalidoError, esquemas.EsquemaNaoEncontradoError) as exc:
            raise _erro("XSD", f"Evento fora do leiaute: {str(exc)[:500]}") from exc

        elemento = next(f for f in raiz if _local(f) and f.get("id"))
        nome = _local(elemento)
        if _texto(elemento, "tpAmb") != "2":
            raise _erro("TPAMB", "A simulação só aceita eventos de teste (tpAmb=2).", f"/Reinf/{nome}/ideEvento/tpAmb")
        ide = _achar(elemento, "ideContri")
        tp_insc, nr_insc = _texto(ide, "tpInsc"), _texto(ide, "nrInsc")
        if (tp_insc, nr_insc) != (lote["tp_insc"], lote["nr_insc"]):
            raise _erro("CONTRIBUINTE", f"ideContri ({tp_insc}/{nr_insc}) difere do contribuinte do lote "
                        f"({lote['tp_insc']}/{lote['nr_insc']}).", f"/Reinf/{nome}/ideContri")
        if tp_insc == "1" and len(nr_insc) == 14:
            avisos.append(_Ocorrencia(
                "SIM-NRINSC",
                "nrInsc com 14 dígitos só vale para órgão da Administração Pública Direta Federal; "
                "nos demais casos a Receita exige a raiz do CNPJ (8 dígitos) e recusa o evento.",
                f"/Reinf/{nome}/ideContri/nrInsc", aviso=True,
            ))
        raiz_cnpj = nr_insc[:8] if tp_insc == "1" else nr_insc
        contribuinte = self.estado["contribuintes"].get(raiz_cnpj)
        if nome == "evtInfoContri":
            if _achar(elemento, "inclusao") is not None and contribuinte:
                raise _erro("R1000-EXISTE", f"Já existe R-1000 do contribuinte desde {contribuinte['ini_valid']}. "
                            "Não envie nova inclusão: use alteração, ou tire o R-1000 do ZIP.",
                            f"/Reinf/{nome}/infoContri/inclusao")
            if _achar(elemento, "inclusao") is None and not contribuinte:
                raise _erro("R1000-INEXISTE", "Alteração/exclusão de R-1000 sem inclusão anterior.")
            return avisos
        if nome == "evtExclusao":
            return avisos

        per_apur = _texto(elemento, "perApur")
        if not contribuinte or contribuinte["ini_valid"] > per_apur:
            vigencia = f" (o R-1000 vale a partir de {contribuinte['ini_valid']})" if contribuinte else ""
            raise _erro("R1000", f"Contribuinte sem R-1000 vigente em {per_apur}{vigencia}.",
                        f"/Reinf/{nome}/ideContri")
        serie = tipo[2:3] or "?"
        fechado = [raiz_cnpj, per_apur, serie] in self.estado["fechados"]
        if nome == "evtFech":
            fech_ret = _texto(elemento, "fechRet")
            if fech_ret == "1" and not fechado:
                raise _erro("REABERTURA", f"fechRet=1 é REABERTURA, mas {per_apur} não está fechado na série R-4000. "
                            "Para fechar o período use fechRet=0.", f"/Reinf/{nome}/infoFech/fechRet")
            if fech_ret == "0" and fechado:
                raise _erro("JA-FECHADO", f"Período {per_apur} da série R-4000 já está fechado.")
            return avisos
        if fechado:
            raise _erro("FECHADO", f"Período {per_apur} da série R-{serie}000 está fechado. Reabra antes de enviar.")
        if nome == "evtFechaEvPer":
            return avisos
        for pagamento in elemento.iter():
            if _local(pagamento) == "dtFG" and not (pagamento.text or "").startswith(per_apur):
                raise _erro("DTFG", f"dtFG {pagamento.text} fora do período de apuração {per_apur}.",
                            f"/Reinf/{nome}/.../dtFG")
        chave = self._chave(elemento, tipo, raiz_cnpj, per_apur)
        if _texto(elemento, "indRetif") != "2" and chave in self.estado["chaves"]:
            raise _erro("DUPLICADO", f"Já existe {tipo} aceito para este beneficiário em {per_apur} "
                        f"(recibo {self.estado['chaves'][chave]}). Para corrigir, envie retificação (indRetif=2).")
        if _texto(elemento, "indRetif") == "2" and self.estado["chaves"].get(chave) != _texto(elemento, "nrRecibo"):
            raise _erro("RETIFICACAO", "Retificação com nrRecibo que não é o do evento original.")
        return avisos

    @staticmethod
    def _chave(elemento, tipo: str, raiz_cnpj: str, per_apur: str) -> str:
        identificacao = next((_texto(elemento, campo) for campo in CHAVES_BENEFICIARIO if _texto(elemento, campo)), "")
        return f"{tipo}|{raiz_cnpj}|{per_apur}|{identificacao}"

    def _aceitar(self, raiz, tipo: str, id_evento: str, protocolo: str) -> str:
        elemento = next(f for f in raiz if _local(f) and f.get("id"))
        nome = _local(elemento)
        ide = _achar(elemento, "ideContri")
        tp_insc, nr_insc = _texto(ide, "tpInsc"), _texto(ide, "nrInsc")
        raiz_cnpj = nr_insc[:8] if tp_insc == "1" else nr_insc
        per_apur = _texto(elemento, "perApur")
        self.estado["seq_recibo"] += 1
        # Mesmo formato do recibo real (o XSD de retificação confere em nrRecibo), com "99-9999" no meio
        # para marcar que é fictício.
        seq = self.estado["seq_recibo"]
        recibo = f"{seq}{MARCA_RECIBO}{self._agora():%y%m}-{seq}"
        if nome == "evtInfoContri" and _achar(elemento, "inclusao") is not None:
            self.estado["contribuintes"][raiz_cnpj] = {"ini_valid": _texto(elemento, "iniValid"), "recibo": recibo}
        elif nome == "evtFech" and _texto(elemento, "fechRet") == "1":
            self.estado["fechados"].remove([raiz_cnpj, per_apur, "4"])
        elif nome in ("evtFech", "evtFechaEvPer"):
            self.estado["fechados"].append([raiz_cnpj, per_apur, tipo[2:3]])
        elif nome not in ("evtInfoContri", "evtExclusao"):
            self.estado["chaves"][self._chave(elemento, tipo, raiz_cnpj, per_apur)] = recibo
        self.estado["eventos"][id_evento] = {"id": id_evento, "tipo": tipo, "raiz": raiz_cnpj, "recibo": recibo,
                                             "protocolo": protocolo}
        return recibo

    def _xml_retorno_evento(self, id_evento, tipo, aceito, recibo, ocorrencias, lote, protocolo) -> str:
        serie = "4" if tipo.startswith("R-4") else "2"
        regs = "".join(
            f"<regOcorrs><tpOcorr>{2 if o.aviso else 1}</tpOcorr><localErroAviso>{escape(o.localizacao)}"
            f"</localErroAviso><codResp>{escape(o.codigo)}</codResp><dscResp>{escape(o.descricao)}</dscResp>"
            f"</regOcorrs>"
            for o in ocorrencias
        )
        agora = f"{self._agora():%Y-%m-%dT%H:%M:%S}"
        return (
            f'<evento Id="{escape(id_evento)}"><retornoEvento><Reinf xmlns="{NS_TOTAL[serie]}">'
            f'<evtRet id="R{escape(id_evento[1:])}">'
            f"<ideContri><tpInsc>{escape(lote['tp_insc'])}</tpInsc><nrInsc>{escape(lote['nr_insc'])}</nrInsc></ideContri>"
            f"<ideRecRetorno><ideStatus><cdRetorno>{0 if aceito else 1}</cdRetorno>"
            f"<descRetorno>{'SUCESSO (SIMULAÇÃO)' if aceito else 'ERRO (SIMULAÇÃO)'}</descRetorno>{regs}"
            f"</ideStatus></ideRecRetorno>"
            f"<infoRecEv><nrRecArqBase>{recibo}</nrRecArqBase><nrProtLote>{protocolo}</nrProtLote>"
            f"<dhRecepcao>{agora}</dhRecepcao><dhProcess>{agora}</dhProcess><tpEv>{escape(tipo)}</tpEv>"
            f"<idEv>{escape(id_evento)}</idEv><hash>simulacao</hash></infoRecEv>"
            f"</evtRet></Reinf></retornoEvento></evento>"
        )


# ------------------------------------------------------------ adaptador HTTP
class AdaptadorSimulado(requests.adapters.BaseAdapter):
    """Adaptador do ``requests`` que entrega a requisição à ``ReceitaSimulada`` dentro do processo (sem socket)."""

    def __init__(self, receita: ReceitaSimulada):
        super().__init__()
        self.receita = receita

    def send(self, request, stream=False, timeout=None, verify=True, cert=None, proxies=None):
        corpo = request.body.encode("utf-8") if isinstance(request.body, str) else request.body
        status, conteudo = self.receita.atender(request.method, request.url, corpo)
        resposta = requests.Response()
        resposta.status_code = status
        resposta._content = conteudo
        resposta.headers["Content-Type"] = "application/xml; charset=utf-8"
        resposta.encoding = "utf-8"
        resposta.url = request.url
        resposta.request = request
        return resposta

    def close(self):
        pass


def sessao_simulada(receita: ReceitaSimulada) -> requests.Session:
    """Sessão cujo único destino possível é a Receita simulada: http(s) genéricos também caem nela e são recusados."""
    sessao = requests.Session()
    adaptador = AdaptadorSimulado(receita)
    for prefixo in ("https://", "http://", URL_SIMULACAO + "/"):
        sessao.mount(prefixo, adaptador)
    sessao.trust_env = False  # nenhum proxy do sistema
    return sessao


def caminho_estado_receita(caminho_registro: str | os.PathLike) -> Path:
    caminho = Path(caminho_registro)
    return caminho.with_name(caminho.stem + "-receita.json")
