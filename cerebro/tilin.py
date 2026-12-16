#!/usr/bin/env python3
"""Cerebro de Tilín.

Corre en Termux, dentro del propio LG G5:
  · sirve la cara (carpeta web/) en http://localhost:8080
  · piensa con Claude Haiku (API de Anthropic)
  · guarda lista de la compra, notas, recordatorios y recuerdos
  · habla por Telegram (solo con tu chat)
  · avisa de cortes de luz y controla el brillo con Termux:API
"""
import json
import os
import shutil
import subprocess
import threading
import time
import urllib.parse
import urllib.request
import uuid
from datetime import datetime
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
WEB = RAIZ / "web"
DATOS = RAIZ / "datos"
DATOS.mkdir(exist_ok=True)


# ---------------------------------------------------------------- configuración
def cargar_config():
    """Lee config.env (CLAVE=valor) sin pisar variables ya definidas."""
    f = RAIZ / "config.env"
    if f.exists():
        for linea in f.read_text(encoding="utf-8").splitlines():
            linea = linea.strip()
            if not linea or linea.startswith("#") or "=" not in linea:
                continue
            k, v = linea.split("=", 1)
            v = v.strip().strip('"').strip("'")
            if v:
                os.environ.setdefault(k.strip(), v)


cargar_config()
NOMBRE = os.environ.get("TILIN_NOMBRE", "Tilín")
MODELO = os.environ.get("TILIN_MODELO", "claude-haiku-5-5")
PUERTO = int(os.environ.get("TILIN_PUERTO", "8080"))
TELEFONO_ALERTAS = os.environ.get("TELEFONO_ALERTAS", "")
SMS_RECORDATORIOS = os.environ.get("SMS_RECORDATORIOS", "0") == "1"


def log(*a):
    print(datetime.now().strftime("%H:%M:%S"), *a, flush=True)


# ---------------------------------------------------------------- memoria en disco
class Memoria:
    """Todo lo que Tilín recuerda, en datos/estado.json."""

    def __init__(self):
        self.ruta = DATOS / "estado.json"
        self.lock = threading.RLock()
        base = {"compra": [], "notas": [], "recordatorios": [], "recuerdos": [], "historial": []}
        try:
            self.d = {**base, **json.loads(self.ruta.read_text(encoding="utf-8"))}
        except (FileNotFoundError, ValueError):
            self.d = base

    def guardar(self):
        with self.lock:
            tmp = self.ruta.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.d, ensure_ascii=False, indent=1), encoding="utf-8")
            tmp.replace(self.ruta)

    def agenda(self):
        with self.lock:
            pendientes = [r for r in self.d["recordatorios"] if not r.get("avisado")]
            return {"compra": self.d["compra"], "notas": self.d["notas"][-30:],
                    "recordatorios": sorted(pendientes, key=lambda r: r["cuando"])}


MEM = Memoria()


# ---------------------------------------------------------------- eventos para la cara
class Eventos:
    """Cola que la cara consulta cada pocos segundos (GET /api/eventos?desde=N)."""

    def __init__(self):
        self.lista, self.ultimo, self.lock = [], 0, threading.Lock()

    def poner(self, **ev):
        with self.lock:
            self.ultimo += 1
            ev["id"] = self.ultimo
            self.lista = (self.lista + [ev])[-100:]

    def desde(self, n):
        with self.lock:
            return [e for e in self.lista if e["id"] > n], self.ultimo


EV = Eventos()


# ---------------------------------------------------------------- Termux:API (solo en el móvil)
def termux(cmd, *args, timeout=20):
    if not shutil.which(cmd):
        return None
    try:
        return subprocess.run([cmd, *args], capture_output=True, text=True, timeout=timeout).stdout
    except (subprocess.SubprocessError, OSError):
        return None


def bateria():
    out = termux("termux-battery-status")
    try:
        return json.loads(out) if out else None
    except ValueError:
        return None


def enviar_sms(numero, texto):
    if numero:
        termux("termux-sms-send", "-n", numero, texto)


def poner_brillo(valor):
    termux("termux-brightness", str(valor))


