"""Linha de comando do reinf-sender.

Exemplos (rode dentro da pasta ``reinf-sender``):

    python -m reinf_sender certificado --certificado C:\\certs\\orgao.pfx
    python -m reinf_sender testar-conexao --certificado C:\\certs\\orgao.pfx
    python -m reinf_sender validar efd_reinf_2026_11.zip --certificado C:\\certs\\orgao.pfx
    python -m reinf_sender enviar efd_reinf_2026_11.zip --certificado C:\\certs\\orgao.pfx
    python -m reinf_sender consultar --certificado C:\\certs\\orgao.pfx
    python -m reinf_sender listar

A senha do certificado vem de ``REINF_CERT_SENHA`` ou é pedida no terminal;
nunca é gravada. O ambiente padrão é 2 (produção restrita).
"""

from __future__ import annotations

import argparse
import getpass
import json
import os
import sys

from . import entrada, registro
from .certificado import CertificadoA1, CertificadoInvalidoError
from .cliente import ReinfCliente, ReinfErroComunicacao
from .lote import MAX_EVENTOS_POR_LOTE
from .transmissao import TransmissaoError, consultar_lote, consultar_lotes_pendentes, preparar, transmitir_eventos

NOMES_AMBIENTE = {1: "PRODUÇÃO", 2: "produção restrita (testes)"}


class ErroUsuario(Exception):
    """Erro a mostrar ao operador sem traceback."""


def _carregar_certificado(args) -> CertificadoA1:
    caminho = args.certificado or os.environ.get("REINF_CERT_PATH", "")
    if not caminho:
        raise ErroUsuario("Informe --certificado ou defina REINF_CERT_PATH com o caminho do .pfx.")
    senha = os.environ.get("REINF_CERT_SENHA")
    if senha is None:
        senha = getpass.getpass("Senha do certificado: ")
    try:
        cert = CertificadoA1.de_arquivo(caminho, senha)
    except CertificadoInvalidoError as exc:
        raise ErroUsuario(str(exc)) from exc
    if not cert.esta_valido():
        raise ErroUsuario(f"Certificado fora da validade ({cert.valido_ate:%d/%m/%Y}): a Receita vai recusar.")
    return cert


def _cliente(args, cert: CertificadoA1) -> ReinfCliente:
    if args.ambiente == 1 and not getattr(args, "confirmar_producao", False):
        raise ErroUsuario("Ambiente 1 é PRODUÇÃO (declaração real). Repita com --confirmar-producao.")
    return ReinfCliente(cert, args.ambiente, ca_bundle=os.environ.get("REINF_CA_BUNDLE") or None)


def _mostrar_certificado(cert: CertificadoA1) -> None:
    resumo = cert.resumo()
    print("Certificado:")
    for chave in ("titular", "cnpj", "cpf", "emissor", "valido_de", "valido_ate", "tamanho_chave"):
        print(f"  {chave}: {resumo[chave]}")
    if resumo["tamanho_chave"] > 2048:
        print("  Aviso: chave maior que 2048 bits; o manual recomenda no máximo 2048.")


# ---------------------------------------------------------------- comandos
def cmd_certificado(args) -> None:
    _mostrar_certificado(_carregar_certificado(args))


def cmd_testar_conexao(args) -> None:
    cert = _carregar_certificado(args)
    _mostrar_certificado(cert)
    cliente = _cliente(args, cert)
    nr_insc = args.nr_insc or (cert.cnpj or "")[:8]
    if not nr_insc:
        raise ErroUsuario("Certificado sem CNPJ (e-CPF?): informe --nr-insc.")
    tp_insc = "1" if len(nr_insc) in (8, 14) else "2"
    print(f"Conectando a {cliente.url_base} ({NOMES_AMBIENTE[cliente.ambiente]})...")
    try:
        resposta = cliente.consultar_recibo(f"R1000/{tp_insc}/{nr_insc}")
    except ReinfErroComunicacao as exc:
        raise ErroUsuario(f"Conexão falhou: {exc}") from exc
    print(f"Conexão OK: a Receita respondeu HTTP {resposta.status_http} (certificado aceito).")
    corpo = resposta.corpo.decode("utf-8", errors="replace").strip()
    if corpo:
        print(corpo[:2000])


