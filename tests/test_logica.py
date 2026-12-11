"""Pruebas de la lógica sin Telegram ni API real (la lectura de la foto se simula)."""
from __future__ import annotations

import hashlib
import itertools
import sys
from pathlib import Path

import pytest
from openpyxl import load_workbook

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from deuda.db import DB  # noqa: E402
from deuda.servicio import Servicio  # noqa: E402
from deuda.util import (  # noqa: E402
    COINCIDE, NO_COINCIDE, NO_VISIBLE, nombre_archivo_seguro, normalizar_hora, parse_monto, pesos,
    verificar_cuenta,
)

CHAT = 111
_contador = itertools.count(1)
_horas = itertools.count(0)


def lectura(monto=20000, cuenta="****4567", ref=None, fecha="2026-12-09", hora=None, **extra):
    """Simula lo que Claude devolvería al leer una foto."""
    if hora is None:
        n = next(_horas)
        hora = f"{8 + n // 60:02d}:{n % 60:02d}"
    datos = {
        "es_comprobante": True,
        "legible": True,
        "monto": monto,
        "fecha": fecha,
        "hora": hora,
        "cuenta_destino": cuenta,
        "nombre_destino": "Juan Pérez",
        "referencia": ref,
        "banco": "Nequi",
        "observacion": None,
    }
    datos.update(extra)
    return datos


def foto_nueva():
    """Hash distinto para cada 'foto'."""
    h = hashlib.sha256(f"foto-{next(_contador)}".encode()).hexdigest()
    return f"/fotos/{h[:8]}.jpg", h


@pytest.fixture
def srv(tmp_path):
    db = DB(tmp_path / "test.sqlite3")
    s = Servicio(db, tmp_path, margen_defecto=40000)
    yield s
    db.cerrar()


@pytest.fixture
def abierto(srv):
    res = srv.nuevo_ciclo(
        {"nombre": "Juan Pérez", "cuentas": ["3001234567", "0123456789"], "llave": "@juan",
         "deuda": 1800000, "margen": None}
    )
    assert res.ok, res.texto
    return srv


def enviar(srv, lect, foto=None, turno="Ana"):
    ruta, h = foto or foto_nueva()
    return srv.procesar_foto(CHAT, lect, ruta, h, turno)


def saldo(srv):
    return srv.totales(srv.ciclo_abierto())[1]


# ------------------------------------------------------------------ utilidades
def test_formatos():
    assert pesos(1800000) == "$1.800.000"
    assert pesos(-5000) == "-$5.000"
    assert parse_monto("$20.000") == 20000
    assert parse_monto("1.800.000") == 1800000
    assert parse_monto("20.000,00") == 20000
    assert parse_monto(None) is None
    assert normalizar_hora("10:41 p. m.") == "22:41"
    assert normalizar_hora("12:05 AM") == "00:05"
    assert nombre_archivo_seguro("Registro Juan Pérez 2026-12-09 1430/:*") == "Registro Juan Perez 2026-12-09 1430"


@pytest.mark.parametrize(
    "leida,esperado",
    [
        ("3001234567", COINCIDE),
        ("300 123 4567", COINCIDE),
        ("+57 300 123 4567", COINCIDE),
        ("****4567", COINCIDE),
        ("300***4567", COINCIDE),
        ("*******6789", COINCIDE),         # segunda cuenta
        ("Ahorros ****6789", COINCIDE),
        ("@Juan", COINCIDE),               # alias sin distinguir mayúsculas
        ("@pedro", NO_COINCIDE),
        ("****9999", NO_COINCIDE),
        ("301***4567", NO_COINCIDE),       # inicio visible no coincide
        ("3109876543", NO_COINCIDE),
        ("***567", NO_VISIBLE),            # menos de 4 dígitos visibles
        (None, NO_VISIBLE),
        ("", NO_VISIBLE),
    ],
)
def test_verificar_cuenta(leida, esperado):
    assert verificar_cuenta(leida, ["3001234567", "0123456789"], "@juan") == esperado


