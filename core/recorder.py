"""Gravador de tráfego do WebSocket (fase 0: descoberta do protocolo).

Grava em data/recordings/<conta>/<data-hora>.jsonl uma linha por mensagem:
{"ts": ..., "dir": "in"|"out", "t": "...", "bytes": N, "data": {...}}

- Mensagens enviadas (dir "out") são sempre gravadas: são as ações que você faz
  no jogo e é delas que tiramos o formato exato de cada ação.
- Mensagens recebidas guardam até `max_per_type` exemplos de cada tipo; o resto
  só é contado no resumo (summary.json), para o arquivo não explodir.
- Campos sensíveis (token, senha, e-mail...) são trocados por "***" antes de gravar.
- Conteúdo de outros jogadores (chat, amigos, avisos globais de shiny) só é contado, nunca gravado.
"""
from __future__ import annotations

import json
import time
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

SENSITIVE_KEYS = {
    "token", "senha", "password", "email", "cpf", "dispositivo",
    "refreshToken", "turnstile", "cf-turnstile-response", "codigo", "code2fa",
}
# Mensagens recebidas com conteúdo de outros jogadores: só entram na contagem.
COUNT_ONLY_PREFIXES = ("chat", "amigo", "bloqueio", "shiny.captura")


def redact(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: ("***" if k in SENSITIVE_KEYS else redact(v)) for k, v in value.items()}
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
        self.path = self.folder / f"{stamp}.jsonl"
        self._file = self.path.open("a", encoding="utf-8")
        return self.path

    def record(self, direction: str, raw: str | bytes) -> None:
        if self._file is None:
            return
        size = len(raw)
        if isinstance(raw, bytes):
            data: Any = {"_binario": True}
            t = "(binario)"
        else:
            try:
                data = json.loads(raw)
                t = data.get("t", "(sem t)") if isinstance(data, dict) else "(nao-objeto)"
            except json.JSONDecodeError:
                data, t = {"_texto": raw[:2000]}, "(nao-json)"
        key = f"{direction}:{t}"
        self.counts[key] += 1
        if direction == "in" and (self.saved[key] >= self.max_per_type or t.startswith(COUNT_ONLY_PREFIXES)):
            return
        self.saved[key] += 1
        line = {"ts": round(time.time(), 3), "dir": direction, "t": t, "bytes": size, "data": redact(data)}
        self._file.write(json.dumps(line, ensure_ascii=False) + "\n")
        self._file.flush()

    def close(self) -> None:
        if self._file is None:
            return
        self._file.close()
        self._file = None
        if self.path:
            summary = {
                "arquivo": self.path.name,
                "mensagens": dict(sorted(self.counts.items())),
                "gravadas": dict(sorted(self.saved.items())),
            }
            self.path.with_suffix(".summary.json").write_text(
                json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8"
            )