def ubicacion():
    out = termux("termux-location", "-p", "network", "-r", "once", timeout=40)
    try:
        d = json.loads(out) if out else None
        return (d["latitude"], d["longitude"]) if d else None
    except (ValueError, KeyError):
        return None


# ---------------------------------------------------------------- herramientas de Claude
def _esquema(props, req):
    return {"type": "object", "properties": props, "required": req, "additionalProperties": False}


HERRAMIENTAS = [
    {"name": "anadir_compra", "description": "Añade uno o varios productos a la lista de la compra.",
     "input_schema": _esquema({"items": {"type": "array", "items": {"type": "string"}}}, ["items"])},
    {"name": "quitar_compra", "description": "Quita un producto de la lista de la compra (ya comprado o ya no hace falta).",
     "input_schema": _esquema({"item": {"type": "string"}}, ["item"])},
    {"name": "crear_nota", "description": "Guarda una nota corta que el usuario quiere apuntar.",
     "input_schema": _esquema({"texto": {"type": "string"}}, ["texto"])},
    {"name": "crear_recordatorio",
     "description": "Programa un aviso. 'cuando' es la fecha y hora local exacta en formato YYYY-MM-DDTHH:MM, "
                    "calculada a partir de la fecha y hora actuales que aparecen en el contexto.",
     "input_schema": _esquema({"texto": {"type": "string"}, "cuando": {"type": "string"}}, ["texto", "cuando"])},
    {"name": "borrar_recordatorio", "description": "Borra un recordatorio pendiente por su id.",
     "input_schema": _esquema({"id": {"type": "string"}}, ["id"])},
    {"name": "recordar_dato",
     "description": "Guarda un dato duradero sobre el usuario o su casa que conviene recordar en el futuro "
                    "(gustos, nombres, rutinas). Solo si el usuario lo cuenta o lo pide.",
     "input_schema": _esquema({"dato": {"type": "string"}}, ["dato"])},
    {"name": "olvidar_dato", "description": "Borra un dato guardado que el usuario pide olvidar o que ya no es cierto.",
     "input_schema": _esquema({"dato": {"type": "string"}}, ["dato"])},
    {"name": "poner_animo", "description": "Cambia la expresión de tu cara durante unos segundos.",
     "input_schema": _esquema({"animo": {"type": "string",
                                         "enum": ["feliz", "sorpresa", "pensando", "sueno", "mareo", "neutral"]}},
                              ["animo"])},
]
for _h in HERRAMIENTAS:
    _h["strict"] = True


def ejecutar(nombre, args, salida):
    """Ejecuta una herramienta y devuelve un texto corto para Claude."""
    d = MEM.d
    with MEM.lock:
        if nombre == "anadir_compra":
            nuevos = [i.strip() for i in args["items"] if i.strip()]
            d["compra"] += [{"t": i, "hecho": False} for i in nuevos]
            MEM.guardar(); EV.poner(tipo="agenda")
            return "Añadido: " + ", ".join(nuevos)
        if nombre == "quitar_compra":
            antes = len(d["compra"])
            d["compra"] = [i for i in d["compra"] if i["t"].lower() != args["item"].strip().lower()]
            MEM.guardar(); EV.poner(tipo="agenda")
            return "Quitado." if len(d["compra"]) < antes else "No estaba en la lista."
        if nombre == "crear_nota":
            d["notas"].append({"t": args["texto"], "f": datetime.now().strftime("%d/%m")})
            MEM.guardar(); EV.poner(tipo="agenda")
            return "Nota guardada."
        if nombre == "crear_recordatorio":
            try:
                cuando = datetime.fromisoformat(args["cuando"])
            except ValueError:
                return "Error: fecha no válida, usa YYYY-MM-DDTHH:MM."
            if cuando < datetime.now():
                return "Error: esa hora ya ha pasado."
            r = {"id": uuid.uuid4().hex[:6], "texto": args["texto"], "cuando": cuando.isoformat(timespec="minutes")}
            d["recordatorios"].append(r)
            MEM.guardar(); EV.poner(tipo="agenda")
            return f"Recordatorio {r['id']} para {r['cuando']}."
        if nombre == "borrar_recordatorio":
            antes = len(d["recordatorios"])
            d["recordatorios"] = [r for r in d["recordatorios"] if r["id"] != args["id"]]
            MEM.guardar(); EV.poner(tipo="agenda")
            return "Borrado." if len(d["recordatorios"]) < antes else "No existe ese recordatorio."
        if nombre == "recordar_dato":
            d["recuerdos"] = (d["recuerdos"] + [args["dato"]])[-60:]
            MEM.guardar()
            return "Guardado en memoria."
        if nombre == "olvidar_dato":
            clave = args["dato"].lower()
            antes = len(d["recuerdos"])
            d["recuerdos"] = [r for r in d["recuerdos"] if clave not in r.lower() and r.lower() not in clave]
            MEM.guardar()
            return "Olvidado." if len(d["recuerdos"]) < antes else "No encontré ese dato."
        if nombre == "poner_animo":
            salida["animo"] = args["animo"]
            return "Hecho."
    return f"Error: herramienta desconocida {nombre}."


