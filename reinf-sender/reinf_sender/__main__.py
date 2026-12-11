"""Ponto de entrada do reinf-sender.

Sem argumentos (ex.: duplo clique no .exe) abre a interface no navegador.
Com argumentos, funciona como linha de comando:

    reinf-sender certificado    --certificado C:\\certs\\orgao.pfx
    reinf-sender testar-conexao --certificado C:\\certs\\orgao.pfx
    reinf-sender validar efd_reinf.zip --certificado C:\\certs\\orgao.pfx
    reinf-sender enviar  efd_reinf.zip --certificado C:\\certs\\orgao.pfx
    reinf-sender consultar --certificado C:\\certs\\orgao.pfx
    reinf-sender listar [--lote N]

A senha do certificado vem de ``REINF_CERT_SENHA`` ou é pedida no terminal;
nunca é gravada. O ambiente padrão é 2 (produção restrita).
"""

from __future__ import annotations

import argparse
import getpass
import os
import sys

from . import __version__, entrada, operacoes, registro
from .certificado import CertificadoA1, CertificadoInvalidoError
from .cliente import ReinfCliente, ReinfErroComunicacao
from .lote import MAX_EVENTOS_POR_LOTE
from .transmissao import TransmissaoError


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


def _registro(args) -> registro.Registro:
    return registro.Registro(args.registro or registro.caminho_padrao())


# ---------------------------------------------------------------- comandos
def cmd_certificado(args) -> None:
    _mostrar_certificado(_carregar_certificado(args))


def cmd_testar_conexao(args) -> None:
    cert = _carregar_certificado(args)
    _mostrar_certificado(cert)
    cliente = _cliente(args, cert)
    print(f"Conectando a {cliente.url_base} ({operacoes.NOMES_AMBIENTE[cliente.ambiente]})...")
    try:
        resultado = operacoes.testar_conexao(cliente, cert, args.nr_insc)
    except (ReinfErroComunicacao, TransmissaoError) as exc:
        raise ErroUsuario(f"Conexão falhou: {exc}") from exc
    print(f"Conexão OK: a Receita respondeu HTTP {resultado['status_http']} (certificado aceito).")
    if resultado["corpo"]:
        print(resultado["corpo"][:2000])


def _eventos_selecionados(args):
    try:
        eventos, aviso = operacoes.selecionar_por_etapa(
            entrada.ler_eventos(args.entradas), args.tudo, _registro(args)
        )
    except (TransmissaoError, ValueError) as exc:
        raise ErroUsuario(str(exc)) from exc
    if aviso:
        print(aviso)
    return eventos


def cmd_validar(args) -> None:
    cert = _carregar_certificado(args)
    eventos = _eventos_selecionados(args)
    resultado = operacoes.validar(eventos, ReinfCliente(cert, args.ambiente))
    for item in resultado:
        if item["ok"]:
            print(f"OK    {item['tipo']:7} {item['id_evento']}  {item['origem']}")
        else:
            print(f"ERRO  {item['erro']}")
    erros = sum(not item["ok"] for item in resultado)
    print(f"{len(resultado) - erros} de {len(resultado)} eventos prontos para envio. Nada foi enviado.")
    if erros:
        raise SystemExit(1)


def cmd_enviar(args) -> None:
    cert = _carregar_certificado(args)
    cliente = _cliente(args, cert)
    eventos = _eventos_selecionados(args)
    print(f"{len(eventos)} evento(s) para {operacoes.NOMES_AMBIENTE[cliente.ambiente]}.")
    reg = _registro(args)
    try:
        lotes = operacoes.enviar(
            eventos, cliente, reg, confirmar_producao=args.confirmar_producao, tamanho_lote=args.tamanho_lote
        )
    except (TransmissaoError, ValueError) as exc:
        raise ErroUsuario(str(exc)) from exc
    for lote_id in lotes:
        _imprimir_lote(operacoes.lote_como_dict(reg.lote(lote_id)))
    print("Consulte em alguns minutos para obter os recibos.")


def cmd_consultar(args) -> None:
    cert = _carregar_certificado(args)
    cliente = _cliente(args, cert)
    reg = _registro(args)
    try:
        ids = operacoes.consultar(cliente, reg, args.lote)
    except (TransmissaoError, ReinfErroComunicacao) as exc:
        raise ErroUsuario(str(exc)) from exc
    if not ids:
        print("Nenhum lote em processamento.")
    for lote_id in ids:
        _imprimir_lote(operacoes.lote_como_dict(reg.lote(lote_id), reg, com_eventos=True))


def cmd_listar(args) -> None:
    reg = _registro(args)
    lotes = [reg.lote(args.lote)] if args.lote else reg.lotes()
    if not lotes or lotes[0] is None:
        print("Registro vazio.")
        return
    for lote in lotes:
        _imprimir_lote(operacoes.lote_como_dict(lote, reg, com_eventos=bool(args.lote)))


def cmd_interface(args) -> None:
    from .interface import iniciar

    iniciar(pasta_dados=args.pasta_dados, abrir_navegador=not args.sem_navegador)


def _imprimir_lote(lote: dict) -> None:
    print(
        f"Lote {lote['id']}: {lote['status']}  protocolo={lote['protocolo'] or '-'}  "
        f"ambiente={lote['ambiente']}  {lote['descricao']}".rstrip()
    )
    for ocorrencia in lote["ocorrencias"]:
        print(f"    [{ocorrencia['codigo']}] {ocorrencia['descricao']}")
    for evento in lote.get("eventos", []):
        print(
            f"  {evento['status']:9} {evento['tipo']:7} {evento['id_evento']}  "
            f"recibo={evento['recibo'] or '-'}  {evento['origem']}"
        )
        for ocorrencia in evento["ocorrencias"]:
            local = f" ({ocorrencia['localizacao']})" if ocorrencia.get("localizacao") else ""
            print(f"      [{ocorrencia['codigo']}] {ocorrencia['descricao']}{local}")


# ------------------------------------------------------------------ parser
def criar_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="reinf-sender", description="Envio de eventos EFD-Reinf à Receita.")
    parser.add_argument("--version", action="version", version=f"reinf-sender {__version__}")
    sub = parser.add_subparsers(dest="comando")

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
            p.add_argument("--registro", help="Arquivo SQLite do registro (padrão: pasta de dados do usuário).")
        return p

    p = sub.add_parser("interface", help="Abre a interface no navegador (padrão sem argumentos).")
    p.add_argument("--pasta-dados", help="Onde guardar o registro (padrão: pasta de dados do usuário).")
    p.add_argument("--sem-navegador", action="store_true", help="Só mostra o endereço, sem abrir o navegador.")
    p.set_defaults(func=cmd_interface)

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
    argv = sys.argv[1:] if argv is None else argv
    args = criar_parser().parse_args(argv or ["interface"])
    try:
        args.func(args)
    except ErroUsuario as exc:
        print(f"Erro: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