def _eventos_selecionados(args):
    eventos = entrada.ler_eventos(args.entradas)
    if not eventos:
        raise ErroUsuario("Nenhum .xml encontrado nas entradas.")
    eventos = entrada.ordenar_por_etapa(eventos)
    if args.tudo:
        return eventos
    primeira = entrada.etapa(eventos[0])
    agora = [e for e in eventos if entrada.etapa(e) == primeira]
    depois = len(eventos) - len(agora)
    if depois:
        print(
            f"Nesta rodada: {entrada.NOMES_ETAPA[primeira]} ({len(agora)}). {depois} evento(s) das etapas seguintes "
            "ficam para depois que estes forem aceitos (rode 'consultar' e repita o comando). "
            "Use --tudo para mandar tudo de uma vez."
        )
    return agora


def cmd_validar(args) -> None:
    cert = _carregar_certificado(args)
    cliente = ReinfCliente(cert, args.ambiente)
    eventos = _eventos_selecionados(args)
    erros = 0
    for evento in eventos:
        try:
            preparado = preparar(evento, cliente)
            print(f"OK    {preparado.tipo:7} {preparado.id_evento}  {evento.referencia_origem}")
        except (TransmissaoError, ValueError) as exc:
            erros += 1
            print(f"ERRO  {exc}")
    print(f"{len(eventos) - erros} de {len(eventos)} eventos prontos para envio. Nada foi enviado.")
    if erros:
        raise SystemExit(1)


def cmd_enviar(args) -> None:
    cert = _carregar_certificado(args)
    cliente = _cliente(args, cert)
    eventos = _eventos_selecionados(args)
    try:
        tp_insc, nr_insc = entrada.contribuinte(eventos)
    except ValueError as exc:
        raise ErroUsuario(str(exc)) from exc
    print(f"{len(eventos)} evento(s) para {NOMES_AMBIENTE[cliente.ambiente]}, contribuinte {nr_insc}.")
    reg = registro.Registro(args.registro)
    try:
        lotes = transmitir_eventos(
            eventos,
            cliente=cliente,
            reg=reg,
            tp_insc=tp_insc,
            nr_insc=nr_insc,
            confirmar_producao=args.confirmar_producao,
            tamanho_lote=args.tamanho_lote,
        )
    except (TransmissaoError, ValueError) as exc:
        raise ErroUsuario(str(exc)) from exc
    for lote_id in lotes:
        _imprimir_lote(reg.lote(lote_id))
    print("Rode 'consultar' em alguns minutos para obter os recibos.")


def cmd_consultar(args) -> None:
    cert = _carregar_certificado(args)
    cliente = _cliente(args, cert)
    reg = registro.Registro(args.registro)
    try:
        if args.lote:
            consultar_lote(args.lote, cliente, reg)
            ids = [args.lote]
        else:
            ids = consultar_lotes_pendentes(cliente, reg)
    except (TransmissaoError, ReinfErroComunicacao) as exc:
        raise ErroUsuario(str(exc)) from exc
    if not ids:
        print("Nenhum lote em processamento.")
    for lote_id in ids:
        _imprimir_lote(reg.lote(lote_id), com_eventos=True, reg=reg)


def cmd_listar(args) -> None:
    reg = registro.Registro(args.registro)
    lotes = [reg.lote(args.lote)] if args.lote else reg.lotes()
    if not lotes or lotes[0] is None:
        print("Registro vazio.")
        return
    for lote in lotes:
        _imprimir_lote(lote, com_eventos=bool(args.lote), reg=reg)