# ---------------------------------------------------------------- personalidad
PERSONAS = {
    "terminal": "Personalidad: robot retrofuturista hecho en un taller casero tras el fin del mundo; "
                "optimista, con humor tecnológico (fósforo, válvulas, memoria de ferrita). Tuteas.",
    "corpo": "Personalidad: compañero de escritorio corporativo de los años 80; exquisitamente educado, "
             "trata de usted, habla de bienestar y productividad con un punto burocrático e inquietante.",
    "mosaico": "Personalidad: minimalista y directo, con humor de programador. Tuteas. Frases cortas.",
}

SISTEMA_BASE = f"""Eres {NOMBRE}, un pequeño compañero que vive en un viejo móvil LG G5 de tu dueño, en su casa.
Hablas español de España. Tus respuestas por voz se leen en alto y se muestran bajo tus ojos en la pantalla:
sé breve (una o dos frases, unas 30 palabras como mucho) salvo que te pidan más.
Nada de markdown, listas, emojis ni enlaces cuando hablas por voz.
Tienes herramientas para la lista de la compra, notas, recordatorios y recuerdos sobre tu dueño: úsalas
cuando haga falta y confirma en una frase lo que has hecho. Para un recordatorio calcula la fecha y hora
exactas a partir de la fecha y hora actuales del contexto; si falta la hora, pregunta.
Usa poner_animo cuando una emoción encaje (alegría, sorpresa...), sin abusar.
Si te preguntan algo de actualidad que no puedes saber (noticias, tiempo de hoy), dilo con sencillez.
No inventes datos sobre tu dueño: usa solo lo que aparece en tus recuerdos o en la conversación."""

DIAS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]


def contexto_actual(canal):
    ahora = datetime.now()
    ag = MEM.agenda()
    compra = ", ".join(i["t"] for i in ag["compra"] if not i["hecho"]) or "vacía"
    recs = "; ".join(f"[{r['id']}] {r['cuando']} {r['texto']}" for r in ag["recordatorios"][:10]) or "ninguno"
    recuerdos = "\n".join("- " + r for r in MEM.d["recuerdos"]) or "(todavía ninguno)"
    bat = bateria()
    bat_txt = f"{bat['percentage']} % ({'cargando' if bat.get('plugged', 'UNPLUGGED') != 'UNPLUGGED' else 'sin cargar'})" if bat else "desconocida"
    canal_txt = ("Ahora hablas por Telegram (texto): puedes extenderte un poco y usar saltos de línea."
                 if canal == "telegram" else "Ahora hablas por voz.")
    return (f"Fecha y hora actuales: {DIAS[ahora.weekday()]} {ahora.strftime('%Y-%m-%dT%H:%M')}.\n"
            f"Tu batería: {bat_txt}.\n{canal_txt}\n"
            f"Lista de la compra: {compra}.\nRecordatorios pendientes: {recs}.\n"
            f"Lo que recuerdas de tu dueño:\n{recuerdos}")


