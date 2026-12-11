"""Generación del Excel (hojas Registro, Resumen y Eliminados)."""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from .util import ahora, nombre_archivo_seguro, nombre_dia, pesos

FORMATO_PESOS = '"$"#,##0'
RELLENO_ENCABEZADO = PatternFill("solid", fgColor="1F4E78")
FUENTE_ENCABEZADO = Font(bold=True, color="FFFFFF")
RELLENO_TOTAL = PatternFill("solid", fgColor="DDEBF7")

COLUMNAS_REGISTRO = [
    ("N°", 6),
    ("Fecha", 12),
    ("Día", 11),
    ("Hora", 10),
    ("Monto enviado", 15),
    ("Saldo antes", 15),
    ("Saldo después", 15),
    ("Cuenta leída", 20),
    ("Referencia", 18),
    ("Fecha/hora en la foto", 22),
    ("Banco", 16),
    ("Turno", 12),
    ("Nota", 40),
]

COLUMNAS_ELIMINADOS = [
    ("N°", 6),
    ("Llegó", 18),
    ("Monto", 15),
    ("Cuenta leída", 20),
    ("Referencia", 18),
    ("Turno que lo registró", 20),
    ("Eliminado el", 18),
    ("Eliminado por (turno)", 20),
    ("Nota", 40),
]


def _encabezado(hoja, columnas):
    for i, (titulo, ancho) in enumerate(columnas, start=1):
        celda = hoja.cell(row=1, column=i, value=titulo)
        celda.font = FUENTE_ENCABEZADO
        celda.fill = RELLENO_ENCABEZADO
        celda.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        hoja.column_dimensions[get_column_letter(i)].width = ancho
    hoja.freeze_panes = "A2"


def _dt(texto: str) -> datetime:
    return datetime.fromisoformat(texto)


def generar_excel(ciclo, activos, eliminados, carpeta: Path) -> Path:
    """Crea el archivo y devuelve su ruta.

    `ciclo` y los registros son filas sqlite3.Row (o dicts con las mismas llaves).
    `activos` debe venir ordenado por número.
    """
    carpeta.mkdir(parents=True, exist_ok=True)
    generado = ahora()
    wb = Workbook()

    # ------------------------------------------------------------ Registro
    hoja = wb.active
    hoja.title = "Registro"
    _encabezado(hoja, COLUMNAS_REGISTRO)
    saldo = ciclo["deuda"]
    total = 0
    fila = 2
    for r in activos:
        llegada = _dt(r["hora_llegada"])
        antes = saldo
        saldo -= r["monto"]
        total += r["monto"]
        valores = [
            r["numero"],
            llegada.strftime("%d/%m/%Y"),
            nombre_dia(llegada),
            llegada.strftime("%I:%M %p"),
            r["monto"],
            antes,
            saldo,
            r["cuenta_leida"] or "",
            r["referencia"] or "",
            r["fecha_hora_foto"] or "",
            r["banco"] or "",
            r["turno"] or "",
            r["nota"] or "",
        ]
        for col, v in enumerate(valores, start=1):
            hoja.cell(row=fila, column=col, value=v)
        for col in (5, 6, 7):
            hoja.cell(row=fila, column=col).number_format = FORMATO_PESOS
        fila += 1

    # Fila de total
    hoja.cell(row=fila, column=1, value="TOTAL ENVIADO")
    hoja.cell(row=fila, column=5, value=total).number_format = FORMATO_PESOS
    hoja.cell(row=fila, column=6, value="Saldo final")
    hoja.cell(row=fila, column=7, value=saldo).number_format = FORMATO_PESOS
    for col in range(1, len(COLUMNAS_REGISTRO) + 1):
        c = hoja.cell(row=fila, column=col)
        c.font = Font(bold=True)
        c.fill = RELLENO_TOTAL

    # ------------------------------------------------------------ Resumen
    res = wb.create_sheet("Resumen")
    cuentas = json.loads(ciclo["cuentas"] or "[]")
    datos = [
        ("Vendedor", ciclo["vendedor"]),
        ("Cuentas", ", ".join(cuentas) if cuentas else "(ninguna)"),
        ("Llave", ciclo["llave"] or "(ninguna)"),
        ("Deuda inicial", ciclo["deuda"]),
        ("Total enviado", total),
        ("Saldo pendiente", ciclo["deuda"] - total),
        ("Margen", ciclo["margen"]),
        ("Número de transferencias", len(activos)),
        ("Estado del ciclo", ciclo["estado"]),
        ("Ciclo creado", _dt(ciclo["creado"]).strftime("%d/%m/%Y %I:%M %p")),
        ("Ciclo cerrado", _dt(ciclo["cerrado"]).strftime("%d/%m/%Y %I:%M %p") if ciclo["cerrado"] else ""),
        ("Generado", generado.strftime("%d/%m/%Y %I:%M %p")),
    ]
    for i, (k, v) in enumerate(datos, start=1):
        res.cell(row=i, column=1, value=k).font = Font(bold=True)
        c = res.cell(row=i, column=2, value=v)
        if k in ("Deuda inicial", "Total enviado", "Saldo pendiente", "Margen"):
            c.number_format = FORMATO_PESOS
    res.column_dimensions["A"].width = 26
    res.column_dimensions["B"].width = 45

    # ------------------------------------------------------------ Eliminados
    if eliminados:
        el = wb.create_sheet("Eliminados")
        _encabezado(el, COLUMNAS_ELIMINADOS)
        for i, r in enumerate(eliminados, start=2):
            valores = [
                r["numero"],
                _dt(r["hora_llegada"]).strftime("%d/%m/%Y %I:%M %p"),
                r["monto"],
                r["cuenta_leida"] or "",
                r["referencia"] or "",
                r["turno"] or "",
                _dt(r["eliminado_en"]).strftime("%d/%m/%Y %I:%M %p") if r["eliminado_en"] else "",
                r["eliminado_por"] or "",
                r["nota"] or "",
            ]
            for col, v in enumerate(valores, start=1):
                el.cell(row=i, column=col, value=v)
            el.cell(row=i, column=3).number_format = FORMATO_PESOS

    nombre = nombre_archivo_seguro(
        f"Registro {ciclo['vendedor']} {generado.strftime('%Y-%m-%d %H%M')}"
    ) + ".xlsx"
    ruta = carpeta / nombre
    # Evitar sobrescribir si se generan dos en el mismo minuto
    n = 2
    while ruta.exists():
        ruta = carpeta / nombre.replace(".xlsx", f" ({n}).xlsx")
        n += 1
    wb.save(ruta)
    return ruta


__all__ = ["generar_excel", "pesos"]
