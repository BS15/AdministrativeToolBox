"""Conferência de valores: o que cada evento declara (beneficiário, base, retenção) e os totais do período.

Serve para o operador comparar com a planilha de controle antes de enviar, e para o comprovante
depois do envio. Lê só os XMLs (assinados ou não); não altera nada.

Também aponta inconsistências que a Receita costuma recusar ou que indicam erro de planilha:
base maior que o valor bruto, retenção maior que a base, total do R-2010 diferente da soma das
notas, e retenção do INSS fora de 11% (ou 3,5% com CPRB).
"""

from __future__ import annotations

from collections.abc import Iterable
from decimal import Decimal, InvalidOperation

from lxml import etree

# Campos somados por tipo de evento, na ordem de exibição: (campo no XML, rótulo).
CAMPOS = {
    "R-2010": [
        ("vlrTotalBruto", "Valor bruto"),
        ("vlrTotalBaseRet", "Base INSS"),
        ("vlrTotalRetPrinc", "Retenção INSS"),
    ],
    "R-4020": [
        ("vlrBruto", "Valor bruto"),
        ("vlrBaseAgreg", "Base agregada"),
        ("vlrAgreg", "Retenção agregada"),
        ("vlrBaseIR", "Base IR"),
        ("vlrIR", "IR"),
        ("vlrBaseCSLL", "Base CSLL"),
        ("vlrCSLL", "CSLL"),
        ("vlrBaseCofins", "Base Cofins"),
        ("vlrCofins", "Cofins"),
        ("vlrBasePP", "Base PIS/Pasep"),
        ("vlrPP", "PIS/Pasep"),
    ],
    "R-4010": [
        ("vlrRendBruto", "Rendimento bruto"),
        ("vlrRendTrib", "Rendimento tributável"),
        ("vlrIR", "IR"),
        ("vlrIsento", "Isento"),
    ],
}
# (base, retenção) que não podem inverter; e o bruto que limita as bases.
PARES_BASE_RETENCAO = [
    ("vlrTotalBaseRet", "vlrTotalRetPrinc"), ("vlrBaseAgreg", "vlrAgreg"), ("vlrBaseIR", "vlrIR"),
    ("vlrBaseCSLL", "vlrCSLL"), ("vlrBaseCofins", "vlrCofins"), ("vlrBasePP", "vlrPP"),
]
BRUTO = {"R-2010": "vlrTotalBruto", "R-4020": "vlrBruto", "R-4010": "vlrRendBruto"}
ALIQUOTAS_INSS = (Decimal("0.11"), Decimal("0.035"))
NS_TIPO = {
    "evtTomadorServicos": "R-2010",
    "evt4020PagtoBeneficiarioPJ": "R-4020",
    "evt4010PagtoBeneficiarioPF": "R-4010",
}
ZERO = Decimal("0")


def _parser() -> etree.XMLParser:
    return etree.XMLParser(resolve_entities=False, no_network=True)


def _local(elemento) -> str:
    return etree.QName(elemento).localname if isinstance(elemento.tag, str) else ""


def _decimal(texto: str | None) -> Decimal:
    try:
        return Decimal((texto or "0").strip().replace(".", "").replace(",", "."))
    except InvalidOperation:
        return ZERO


def _texto(elemento, nome: str) -> str:
    for item in elemento.iter():
        if _local(item) == nome:
            return (item.text or "").strip()
    return ""


def _tipo(raiz) -> str:
    namespace = etree.QName(raiz).namespace or ""
    return next((tipo for trecho, tipo in NS_TIPO.items() if f"/{trecho}/" in namespace), "")


def resumo_evento(xml: bytes | str, origem: str = "") -> dict | None:
    """Valores de um evento R-2010, R-4020 ou R-4010; ``None`` para os demais (R-1000, fechamentos...)."""
    if isinstance(xml, str):
        xml = xml.encode("utf-8")
    try:
        raiz = etree.fromstring(xml, _parser())
    except etree.XMLSyntaxError:
        return None
    tipo = _tipo(raiz)
    if not tipo:
        return None
    somas = {campo: ZERO for campo, _ in CAMPOS[tipo]}
    soma_nfs = ZERO
    for item in raiz.iter():
        nome = _local(item)
        if nome in somas:
            somas[nome] += _decimal(item.text)
        if tipo == "R-2010" and nome == "vlrBruto":
            soma_nfs += _decimal(item.text)
    beneficiario = _texto(raiz, "cnpjBenef") or _texto(raiz, "cpfBenef") or _texto(raiz, "cnpjPrestador")
    avisos = _avisos(tipo, somas, soma_nfs)
    return {
        "tipo": tipo,
        "origem": origem,
        "per_apur": _texto(raiz, "perApur"),
        "beneficiario": beneficiario,
        "nome": _texto(raiz, "nmBenef"),
        "retificacao": _texto(raiz, "indRetif") == "2",
        "valores": {campo: str(valor) for campo, valor in somas.items()},
        "avisos": avisos,
    }