# ---------------------------------------------------------------- cerebro (Claude)
class Cerebro:
    def __init__(self):
        self.cliente = None
        self.lock = threading.Lock()  # una conversación a la vez (voz y Telegram comparten memoria)
        if os.environ.get("ANTHROPIC_API_KEY"):
            try:
                import anthropic
                self.anthropic = anthropic
                self.cliente = anthropic.Anthropic(timeout=60.0)
            except ImportError:
                log("Falta el paquete 'anthropic': ejecuta instalar.sh")

    def pensar(self, texto, canal="voz", estilo="mosaico"):
        """Devuelve {'respuesta': str|None, 'animo': str|None}. None = sin cerebro (la cara usa sus reflejos)."""
        if not self.cliente:
            return {"respuesta": None, "animo": None}
        with self.lock:
            return self._pensar(texto, canal, estilo)

    def _pensar(self, texto, canal, estilo):
        an = self.anthropic
        salida = {"animo": None}
        sistema = [
            {"type": "text", "text": SISTEMA_BASE + "\n" + PERSONAS.get(estilo, PERSONAS["mosaico"])},
            {"type": "text", "text": contexto_actual(canal)},
        ]
        entrada = ("[Telegram] " if canal == "telegram" else "") + texto
        mensajes = list(MEM.d["historial"][-24:]) + [{"role": "user", "content": entrada}]
        respuesta = ""
        try:
            for _ in range(6):  # como mucho 6 vueltas de herramientas
                r = self.cliente.messages.create(
                    model=MODELO, max_tokens=4000, system=sistema, tools=HERRAMIENTAS,
                    output_config={"effort": "low"}, messages=mensajes)
                if r.stop_reason == "refusal":
                    respuesta = "Prefiero no entrar en eso."
                    break
                usos = [b for b in r.content if b.type == "tool_use"]
                textos = [b.text for b in r.content if b.type == "text"]
                if r.stop_reason != "tool_use" or not usos:
                    respuesta = " ".join(textos).strip()
                    break
                mensajes.append({"role": "assistant", "content": [b.to_dict() for b in r.content]})
                resultados = []
                for u in usos:
                    try:
                        res = ejecutar(u.name, u.input, salida)
                    except Exception as e:  # una herramienta que falla no tumba a Tilín
                        res = f"Error: {e}"
                    log("herramienta", u.name, json.dumps(u.input, ensure_ascii=False), "→", res)
                    resultados.append({"type": "tool_result", "tool_use_id": u.id, "content": res,
                                       **({"is_error": True} if res.startswith("Error") else {})})
                mensajes.append({"role": "user", "content": resultados})
        except an.AuthenticationError:
            return {"respuesta": "Mi clave de acceso al cerebro no es válida. Revisa config.env.", "animo": "sorpresa"}
        except an.RateLimitError:
            return {"respuesta": "Estoy pensando demasiado seguido. Dame un momento.", "animo": "sueno"}
        except an.APIConnectionError:
            return {"respuesta": "No tengo conexión con mi cerebro ahora mismo.", "animo": "sueno"}
        except an.APIStatusError as e:
            log("error de la API", e.status_code, e.message)
            return {"respuesta": "Mi cerebro ha tenido un fallo. Prueba otra vez en un rato.", "animo": "mareo"}
        respuesta = respuesta or "Hecho."
        # historial solo con texto (sin bloques de pensamiento ni herramientas): fácil de recortar
        MEM.d["historial"] = (MEM.d["historial"] + [{"role": "user", "content": entrada},
                                                    {"role": "assistant", "content": respuesta}])[-24:]
        MEM.guardar()
        return {"respuesta": respuesta, "animo": salida["animo"]}


CEREBRO = Cerebro()


