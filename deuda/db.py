"""Base de datos SQLite. Todas las escrituras pasan por un bloqueo."""
from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path

ESQUEMA = """
CREATE TABLE IF NOT EXISTS ciclos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    vendedor TEXT NOT NULL,
    cuentas TEXT NOT NULL DEFAULT '[]',
    llave TEXT,
    deuda INTEGER NOT NULL,
    margen INTEGER NOT NULL,
    estado TEXT NOT NULL DEFAULT 'abierto',
    bandera_limite INTEGER NOT NULL DEFAULT 0,
    creado TEXT NOT NULL,
    cerrado TEXT
);

CREATE TABLE IF NOT EXISTS registros (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ciclo_id INTEGER NOT NULL REFERENCES ciclos(id),
    numero INTEGER NOT NULL,
    hora_llegada TEXT NOT NULL,
    monto INTEGER NOT NULL,
    cuenta_leida TEXT,
    nombre_destino TEXT,
    referencia TEXT,
    fecha_foto TEXT,
    hora_foto TEXT,
    fecha_hora_foto TEXT,
    banco TEXT,
    turno TEXT,
    nota TEXT,
    ruta_foto TEXT,
    hash_foto TEXT,
    estado TEXT NOT NULL DEFAULT 'activo',
    eliminado_en TEXT,
    eliminado_por TEXT
);
CREATE INDEX IF NOT EXISTS idx_registros_ciclo ON registros(ciclo_id, estado);

CREATE TABLE IF NOT EXISTS espera (
    chat_id INTEGER PRIMARY KEY,
    ciclo_id INTEGER NOT NULL,
    datos TEXT NOT NULL,
    motivo TEXT NOT NULL,
    creado TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ajustes (
    clave TEXT PRIMARY KEY,
    valor TEXT
);
"""


class DB:
    def __init__(self, ruta: Path | str):
        self.ruta = str(ruta)
        if self.ruta != ":memory:":
            Path(self.ruta).parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.con = sqlite3.connect(self.ruta, check_same_thread=False, isolation_level=None)
        self.con.row_factory = sqlite3.Row
        self.con.execute("PRAGMA journal_mode=WAL" if self.ruta != ":memory:" else "PRAGMA journal_mode=MEMORY")
        self.con.execute("PRAGMA foreign_keys=ON")
        self.con.executescript(ESQUEMA)

    # ---------------------------------------------------------------- básicos
    def uno(self, sql: str, params=()) -> sqlite3.Row | None:
        with self.lock:
            return self.con.execute(sql, params).fetchone()

    def todos(self, sql: str, params=()) -> list[sqlite3.Row]:
        with self.lock:
            return self.con.execute(sql, params).fetchall()

    def ejecutar(self, sql: str, params=()) -> int:
        with self.lock:
            cur = self.con.execute(sql, params)
            return cur.lastrowid

    def transaccion(self):
        """Uso: with db.transaccion(): ...  (bloqueo + BEGIN/COMMIT)."""
        return _Transaccion(self)

    # ---------------------------------------------------------------- ajustes
    def get_ajuste(self, clave: str, defecto=None):
        fila = self.uno("SELECT valor FROM ajustes WHERE clave=?", (clave,))
        return fila["valor"] if fila else defecto

    def set_ajuste(self, clave: str, valor) -> None:
        self.ejecutar(
            "INSERT INTO ajustes(clave, valor) VALUES(?, ?) "
            "ON CONFLICT(clave) DO UPDATE SET valor=excluded.valor",
            (clave, None if valor is None else str(valor)),
        )

    # ---------------------------------------------------------------- espera
    def guardar_espera(self, chat_id: int, ciclo_id: int, datos: dict, motivo: str, creado: str):
        self.ejecutar(
            "INSERT INTO espera(chat_id, ciclo_id, datos, motivo, creado) VALUES(?,?,?,?,?) "
            "ON CONFLICT(chat_id) DO UPDATE SET ciclo_id=excluded.ciclo_id, datos=excluded.datos, "
            "motivo=excluded.motivo, creado=excluded.creado",
            (chat_id, ciclo_id, json.dumps(datos, ensure_ascii=False), motivo, creado),
        )

    def obtener_espera(self, chat_id: int) -> dict | None:
        fila = self.uno("SELECT * FROM espera WHERE chat_id=?", (chat_id,))
        if not fila:
            return None
        return {
            "ciclo_id": fila["ciclo_id"],
            "datos": json.loads(fila["datos"]),
            "motivo": fila["motivo"],
            "creado": fila["creado"],
        }

    def borrar_espera(self, chat_id: int) -> None:
        self.ejecutar("DELETE FROM espera WHERE chat_id=?", (chat_id,))

    def cerrar(self):
        with self.lock:
            self.con.close()


class _Transaccion:
    def __init__(self, db: DB):
        self.db = db

    def __enter__(self):
        self.db.lock.acquire()
        self.db.con.execute("BEGIN IMMEDIATE")
        return self.db

    def __exit__(self, tipo, valor, tb):
        try:
            if tipo is None:
                self.db.con.execute("COMMIT")
            else:
                self.db.con.execute("ROLLBACK")
        finally:
            self.db.lock.release()
        return False
