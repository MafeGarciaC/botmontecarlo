"""Pruebas del lector con Gemini y de la configuración, sin llamar a la API real."""
from __future__ import annotations

import asyncio
import base64
import json
import sys
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from deuda.config import Config  # noqa: E402
from deuda.lector import (  # noqa: E402
    ESQUEMA_COMPROBANTE,
    ErrorLectura,
    LectorClaude,
    LectorGemini,
    _esquema_gemini,
    crear_lector,
)

JPEG = b"\xff\xd8\xff\xe0" + b"0" * 100

LECTURA = {
    "es_comprobante": True, "legible": True, "monto": 20000, "fecha": "2026-12-10",
    "hora": "10:41", "cuenta_destino": "****4567", "nombre_destino": "Juan Pérez",
    "referencia": "8832", "banco": "Nequi", "observacion": None,
}


def respuesta_ok(datos: dict) -> dict:
    return {"candidates": [{"content": {"parts": [{"text": json.dumps(datos)}]}, "finishReason": "STOP"}]}


def lector_con(manejador, reintentos: int = 3) -> LectorGemini:
    cliente = httpx.AsyncClient(transport=httpx.MockTransport(manejador))
    lector = LectorGemini("gemini-flash-latest", "clave-de-prueba", cliente)
    lector.REINTENTOS = reintentos
    return lector


def test_lee_comprobante_y_envia_bien_la_peticion():
    vistas = []

    def manejador(req: httpx.Request) -> httpx.Response:
        vistas.append(req)
        return httpx.Response(200, json=respuesta_ok(LECTURA))

    datos = asyncio.run(lector_con(manejador).leer_comprobante(JPEG))
    assert datos == LECTURA
    req = vistas[0]
    assert req.url.path.endswith("/models/gemini-flash-latest:generateContent")
    assert req.headers["x-goog-api-key"] == "clave-de-prueba"
    assert "clave-de-prueba" not in str(req.url)  # la clave no va en la URL
    cuerpo = json.loads(req.content)
    partes = cuerpo["contents"][0]["parts"]
    assert partes[0]["inline_data"]["mime_type"] == "image/jpeg"
    assert base64.b64decode(partes[0]["inline_data"]["data"]) == JPEG
    assert "separador de MILES" in partes[1]["text"]
    config = cuerpo["generationConfig"]
    assert config["responseMimeType"] == "application/json"
    assert config["responseSchema"]["properties"]["monto"] == {"type": "INTEGER", "nullable": True}


def test_esquema_gemini():
    esq = _esquema_gemini(ESQUEMA_COMPROBANTE)
    assert esq["type"] == "OBJECT"
    assert esq["properties"]["legible"] == {"type": "BOOLEAN"}
    assert "additionalProperties" not in esq
    assert set(esq["required"]) == set(ESQUEMA_COMPROBANTE["required"])


def test_campos_faltantes_quedan_en_null():
    def manejador(req):
        return httpx.Response(200, json=respuesta_ok({"es_comprobante": True, "legible": False}))

    datos = asyncio.run(lector_con(manejador).leer_comprobante(JPEG))
    assert datos["monto"] is None and datos["cuenta_destino"] is None


def test_ignora_partes_de_pensamiento():
    def manejador(req):
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [
            {"text": "pensando...", "thought": True},
            {"text": json.dumps(LECTURA)},
        ]}, "finishReason": "STOP"}]})

    assert asyncio.run(lector_con(manejador).leer_comprobante(JPEG))["monto"] == 20000


@pytest.mark.parametrize(
    "estado, cuerpo, texto",
    [
        (400, {"error": {"message": "API key not valid. Please pass a valid API key."}}, "clave"),
        (404, {"error": {"message": "models/x is not found"}}, "GEMINI_MODEL"),
        (429, {"error": {"message": "Resource exhausted"}}, "Límite"),
        (500, {"error": {"message": "internal"}}, "500"),
    ],
)
def test_errores_de_api(estado, cuerpo, texto):
    def manejador(req):
        return httpx.Response(estado, json=cuerpo)

    with pytest.raises(ErrorLectura, match=texto):
        asyncio.run(lector_con(manejador, reintentos=1).leer_comprobante(JPEG))