# ------------------------------------------------------------------ flujo
def test_descuento_correcto(abierto):
    res = enviar(abierto, lectura(20000, ref="8832"))
    assert res.ok
    assert "✅ Registrado #1: $20.000" in res.texto
    assert "ref 8832" in res.texto
    assert "Saldo de Juan Pérez: $1.780.000 (1 transferencia, $20.000 enviados)" in res.texto
    assert "Todavía puedes seguir enviando" in res.texto
    assert "/corregir" in res.texto and "/borrar 1" in res.texto
    assert res.excel is None
    assert saldo(abierto) == 1780000


def test_sin_ciclo_abierto(srv):
    res = enviar(srv, lectura())
    assert not res.ok and "/nuevo" in res.texto


def test_limite_y_excel_una_sola_vez(abierto):
    r1 = enviar(abierto, lectura(1700000, ref="A1"))
    assert "Todavía puedes" in r1.texto and r1.excel is None
    r2 = enviar(abierto, lectura(70000, ref="A2"))  # saldo 30.000 <= 40.000
    assert "🛑 Deja de enviar transferencias" in r2.texto
    assert "$30.000" in r2.texto
    assert r2.excel is not None and r2.excel.exists()
    assert r2.aviso_duenos and "Límite" in r2.aviso_duenos
    # Siguiente foto: repite la advertencia pero NO vuelve a mandar el Excel
    r3 = enviar(abierto, lectura(50000, ref="A3"))
    assert r3.ok
    assert "🛑 Deja de enviar" in r3.texto
    assert "Te pasaste por $20.000" in r3.texto
    assert r3.excel is None and r3.aviso_duenos is None


def test_borrado_reinicia_bandera(abierto):
    enviar(abierto, lectura(1700000, ref="B1"))
    r = enviar(abierto, lectura(70000, ref="B2"))
    assert r.excel is not None
    rb = abierto.borrar(None, "Ana")  # borra el último -> saldo 100.000 > margen
    assert "Todavía puedes" in rb.texto
    assert abierto.ciclo_abierto()["bandera_limite"] == 0
    r = enviar(abierto, lectura(70000, ref="B3"))
    assert r.excel is not None  # se vuelve a avisar porque se reinició la bandera


def test_foto_ilegible(abierto):
    for lect in (
        lectura(legible=False, observacion="Reflejo sobre el monto"),
        lectura(es_comprobante=False),
        lectura(monto=None),
    ):
        res = enviar(abierto, lect)
        assert not res.ok
        assert "📷 No pude leer bien esa foto. No descontí nada." in res.texto
    assert "Reflejo sobre el monto" in enviar(abierto, lectura(legible=False, observacion="Reflejo sobre el monto")).texto
    assert saldo(abierto) == 1800000
    # Ilegible nunca queda en espera
    assert abierto.db.obtener_espera(CHAT) is None
    assert not abierto.aceptar(CHAT).ok


def test_cuenta_no_visible(abierto):
    res = enviar(abierto, lectura(20000, cuenta=None))
    assert not res.ok
    assert "⚠️ Leí $20.000 pero no se ve la cuenta destino" in res.texto
    assert saldo(abierto) == 1800000
    assert abierto.db.obtener_espera(CHAT) is not None


def test_cuenta_equivocada(abierto):
    res = enviar(abierto, lectura(20000, cuenta="****9999"))
    assert not res.ok
    assert "⛔ La cuenta destino (****9999) NO coincide con las de Juan Pérez" in res.texto
    assert res.aviso_duenos and res.foto_duenos
    assert saldo(abierto) == 1800000


def test_misma_transferencia_fotos_distintas_por_referencia(abierto):
    enviar(abierto, lectura(20000, ref="8832"))
    res = enviar(abierto, lectura(20000, ref="8832", hora="23:59"))  # otra foto
    assert not res.ok
    assert "🔁 Esa transferencia ya está registrada en #1" in res.texto
    assert saldo(abierto) == 1780000


