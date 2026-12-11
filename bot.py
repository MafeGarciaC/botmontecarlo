"""Bot de Telegram para controlar una deuda con fotos de transferencias.

Ejecutar:  python bot.py
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import logging
from pathlib import Path

from telegram import Update
from telegram.constants import ChatAction
from telegram.error import TelegramError
from telegram.ext import (
    Application,
    ApplicationBuilder,
    ApplicationHandlerStop,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    TypeHandler,
    filters,
)

from deuda.config import Config
from deuda.db import DB
from deuda.lector import ErrorLectura, crear_lector, tipo_imagen
from deuda.servicio import Resultado, Servicio
from deuda.util import ahora, parse_monto

log = logging.getLogger("bot")

LIMITE_IMAGEN = 5 * 1024 * 1024  # tope por imagen que aceptan Claude y Gemini sin problemas
EXTENSIONES = {"image/jpeg": "jpg", "image/png": "png", "image/gif": "gif", "image/webp": "webp"}

AYUDA = """🤖 Bot de transferencias

📷 Envía la FOTO del comprobante (derecha, sin reflejos, completa). El bot la lee, verifica la cuenta y descuenta.

Consultas (sin clave):
/saldo – cuánto se debe y si se puede seguir enviando
/registro – últimas 25 transferencias
/excel – Excel con todo el registro
/historial – deudas anteriores (/historial 3 envía el Excel de la 3)
/turno NOMBRE – quién está atendiendo (ej. /turno Ana)

