"""Gravação de arquivos sem risco de deixar um arquivo pela metade.

Escreve num .tmp ao lado e troca de uma vez (os.replace é atômico no mesmo disco):
se o app cair ou o OneDrive travar no meio, o arquivo antigo continua inteiro.
"""
from __future__ import annotations

import os
from pathlib import Path


def write_text_atomic(path: Path, text: str, encoding: str = "utf-8") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with tmp.open("w", encoding=encoding) as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