def _avisos(tipo: str, somas: dict[str, Decimal], soma_nfs: Decimal) -> list[str]:
    avisos = []
    bruto = somas.get(BRUTO[tipo], ZERO)
    rotulos = dict(CAMPOS[tipo])
    for base, retencao in PARES_BASE_RETENCAO:
        if base not in somas:
            continue
        if somas[retencao] > somas[base]:
            avisos.append(f"{rotulos[retencao]} maior que a {rotulos[base].lower()}.")
        if bruto and somas[base] > bruto:
            avisos.append(f"{rotulos[base]} maior que o valor bruto.")
    if tipo == "R-2010":
        if soma_nfs != bruto:
            avisos.append(f"Valor bruto total ({bruto}) diferente da soma das notas ({soma_nfs}).")
        base, ret = somas["vlrTotalBaseRet"], somas["vlrTotalRetPrinc"]
        if base and all(abs(ret - (base * a).quantize(Decimal("0.01"))) > Decimal("0.01") for a in ALIQUOTAS_INSS):
            avisos.append(f"Retenção de {ret / base:.2%} da base: o INSS retido é 11% (ou 3,5% com CPRB).")
    if tipo == "R-4010" and somas["vlrIsento"] > somas["vlrRendBruto"]:
        avisos.append("Valor isento maior que o rendimento bruto.")
    return avisos


def conferencia(itens: Iterable[tuple[bytes | str, str]]) -> dict:
    """Resumo de vários eventos ``(xml, origem)``: linhas por evento e totais por tipo e período."""
    eventos, totais = [], {}
    for xml, origem in itens:
        resumo = resumo_evento(xml, origem)
        if resumo is None:
            continue
        eventos.append(resumo)
        chave = (resumo["tipo"], resumo["per_apur"])
        total = totais.setdefault(chave, {"tipo": resumo["tipo"], "per_apur": resumo["per_apur"], "eventos": 0,
                                          "valores": {campo: ZERO for campo, _ in CAMPOS[resumo["tipo"]]}})
        total["eventos"] += 1
        for campo, valor in resumo["valores"].items():
            total["valores"][campo] += Decimal(valor)
    eventos.sort(key=lambda e: (list(CAMPOS).index(e["tipo"]), e["per_apur"], e["beneficiario"]))
    linhas_totais = []
    for chave in sorted(totais, key=lambda c: (list(CAMPOS).index(c[0]), c[1])):
        total = totais[chave]
        total["valores"] = {campo: str(valor) for campo, valor in total["valores"].items()}
        linhas_totais.append(total)
    return {
        "campos": {tipo: [{"campo": c, "rotulo": r} for c, r in campos] for tipo, campos in CAMPOS.items()},
        "eventos": eventos,
        "totais": linhas_totais,
        "avisos": sum(len(e["avisos"]) for e in eventos),
    }


def formatar_brl(valor: str | Decimal) -> str:
    """``1234.5`` → ``1.234,50``."""
    texto = f"{Decimal(valor):,.2f}"
    return texto.replace(",", "_").replace(".", ",").replace("_", ".")


def _data_hora(xml_retorno: str, campo: str) -> str:
    if not xml_retorno:
        return ""
    try:
        raiz = etree.fromstring(xml_retorno.encode("utf-8"), _parser())
    except etree.XMLSyntaxError:
        return ""
    return _texto(raiz, campo)


def comprovante(lote, eventos, *, simulacao: bool = False) -> dict:
    """Dados do comprovante de um lote já consultado: recibo e valores de cada evento, e totais.

    ``lote`` e ``eventos`` são as linhas do registro (``Registro.lote`` e ``Registro.eventos``).
    """
    linhas = []
    for evento in eventos:
        resumo = resumo_evento(evento["xml_assinado"], evento["referencia_origem"]) or {}
        linhas.append({
            "id_evento": evento["id_evento"],
            "tipo": evento["tipo"] or resumo.get("tipo", ""),
            "status": evento["status"],
            "recibo": evento["recibo"],
            "origem": evento["referencia_origem"],
            "processado_em": _data_hora(evento["xml_retorno"], "dhProcess"),
            "beneficiario": resumo.get("beneficiario", ""),
            "nome": resumo.get("nome", ""),
            "per_apur": resumo.get("per_apur", ""),
            "retificacao": resumo.get("retificacao", False),
            "valores": resumo.get("valores", {}),
        })
    aceitos = [(e["xml_assinado"], e["referencia_origem"]) for e in eventos if e["recibo"]]
    return {
        "simulacao": simulacao,
        "lote": {
            "id": lote["id"], "ambiente": lote["ambiente"], "status": lote["status"],
            "protocolo": lote["protocolo"], "descricao": lote["desc_resposta"],
            "enviado_em": lote["enviado_em"], "consultado_em": lote["consultado_em"],
        },
        "contribuinte": {"tp_insc": lote["tp_insc"], "nr_insc": lote["nr_insc"]},
        "campos": {tipo: [{"campo": c, "rotulo": r} for c, r in campos] for tipo, campos in CAMPOS.items()},
        "eventos": linhas,
        "totais": conferencia(aceitos)["totais"],
    }
