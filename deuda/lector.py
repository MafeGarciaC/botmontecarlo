"""Lectura de fotos de comprobantes y del texto libre de /nuevo (con Gemini o con Claude)."""
from __future__ import annotations

import asyncio
import base64
import json
import logging
import re

import anthropic
import httpx

log = logging.getLogger(__name__)

# Modelos que aceptan el respaldo automático del servidor cuando el modelo
# principal declina una solicitud (fallbacks="default").
MODELOS_CON_RESPALDO = {
    "claude-fable-5-2",
    "claude-fable-5-1",
    "claude-opus-5-5",
    "claude-opus-5",
    "claude-sonnet-5-5",
}


class ErrorLectura(Exception):
    """Fallo al consultar a Claude (red, API, respuesta inválida). No se descuenta nada."""


def _nulo(tipo: str) -> dict:
    return {"anyOf": [{"type": tipo}, {"type": "null"}]}


ESQUEMA_COMPROBANTE = {
    "type": "object",
    "properties": {
        "es_comprobante": {"type": "boolean"},
        "legible": {"type": "boolean"},
        "monto": _nulo("integer"),
        "fecha": _nulo("string"),
        "hora": _nulo("string"),
        "cuenta_destino": _nulo("string"),
        "nombre_destino": _nulo("string"),
        "referencia": _nulo("string"),
        "banco": _nulo("string"),
        "observacion": _nulo("string"),
    },
    "required": [
        "es_comprobante", "legible", "monto", "fecha", "hora", "cuenta_destino",
        "nombre_destino", "referencia", "banco", "observacion",
    ],
    "additionalProperties": False,
}

ESQUEMA_NUEVO = {
    "type": "object",
    "properties": {
        "nombre": _nulo("string"),
        "cuentas": {"type": "array", "items": {"type": "string"}},
        "llave": _nulo("string"),
        "deuda": _nulo("integer"),
        "margen": _nulo("integer"),
    },
    "required": ["nombre", "cuentas", "llave", "deuda", "margen"],
    "additionalProperties": False,
}

PROMPT_COMPROBANTE = """Eres un asistente que lee comprobantes de transferencias bancarias colombianas \
(Nequi, Daviplata, Bancolombia, Davivienda, BBVA, Banco de Bogotá, Breb/llaves, etc.).

La imagen es una FOTO tomada con un celular a la PANTALLA de otro celular: puede tener reflejos, \
brillo, moiré, estar inclinada, desenfocada o cortada.

Extrae los datos de la transferencia y responde SOLO con el JSON pedido:
- es_comprobante: true solo si la imagen muestra el comprobante o la confirmación de una transferencia o pago ya hecho.
- legible: false si no puedes leer con seguridad el monto (dígitos borrosos, tapados por reflejo, cortados) \
o si dudas de cualquier dígito del monto.
- monto: entero en pesos colombianos. En Colombia el punto es separador de MILES: "$20.000" = 20000, \
"$1.250.000" = 1250000. Si aparece ",00" son centavos y se ignoran. Si tienes la menor duda, pon legible=false.
- fecha: la fecha de la transferencia como aparece, convertida a AAAA-MM-DD si se puede.
- hora: la hora como aparece, convertida a HH:MM en formato 24 horas si se puede.
- cuenta_destino: el número de cuenta, celular o llave de DESTINO tal como aparece, incluyendo máscaras \
(por ejemplo "****4521", "300***4567", "@juan"). No la cuenta de origen.
- nombre_destino: nombre del destinatario si se ve.
- referencia: número de referencia, comprobante, aprobación o transacción si se ve.
- banco: banco o aplicación desde donde se hizo.
- observacion: explicación corta en español de cualquier problema (reflejo, foto cortada, no es comprobante, \
monto dudoso, no se ve la cuenta destino). null si todo está bien.

REGLA PRINCIPAL: NO inventes ni adivines. Todo lo que no se vea claramente va en null. \
Es preferible decir legible=false a dar un monto equivocado."""

PROMPT_NUEVO = """Del siguiente texto, escrito por el personal de un local en Colombia, extrae los datos \
de un vendedor al que el local le debe dinero:
- nombre: nombre del vendedor.
- cuentas: lista de números de cuenta o celulares (solo como aparecen, sin inventar).
- llave: llave o alias de transferencia (por ejemplo "@juan" o una llave Bre-B). null si no hay.
- deuda: valor total que se le debe, entero en pesos. El punto separa miles: "1.800.000" = 1800000. \
"1,8 millones" = 1800000.
- margen: margen en pesos si se menciona, entero; null si no se menciona.
No inventes datos: lo que no esté en el texto va en null (o lista vacía).

Texto:
"""