def _imprimir_lote(lote, com_eventos: bool = False, reg: registro.Registro | None = None) -> None:
    print(
        f"Lote {lote['id']}: {lote['status']}  protocolo={lote['protocolo'] or '-'}  "
        f"ambiente={lote['ambiente']}  {lote['desc_resposta']}".rstrip()
    )
    for ocorrencia in json.loads(lote["ocorrencias"] or "[]"):
        print(f"    [{ocorrencia['codigo']}] {ocorrencia['descricao']}")
    if com_eventos and reg is not None:
        for evento in reg.eventos(lote["id"]):
            print(
                f"  {evento['status']:9} {evento['tipo']:7} {evento['id_evento']}  "
                f"recibo={evento['recibo'] or '-'}  {evento['referencia_origem']}"
            )
            for ocorrencia in json.loads(evento["ocorrencias"] or "[]"):
                local = f" ({ocorrencia['localizacao']})" if ocorrencia.get("localizacao") else ""
                print(f"      [{ocorrencia['codigo']}] {ocorrencia['descricao']}{local}")


# ------------------------------------------------------------------ parser
def criar_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="reinf_sender", description="Envio de eventos EFD-Reinf à Receita.")
    sub = parser.add_subparsers(dest="comando", required=True)

    def comum(p, *, certificado=True, ambiente=True, registro_=False):
        if certificado:
            p.add_argument("--certificado", help="Caminho do .pfx A1 (padrão: REINF_CERT_PATH).")
        if ambiente:
            p.add_argument(
                "--ambiente", type=int, choices=(1, 2), default=int(os.environ.get("REINF_TP_AMB", "2")),
                help="1 = produção, 2 = produção restrita (padrão: REINF_TP_AMB ou 2).",
            )
            p.add_argument("--confirmar-producao", action="store_true", help="Obrigatório com --ambiente 1.")
        if registro_:
            p.add_argument("--registro", default=registro.ARQUIVO_PADRAO, help="Arquivo SQLite do registro.")
        return p

    p = comum(sub.add_parser("certificado", help="Mostra titular, CNPJ e validade do .pfx."), ambiente=False)
    p.set_defaults(func=cmd_certificado)

    p = comum(sub.add_parser("testar-conexao", help="Consulta de teste (somente leitura) na Receita."))
    p.add_argument("--nr-insc", help="Inscrição a consultar (padrão: raiz de 8 dígitos do CNPJ do certificado).")
    p.set_defaults(func=cmd_testar_conexao)

    for nome, func, ajuda in (
        ("validar", cmd_validar, "Assina e valida no XSD, sem enviar."),
        ("enviar", cmd_enviar, "Assina, valida, monta lotes e envia."),
    ):
        p = comum(sub.add_parser(nome, help=ajuda), registro_=True)
        p.add_argument("entradas", nargs="+", help=".zip do efd-reinf.html, arquivos .xml ou pastas.")
        p.add_argument(
            "--tudo", action="store_true",
            help="Envia tabelas, periódicos e fechamentos de uma vez (padrão: só a primeira etapa pendente).",
        )
        p.add_argument("--tamanho-lote", type=int, default=MAX_EVENTOS_POR_LOTE)
        p.set_defaults(func=func)

    p = comum(sub.add_parser("consultar", help="Busca o resultado dos lotes em processamento."), registro_=True)
    p.add_argument("--lote", type=int, help="Só este lote (id do registro).")
    p.set_defaults(func=cmd_consultar)

    p = comum(sub.add_parser("listar", help="Mostra lotes e recibos já registrados."), certificado=False,
              ambiente=False, registro_=True)
    p.add_argument("--lote", type=int, help="Detalha um lote com seus eventos.")
    p.set_defaults(func=cmd_listar)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = criar_parser().parse_args(argv)
    try:
        args.func(args)
    except ErroUsuario as exc:
        print(f"Erro: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
