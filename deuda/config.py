"""Lectura de variables de entorno (.env)."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


def _ids(valor: str | None) -> set[int]:
    ids = set()
    for parte in (valor or "").replace(";", ",").split(","):
        parte = parte.strip()
        if parte.lstrip("-").isdigit():
            ids.add(int(parte))
    return ids


@dataclass(frozen=True)
class Config:
    telegram_token: str
    claude_model: str
    allowed_ids: set[int]
    owner_ids: set[int]
    clave_admin: str
    margen_defecto: int
    data_dir: Path

    @classmethod
    def desde_entorno(cls) -> "Config":
        load_dotenv()
        faltan = [v for v in ("TELEGRAM_TOKEN", "CLAVE_ADMIN") if not os.getenv(v)]
        if not os.getenv("ANTHROPIC_API_KEY"):
            faltan.append("ANTHROPIC_API_KEY")
        if faltan:
            raise SystemExit(f"Faltan variables en el archivo .env: {', '.join(faltan)}")
        return cls(
            telegram_token=os.environ["TELEGRAM_TOKEN"].strip(),
            claude_model=os.getenv("CLAUDE_MODEL", "claude-sonnet-5-5").strip() or "claude-sonnet-5-5",
            allowed_ids=_ids(os.getenv("ALLOWED_IDS")),
            owner_ids=_ids(os.getenv("OWNER_IDS")),
            clave_admin=os.environ["CLAVE_ADMIN"].strip(),
            margen_defecto=int(os.getenv("MARGEN_DEFECTO", "40000").replace(".", "") or 40000),
            data_dir=Path(os.getenv("DATA_DIR", "data")),
        )