Con clave (la clave va al final; el bot borra el mensaje):
/nuevo CLAVE texto – nueva deuda. Ej: /nuevo CLAVE Juan Pérez, cuenta 3001234567, llave @juan, le debo 1.800.000, margen 40.000
/borrar [número] CLAVE – borra un registro (por defecto el último)
/corregir MONTO CLAVE – corrige el monto del último registro
/aceptar CLAVE – registra la última foto rechazada (cuenta no visible, no coincide o repetida)
/cerrar CLAVE – da la deuda por cancelada y envía el Excel final"""


class Bot:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.db = DB(cfg.data_dir / "deuda.sqlite3")
        self.servicio = Servicio(self.db, cfg.data_dir, cfg.margen_defecto)
        self.lector = crear_lector(cfg)
        self.dir_fotos = cfg.data_dir / "fotos"
        # Un solo bloqueo para todo lo que cambia datos: las fotos se procesan de a una.
        self.lock = asyncio.Lock()

    # ============================================================ utilidades
    def autorizado(self, user_id: int | None, chat_id: int | None) -> bool:
        permitidos = self.cfg.allowed_ids | self.cfg.owner_ids
        return (user_id in permitidos) or (chat_id in permitidos)

    async def filtro_acceso(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        user = update.effective_user
        chat = update.effective_chat
        if self.autorizado(user.id if user else None, chat.id if chat else None):
            return
        if update.effective_message and user:
            log.warning("Acceso negado al ID %s", user.id)
            await update.effective_message.reply_text(
                f"⛔ No tienes acceso a este bot.\nTu ID de Telegram es: {user.id}\n"
                "Pídele al administrador que lo agregue."
            )
        raise ApplicationHandlerStop

    async def _borrar_mensaje(self, update: Update):
        try:
            await update.effective_message.delete()
        except TelegramError:
            log.info("No se pudo borrar el mensaje con la clave (puede faltar permiso)")

    async def verificar_clave(self, update: Update, palabras: list[str], al_inicio: bool = False):
        """Busca la clave al final (o al inicio si al_inicio=True). Borra el mensaje.
        Devuelve las palabras restantes, o None si la clave no es válida."""
        await self._borrar_mensaje(update)
        clave = self.cfg.clave_admin.encode()
        if palabras:
            candidatos = [(len(palabras) - 1, palabras[-1])]
            if al_inicio:
                candidatos.insert(0, (0, palabras[0]))
            for i, p in candidatos:
                if hmac.compare_digest(p.encode(), clave):
                    return palabras[:i] + palabras[i + 1:]
        await update.effective_chat.send_message(
            "🔒 Clave incorrecta o faltante. La clave va al final del comando, ej. /borrar 12 CLAVE"
        )
        return None

    async def enviar(self, context: ContextTypes.DEFAULT_TYPE, chat_id: int, res: Resultado, extra: str | None = None):
        texto = res.texto + (f"\n\n{extra}" if extra else "")
        await context.bot.send_message(chat_id, texto)
        if res.excel:
            with open(res.excel, "rb") as f:
                await context.bot.send_document(chat_id, f, filename=res.excel.name)
        await self.avisar_duenos(context, chat_id, res)

    async def avisar_duenos(self, context: ContextTypes.DEFAULT_TYPE, chat_origen: int, res: Resultado):
        for owner in self.cfg.owner_ids:
            if owner == chat_origen:
                continue
            try:
                if res.aviso_duenos:
                    if res.foto_duenos and Path(res.foto_duenos).exists():
                        with open(res.foto_duenos, "rb") as f:
                            await context.bot.send_photo(owner, f, caption=res.aviso_duenos[:1000])
                    else:
                        await context.bot.send_message(owner, res.aviso_duenos)
                if res.excel:
                    with open(res.excel, "rb") as f:
                        await context.bot.send_document(owner, f, filename=res.excel.name, caption="📎 Copia del Excel")
            except TelegramError as e:
                # Pasa si el dueño nunca le escribió /start al bot.
                log.warning("No se pudo avisar al dueño %s: %s", owner, e)

    # ============================================================ comandos libres
    async def cmd_ayuda(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        await update.effective_message.reply_text(AYUDA)

    async def cmd_saldo(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        await update.effective_message.reply_text(self.servicio.texto_saldo())

    async def cmd_registro(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        texto = self.servicio.texto_registro()
        for i in range(0, len(texto), 4000):
            await update.effective_message.reply_text(texto[i:i + 4000])

    async def cmd_excel(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        async with self.lock:
            res = self.servicio.excel_actual()
        await self.enviar(context, update.effective_chat.id, res)

    async def cmd_historial(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if context.args and context.args[0].isdigit():
            res = self.servicio.excel_historial(int(context.args[0]))
            await context.bot.send_message(update.effective_chat.id, res.texto)
            if res.excel:
                with open(res.excel, "rb") as f:
                    await context.bot.send_document(update.effective_chat.id, f, filename=res.excel.name)
        else:
            await update.effective_message.reply_text(self.servicio.texto_historial())

    async def cmd_turno(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not context.args:
            actual = self.servicio.turno_actual()
            await update.effective_message.reply_text(
                f"👤 Turno actual: {actual}" if actual else "No hay turno hoy. Escribe /turno TuNombre"
            )
            return
        await update.effective_message.reply_text(self.servicio.set_turno(" ".join(context.args)))

    # ============================================================ comandos con clave
    async def cmd_nuevo(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        palabras = await self.verificar_clave(update, list(context.args), al_inicio=True)
        if palabras is None:
            return
        chat_id = update.effective_chat.id
        error = self.servicio.puede_abrir()
        if error:
            await context.bot.send_message(chat_id, error)
            return
        texto = " ".join(palabras).strip()
        if not texto:
            await context.bot.send_message(
                chat_id,
                "Escribe los datos después de la clave. Ej: /nuevo CLAVE Juan Pérez, cuenta 3001234567, "
                "llave @juan, le debo 1.800.000, margen 40.000",
            )
            return
        await context.bot.send_chat_action(chat_id, ChatAction.TYPING)
        try:
            datos = await self.lector.interpretar_nuevo(texto)
        except ErrorLectura as e:
            log.error("Error interpretando /nuevo: %s", e)
            await context.bot.send_message(chat_id, "⚠️ Hubo un error entendiendo los datos. Intenta de nuevo.")
            return
        async with self.lock:
            res = self.servicio.nuevo_ciclo(datos)
        await self.enviar(context, chat_id, res)

    async def cmd_borrar(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        palabras = await self.verificar_clave(update, list(context.args))
        if palabras is None:
            return
        numero = None
        if palabras:
            n = palabras[0].lstrip("#")
            if not n.isdigit():
                await update.effective_chat.send_message("Uso: /borrar [número] CLAVE  (ej. /borrar 12 CLAVE)")
                return
            numero = int(n)
        async with self.lock:
            res = self.servicio.borrar(numero, self.servicio.turno_actual())
        await self.enviar(context, update.effective_chat.id, res)

    async def cmd_corregir(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        palabras = await self.verificar_clave(update, list(context.args))
        if palabras is None:
            return
        monto = parse_monto(" ".join(palabras)) if palabras else None
        if not monto:
            await update.effective_chat.send_message("Uso: /corregir MONTO CLAVE  (ej. /corregir 20.000 CLAVE)")
            return
        async with self.lock:
            res = self.servicio.corregir(monto)
        await self.enviar(context, update.effective_chat.id, res)

    async def cmd_aceptar(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        palabras = await self.verificar_clave(update, list(context.args))
        if palabras is None:
            return
        async with self.lock:
            res = self.servicio.aceptar(update.effective_chat.id, self.servicio.turno_actual())
        await self.enviar(context, update.effective_chat.id, res)

    async def cmd_cerrar(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        palabras = await self.verificar_clave(update, list(context.args))
        if palabras is None:
            return
        async with self.lock:
            res = self.servicio.cerrar()
        await self.enviar(context, update.effective_chat.id, res)

    # ============================================================ fotos
    async def foto(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        msg = update.effective_message
        chat_id = update.effective_chat.id

        if msg.photo:
            archivo = await msg.photo[-1].get_file()  # mayor resolución
        elif msg.document:
            if msg.document.file_size and msg.document.file_size > LIMITE_IMAGEN:
                await msg.reply_text(
                    "📷 Esa imagen es muy pesada. Envíala como FOTO (no como archivo). No descontí nada."
                )
                return
            archivo = await msg.document.get_file()
        else:
            return

        async with self.lock:  # de a una foto por vez (también en álbumes)
            try:
                if not self.servicio.ciclo_abierto():
                    await msg.reply_text(
                        "⚠️ No hay ninguna deuda abierta. Primero registra al vendedor con /nuevo CLAVE …"
                    )
                    return
                datos = bytes(await archivo.download_as_bytearray())
                tipo = tipo_imagen(datos)
                if tipo is None:
                    await msg.reply_text(
                        "📷 No reconozco ese formato de imagen. Envíala como FOTO normal. No descontí nada."
                    )
                    return
                if len(datos) > LIMITE_IMAGEN:
                    await msg.reply_text("📷 Esa imagen es muy pesada. Envíala como FOTO. No descontí nada.")
                    return
                hash_foto = hashlib.sha256(datos).hexdigest()
                ruta = self._guardar_foto(datos, tipo, hash_foto)

                await context.bot.send_chat_action(chat_id, ChatAction.TYPING)
                try:
                    lectura = await self.lector.leer_comprobante(datos)
                except ErrorLectura as e:
                    log.error("Error leyendo foto: %s", e)
                    self.db.borrar_espera(chat_id)
                    await msg.reply_text("⚠️ Hubo un error leyendo la foto, envíala de nuevo. No descontí nada.")
                    return

                res = self.servicio.procesar_foto(
                    chat_id, lectura, str(ruta), hash_foto, self.servicio.turno_actual()
                )
                await msg.reply_text(res.texto)
                if res.excel:
                    with open(res.excel, "rb") as f:
                        await context.bot.send_document(chat_id, f, filename=res.excel.name)
                await self.avisar_duenos(context, chat_id, res)
                pregunta = self.servicio.pregunta_turno()
                if pregunta:
                    await context.bot.send_message(chat_id, pregunta)
            except Exception:
                log.exception("Error inesperado procesando foto")
                await msg.reply_text("⚠️ Hubo un error leyendo la foto, envíala de nuevo. No descontí nada.")

    def _guardar_foto(self, datos: bytes, tipo: str, hash_foto: str) -> Path:
        t = ahora()
        carpeta = self.dir_fotos / t.strftime("%Y-%m")
        carpeta.mkdir(parents=True, exist_ok=True)
        ruta = carpeta / f"{t.strftime('%Y%m%d-%H%M%S')}_{hash_foto[:10]}.{EXTENSIONES.get(tipo, 'jpg')}"
        ruta.write_bytes(datos)
        return ruta

    async def documento_no_imagen(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        await update.effective_message.reply_text(
            "Solo acepto fotos de comprobantes. Envía la foto (preferible como FOTO, no como archivo)."
        )

    async def texto_libre(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        await update.effective_message.reply_text("Envíame la foto del comprobante, o usa /ayuda para ver los comandos.")

    async def error(self, update: object, context: ContextTypes.DEFAULT_TYPE):
        log.error("Error no manejado", exc_info=context.error)

    # ============================================================ arranque
    def construir(self) -> Application:
        app = (
            ApplicationBuilder()
            .token(self.cfg.telegram_token)
            .concurrent_updates(True)
            .build()
        )
        app.add_handler(TypeHandler(Update, self.filtro_acceso), group=-1)
        app.add_handler(CommandHandler(["start", "ayuda", "help"], self.cmd_ayuda))
        app.add_handler(CommandHandler("saldo", self.cmd_saldo))
        app.add_handler(CommandHandler("registro", self.cmd_registro))
        app.add_handler(CommandHandler("excel", self.cmd_excel))
        app.add_handler(CommandHandler("historial", self.cmd_historial))
        app.add_handler(CommandHandler("turno", self.cmd_turno))
        app.add_handler(CommandHandler("nuevo", self.cmd_nuevo))
        app.add_handler(CommandHandler("borrar", self.cmd_borrar))
        app.add_handler(CommandHandler("corregir", self.cmd_corregir))
        app.add_handler(CommandHandler("aceptar", self.cmd_aceptar))
        app.add_handler(CommandHandler("cerrar", self.cmd_cerrar))
        app.add_handler(MessageHandler(filters.PHOTO | filters.Document.IMAGE, self.foto))
        app.add_handler(MessageHandler(filters.Document.ALL, self.documento_no_imagen))
        app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, self.texto_libre))
        app.add_error_handler(self.error)
        return app


def configurar_logs(data_dir: Path):
    data_dir.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[logging.StreamHandler(), logging.FileHandler(data_dir / "bot.log", encoding="utf-8")],
    )
    # httpx escribe las URLs de Telegram, que contienen el token: se silencian.
    for nombre in ("httpx", "httpcore", "telegram", "anthropic"):
        logging.getLogger(nombre).setLevel(logging.WARNING)


def main():
    cfg = Config.desde_entorno()
    configurar_logs(cfg.data_dir)
    if not cfg.allowed_ids and not cfg.owner_ids:
        log.warning("ALLOWED_IDS está vacío: nadie podrá usar el bot (cada persona verá su ID).")
    log.info("Iniciando bot: lector %s, modelo %s", cfg.lector, cfg.modelo)
    Bot(cfg).construir().run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
