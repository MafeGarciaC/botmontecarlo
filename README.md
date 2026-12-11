# Bot de Telegram para controlar una deuda con fotos de transferencias

El local le debe dinero a un vendedor. Los clientes del local le pagan con transferencia directa al vendedor, y cada transferencia baja lo que el local le debe. El personal le toma una **foto** a la pantalla del celular del cliente y se la manda a este bot. El bot:

1. Lee la foto con inteligencia artificial con visión: **Gemini** de Google (tiene plan gratis) o **Claude** de Anthropic (de pago).
2. Revisa que sea legible, que no esté repetida y que la plata haya ido a la cuenta del vendedor.
3. Si todo está bien, la registra y la descuenta de la deuda.
4. Cuando la deuda está por terminar, avisa **"🛑 Deja de enviar transferencias"** y manda un Excel con todo el registro (también al dueño).

---

## ⚠️ Lo que el bot NO puede hacer (léelo)

- **No consulta al banco.** Una foto puede ser de una transferencia falsa, editada o que después se reversó. El bot ayuda a llevar la cuenta, detectar transferencias repetidas y cuentas equivocadas, pero **no garantiza que la plata haya llegado**.
- **Compara el saldo con el vendedor cada cierto tiempo** (por ejemplo cada semana o cada vez que llegue al límite): que él confirme cuánto le ha entrado y compárenlo con el Excel.
- La lectura de la foto la hace una IA: casi siempre acierta, pero puede equivocarse. Por eso el bot **muestra lo que leyó** en cada registro; si ven un número raro, corríjanlo con `/corregir`.

---

## 1. Lo que necesitas