def test_reintenta_despues_de_error_temporal(monkeypatch):
    llamadas = []

    async def sin_espera(_):
        return None

    monkeypatch.setattr("deuda.lector.asyncio.sleep", sin_espera)

    def manejador(req):
        llamadas.append(1)
        if len(llamadas) == 1:
            return httpx.Response(503, json={"error": {"message": "overloaded"}})
        return httpx.Response(200, json=respuesta_ok(LECTURA))

    assert asyncio.run(lector_con(manejador).leer_comprobante(JPEG))["monto"] == 20000
    assert len(llamadas) == 2


def test_bloqueo_y_respuesta_vacia():
    def bloqueado(req):
        return httpx.Response(200, json={"promptFeedback": {"blockReason": "SAFETY"}})

    with pytest.raises(ErrorLectura, match="SAFETY"):
        asyncio.run(lector_con(bloqueado).leer_comprobante(JPEG))

    def sin_json(req):
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "no sé"}]}}]})

    with pytest.raises(ErrorLectura, match="JSON"):
        asyncio.run(lector_con(sin_json).leer_comprobante(JPEG))


def test_formato_no_soportado():
    with pytest.raises(ErrorLectura, match="Formato"):
        asyncio.run(lector_con(lambda r: httpx.Response(200)).leer_comprobante(b"no es imagen"))


def test_interpretar_nuevo():
    def manejador(req):
        assert "le debo 100.000" in json.loads(req.content)["contents"][0]["parts"][0]["text"]
        return httpx.Response(200, json=respuesta_ok(
            {"nombre": "Prueba", "cuentas": None, "llave": None, "deuda": 100000, "margen": None}))

    datos = asyncio.run(lector_con(manejador).interpretar_nuevo("Prueba, le debo 100.000"))
    assert datos["deuda"] == 100000 and datos["cuentas"] == []


# ------------------------------------------------------------ configuración
VARIABLES = ("LECTOR", "GEMINI_API_KEY", "GEMINI_MODEL", "ANTHROPIC_API_KEY", "TELEGRAM_TOKEN",
             "CLAVE_ADMIN", "CLAUDE_MODEL", "ALLOWED_IDS", "OWNER_IDS", "MARGEN_DEFECTO", "DATA_DIR")


@pytest.fixture
def entorno(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("deuda.config.load_dotenv", lambda *a, **k: None)  # sin .env real
    for v in VARIABLES:
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setenv("TELEGRAM_TOKEN", "123:abc")
    monkeypatch.setenv("CLAVE_ADMIN", "clave")
    return monkeypatch


def test_config_elige_gemini_si_solo_hay_su_clave(entorno):
    entorno.setenv("GEMINI_API_KEY", "g")
    cfg = Config.desde_entorno()
    assert cfg.lector == "gemini" and cfg.modelo == "gemini-flash-latest"
    assert isinstance(crear_lector(cfg), LectorGemini)
    assert "123:abc" not in repr(cfg)  # el token no sale en los logs


def test_config_claude_por_defecto(entorno):
    entorno.setenv("ANTHROPIC_API_KEY", "sk-ant-x")
    cfg = Config.desde_entorno()
    assert cfg.lector == "claude"
    assert isinstance(crear_lector(cfg), LectorClaude)


def test_config_pide_la_clave_del_lector_elegido(entorno):
    entorno.setenv("LECTOR", "gemini")
    entorno.setenv("ANTHROPIC_API_KEY", "sk-ant-x")
    with pytest.raises(SystemExit, match="GEMINI_API_KEY"):
        Config.desde_entorno()


def test_config_lector_invalido(entorno):
    entorno.setenv("LECTOR", "openai")
    with pytest.raises(SystemExit, match="gemini o claude"):
        Config.desde_entorno()