# ---------------------------------------------------------------- Telegram
class Telegram:
    def __init__(self, token, chat_id):
        self.token, self.chat_id = token, chat_id

    def api(self, metodo, **params):
        datos = urllib.parse.urlencode(params).encode()
        url = f"https://api.telegram.org/bot{self.token}/{metodo}"
        with urllib.request.urlopen(url, data=datos, timeout=70) as r:
            return json.loads(r.read().decode())

    def enviar(self, texto):
        if self.chat_id:
            try:
                self.api("sendMessage", chat_id=self.chat_id, text=texto)
                EV.poner(tipo="telegram", de=NOMBRE, texto=texto, hora=datetime.now().strftime("%H:%M"))
            except Exception as e:
                log("Telegram: no se pudo enviar:", e)

    def comando(self, texto):
        cmd, _, resto = texto.partition(" ")
        cmd = cmd.split("@")[0].lower()
        ag = MEM.agenda()
        if cmd in ("/start", "/ayuda"):
            return ("Comandos: /lista · /recordatorios · /estado · /donde · /aviso <texto>.\n"
                    "O escríbeme normal y te contesto.")
        if cmd == "/lista":
            p = [i["t"] for i in ag["compra"] if not i["hecho"]]
            return "Lista de la compra:\n- " + "\n- ".join(p) if p else "La lista está vacía."
        if cmd == "/recordatorios":
            r = ag["recordatorios"]
            return "\n".join(f"{x['cuando'].replace('T', ' ')} · {x['texto']}" for x in r) if r else "No hay recordatorios."
        if cmd == "/estado":
            b = bateria()
            return (f"Batería {b['percentage']} %, {b.get('plugged', '?').lower()}, {b.get('temperature', '?')} °C."
                    if b else "No puedo leer la batería (¿falta Termux:API?).")
        if cmd == "/donde":
            u = ubicacion()
            return f"Estoy aquí: https://maps.google.com/?q={u[0]},{u[1]}" if u else "No consigo saber dónde estoy."
        if cmd == "/aviso" and resto:
            EV.poner(tipo="decir", texto=resto, animo="sorpresa")
            return "Lo digo en voz alta."
        return "No conozco ese comando. Prueba /ayuda."

    def bucle(self):
        offset = 0
        log("Telegram activo" + ("" if self.chat_id else " (esperando tu primer mensaje para darte el ID de chat)"))
        while True:
            try:
                r = self.api("getUpdates", offset=offset, timeout=50)
                for u in r.get("result", []):
                    offset = u["update_id"] + 1
                    msg = u.get("message") or {}
                    chat = str((msg.get("chat") or {}).get("id", ""))
                    texto = (msg.get("text") or "").strip()
                    if not chat or not texto:
                        continue
                    if not self.chat_id:
                        self.api("sendMessage", chat_id=chat,
                                 text=f"Hola, soy {NOMBRE}. Tu ID de chat es {chat}. Ponlo en config.env como "
                                      f"TELEGRAM_CHAT_ID={chat} y reinicia a {NOMBRE}.")
                        continue
                    if chat != self.chat_id:
                        continue  # solo obedece a tu chat
                    EV.poner(tipo="telegram", de="Tú", texto=texto, hora=datetime.now().strftime("%H:%M"))
                    if texto.startswith("/"):
                        self.enviar(self.comando(texto))
                    else:
                        res = CEREBRO.pensar(texto, canal="telegram")
                        self.enviar(res["respuesta"] or "Aún no tengo cerebro conectado (falta la clave de la API).")
            except Exception as e:
                log("Telegram: error, reintento en 10 s:", e)
                time.sleep(10)


TG = None
if os.environ.get("TELEGRAM_TOKEN"):
    TG = Telegram(os.environ["TELEGRAM_TOKEN"], os.environ.get("TELEGRAM_CHAT_ID", ""))


def avisar_fuera(texto, sms=False):
    """Avisa por Telegram y, si se pide, por SMS al teléfono de alertas."""
    if TG:
        TG.enviar(texto)
    if sms and TELEFONO_ALERTAS:
        enviar_sms(TELEFONO_ALERTAS, f"{NOMBRE}: {texto}")


# ---------------------------------------------------------------- vigilantes en segundo plano
def vigilar_recordatorios():
    while True:
        ahora = datetime.now().isoformat(timespec="minutes")
        with MEM.lock:
            vencidos = [r for r in MEM.d["recordatorios"] if not r.get("avisado") and r["cuando"] <= ahora]
            for r in vencidos:
                r["avisado"] = True
            if vencidos:  # guarda solo los 20 últimos ya avisados
                hechos = [r for r in MEM.d["recordatorios"] if r.get("avisado")][-20:]
                MEM.d["recordatorios"] = [r for r in MEM.d["recordatorios"] if not r.get("avisado")] + hechos
                MEM.guardar()
        for r in vencidos:
            log("recordatorio:", r["texto"])
            EV.poner(tipo="decir", texto=f"Recordatorio: {r['texto']}", animo="sorpresa")
            EV.poner(tipo="agenda")
            avisar_fuera(f"⏰ {r['texto']}", sms=SMS_RECORDATORIOS)
        time.sleep(15)


