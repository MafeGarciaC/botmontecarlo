"""Lógica del negocio, sin Telegram ni API: se puede probar sola."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from .db import DB
from .excel import generar_excel
from .util import (
    COINCIDE,
    NO_COINCIDE,
    ahora,
    fecha_corta,
    normalizar_fecha,
    normalizar_hora,
    normalizar_referencia,
    parse_monto,
    pesos,
    solo_digitos,
    verificar_cuenta,
)

SIN_TURNO = "(sin turno)"


@dataclass
class Resultado:
    texto: str
    excel: Path | None = None          # Excel para enviar al chat (y a los dueños)
    aviso_duenos: str | None = None    # Texto a enviar a OWNER_IDS
    foto_duenos: str | None = None     # Ruta de la foto a adjuntar al aviso
    ok: bool = True
    extra: dict = field(default_factory=dict)


class Servicio:
    def __init__(self, db: DB, data_dir: Path | str, margen_defecto: int = 40000):
        self.db = db
        self.data_dir = Path(data_dir)
        self.dir_excel = self.data_dir / "excel"
        self.margen_defecto = margen_defecto

    # ================================================================ ciclo
    def ciclo_abierto(self):
        return self.db.uno("SELECT * FROM ciclos WHERE estado='abierto' ORDER BY id DESC LIMIT 1")

    def _ciclo(self, ciclo_id: int):
        return self.db.uno("SELECT * FROM ciclos WHERE id=?", (ciclo_id,))

    def _activos(self, ciclo_id: int):
        return self.db.todos(
            "SELECT * FROM registros WHERE ciclo_id=? AND estado='activo' ORDER BY numero",
            (ciclo_id,),
        )

    def _eliminados(self, ciclo_id: int):
        return self.db.todos(
            "SELECT * FROM registros WHERE ciclo_id=? AND estado='eliminado' ORDER BY numero",
            (ciclo_id,),
        )

    def totales(self, ciclo) -> tuple[int, int, int]:
        """(enviado, saldo, cantidad)"""
        fila = self.db.uno(
            "SELECT COALESCE(SUM(monto),0) AS s, COUNT(*) AS n FROM registros "
            "WHERE ciclo_id=? AND estado='activo'",
            (ciclo["id"],),
        )
        enviado = fila["s"]
        return enviado, ciclo["deuda"] - enviado, fila["n"]

    @staticmethod
    def _cuentas(ciclo) -> list[str]:
        return json.loads(ciclo["cuentas"] or "[]")

    # ================================================================ /nuevo
    def puede_abrir(self) -> str | None:
        """Devuelve un mensaje de error si NO se puede abrir un ciclo nuevo."""
        c = self.ciclo_abierto()
        if c:
            return (
                f"⚠️ Ya hay una deuda abierta con {c['vendedor']}. "
                "Primero ciérrala con /cerrar CLAVE y después usa /nuevo."
            )
        return None

    def nuevo_ciclo(self, datos: dict) -> Resultado:
        error = self.puede_abrir()
        if error:
            return Resultado(error, ok=False)
        nombre = (datos.get("nombre") or "").strip()
        deuda = parse_monto(datos.get("deuda"))
        cuentas = [str(c).strip() for c in (datos.get("cuentas") or []) if str(c or "").strip()]
        llave = (datos.get("llave") or "").strip() or None
        margen = parse_monto(datos.get("margen"))
        if margen is None:
            margen = self.margen_defecto

        faltan = []
        if not nombre:
            faltan.append("el nombre del vendedor")
        if not deuda or deuda <= 0:
            faltan.append("el valor de la deuda")
        if faltan:
            return Resultado(
                "❓ Me falta " + " y ".join(faltan) + ". No abrí nada.\n"
                "Ejemplo: /nuevo CLAVE Juan Pérez, cuenta 3001234567, llave @juan, "
                "le debo 1.800.000, margen 40.000",
                ok=False,
            )

        aviso_cuentas = ""
        if not cuentas and not llave:
            aviso_cuentas = (
                "\n⚠️ No entendí ninguna cuenta ni llave: ninguna foto se podrá verificar. "
                "Cierra con /cerrar CLAVE y vuelve a crear la deuda con las cuentas."
            )

        with self.db.transaccion():
            if self.ciclo_abierto():  # doble verificación dentro del bloqueo
                return Resultado(self.puede_abrir(), ok=False)
            self.db.con.execute(
                "INSERT INTO ciclos(vendedor, cuentas, llave, deuda, margen, estado, bandera_limite, creado) "
                "VALUES(?,?,?,?,?, 'abierto', 0, ?)",
                (nombre, json.dumps(cuentas, ensure_ascii=False), llave, deuda, margen, ahora().isoformat()),
            )
        texto = (
            "🆕 Nueva deuda registrada. Revisa que esté bien:\n"
            f"👤 Vendedor: {nombre}\n"
            f"🏦 Cuentas: {', '.join(cuentas) if cuentas else '(ninguna)'}\n"
            f"🔑 Llave: {llave or '(ninguna)'}\n"
            f"💰 Deuda: {pesos(deuda)}\n"
            f"🛑 Margen para parar: {pesos(margen)}"
            f"{aviso_cuentas}\n\n"
            "Si algo quedó mal y aún no hay transferencias: /cerrar CLAVE y vuelve a /nuevo.\n"
            "Ya puedes enviar las fotos de las transferencias 📷"
        )
        return Resultado(texto)

    # ================================================================ límite
    def _evaluar_limite(self, ciclo_id: int) -> Resultado:
        """Revisa el saldo después de un cambio. Devuelve el texto del estado y,
        si se cruzó el límite por primera vez, el Excel y el aviso a los dueños."""
        ciclo = self._ciclo(ciclo_id)
        enviado, saldo, n = self.totales(ciclo)
        margen = ciclo["margen"]
        res = Resultado("")
        if saldo > margen:
            if ciclo["bandera_limite"]:
                self.db.ejecutar("UPDATE ciclos SET bandera_limite=0 WHERE id=?", (ciclo_id,))
            res.texto = "✅ Todavía puedes seguir enviando."
            return res

        lineas = [f"🛑 Deja de enviar transferencias: llegaste a tu límite. Saldo: {pesos(saldo)}."]
        if saldo < 0:
            lineas.append(f"⚠️ Te pasaste por {pesos(-saldo)}.")
        res.texto = "\n".join(lineas)
        if not ciclo["bandera_limite"]:
            self.db.ejecutar("UPDATE ciclos SET bandera_limite=1 WHERE id=?", (ciclo_id,))
            res.excel = self.generar_excel(ciclo_id)
            res.aviso_duenos = (
                f"🛑 Límite alcanzado con {ciclo['vendedor']}.\n"
                f"Deuda {pesos(ciclo['deuda'])} · enviado {pesos(enviado)} · saldo {pesos(saldo)} "
                f"({n} transferencias)."
            )
            res.texto += "\n📎 Te envío el Excel con todo el registro."
        return res

    def _linea_saldo(self, ciclo_id: int) -> str:
        ciclo = self._ciclo(ciclo_id)
        enviado, saldo, n = self.totales(ciclo)
        return (
            f"Saldo de {ciclo['vendedor']}: {pesos(saldo)} "
            f"({n} transferencia{'s' if n != 1 else ''}, {pesos(enviado)} enviados)"
        )

    # ================================================================ fotos
    def procesar_foto(
        self, chat_id: int, lectura: dict, ruta_foto: str, hash_foto: str, turno: str | None = None
    ) -> Resultado:
        """Aplica las reglas de validación en orden. Solo si todas pasan se descuenta."""
        # Cualquier foto nueva descarta la que estaba en espera.
        self.db.borrar_espera(chat_id)

        # 1. Ciclo abierto
        ciclo = self.ciclo_abierto()
        if not ciclo:
            return Resultado(
                "⚠️ No hay ninguna deuda abierta. Primero registra al vendedor con /nuevo CLAVE …",
                ok=False,
            )

        # 2. Ilegible / no es comprobante / sin monto
        monto = parse_monto(lectura.get("monto"))
        if not lectura.get("es_comprobante") or not lectura.get("legible") or not monto or monto <= 0:
            texto = "📷 No pude leer bien esa foto. No descontí nada."
            if lectura.get("observacion"):
                texto += f"\nMotivo: {lectura['observacion']}"
            texto += "\nToma otra sin reflejos, derecha y con todo el comprobante dentro."
            return Resultado(texto, ok=False)

        datos = self._datos_registro(lectura, monto, ruta_foto, hash_foto)
        cuenta_txt = datos["cuenta_leida"] or "no visible"

        # 3. Misma foto exacta
        previo = self.db.uno(
            "SELECT * FROM registros WHERE ciclo_id=? AND hash_foto=? AND estado='activo'",
            (ciclo["id"], hash_foto),
        )
        if previo:
            return self._rechazo(
                chat_id, ciclo, datos,
                motivo=f"foto repetida de #{previo['numero']}",
                texto=(
                    f"🔁 Esa foto ya está registrada en #{previo['numero']} "
                    f"({fecha_corta(datetime.fromisoformat(previo['hora_llegada']))}). No descontí nada."
                ),
            )

        # 4. Misma transferencia con otra foto
        previo = self._buscar_repetida(ciclo["id"], datos)
        if previo:
            return self._rechazo(
                chat_id, ciclo, datos,
                motivo=f"transferencia repetida de #{previo['numero']}",
                texto=(
                    f"🔁 Esa transferencia ya está registrada en #{previo['numero']} "
                    f"({fecha_corta(datetime.fromisoformat(previo['hora_llegada']))}). No descontí nada."
                ),
            )

        # 5. Cuenta destino
        estado_cuenta = verificar_cuenta(datos["cuenta_leida"], self._cuentas(ciclo), ciclo["llave"])
        if estado_cuenta == NO_COINCIDE:
            return self._rechazo(
                chat_id, ciclo, datos,
                motivo=f"cuenta {cuenta_txt} no coincide",
                texto=(
                    f"⛔ La cuenta destino ({cuenta_txt}) NO coincide con las de {ciclo['vendedor']}. "
                    f"No descontí nada.\nLeí {pesos(monto)}."
                ),
            )
        if estado_cuenta != COINCIDE:
            return self._rechazo(
                chat_id, ciclo, datos,
                motivo="no se veía la cuenta destino",
                texto=(
                    f"⚠️ Leí {pesos(monto)} pero no se ve la cuenta destino, no la di por verificada. "
                    "Envía otra foto donde se vea."
                ),
            )

        # 6. Todo bien: registrar y descontar
        return self._registrar(ciclo["id"], datos, turno, nota=None)

    def _datos_registro(self, lectura: dict, monto: int, ruta_foto: str, hash_foto: str) -> dict:
        fecha = lectura.get("fecha")
        hora = lectura.get("hora")
        visible = " ".join(str(x) for x in (fecha, hora) if x) or None
        return {
            "monto": monto,
            "cuenta_leida": (str(lectura.get("cuenta_destino")).strip() if lectura.get("cuenta_destino") else None),
            "nombre_destino": lectura.get("nombre_destino"),
            "referencia": (str(lectura.get("referencia")).strip() if lectura.get("referencia") else None),
            "fecha_foto": normalizar_fecha(fecha),
            "hora_foto": normalizar_hora(hora),
            "fecha_hora_foto": visible,
            "banco": lectura.get("banco"),
            "ruta_foto": ruta_foto,
            "hash_foto": hash_foto,
        }

    def _buscar_repetida(self, ciclo_id: int, datos: dict):
        """Busca un registro activo que sea la misma transferencia.

        - Si ambos tienen referencia: repetida solo si la referencia es igual.
        - Si alguno no tiene referencia: repetida si coinciden monto, cuenta, fecha y hora.
          Un dato que no se ve en una de las dos fotos no sirve para diferenciarlas, así
          que se toma como coincidencia (decisión segura: no descontar de más; si era otra
          transferencia, /aceptar la registra).
        """
        ref = normalizar_referencia(datos["referencia"])
        for r in self.db.todos(
            "SELECT * FROM registros WHERE ciclo_id=? AND estado='activo' ORDER BY numero DESC",
            (ciclo_id,),
        ):
            ref_r = normalizar_referencia(r["referencia"])
            if ref and ref_r:
                if ref == ref_r:
                    return r
                continue
            if r["monto"] != datos["monto"]:
                continue
            if not _igual_o_desconocido(_cuenta_clave(r["cuenta_leida"]), _cuenta_clave(datos["cuenta_leida"])):
                continue
            if not _igual_o_desconocido(r["fecha_foto"], datos["fecha_foto"]):
                continue
            if not _igual_o_desconocido(r["hora_foto"], datos["hora_foto"]):
                continue
            return r
        return None

    def _rechazo(self, chat_id: int, ciclo, datos: dict, motivo: str, texto: str) -> Resultado:
        self.db.guardar_espera(chat_id, ciclo["id"], datos, motivo, ahora().isoformat())
        texto += (
            "\n\nSi estás seguro de que está bien, el administrador puede registrarla igual con "
            "/aceptar CLAVE. Si envías otra foto, esta se descarta."
        )
        _, saldo, _ = self.totales(ciclo)
        if saldo <= ciclo["margen"]:
            texto += f"\n🛑 Recuerda: ya llegaste al límite. Saldo: {pesos(saldo)}."
        return Resultado(
            texto,
            ok=False,
            aviso_duenos=(
                f"⚠️ Transferencia rechazada ({motivo}).\n"
                f"Monto leído {pesos(datos['monto'])} · cuenta {datos['cuenta_leida'] or 'no visible'} · "
                f"ref {datos['referencia'] or '-'}"
            ),
            foto_duenos=datos.get("ruta_foto"),
        )

    def _registrar(self, ciclo_id: int, datos: dict, turno: str | None, nota: str | None) -> Resultado:
        with self.db.transaccion():
            fila = self.db.con.execute(
                "SELECT COALESCE(MAX(numero),0)+1 AS n FROM registros WHERE ciclo_id=?", (ciclo_id,)
            ).fetchone()
            numero = fila["n"]
            self.db.con.execute(
                "INSERT INTO registros(ciclo_id, numero, hora_llegada, monto, cuenta_leida, nombre_destino, "
                "referencia, fecha_foto, hora_foto, fecha_hora_foto, banco, turno, nota, ruta_foto, hash_foto, estado) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?, 'activo')",
                (
                    ciclo_id, numero, ahora().isoformat(), datos["monto"], datos["cuenta_leida"],
                    datos.get("nombre_destino"), datos["referencia"], datos.get("fecha_foto"),
                    datos.get("hora_foto"), datos.get("fecha_hora_foto"), datos.get("banco"),
                    turno or SIN_TURNO, nota, datos.get("ruta_foto"), datos.get("hash_foto"),
                ),
            )
        partes = [f"✅ Registrado #{numero}: {pesos(datos['monto'])}"]
        partes.append(f"cuenta {datos['cuenta_leida'] or 'no visible'}")
        if datos["referencia"]:
            partes.append(f"ref {datos['referencia']}")
        texto = " · ".join(partes)
        if datos.get("nombre_destino"):
            texto += f"\n👤 Destino: {datos['nombre_destino']}"
        if datos.get("fecha_hora_foto"):
            texto += f"\n🕒 En la foto: {datos['fecha_hora_foto']}"
        if nota:
            texto += f"\n📝 {nota}"
        texto += "\n" + self._linea_saldo(ciclo_id)
        lim = self._evaluar_limite(ciclo_id)
        texto += "\n" + lim.texto
        texto += f"\nSi algo quedó mal: /corregir MONTO CLAVE o /borrar {numero} CLAVE"
        return Resultado(texto, excel=lim.excel, aviso_duenos=lim.aviso_duenos, extra={"numero": numero})

    # ================================================================ /aceptar
    def aceptar(self, chat_id: int, turno: str | None = None) -> Resultado:
        espera = self.db.obtener_espera(chat_id)
        if not espera:
            return Resultado("No hay ninguna foto en espera para aceptar.", ok=False)
        ciclo = self.ciclo_abierto()
        if not ciclo or ciclo["id"] != espera["ciclo_id"]:
            self.db.borrar_espera(chat_id)
            return Resultado("La foto en espera era de otra deuda. No registré nada.", ok=False)
        self.db.borrar_espera(chat_id)
        return self._registrar(
            ciclo["id"], espera["datos"], turno, nota=f"aceptada manualmente: {espera['motivo']}"
        )

    # ================================================================ /borrar
    def borrar(self, numero: int | None = None, turno: str | None = None) -> Resultado:
        ciclo = self.ciclo_abierto()
        if not ciclo:
            return Resultado("No hay ninguna deuda abierta.", ok=False)
        if numero is None:
            r = self.db.uno(
                "SELECT * FROM registros WHERE ciclo_id=? AND estado='activo' ORDER BY numero DESC LIMIT 1",
                (ciclo["id"],),
            )
        else:
            r = self.db.uno(
                "SELECT * FROM registros WHERE ciclo_id=? AND numero=? AND estado='activo'",
                (ciclo["id"], numero),
            )
        if not r:
            return Resultado(
                "No encontré ese registro activo." if numero else "No hay registros para borrar.", ok=False
            )
        self.db.ejecutar(
            "UPDATE registros SET estado='eliminado', eliminado_en=?, eliminado_por=? WHERE id=?",
            (ahora().isoformat(), turno or SIN_TURNO, r["id"]),
        )
        texto = f"🗑️ Borré el #{r['numero']} ({pesos(r['monto'])}).\n" + self._linea_saldo(ciclo["id"])
        lim = self._evaluar_limite(ciclo["id"])
        return Resultado(texto + "\n" + lim.texto, excel=lim.excel, aviso_duenos=lim.aviso_duenos)

    # ================================================================ /corregir
    def corregir(self, monto_nuevo: int) -> Resultado:
        ciclo = self.ciclo_abierto()
        if not ciclo:
            return Resultado("No hay ninguna deuda abierta.", ok=False)
        if not monto_nuevo or monto_nuevo <= 0:
            return Resultado("El monto debe ser mayor que cero. Ejemplo: /corregir 20.000 CLAVE", ok=False)
        r = self.db.uno(
            "SELECT * FROM registros WHERE ciclo_id=? AND estado='activo' ORDER BY numero DESC LIMIT 1",
            (ciclo["id"],),
        )
        if not r:
            return Resultado("No hay registros para corregir.", ok=False)
        nota_previa = r["nota"] + " | " if r["nota"] else ""
        nota = f"{nota_previa}corregido: antes {pesos(r['monto'])}"
        self.db.ejecutar("UPDATE registros SET monto=?, nota=? WHERE id=?", (monto_nuevo, nota, r["id"]))
        texto = (
            f"✏️ Corregí el #{r['numero']}: {pesos(r['monto'])} → {pesos(monto_nuevo)}.\n"
            + self._linea_saldo(ciclo["id"])
        )
        lim = self._evaluar_limite(ciclo["id"])
        return Resultado(texto + "\n" + lim.texto, excel=lim.excel, aviso_duenos=lim.aviso_duenos)

    # ================================================================ /cerrar
    def cerrar(self) -> Resultado:
        ciclo = self.ciclo_abierto()
        if not ciclo:
            return Resultado("No hay ninguna deuda abierta para cerrar.", ok=False)
        self.db.ejecutar(
            "UPDATE ciclos SET estado='cerrado', cerrado=? WHERE id=?", (ahora().isoformat(), ciclo["id"])
        )
        self.db.ejecutar("DELETE FROM espera WHERE ciclo_id=?", (ciclo["id"],))
        enviado, saldo, n = self.totales(ciclo)
        excel = self.generar_excel(ciclo["id"])
        texto = (
            f"🔒 Cerré la deuda con {ciclo['vendedor']}.\n"
            f"Deuda {pesos(ciclo['deuda'])} · enviado {pesos(enviado)} · saldo {pesos(saldo)} ({n} transferencias).\n"
            "📎 Aquí está el Excel final. Ya puedes registrar otra deuda con /nuevo."
        )
        return Resultado(
            texto,
            excel=excel,
            aviso_duenos=f"🔒 Se cerró la deuda con {ciclo['vendedor']}. Enviado {pesos(enviado)}, saldo {pesos(saldo)}.",
        )

    # ================================================================ consultas
    def texto_saldo(self) -> str:
        ciclo = self.ciclo_abierto()
        if not ciclo:
            return "No hay ninguna deuda abierta. Registra una con /nuevo CLAVE …"
        enviado, saldo, n = self.totales(ciclo)
        texto = (
            f"👤 {ciclo['vendedor']}\n"
            f"💰 Deuda inicial: {pesos(ciclo['deuda'])}\n"
            f"📤 Enviado: {pesos(enviado)} ({n} transferencias)\n"
            f"📌 Saldo: {pesos(saldo)}\n"
            f"🛑 Margen: {pesos(ciclo['margen'])}\n"
        )
        if saldo > ciclo["margen"]:
            texto += f"✅ Todavía puedes seguir enviando (faltan {pesos(saldo - ciclo['margen'])} para el margen)."
        else:
            texto += "🛑 Deja de enviar transferencias: llegaste a tu límite."
            if saldo < 0:
                texto += f"\n⚠️ Te pasaste por {pesos(-saldo)}."
        return texto

    def texto_registro(self, limite: int = 25) -> str:
        ciclo = self.ciclo_abierto()
        if not ciclo:
            return "No hay ninguna deuda abierta."
        activos = self._activos(ciclo["id"])
        if not activos:
            return f"Todavía no hay transferencias registradas para {ciclo['vendedor']}."
        saldo = ciclo["deuda"]
        filas = []
        for r in activos:
            saldo -= r["monto"]
            filas.append(
                f"#{r['numero']} · {fecha_corta(datetime.fromisoformat(r['hora_llegada']))} · "
                f"{pesos(r['monto'])} · {r['turno'] or SIN_TURNO} · queda {pesos(saldo)}"
            )
        ultimas = filas[-limite:]
        texto = f"📋 Últimas {len(ultimas)} de {len(filas)} transferencias de {ciclo['vendedor']}:\n"
        texto += "\n".join(ultimas)
        texto += "\n\nEl Excel (/excel) trae todas."
        return texto

    def generar_excel(self, ciclo_id: int) -> Path:
        ciclo = self._ciclo(ciclo_id)
        return generar_excel(ciclo, self._activos(ciclo_id), self._eliminados(ciclo_id), self.dir_excel)

    def excel_actual(self) -> Resultado:
        ciclo = self.ciclo_abierto()
        if not ciclo:
            return Resultado("No hay ninguna deuda abierta. Para ciclos anteriores usa /historial.", ok=False)
        return Resultado("📎 Excel actual:", excel=self.generar_excel(ciclo["id"]))

    def texto_historial(self) -> str:
        ciclos = self.db.todos("SELECT * FROM ciclos WHERE estado='cerrado' ORDER BY id DESC LIMIT 30")
        if not ciclos:
            return "No hay deudas cerradas todavía."
        lineas = ["📚 Deudas cerradas:"]
        for c in ciclos:
            enviado, _, n = self.totales(c)
            lineas.append(
                f"{c['id']}. {c['vendedor']} · {datetime.fromisoformat(c['creado']).strftime('%d/%m/%Y')}"
                f" → {datetime.fromisoformat(c['cerrado']).strftime('%d/%m/%Y')} · deuda {pesos(c['deuda'])}"
                f" · enviado {pesos(enviado)} ({n})"
            )
        lineas.append("\nPara el Excel de uno: /historial NÚMERO (ej. /historial 3)")
        return "\n".join(lineas)

    def excel_historial(self, ciclo_id: int) -> Resultado:
        c = self._ciclo(ciclo_id)
        if not c:
            return Resultado("No existe ese número de deuda. Mira la lista con /historial.", ok=False)
        return Resultado(f"📎 Excel de la deuda {c['id']} ({c['vendedor']}):", excel=self.generar_excel(c["id"]))

    # ================================================================ turno
    def set_turno(self, nombre: str) -> str:
        nombre = " ".join(nombre.split())[:40]
        self.db.set_ajuste("turno", nombre)
        self.db.set_ajuste("turno_fecha", ahora().date().isoformat())
        return f"👤 Listo, ahora está atendiendo {nombre}. Los registros quedarán a su nombre."

    def turno_actual(self) -> str | None:
        """El turno vale solo para el día en que se puso."""
        if self.db.get_ajuste("turno_fecha") == ahora().date().isoformat():
            return self.db.get_ajuste("turno")
        return None

    def pregunta_turno(self) -> str | None:
        """Si hoy no hay turno, devuelve la pregunta (una sola vez por día)."""
        hoy = ahora().date().isoformat()
        if self.turno_actual() or self.db.get_ajuste("turno_preguntado") == hoy:
            return None
        self.db.set_ajuste("turno_preguntado", hoy)
        return "👤 ¿Quién está atendiendo hoy? Escribe /turno TuNombre (ej. /turno Ana)."


def _cuenta_clave(cuenta: str | None) -> str | None:
    if not cuenta:
        return None
    s = str(cuenta).strip().lower()
    if "@" in s:
        return s.replace(" ", "")
    # Comparar solo los últimos 4 dígitos visibles: distintas fotos de la misma
    # pantalla pueden mostrar la máscara un poco distinto.
    d = solo_digitos(s)
    return d[-4:] if len(d) >= 4 else None


def _igual_o_desconocido(a, b) -> bool:
    return a is None or b is None or a == b