def test_misma_transferencia_sin_referencia(abierto):
    enviar(abierto, lectura(20000, ref=None, cuenta="****4567", fecha="2026-12-09", hora="10:41"))
    res = enviar(abierto, lectura(20000, ref=None, cuenta="300***4567", fecha="09/12/2026", hora="10:41 a. m."))
    assert not res.ok and "🔁" in res.texto
    # Misma cuenta y monto pero distinta hora: es otra transferencia
    res = enviar(abierto, lectura(20000, ref=None, cuenta="****4567", fecha="2026-12-09", hora="11:15"))
    assert res.ok
    assert saldo(abierto) == 1760000


def test_misma_foto_exacta(abierto):
    foto = foto_nueva()
    assert enviar(abierto, lectura(20000, ref="X1"), foto=foto).ok
    res = enviar(abierto, lectura(20000, ref="X1"), foto=foto)
    assert not res.ok
    assert "Esa foto ya está registrada en #1" in res.texto
    assert saldo(abierto) == 1780000


def test_aceptar(abierto):
    enviar(abierto, lectura(20000, cuenta=None))
    res = abierto.aceptar(CHAT, "Ana")
    assert res.ok
    assert "aceptada manualmente: no se veía la cuenta destino" in res.texto
    assert saldo(abierto) == 1780000
    assert abierto.db.obtener_espera(CHAT) is None
    # No se puede aceptar dos veces
    assert not abierto.aceptar(CHAT).ok
    assert saldo(abierto) == 1780000


def test_nueva_foto_descarta_espera(abierto):
    enviar(abierto, lectura(20000, cuenta="****9999"))
    enviar(abierto, lectura(30000, ref="Z9"))  # foto buena: descarta la espera
    assert not abierto.aceptar(CHAT).ok
    assert saldo(abierto) == 1770000


def test_borrar_con_recalculo(abierto):
    enviar(abierto, lectura(20000, ref="1"))
    enviar(abierto, lectura(30000, ref="2"))
    enviar(abierto, lectura(50000, ref="3"))
    assert saldo(abierto) == 1700000
    res = abierto.borrar(2, "Luisa")
    assert res.ok and "Borré el #2 ($30.000)" in res.texto
    assert saldo(abierto) == 1730000
    res = abierto.borrar(None)  # el último activo (#3)
    assert "#3" in res.texto and saldo(abierto) == 1780000
    # Se conserva para auditoría
    fila = abierto.db.uno("SELECT * FROM registros WHERE numero=2")
    assert fila["estado"] == "eliminado" and fila["eliminado_en"] and fila["eliminado_por"] == "Luisa"
    assert not abierto.borrar(2).ok  # ya no está activo
    # Una foto borrada se puede volver a enviar
    res = enviar(abierto, lectura(30000, ref="2"))
    assert res.ok and "#4" in res.texto


def test_corregir(abierto):
    enviar(abierto, lectura(20000, ref="1"))
    res = abierto.corregir(25000)
    assert res.ok and "$20.000 → $25.000" in res.texto
    assert saldo(abierto) == 1775000
    fila = abierto.db.uno("SELECT * FROM registros WHERE numero=1")
    assert fila["monto"] == 25000 and "antes $20.000" in fila["nota"]


def test_cerrar(abierto):
    enviar(abierto, lectura(20000, ref="1"))
    res = abierto.cerrar()
    assert res.ok and res.excel and res.excel.exists() and res.aviso_duenos
    assert abierto.ciclo_abierto() is None
    assert "Juan Pérez" in abierto.texto_historial()
    assert abierto.excel_historial(1).excel.exists()
    # Fotos sin ciclo
    assert not enviar(abierto, lectura(20000, ref="2")).ok
    # Se puede abrir uno nuevo
    assert abierto.nuevo_ciclo({"nombre": "Pedro", "cuentas": ["3111111111"], "llave": None, "deuda": 500000}).ok