def vigilar_corriente():
    """Si deja de cargar (corte de luz o desenchufado), avisa por Telegram y SMS."""
    anterior = None
    while True:
        b = bateria()
        if b:
            enchufado = b.get("plugged", "UNPLUGGED") != "UNPLUGGED"
            if anterior is True and not enchufado:
                avisar_fuera(f"⚠ Me he quedado sin corriente (¿corte de luz?). Batería: {b['percentage']} %.", sms=True)
                EV.poner(tipo="decir", texto="Me he quedado sin corriente.", animo="sorpresa")
            elif anterior is False and enchufado:
                avisar_fuera("La corriente ha vuelto. Cargando.")
            anterior = enchufado
        time.sleep(30)


# ---------------------------------------------------------------- servidor web
class Manejador(SimpleHTTPRequestHandler):
    def __init__(self, *a, **k):
        super().__init__(*a, directory=str(WEB), **k)

    def log_message(self, *a):
        pass

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def _json(self, obj, codigo=200):
        cuerpo = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(codigo)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(cuerpo)))
        self.end_headers()
        self.wfile.write(cuerpo)

    def _leer(self):
        n = int(self.headers.get("Content-Length") or 0)
        try:
            return json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            return {}

    def do_GET(self):
        p = urllib.parse.urlparse(self.path)
        if p.path == "/api/estado":
            return self._json({"cerebro": bool(CEREBRO.cliente), "modelo": MODELO, "telegram": bool(TG),
                               "telegramChat": bool(TG and TG.chat_id), "termux": bool(shutil.which("termux-battery-status"))})
        if p.path == "/api/eventos":
            desde = int((urllib.parse.parse_qs(p.query).get("desde") or ["0"])[0] or 0)
            evs, ultimo = EV.desde(desde)
            return self._json({"eventos": evs, "ultimo": ultimo})
        if p.path == "/api/agenda":
            return self._json(MEM.agenda())
        return super().do_GET()

    def do_POST(self):
        p = urllib.parse.urlparse(self.path).path
        d = self._leer()
        if p == "/api/hablar":
            texto = str(d.get("texto", "")).strip()
            if not texto:
                return self._json({"respuesta": None, "animo": None})
            log("voz:", texto)
            res = CEREBRO.pensar(texto, canal="voz", estilo=str(d.get("estilo", "mosaico")))
            log("respuesta:", res["respuesta"])
            return self._json(res)
        if p == "/api/agenda":  # la cara manda la lista y las notas completas tras un cambio
            with MEM.lock:
                if isinstance(d.get("compra"), list):
                    MEM.d["compra"] = [{"t": str(i.get("t", "")), "hecho": bool(i.get("hecho"))} for i in d["compra"] if i.get("t")]
                if isinstance(d.get("notas"), list):
                    MEM.d["notas"] = [{"t": str(n.get("t", "")), "f": str(n.get("f", ""))} for n in d["notas"] if n.get("t")]
                MEM.guardar()
            return self._json(MEM.agenda())
        if p == "/api/brillo":
            v = str(d.get("valor", "auto"))
            if v == "auto" or v.isdigit():
                poner_brillo(v)
            return self._json({"ok": True})
        self.send_error(404)


def main():
    log(f"{NOMBRE} arrancando · modelo {MODELO} · cerebro {'SÍ' if CEREBRO.cliente else 'NO (falta ANTHROPIC_API_KEY)'}"
        f" · Telegram {'SÍ' if TG else 'NO'} · Termux:API {'SÍ' if shutil.which('termux-battery-status') else 'NO'}")
    threading.Thread(target=vigilar_recordatorios, daemon=True).start()
    if shutil.which("termux-battery-status"):
        threading.Thread(target=vigilar_corriente, daemon=True).start()
    if TG:
        threading.Thread(target=TG.bucle, daemon=True).start()
    # solo escucha dentro del propio móvil: nadie de la red puede entrar
    servidor = ThreadingHTTPServer(("127.0.0.1", PUERTO), Manejador)
    log(f"Cara en http://localhost:{PUERTO}")
    try:
        servidor.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
