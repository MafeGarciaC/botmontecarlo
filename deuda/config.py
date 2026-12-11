"""Lectura de variables de entorno (.env)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

GEMINI_MODELO_DEFECTO = "gemini-flash-latest"
CLAUDE_MODELO_DEFECTO = "claude-sonnet-5-5"


def _ids(valor: str | None) -> set[int]:
    ids = set()
    for parte in (valor or "").replace(";", ",").split(","):
        parte = parte.strip()
        if parte.lstrip("-").isdigit():
            ids.add(int(parte))
    return ids


def _env(nombre: str) -> str:
    return (os.getenv(nombre) or "").strip()


@dataclass(frozen=True)
class Config:
    telegram_token: str = field(repr=False)
    claude_model: str
    allowed_ids: set[int]
    owner_ids: set[int]
    clave_admin: str = field(repr=False)
    margen_defecto: int = 40000
    data_dir: Path = Path("data")
    lector: str = "claude"  # "gemini" o "claude"
    gemini_api_key: str = field(default="", repr=False)
    gemini_model: str = GEMINI_MODELO_DEFECTO

    @property
    def modelo(self) -> str:
        return self.gemini_model if self.lector == "gemini" else self.claude_model

    @classmethod
    def desde_entorno(cls) -> "Config":
        load_dotenv()
        lector = _env("LECTOR").lower()
        if not lector:
            # Sin LECTOR explícito: Gemini si solo está su clave; si no, Claude.
            lector = "gemini" if _env("GEMINI_API_KEY") and not _env("ANTHROPIC_API_KEY") else "claude"
        if lector not in ("gemini", "claude"):
            raise SystemExit("LECTOR en el archivo .env debe ser gemini o claude")
        faltan = [v for v in ("TELEGRAM_TOKEN", "CLAVE_ADMIN") if not _env(v)]
        clave_ia = "GEMINI_API_KEY" if lector == "gemini" else "ANTHROPIC_API_KEY"
        if not _env(clave_ia):
            faltan.append(clave_ia)
        if faltan:
            raise SystemExit(f"Faltan variables en el archivo .env: {', '.join(faltan)}")
        return cls(
            lector=lector,
            telegram_token=_env("TELEGRAM_TOKEN"),
            claude_model=_env("CLAUDE_MODEL") or CLAUDE_MODELO_DEFECTO,
            gemini_api_key=_env("GEMINI_API_KEY"),
            gemini_model=_env("GEMINI_MODEL") or GEMINI_MODELO_DEFECTO,
            allowed_ids=_ids(os.getenv("ALLOWED_IDS")),
            owner_ids=_ids(os.getenv("OWNER_IDS")),
            clave_admin=_env("CLAVE_ADMIN"),
            margen_defecto=int(_env("MARGEN_DEFECTO").replace(".", "") or 40000),
            data_dir=Path(_env("DATA_DIR") or "data"),
        )
