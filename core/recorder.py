"""Gravador de tráfego do WebSocket (fase 0: descoberta do protocolo).

Desligado por padrão: liga com `"record_traffic": true` na conta, em data/config.json.

Grava em data/recordings/<conta>/<data-hora>.jsonl uma linha por mensagem:
{"ts": ..., "dir": "in"|"out", "t": "...", "bytes": N, "data": {...}}

- Mensagens enviadas (dir "out") são gravadas inteiras: são as ações que você faz
  no jogo e é delas que tiramos o formato exato de cada ação.
- Mensagens recebidas guardam até `max_per_type` exemplos de cada tipo; o resto
  só é contado no resumo (summary.json), para o arquivo não explodir.
- Campos sensíveis são trocados por "***" antes de gravar. O nome do campo é comparado
  sem diferenciar maiúsculas e por pedaço (deviceId, accessToken, emailConta...).
- Texto que não é JSON nunca é gravado, só o tamanho.
- Conversa e conteúdo de outros jogadores (chat, amigos, DMs, tickets, comércio, perfis,
  avisos globais de shiny) só é contado, nunca gravado, nos dois sentidos.
"""
from __future__ import annotations

import json
import logging
import time
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

from core.fileio import write_text_atomic

log = logging.getLogger(__name__)

# Pedaços de nome de campo que indicam segredo ou dado pessoal (comparados em minúsculas,
# sem "_" e "-"). "passe" (Passe de Batalha) não entra: por isso "password" e não "pass".
SENSITIVE_KEY_PARTS = (
    "token", "senha", "password", "passwd", "email", "mail", "cpf", "telefone", "phone",
    "dispositivo", "device", "turnstile", "captcha", "codigo", "code2fa", "2fa", "otp",
    "jwt", "auth", "cookie", "secret", "segredo", "sessao", "session",
)
# "ip" é curto demais para comparar por pedaço (tipo, equipe, shiny...): só nomes exatos.
SENSITIVE_EXACT_KEYS = {"ip", "ipaddress", "enderecoip", "clientip", "remoteip", "ipcliente"}

# Mensagens com conversa ou conteúdo de outros jogadores: só entram na contagem.
COUNT_ONLY_PREFIXES = (
    "chat", "amigo", "bloqueio", "shiny.captura", "comercio", "ticket", "perfil", "guild.chat",
    "suporte", "market.anunciarChat",
)


def _sensitive(key: str) -> bool:
    k = str(key).lower().replace("_", "").replace("-", "")
    return k in SENSITIVE_EXACT_KEYS or any(part in k for part in SENSITIVE_KEY_PARTS)


def redact(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: ("***" if _sensitive(k) else redact(v)) for k, v in value.items()}
    if isinstance(value, list):
        return [redact(v) for v in value]
    return value


class TrafficRecorder:
    def __init__(self, folder: Path, max_per_type: int = 300) -> None:
        self.folder = folder
        self.max_per_type = max_per_type
        self.counts: Counter[str] = Counter()
        self.saved: Counter[str] = Counter()
        self._file = None
        self.path: Path | None = None

    def open(self) -> Path:
        self.folder.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        path = self.folder / f"{stamp}.jsonl"
        n = 1
        while path.exists():
            n += 1
            path = self.folder / f"{stamp}-{n}.jsonl"
        self.path = path
        self._file = self.path.open("a", encoding="utf-8")
        return self.path

    def record(self, direction: str, raw: str | bytes) -> None:
        """Nunca levanta erro: uma mensagem estranha do jogo não pode derrubar quem chamou."""
        if self._file is None:
            return
        try:
            self._record(direction, raw)
        except Exception:
            log.exception("gravador: mensagem ignorada")

    def _record(self, direction: str, raw: str | bytes) -> None:
        size = len(raw)
        if isinstance(raw, bytes):
            data: Any = {"_binario": True}
            t = "(binario)"
        else:
            try:
                data = json.loads(raw)
            except json.JSONDecodeError:
                data, t = {"_nao_json": True}, "(nao-json)"
            else:
                if isinstance(data, dict):
                    t = data.get("t")
                    t = t if isinstance(t, str) and t else "(sem t)"
                else:
                    t = "(nao-objeto)"
        key = f"{direction}:{t}"
        self.counts[key] += 1
        if t.startswith(COUNT_ONLY_PREFIXES):
            return
        if direction == "in" and self.saved[key] >= self.max_per_type:
            return
        self.saved[key] += 1
        line = {"ts": round(time.time(), 3), "dir": direction, "t": t, "bytes": size, "data": redact(data)}
        self._file.write(json.dumps(line, ensure_ascii=False) + "\n")
        self._file.flush()

    def close(self) -> None:
        if self._file is None:
            return
        try:
            self._file.close()
        finally:
            self._file = None
        if self.path:
            summary = {
                "arquivo": self.path.name,
                "mensagens": dict(sorted(self.counts.items())),
                "gravadas": dict(sorted(self.saved.items())),
            }
            try:
                write_text_atomic(self.path.with_suffix(".summary.json"),
                                  json.dumps(summary, indent=2, ensure_ascii=False))
            except OSError as exc:
                log.warning("gravador: não salvou o resumo: %s", exc)