def _detectar_tipo(datos: bytes) -> str | None:
    if datos.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if datos.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if datos[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if datos[:4] == b"RIFF" and datos[8:12] == b"WEBP":
        return "image/webp"
    return None


def _extraer_json(texto: str) -> dict:
    try:
        return json.loads(texto)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", texto, re.S)
        if not m:
            raise
        return json.loads(m.group(0))


class LectorClaude:
    def __init__(self, modelo: str, cliente: anthropic.AsyncAnthropic | None = None):
        self.modelo = modelo
        self.cliente = cliente or anthropic.AsyncAnthropic(max_retries=3, timeout=120)

    async def _pedir(self, contenido: list, esquema: dict) -> dict:
        kwargs = dict(
            model=self.modelo,
            max_tokens=16000,
            messages=[{"role": "user", "content": contenido}],
            output_config={"format": {"type": "json_schema", "schema": esquema}},
        )
        try:
            if self.modelo in MODELOS_CON_RESPALDO:
                resp = await self.cliente.beta.messages.create(
                    betas=["server-side-fallback-2026-07-01"],
                    fallbacks="default",
                    **kwargs,
                )
            else:
                resp = await self.cliente.messages.create(**kwargs)
        except anthropic.AuthenticationError as e:
            raise ErrorLectura("La clave de la API de Claude no es válida") from e
        except anthropic.RateLimitError as e:
            raise ErrorLectura("Límite de uso de la API de Claude") from e
        except anthropic.APIStatusError as e:
            raise ErrorLectura(f"Error de la API de Claude ({e.status_code})") from e
        except anthropic.APIConnectionError as e:
            raise ErrorLectura("No hay conexión con la API de Claude") from e

        if resp.stop_reason == "refusal":
            raise ErrorLectura("Claude no procesó la imagen")
        if resp.stop_reason == "max_tokens":
            raise ErrorLectura("Respuesta incompleta de Claude")
        texto = next((b.text for b in resp.content if b.type == "text"), None)
        if not texto:
            raise ErrorLectura("Respuesta vacía de Claude")
        try:
            return _extraer_json(texto)
        except (json.JSONDecodeError, ValueError) as e:
            raise ErrorLectura("Respuesta de Claude sin JSON válido") from e

    async def leer_comprobante(self, imagen: bytes) -> dict:
        tipo = _detectar_tipo(imagen)
        if tipo is None:
            raise ErrorLectura("Formato de imagen no soportado")
        contenido = [
            {
                "type": "image",
                "source": {
                    "type": "base64",
                    "media_type": tipo,
                    "data": base64.standard_b64encode(imagen).decode("ascii"),
                },
            },
            {"type": "text", "text": PROMPT_COMPROBANTE},
        ]
        datos = await self._pedir(contenido, ESQUEMA_COMPROBANTE)
        log.info(
            "Lectura: comprobante=%s legible=%s monto=%s",
            datos.get("es_comprobante"), datos.get("legible"), datos.get("monto"),
        )
        return datos

    async def interpretar_nuevo(self, texto: str) -> dict:
        return await self._pedir(
            [{"type": "text", "text": PROMPT_NUEVO + texto}], ESQUEMA_NUEVO
        )


def _esquema_gemini(esquema: dict) -> dict:
    """Convierte el JSON Schema de arriba al formato `responseSchema` de Gemini (OpenAPI)."""
    if "anyOf" in esquema:
        tipos = [s["type"] for s in esquema["anyOf"] if s.get("type") != "null"]
        salida = _esquema_gemini({"type": tipos[0]})
        salida["nullable"] = True
        return salida
    tipo = esquema["type"]
    salida = {"type": tipo.upper()}
    if tipo == "object":
        salida["properties"] = {k: _esquema_gemini(v) for k, v in esquema["properties"].items()}
        salida["required"] = list(esquema.get("required", []))
        salida["propertyOrdering"] = list(esquema["properties"])
    elif tipo == "array":
        salida["items"] = _esquema_gemini(esquema["items"])
    return salida


class LectorGemini:
    """Lectura con la API de Gemini (Google). Tiene plan gratis sin tarjeta."""

    URL = "https://generativelanguage.googleapis.com/v1beta/models/{modelo}:generateContent"
    REINTENTOS = 3

    def __init__(self, modelo: str, api_key: str, cliente: httpx.AsyncClient | None = None):
        self.modelo = modelo
        self._api_key = api_key
        self.cliente = cliente or httpx.AsyncClient(timeout=120)

    async def _pedir(self, partes: list, esquema: dict) -> dict:
        cuerpo = {
            "contents": [{"role": "user", "parts": partes}],
            "generationConfig": {
                "temperature": 0,
                "responseMimeType": "application/json",
                "responseSchema": _esquema_gemini(esquema),
            },
        }
        url = self.URL.format(modelo=self.modelo)
        resp = None
        for intento in range(self.REINTENTOS):
            try:
                resp = await self.cliente.post(
                    url, json=cuerpo, headers={"x-goog-api-key": self._api_key}
                )
            except httpx.HTTPError as e:
                if intento == self.REINTENTOS - 1:
                    raise ErrorLectura("No hay conexión con la API de Gemini") from e
                await asyncio.sleep(2 * (intento + 1))
                continue
            if resp.status_code == 429 or resp.status_code >= 500:
                if intento < self.REINTENTOS - 1:
                    await asyncio.sleep(5 * (intento + 1))
                    continue
            break

        if resp.status_code != 200:
            detalle = ""
            try:
                detalle = resp.json().get("error", {}).get("message", "")
            except ValueError:
                pass
            log.warning("Gemini respondió %s: %s", resp.status_code, detalle[:200])
            if resp.status_code in (400, 401, 403) and "key" in detalle.lower():
                raise ErrorLectura("La clave de la API de Gemini no es válida")
            if resp.status_code == 404:
                raise ErrorLectura(f"El modelo {self.modelo} no existe en Gemini (revisa GEMINI_MODEL)")
            if resp.status_code == 429:
                raise ErrorLectura("Límite de uso gratis de Gemini, espera un minuto")
            raise ErrorLectura(f"Error de la API de Gemini ({resp.status_code})")

        try:
            datos = resp.json()
        except ValueError as e:
            raise ErrorLectura("Respuesta de Gemini inválida") from e
        bloqueo = (datos.get("promptFeedback") or {}).get("blockReason")
        if bloqueo:
            raise ErrorLectura(f"Gemini no procesó la imagen ({bloqueo})")
        candidatos = datos.get("candidates") or []
        if not candidatos:
            raise ErrorLectura("Respuesta vacía de Gemini")
        fin = candidatos[0].get("finishReason")
        if fin == "MAX_TOKENS":
            raise ErrorLectura("Respuesta incompleta de Gemini")
        texto = "".join(
            p.get("text", "")
            for p in (candidatos[0].get("content") or {}).get("parts", [])
            if not p.get("thought")
        )
        if not texto:
            raise ErrorLectura(f"Gemini no devolvió texto ({fin})")
        try:
            resultado = _extraer_json(texto)
        except (json.JSONDecodeError, ValueError) as e:
            raise ErrorLectura("Respuesta de Gemini sin JSON válido") from e
        if not isinstance(resultado, dict):
            raise ErrorLectura("Respuesta de Gemini sin JSON válido")
        for clave in esquema["properties"]:
            resultado.setdefault(clave, None)
        return resultado

    async def leer_comprobante(self, imagen: bytes) -> dict:
        tipo = _detectar_tipo(imagen)
        if tipo is None:
            raise ErrorLectura("Formato de imagen no soportado")
        partes = [
            {"inline_data": {"mime_type": tipo, "data": base64.standard_b64encode(imagen).decode("ascii")}},
            {"text": PROMPT_COMPROBANTE},
        ]
        datos = await self._pedir(partes, ESQUEMA_COMPROBANTE)
        log.info(
            "Lectura: comprobante=%s legible=%s monto=%s",
            datos.get("es_comprobante"), datos.get("legible"), datos.get("monto"),
        )
        return datos

    async def interpretar_nuevo(self, texto: str) -> dict:
        datos = await self._pedir([{"text": PROMPT_NUEVO + texto}], ESQUEMA_NUEVO)
        if datos.get("cuentas") is None:
            datos["cuentas"] = []
        return datos


def crear_lector(cfg):
    """Devuelve el lector configurado en el .env (LECTOR=gemini o claude)."""
    if cfg.lector == "gemini":
        return LectorGemini(cfg.gemini_model, cfg.gemini_api_key)
    return LectorClaude(cfg.claude_model)


def tipo_imagen(datos: bytes) -> str | None:
    return _detectar_tipo(datos)
