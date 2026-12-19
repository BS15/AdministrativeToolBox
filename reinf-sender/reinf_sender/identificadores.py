"""Identificador dos eventos da EFD-Reinf (atributo ``id`` do evento, 36 posições).

Formato (Manual do Desenvolvedor v2.8): ``ID`` + T + NNNNNNNNNNNNNN + AAAAMMDD + HHMMSS + QQQQQ

- T: 1 = CNPJ, 2 = CPF
- N: inscrição do contribuinte (a mesma de ``ideContri/nrInsc``, 8 ou 14 posições se CNPJ) completada
  com zeros à DIREITA até 14 posições (Manual do Desenvolvedor, 7.2)
- QQQQQ: sequencial que só varia entre eventos gerados no mesmo segundo
"""

from __future__ import annotations

import re
from datetime import datetime

PADRAO_ID = re.compile(r"^ID[12][0-9A-Z]{14}\d{14}\d{5}$")


def gerar_id_evento(tp_insc: int | str, nr_insc: str, momento: datetime, sequencial: int) -> str:
    """Gera o ``id`` do evento. ``nr_insc`` aceita CNPJ alfanumérico (NT 03/2026)."""
    tp_insc = str(tp_insc)
    if tp_insc not in ("1", "2"):
        raise ValueError("tpInsc deve ser 1 (CNPJ) ou 2 (CPF).")
    inscricao = "".join(ch for ch in str(nr_insc).upper() if ch.isalnum())
    if not inscricao or len(inscricao) > 14:
        raise ValueError("Inscrição deve ter de 1 a 14 caracteres alfanuméricos.")
    if not 1 <= sequencial <= 99999:
        raise ValueError("Sequencial deve estar entre 1 e 99999.")
    return f"ID{tp_insc}{inscricao.ljust(14, '0')}{momento:%Y%m%d%H%M%S}{sequencial:05d}"


def id_valido(id_evento: str) -> bool:
    return bool(PADRAO_ID.match(id_evento or ""))
