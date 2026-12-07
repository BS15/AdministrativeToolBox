"""Registro local (SQLite) de tudo que foi enviado à EFD-Reinf.

Um arquivo ``reinf-registro.sqlite3`` guarda cada lote (XML enviado, protocolo,
respostas) e cada evento (XML assinado, recibo, ocorrências). É a prova do que
saiu e a base para retificar (``indRetif=2`` + ``nrRecibo``) ou excluir (R-9000).
Nada é apagado. Guarde uma cópia de segurança deste arquivo.
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

ARQUIVO_PADRAO = "reinf-registro.sqlite3"

# Status do lote
MONTADO = "MONTADO"
RECUSADO = "RECUSADO"
EM_PROCESSAMENTO = "EM_PROCESSAMENTO"
PROCESSADO = "PROCESSADO"
PROCESSADO_COM_OCORRENCIAS = "PROCESSADO_COM_OCORRENCIAS"
FALHA_COMUNICACAO = "FALHA_COMUNICACAO"

# Status do evento
PENDENTE = "PENDENTE"
ACEITO = "ACEITO"
REJEITADO = "REJEITADO"

_ESQUEMA = """
CREATE TABLE IF NOT EXISTS lote (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ambiente INTEGER NOT NULL,
    tp_insc TEXT NOT NULL,
    nr_insc TEXT NOT NULL,
    status TEXT NOT NULL,
    protocolo TEXT NOT NULL DEFAULT '',
    cd_resposta INTEGER,
    desc_resposta TEXT NOT NULL DEFAULT '',
    ocorrencias TEXT NOT NULL DEFAULT '[]',
    xml_enviado TEXT NOT NULL,
    resposta_envio TEXT NOT NULL DEFAULT '',
    resposta_consulta TEXT NOT NULL DEFAULT '',
    criado_em TEXT NOT NULL,
    enviado_em TEXT,
    consultado_em TEXT,
    tentativas_consulta INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS lote_protocolo ON lote (protocolo);
CREATE TABLE IF NOT EXISTS evento (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    lote_id INTEGER NOT NULL REFERENCES lote (id),
    id_evento TEXT NOT NULL UNIQUE,
    tipo TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL,
    xml_assinado TEXT NOT NULL,
    cd_retorno INTEGER,
    desc_retorno TEXT NOT NULL DEFAULT '',
    recibo TEXT NOT NULL DEFAULT '',
    hash TEXT NOT NULL DEFAULT '',
    duplicado INTEGER NOT NULL DEFAULT 0,
    ocorrencias TEXT NOT NULL DEFAULT '[]',
    xml_retorno TEXT NOT NULL DEFAULT '',
    referencia_origem TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS evento_recibo ON evento (recibo);
"""


class EventoJaRegistradoError(ValueError):
    """O ``id`` do evento já foi enviado antes: reenviar duplicaria o evento."""


def agora() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


class Registro:
    def __init__(self, caminho: str | Path = ARQUIVO_PADRAO):
        self.caminho = str(caminho)
        self.conexao = sqlite3.connect(self.caminho)
        self.conexao.row_factory = sqlite3.Row
        self.conexao.execute("PRAGMA foreign_keys = ON")
        self.conexao.executescript(_ESQUEMA)

    def fechar(self) -> None:
        self.conexao.close()

    @contextmanager
    def transacao(self):
        try:
            yield self.conexao
            self.conexao.commit()
        except Exception:
            self.conexao.rollback()
            raise

    # ----------------------------------------------------------------- escrita
    def ids_ja_registrados(self, ids: list[str]) -> list[str]:
        if not ids:
            return []
        marcadores = ",".join("?" * len(ids))
        linhas = self.conexao.execute(f"SELECT id_evento FROM evento WHERE id_evento IN ({marcadores})", ids)
        return [linha["id_evento"] for linha in linhas]

    def criar_lote(self, *, ambiente: int, tp_insc: str, nr_insc: str, xml_enviado: str, eventos: list[dict]) -> int:
        """Grava o lote e seus eventos (status MONTADO/PENDENTE) numa transação; devolve o id do lote."""
        repetidos = self.ids_ja_registrados([evento["id_evento"] for evento in eventos])
        if repetidos:
            raise EventoJaRegistradoError(f"Eventos já enviados antes: {', '.join(repetidos)}")
        with self.transacao() as conexao:
            cursor = conexao.execute(
                "INSERT INTO lote (ambiente, tp_insc, nr_insc, status, xml_enviado, criado_em) VALUES (?,?,?,?,?,?)",
                (ambiente, tp_insc, nr_insc, MONTADO, xml_enviado, agora()),
            )
            lote_id = cursor.lastrowid
            conexao.executemany(
                "INSERT INTO evento (lote_id, id_evento, tipo, status, xml_assinado, referencia_origem) "
                "VALUES (?,?,?,?,?,?)",
                [
                    (lote_id, e["id_evento"], e.get("tipo", ""), PENDENTE, e["xml_assinado"], e.get("referencia_origem", ""))
                    for e in eventos
                ],
            )
        return lote_id

    def atualizar_lote(self, lote_id: int, **campos) -> None:
        if "ocorrencias" in campos:
            campos["ocorrencias"] = json.dumps(campos["ocorrencias"], ensure_ascii=False)
        colunas = ", ".join(f"{nome} = ?" for nome in campos)
        with self.transacao() as conexao:
            conexao.execute(f"UPDATE lote SET {colunas} WHERE id = ?", (*campos.values(), lote_id))

    def atualizar_evento(self, lote_id: int, id_evento: str, **campos) -> bool:
        if "ocorrencias" in campos:
            campos["ocorrencias"] = json.dumps(campos["ocorrencias"], ensure_ascii=False)
        colunas = ", ".join(f"{nome} = ?" for nome in campos)
        with self.transacao() as conexao:
            cursor = conexao.execute(
                f"UPDATE evento SET {colunas} WHERE lote_id = ? AND id_evento = ?",
                (*campos.values(), lote_id, id_evento),
            )
        return cursor.rowcount == 1

    # ----------------------------------------------------------------- leitura
    def lote(self, lote_id: int) -> sqlite3.Row | None:
        return self.conexao.execute("SELECT * FROM lote WHERE id = ?", (lote_id,)).fetchone()

    def lotes(self, *, status: str | None = None, ambiente: int | None = None) -> list[sqlite3.Row]:
        sql, params = "SELECT * FROM lote WHERE 1=1", []
        if status:
            sql += " AND status = ?"
            params.append(status)
        if ambiente:
            sql += " AND ambiente = ?"
            params.append(ambiente)
        return self.conexao.execute(sql + " ORDER BY id", params).fetchall()

    def eventos(self, lote_id: int | None = None) -> list[sqlite3.Row]:
        if lote_id is None:
            return self.conexao.execute("SELECT * FROM evento ORDER BY id").fetchall()
        return self.conexao.execute("SELECT * FROM evento WHERE lote_id = ? ORDER BY id", (lote_id,)).fetchall()

    def evento(self, id_evento: str) -> sqlite3.Row | None:
        return self.conexao.execute("SELECT * FROM evento WHERE id_evento = ?", (id_evento,)).fetchone()