def test_no_abrir_con_otro_abierto(abierto):
    res = abierto.nuevo_ciclo({"nombre": "Pedro", "cuentas": [], "llave": None, "deuda": 1000})
    assert not res.ok and "/cerrar" in res.texto
    assert abierto.ciclo_abierto()["vendedor"] == "Juan Pérez"


def test_nuevo_faltan_datos(srv):
    res = srv.nuevo_ciclo({"nombre": None, "cuentas": [], "llave": None, "deuda": None})
    assert not res.ok and "nombre" in res.texto and "deuda" in res.texto
    assert srv.ciclo_abierto() is None
    res = srv.nuevo_ciclo({"nombre": "Juan", "cuentas": ["300"], "llave": None, "deuda": "1.800.000", "margen": "50.000"})
    assert res.ok and "$1.800.000" in res.texto and "$50.000" in res.texto


def test_turno(abierto):
    assert abierto.pregunta_turno() is not None
    assert abierto.pregunta_turno() is None  # solo una vez al día
    abierto.set_turno("Ana")
    assert abierto.turno_actual() == "Ana"
    enviar(abierto, lectura(20000, ref="1"), turno=abierto.turno_actual())
    assert "Ana" in abierto.texto_registro()


def test_contenido_excel(abierto):
    enviar(abierto, lectura(20000, ref="8832", cuenta="****4567"))
    enviar(abierto, lectura(30000, ref="8833", cuenta="300***4567"))
    enviar(abierto, lectura(40000, ref="8834"))
    abierto.borrar(2, "Ana")
    ruta = abierto.excel_actual().excel
    assert ruta.name.startswith("Registro Juan Perez ") and ruta.suffix == ".xlsx"
    assert all(c.isalnum() or c in " ._-" for c in ruta.name)

    wb = load_workbook(ruta)
    assert wb.sheetnames == ["Registro", "Resumen", "Eliminados"]
    h = wb["Registro"]
    encabezado = [c.value for c in h[1]]
    assert encabezado[:7] == ["N°", "Fecha", "Día", "Hora", "Monto enviado", "Saldo antes", "Saldo después"]
    assert h.freeze_panes == "A2"
    assert h["A1"].font.bold
    filas = list(h.iter_rows(min_row=2, values_only=True))
    assert len(filas) == 3  # 2 activas + total
    assert filas[0][0] == 1 and filas[0][4] == 20000 and filas[0][5] == 1800000 and filas[0][6] == 1780000
    assert filas[1][0] == 3 and filas[1][4] == 40000 and filas[1][5] == 1780000 and filas[1][6] == 1740000
    assert filas[0][2] in ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")
    assert filas[0][8] == "8832" and filas[0][11] == "Ana"
    assert filas[2][0] == "TOTAL ENVIADO" and filas[2][4] == 60000 and filas[2][6] == 1740000
    assert "#,##0" in h["E2"].number_format

    r = {row[0]: row[1] for row in wb["Resumen"].iter_rows(values_only=True)}
    assert r["Vendedor"] == "Juan Pérez"
    assert r["Deuda inicial"] == 1800000 and r["Total enviado"] == 60000
    assert r["Saldo pendiente"] == 1740000 and r["Margen"] == 40000
    assert r["Número de transferencias"] == 2
    assert "3001234567" in r["Cuentas"] and r["Llave"] == "@juan"

    el = list(wb["Eliminados"].iter_rows(min_row=2, values_only=True))
    assert len(el) == 1 and el[0][0] == 2 and el[0][2] == 30000 and el[0][7] == "Ana"


def test_registro_texto(abierto):
    for i in range(30):
        enviar(abierto, lectura(1000, ref=f"R{i}"))
    t = abierto.texto_registro()
    assert "Últimas 25 de 30" in t and "#30" in t and "#5 " not in t and "Excel" in t
