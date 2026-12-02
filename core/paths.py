"""Caminhos do projeto.

Config, gravações, cache e logs ficam em data/, dentro do projeto.
Os perfis do Chrome (login de cada conta) ficam fora, em %LOCALAPPDATA%\\OaksLab\\profiles:
o projeto pode estar numa pasta do OneDrive, e o sync travando os arquivos do Chrome derruba o login.
"""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
CONFIG_FILE = DATA_DIR / "config.json"
RECORDINGS_DIR = DATA_DIR / "recordings"
CACHE_DIR = DATA_DIR / "cache"
LOGS_DIR = DATA_DIR / "logs"
MEASURE_DIR = DATA_DIR / "measure"

_LOCAL = os.environ.get("LOCALAPPDATA")
PROFILES_DIR = Path(_LOCAL) / "OaksLab" / "profiles" if _LOCAL else DATA_DIR / "profiles"

# Reutiliza perfis existentes para preservar o login de instalações anteriores.
if _LOCAL:
    _legacy_profiles = Path(_LOCAL) / "PokeIdleBot" / "profiles"
    if _legacy_profiles.exists() and not PROFILES_DIR.exists():
        PROFILES_DIR = _legacy_profiles


def ensure_dirs() -> None:
    for d in (DATA_DIR, PROFILES_DIR, RECORDINGS_DIR, CACHE_DIR, LOGS_DIR, MEASURE_DIR):
        d.mkdir(parents=True, exist_ok=True)


def profile_dir(instance_id: str) -> Path:
    return PROFILES_DIR / instance_id


def recordings_dir(instance_id: str) -> Path:
    return RECORDINGS_DIR / instance_id
