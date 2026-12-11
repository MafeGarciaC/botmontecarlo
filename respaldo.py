"""Copia de seguridad de la carpeta data/ en un .zip dentro de respaldos/.

Uso:  python respaldo.py            (o programarlo con cron / Programador de tareas)
La base de datos se copia con la API de respaldo de SQLite, así que funciona
aunque el bot esté corriendo.
"""
from __future__ import annotations

import os
import sqlite3
import sys
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv


def respaldar(data_dir: Path, destino: Path) -> Path:
    destino.mkdir(parents=True, exist_ok=True)
    nombre = destino / f"respaldo-{datetime.now().strftime('%Y-%m-%d-%H%M%S')}.zip"
    db = data_dir / "deuda.sqlite3"
    with tempfile.TemporaryDirectory() as tmp, zipfile.ZipFile(nombre, "w", zipfile.ZIP_DEFLATED) as z:
        if db.exists():
            copia = Path(tmp) / "deuda.sqlite3"
            origen = sqlite3.connect(db)
            dest = sqlite3.connect(copia)
            with dest:
                origen.backup(dest)
            origen.close()
            dest.close()
            z.write(copia, "data/deuda.sqlite3")
        for ruta in data_dir.rglob("*"):
            if ruta.is_file() and not ruta.name.startswith("deuda.sqlite3"):
                z.write(ruta, Path("data") / ruta.relative_to(data_dir))
    return nombre


if __name__ == "__main__":
    load_dotenv()
    data = Path(os.getenv("DATA_DIR", "data"))
    if not data.exists():
        sys.exit(f"No existe la carpeta {data}")
    destino = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("respaldos")
    print(f"Respaldo creado: {respaldar(data, destino)}")