- Un computador (Windows, Mac o Linux) o un servidor pequeño que esté **encendido todo el día**.
- Python 3.11 o más nuevo ([python.org/downloads](https://www.python.org/downloads/)). En Windows marca la casilla **"Add Python to PATH"** al instalar.
- Telegram en el celular del local y en el del dueño.
- Una clave de IA para leer las fotos. Elige una:
  - **Gemini (gratis, recomendado para empezar):** solo necesitas una cuenta de Google. Ver paso 3A.
  - **Claude (de pago por uso, cada foto cuesta muy poco):** ver paso 3B.

## 2. Crear el bot en Telegram (@BotFather)

1. En Telegram busca **@BotFather** (tiene chulito azul) y ábrelo.
2. Escribe `/newbot`.
3. Te pide un nombre (ej. `Transferencias Local`) y un usuario que termine en `bot` (ej. `transferencias_local_bot`).
4. Te responde con un **token** parecido a `123456789:ABCdefGhIJKlmNoPQRsTUVwxyZ`. **Cópialo y no lo compartas**: quien lo tenga controla el bot.
5. (Opcional) Si lo van a usar en un grupo, dale permiso de administrador para que pueda borrar los mensajes que tienen la clave.

## 3. Obtener la clave de la IA que lee las fotos

### 3A. Gemini (gratis)

1. Entra a [aistudio.google.com](https://aistudio.google.com) con tu cuenta de Google y acepta los términos.
2. Haz clic en **Get API key** → **Create API key**. Copia la clave (empieza por `AIza`).
3. En el `.env` ponla en `GEMINI_API_KEY` y deja `LECTOR=gemini`.

> ⚠️ **Privacidad en el plan gratis:** Google puede usar lo que le envías (las fotos de los comprobantes, con nombres, cuentas y montos) para mejorar sus productos, y personas pueden revisarlo. Si eso no es aceptable, activa la facturación en Google AI Studio (plan de pago) o usa Claude.
>
> El plan gratis tiene un límite de solicitudes por minuto y por día; para un local alcanza de sobra. Si se pasa, el bot responde que hubo un error y pide reenviar la foto, sin descontar nada.

### 3B. Claude (de pago)

1. Entra a [console.anthropic.com](https://console.anthropic.com) y crea una cuenta.
2. En **Billing** carga saldo (con unos pocos dólares alcanza para miles de fotos).
3. Ve a **API Keys** → **Create Key**. Copia la clave (empieza por `sk-ant-`). Solo se muestra una vez.
4. En el `.env` ponla en `ANTHROPIC_API_KEY` y cambia `LECTOR=claude`.

## 4. Descargar e instalar

**Windows (fácil):** descarga el proyecto (botón verde **Code → Download ZIP** en GitHub), descomprímelo y haz doble clic en **`instalar.bat`**. Luego sigue con el paso 5. Para arrancar el bot, doble clic en **`iniciar-bot.bat`** (si se cae, se reinicia solo). Para la copia de seguridad, **`respaldo.bat`**.

**Mac / Linux:** `./instalar.sh`

**Manual:** abre una terminal (en Windows: busca "Símbolo del sistema" o "PowerShell") dentro de la carpeta del bot y ejecuta:

```bash
python -m venv .venv
# Windows:
.venv\Scripts\activate
# Mac / Linux:
source .venv/bin/activate

pip install -r requirements.txt
```

## 5. Llenar el archivo `.env`

Copia `.env.example` con el nombre `.env` y ábrelo con el Bloc de notas:

| Variable | Qué poner |
|---|---|
| `TELEGRAM_TOKEN` | El token que te dio @BotFather |
| `LECTOR` | `gemini` (gratis) o `claude` (de pago) |
| `GEMINI_API_KEY` | La clave de Gemini (`AIza...`), si usas Gemini |
| `GEMINI_MODEL` | Déjalo en `gemini-flash-latest` |
| `ANTHROPIC_API_KEY` | La clave de Claude (`sk-ant-...`), si usas Claude |
| `CLAUDE_MODEL` | Déjalo en `claude-sonnet-5-5` |
| `ALLOWED_IDS` | ID de Telegram del celular del local. Varios separados por coma |
| `OWNER_IDS` | ID del dueño: recibe copia de alertas, rechazos y cada Excel. También puede usar el bot |
| `CLAVE_ADMIN` | Una clave para los comandos delicados. **Cámbiala**, que no sea `1234` |
| `MARGEN_DEFECTO` | Cuándo avisar que paren, en pesos (por defecto `40000`) |
| `DATA_DIR` | Carpeta de datos (por defecto `data`) |

### ¿Cómo sé mi ID de Telegram?

La forma más fácil: arranca el bot con `ALLOWED_IDS` vacío y escríbele cualquier cosa desde el celular. Te responde **"No tienes acceso… Tu ID de Telegram es: 123456789"**. Copia ese número en `ALLOWED_IDS` (o en `OWNER_IDS` si es el del dueño) y reinicia el bot.

> El dueño debe escribirle `/start` al bot al menos una vez desde su Telegram; si no, Telegram no deja que el bot le mande mensajes.

## 6. Ejecutar

```bash
python bot.py
```

Mientras esa ventana esté abierta, el bot funciona. Para detenerlo: `Ctrl + C`.

---

## 7. Cómo se usa (para el personal)

### Empezar una deuda nueva (administradora)

```
/nuevo CLAVE Juan Pérez, cuenta 3001234567 y 0123456789, llave @juan, le debo 1.800.000, margen 40.000
```

El bot muestra lo que entendió (nombre, cuentas, llave, deuda, margen). **Revísalo.** Si algo quedó mal y todavía no se ha enviado ninguna foto, ciérrala con `/cerrar CLAVE` y vuelve a crearla.

### Cada transferencia

1. Cuando el cliente muestre la transferencia, tómale una foto a su pantalla: **derecha, sin reflejos y con todo el comprobante dentro** (monto, cuenta destino, fecha/hora y referencia).
2. Envíala al bot. Se pueden mandar varias juntas (álbum): cada una se revisa por separado.
3. El bot responde, por ejemplo:

```
✅ Registrado #12: $20.000 · cuenta ****4521 · ref 8832
Saldo de Juan Pérez: $1.380.000 (7 transferencias, $420.000 enviados)
✅ Todavía puedes seguir enviando.
```

El bot **no pregunta "¿es correcto?"**: registra de una. Si leyó mal, corrígelo (ver abajo).

### Lo que puede responder

| Mensaje | Qué significa | Qué hacer |
|---|---|---|
| 📷 No pude leer bien esa foto | Reflejo, borrosa, cortada o no es un comprobante | Tomar otra foto mejor |
| ⚠️ … no se ve la cuenta destino | Se leyó el monto pero no a qué cuenta fue | Otra foto donde se vea la cuenta |
| ⛔ La cuenta destino … NO coincide | La plata fue a otra cuenta | Revisar con el cliente. Si es correcta, `/aceptar CLAVE` |
| 🔁 Esa transferencia ya está registrada en #8 | Ya se había mandado esa misma transferencia | Nada. Si de verdad es otra, `/aceptar CLAVE` |
| 🛑 Deja de enviar transferencias | Se llegó al límite | Dejar de recibir pagos para el vendedor |
| ⚠️ Hubo un error leyendo la foto | Falló internet o la IA | Enviar la foto otra vez |

### Comandos

Sin clave:

- `/saldo` – deuda, enviado, saldo y si se puede seguir.
- `/registro` – últimas 25 transferencias (el Excel trae todas).
- `/excel` – el Excel en cualquier momento.
- `/turno Ana` – quién está atendiendo. Cada registro queda con ese nombre. El turno dura hasta el final del día; si no hay, el bot lo pregunta una vez.
- `/historial` – deudas anteriores. `/historial 3` manda el Excel de la deuda 3.
- `/ayuda` – lista de comandos.

Con clave (**la clave va al final**; el bot borra el mensaje para que no quede visible):

- `/borrar CLAVE` – borra el último registro. `/borrar 12 CLAVE` borra el #12.
- `/corregir 25.000 CLAVE` – cambia el monto del último registro.
- `/aceptar CLAVE` – registra igual la última foto rechazada por cuenta o por repetida.
- `/cerrar CLAVE` – da la deuda por pagada, manda el Excel final y deja el bot listo para otra.
- `/nuevo CLAVE …` – nueva deuda (aquí la clave puede ir al inicio o al final).

---

## 8. Dejarlo corriendo todo el día

### Opción A: un computador siempre encendido (lo más simple)

- Desactiva la suspensión del computador.
- **Windows:** usa `iniciar-bot.bat` (incluido; reinicia el bot si se cae) y ponle un acceso directo en la carpeta de inicio (`Win + R` → `shell:startup`) para que arranque solo.
- Si se va la luz o internet, el bot se reconecta solo cuando vuelva (si el computador arranca solo).

### Opción B: servidor pequeño con systemd (Linux)

Un servidor pequeño (DigitalOcean, Hetzner, Lightsail, etc.) basta:

```bash
sudo adduser --disabled-password botuser
sudo -iu botuser
git clone <este repositorio> bot-deuda && cd bot-deuda
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp .env.example .env && nano .env      # llenar
exit
sudo cp /home/botuser/bot-deuda/deploy/bot-deuda.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now bot-deuda
sudo journalctl -u bot-deuda -f        # ver los logs
```

### Opción C: Docker

```bash
cp .env.example .env   # llenar
docker compose up -d --build
docker compose logs -f
```

Los datos quedan en la carpeta `data/` del equipo.

**Importante:** corre **una sola copia** del bot a la vez con el mismo token.

---

## 9. Copias de seguridad

Todo está en la carpeta `data/`:

- `data/deuda.sqlite3` – la base de datos (ciclos y registros).
- `data/fotos/` – las fotos originales, por mes.
- `data/excel/` – los Excel generados.
- `data/bot.log` – el registro de lo que hace el bot.

Para hacer una copia:

```bash
python respaldo.py                  # crea respaldos/respaldo-AAAA-MM-DD-HHMMSS.zip
python respaldo.py D:\MisRespaldos  # o en otra carpeta / USB
```

Funciona aunque el bot esté prendido. **Recomendado:** hacerlo al menos una vez por semana y guardar el `.zip` fuera del computador (USB, Google Drive, correo). En Linux se puede programar con `crontab -e`:

```
0 23 * * * cd /home/botuser/bot-deuda && .venv/bin/python respaldo.py
```

Para restaurar: descomprime el `.zip` y pon la carpeta `data/` en la carpeta del bot.

---

## 10. Seguridad

- `.env` tiene el token y las claves: **no lo compartas ni lo subas a internet** (ya está en `.gitignore`).
- El bot no escribe en los logs el token, las claves de Gemini o Claude ni la `CLAVE_ADMIN`.
- Solo los IDs de `ALLOWED_IDS` y `OWNER_IDS` pueden usar el bot.
- Si el celular del local se pierde: en @BotFather usa `/revoke` para cambiar el token, cambia `CLAVE_ADMIN` y actualiza `.env`.

---

## 11. Decisiones tomadas donde la especificación era ambigua

Siempre se eligió la opción que **no descuenta de más**; lo dudoso queda en espera para `/aceptar`.

1. **Orden de la revisión**: se revisa primero si hay deuda abierta (sin gastar en la IA), luego se lee la foto y se aplican las reglas en el orden de la especificación.
2. **Repetidas sin referencia**: si alguna de las dos fotos no tiene referencia legible, se comparan monto, últimos 4 dígitos de la cuenta, fecha y hora. **Un dato que no se ve en una de las dos fotos cuenta como coincidencia** (no sirve para diferenciarlas). Puede marcar como repetida una transferencia distinta del mismo valor; en ese caso `/aceptar CLAVE` la registra.
3. **Repetidas con referencia**: si ambas fotos tienen referencia, solo se comparan las referencias (sin espacios ni guiones, sin distinguir mayúsculas).
4. **Foto repetida exacta**: solo cuenta contra registros activos. Si se borró un registro, la misma foto se puede volver a mandar.
5. **Cuentas**: se quitan espacios, guiones, `+`, paréntesis y puntos; `*`, `x`, `•` y letras se toman como dígitos ocultos. Se acepta el prefijo `+57` de los celulares. Se exigen 4 dígitos visibles. La llave numérica (celular) se trata como una cuenta más. Si se ve un alias `@…` y el vendedor no tiene alias, se rechaza.
6. **Avisos al dueño por rechazo**: se le avisa (con la foto) cuando la cuenta no coincide, no se ve, o la transferencia es repetida. Las fotos ilegibles no se le avisan (solo se pide otra foto).
7. **Excel a los dueños**: cada Excel generado (límite, `/excel`, `/cerrar`) se le manda también a `OWNER_IDS`. El de `/historial N` solo a quien lo pidió.
8. **Los dueños también pueden usar el bot** (no hace falta repetirlos en `ALLOWED_IDS`).
9. **Bloqueo**: se usa un solo bloqueo para todo el bot (no por chat), porque hay una sola deuda: así ni siquiera dos chats distintos pueden saltarse la revisión de repetidas.
10. **Turno**: vale solo para el día en que se pone. Los registros sin turno quedan como "(sin turno)". La pregunta "¿Quién está atendiendo?" sale una vez al día, después de la primera foto.
11. **Numeración**: cada deuda numera sus registros desde #1. Los números de registros borrados no se reutilizan.
12. **Corregir un `/nuevo` mal entendido**: no se permite abrir otro ciclo con uno abierto; se cierra con `/cerrar` (queda en el historial) y se vuelve a crear.
13. **Espera**: se guarda en la base de datos (sobrevive a reinicios), una por chat. Cualquier foto nueva —incluso ilegible o con error— la descarta. `/cerrar` también la descarta.
14. **Imágenes como archivo**: se aceptan JPG, PNG, GIF y WEBP de hasta 5 MB. HEIC (iPhone "como archivo") no se acepta: hay que mandarla como foto.
15. **Montos**: siempre enteros. Si la IA duda de un dígito debe marcar la foto como ilegible; nunca se adivina el monto.
16. **Respaldo de la IA (solo Claude)**: con modelos que lo permiten, si el modelo principal se niega a procesar una imagen, el servidor de Claude reintenta automáticamente con otro modelo. Si aun así falla, el bot pide reenviar la foto sin descontar nada.
17. **Gemini o Claude**: si no se pone `LECTOR`, se usa Gemini cuando solo está `GEMINI_API_KEY`, y Claude en los demás casos. Con Gemini se usa el mismo prompt y las mismas reglas, con temperatura 0 y respuesta JSON obligatoria; los errores temporales (límite por minuto, servidor ocupado) se reintentan hasta 3 veces antes de pedir reenviar la foto.
18. **Columnas extra en la base de datos**: `registros` tiene además `numero`, `nombre_destino`, `fecha_foto`, `hora_foto` (normalizadas para comparar repetidas) y `eliminado_por`. Hay una tabla `ajustes` para el turno.

---

## 12. Para desarrolladores

```
bot.py              # Telegram: comandos, fotos, permisos, avisos
deuda/servicio.py   # Reglas del negocio (sin Telegram ni API)
deuda/lector.py     # Lectura con Gemini o Claude (foto y texto de /nuevo)
deuda/util.py       # Pesos, fechas en Bogotá, comparación de cuentas
deuda/excel.py      # Generación del .xlsx
deuda/db.py         # SQLite con bloqueo
respaldo.py         # Copia de seguridad de data/
tests/              # Pruebas con lectura simulada
```

Pruebas:

```bash
pip install -r requirements-dev.txt
python -m pytest -q
```

Las pruebas no usan Telegram ni las APIs reales: simulan lo que la IA leería de la foto.
