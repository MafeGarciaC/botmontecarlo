"""Utilidades: dinero, fechas en Bogotá, normalización y comparación de cuentas."""
from __future__ import annotations

import re
import unicodedata
from datetime import datetime
from zoneinfo import ZoneInfo

TZ = ZoneInfo("America/Bogota")

DIAS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]


def ahora() -> datetime:
    return datetime.now(TZ)


def pesos(valor: int) -> str:
    """1800000 -> '$1.800.000' (negativos: '-$5.000')."""
    signo = "-" if valor < 0 else ""
    return f"{signo}${abs(int(valor)):,}".replace(",", ".")


def parse_monto(texto) -> int | None:
    """Convierte '1.800.000', '$20.000', '20000', 20000 en entero. None si no se puede.

    En Colombia el punto separa miles. Si viene ',00' o '.00' al final (centavos) se ignora.
    """
    if texto is None:
        return None
    if isinstance(texto, bool):
        return None
    if isinstance(texto, int):
        return texto
    if isinstance(texto, float):
        return int(round(texto))
    s = str(texto).strip()
    s = re.sub(r"[,\.]00$", "", s)  # centavos en cero
    digitos = re.sub(r"\D", "", s)
    if not digitos:
        return None
    return int(digitos)


def hora_ampm(dt: datetime) -> str:
    """'10:41 AM'"""
    return dt.strftime("%I:%M %p")


def fecha_corta(dt: datetime) -> str:
    """'09/12 10:41 AM'"""
    return f"{dt.strftime('%d/%m')} {hora_ampm(dt)}"


def nombre_dia(dt: datetime) -> str:
    return DIAS[dt.weekday()]


def sin_tildes(texto: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFKD", texto) if not unicodedata.combining(c)
    )


def nombre_archivo_seguro(texto: str) -> str:
    """Solo letras, números, espacios, punto, guion y guion bajo."""
    limpio = re.sub(r"[^A-Za-z0-9 ._-]", "", sin_tildes(texto))
    limpio = re.sub(r"\s+", " ", limpio).strip()
    return limpio or "Registro"


def solo_digitos(texto) -> str:
    return re.sub(r"\D", "", str(texto or ""))


def normalizar_referencia(ref) -> str | None:
    if ref is None:
        return None
    r = re.sub(r"[^A-Za-z0-9]", "", str(ref)).upper()
    return r or None


def normalizar_fecha(fecha) -> str | None:
    """Acepta 'AAAA-MM-DD' o 'DD/MM/AAAA' y devuelve 'AAAA-MM-DD'. Si no reconoce, texto limpio."""
    if not fecha:
        return None
    s = str(fecha).strip()
    m = re.search(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", s)
    if m:
        return f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    m = re.search(r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{2,4})", s)
    if m:
        anio = m.group(3)
        if len(anio) == 2:
            anio = "20" + anio
        return f"{anio}-{int(m.group(2)):02d}-{int(m.group(1)):02d}"
    return re.sub(r"\s+", " ", s.lower())


def normalizar_hora(hora) -> str | None:
    """'10:41 a. m.' / '10:41 AM' / '22:41' -> 'HH:MM' en 24 horas."""
    if not hora:
        return None
    s = str(hora).strip().lower()
    m = re.search(r"(\d{1,2})[:.h](\d{2})", s)
    if not m:
        return None
    h, mi = int(m.group(1)), int(m.group(2))
    resto = re.sub(r"[\s.]", "", s[m.end():])
    if resto.startswith("pm") and h < 12:
        h += 12
    elif resto.startswith("am") and h == 12:
        h = 0
    return f"{h:02d}:{mi:02d}"


# ---------------------------------------------------------------- cuentas

COINCIDE = "coincide"
NO_COINCIDE = "no_coincide"
NO_VISIBLE = "no_visible"

MIN_DIGITOS_VISIBLES = 4


def es_alias(texto: str | None) -> bool:
    return bool(texto) and "@" in str(texto)


def _alias(texto: str) -> str:
    return re.sub(r"\s+", "", str(texto)).lower().lstrip("@")


def verificar_cuenta(cuenta_leida: str | None, cuentas: list[str], llave: str | None) -> str:
    """Compara la cuenta que se ve en la foto con las del vendedor.

    Devuelve COINCIDE, NO_COINCIDE o NO_VISIBLE.
    - Alias (con @): se compara sin distinguir mayúsculas contra la llave.
    - Números: se quitan espacios y guiones; los caracteres de máscara (*, x, •, etc.)
      se tratan como "dígitos ocultos". Lo visible debe coincidir con el inicio y el final.
    - Se exigen al menos 4 dígitos visibles para dar la cuenta por verificada.
    """
    if not cuenta_leida or not str(cuenta_leida).strip():
        return NO_VISIBLE
    texto = str(cuenta_leida).strip()

    if es_alias(texto):
        if llave and es_alias(llave):
            return COINCIDE if _alias(texto) == _alias(llave) else NO_COINCIDE
        # Se ve un alias, pero el vendedor no tiene alias registrado: no coincide.
        return NO_COINCIDE

    # Números del vendedor (cuentas + llave si es numérica)
    numeros = [solo_digitos(c) for c in cuentas if solo_digitos(c)]
    if llave and not es_alias(llave) and solo_digitos(llave):
        numeros.append(solo_digitos(llave))

    compacto = re.sub(r"[\s\-+().]", "", texto)
    visibles = solo_digitos(compacto)
    if len(visibles) < MIN_DIGITOS_VISIBLES:
        return NO_VISIBLE

    # Construir patrón: dígitos literales, cualquier otra cosa = dígitos ocultos.
    partes = re.findall(r"\d+|\D+", compacto)
    enmascarada = any(not p.isdigit() for p in partes)
    if not enmascarada:
        for n in numeros:
            if visibles == n or visibles == "57" + n:  # +57 de celulares
                return COINCIDE
        return NO_COINCIDE

    patron = "".join(re.escape(p) if p.isdigit() else r"\d*" for p in partes)
    regex = re.compile(patron)
    for n in numeros:
        if len(visibles) <= len(n) and (regex.fullmatch(n) or regex.fullmatch("57" + n)):
            return COINCIDE
    return NO_COINCIDE
