# Tilín

Un pequeño compañero que vive en un viejo **LG G5 (H850, Android 8)**. Es todo ojos: los tiene en reposo, muy tenues, y te siguen con la cámara cuando te mueves. Si le tocas o le hablas, se iluminan unos segundos, contesta y vuelve a quedarse latente.

- **Cara**: `web/` (HTML, sin instalar nada). Tiene tres estilos: *mosaico* (el de serie), *terminal* y *oficina*.
- **Cerebro**: `cerebro/tilin.py` en Termux. Piensa con Claude Haiku, guarda la lista de la compra, las notas, los recordatorios y lo que sabe de ti. Habla por Telegram y avisa si se va la luz.

> Homenaje original inspirado en proyectos como TROKO. No usa marcas ni personajes de terceros.

---

## 1. Preparar el móvil

1. Instala **F-Droid** (desde f-droid.org). Desde F-Droid instala **Termux**, **Termux:API** y **Termux:Boot**.
   No uses el Termux de Play Store: está anticuado.
2. Abre **Termux:Boot** una vez y ciérrala. Así quedará activado el arranque automático.
3. Ajustes de Android:
   - *Batería → Optimización*: quita la optimización a Termux, Termux:API y Chrome.
   - *Pantalla → Tiempo de espera*: el máximo. Tilín ya mantiene la pantalla encendida mientras está abierto.
   - *Opciones de desarrollador → Pantalla activa (mientras se carga)*: actívala.

## 2. Instalar Tilín

En Termux:

```bash
pkg upgrade -y
pkg install -y git
git clone https://github.com/TU_USUARIO/tilin.git
cd tilin
bash instalar.sh
```

El instalador:

- instala Python y las dependencias (tarda un rato la primera vez);
- te pide las claves y las guarda en `config.env`, que no se sube nunca a GitHub;
- deja configurado el arranque automático;
- abre la cara en Chrome.

En Chrome, abre el menú **⋮** y pulsa **«Añadir a pantalla de inicio»**. Desde ese icono, Tilín se abre a pantalla completa.
Acepta los permisos de **cámara** y **micrófono**.

Para que nadie salga de Tilín, usa *Ajustes → Seguridad → Fijar pantalla*.

**Actualizar:** en Termux, `cd tilin && git pull && tilin`.

## 3. El cerebro (opcional, pero es lo que le da vida)

1. Entra en https://console.anthropic.com, crea una **API key** y pon un **límite de gasto** (por ejemplo, 5 € al mes).
2. Escríbela en `config.env` en la línea `ANTHROPIC_API_KEY=...`. Para editar el archivo: `nano ~/tilin/config.env`.
3. Reinicia con `tilin`.

Usa **Claude Haiku 5.5**, el modelo más barato: 0,10 $ por millón de tokens de entrada y 0,50 $ por millón de salida.
Cada charla corta cuesta una fracción de céntimo. Lo sencillo, como la hora, la batería, la lista o los cambios de estilo, se responde en el propio móvil y no gasta nada.

Sin clave, Tilín sigue funcionando con sus reflejos.

## 4. Telegram

1. En Telegram, habla con **@BotFather**, escribe `/newbot` y ponle nombre. Te dará un **token**.
2. Pon el token en `config.env` (`TELEGRAM_TOKEN=...`) y reinicia con `tilin`.
3. Escríbele cualquier cosa a tu bot. Te contestará con tu **ID de chat**.
4. Pon ese ID en `config.env` (`TELEGRAM_CHAT_ID=...`) y reinicia. A partir de ahí, solo te obedece a ti.

Comandos del bot:

| Comando | Qué hace |
|---|---|
| `/lista` | Lista de la compra |
| `/recordatorios` | Avisos pendientes |
| `/estado` | Batería y temperatura |
| `/donde` | Dónde está el móvil, con enlace al mapa |
| `/aviso texto` | Tilín lo dice en voz alta en casa |

También puedes escribirle normal y te contesta con el cerebro.

## 5. Avisos fuera de casa

- **Se va la luz**: si el móvil deja de cargar, te avisa por Telegram y por SMS. Para el SMS, rellena `TELEFONO_ALERTAS` y pon una SIM.
- **Recordatorios**: llegan a su hora en pantalla, por voz y por Telegram. Si pones `SMS_RECORDATORIOS=1`, también por SMS.

## 6. Cómo se usa

| Gesto | Qué pasa |
|---|---|
| Tocar | Se ilumina y te mira |
| Tres toques | Cosquillas |
| Mantener pulsado | Te escucha |
| Deslizar hacia arriba | Menú: agenda, ojos, mensajes, sistema |
| Deslizar a los lados (en el menú) | Cambia de pantalla |

Cosas que puedes decirle:

- «Añade pan y leche a la lista»
- «Apunta que el lunes viene el técnico»
- «Recuérdame mañana a las nueve llamar al dentista» (necesita el cerebro)
- «Acuérdate de que mi gato se llama Lucas» (necesita el cerebro)
- «Qué hora es», «modo oficina», «modo terminal», «modo mosaico», «cambia el color»

## 7. La batería del G5

El G5 no arranca sin batería, así que pasará la vida enchufado. Para cuidarla:

- revisa de vez en cuando que **no esté hinchada**;
- mejor aún, conéctalo a un **enchufe inteligente** con API local (Shelly o Tasmota) o a un enchufe con temporizador, para que no esté siempre al 100 %.

## Archivos

```
web/            la cara (index.html, manifest, iconos)
cerebro/        tilin.py: servidor, Claude, Telegram y avisos
instalar.sh     instalación en Termux
arrancar.sh     arranca el cerebro y abre la cara
config.env      tus claves (lo crea instalar.sh, no se sube)
datos/          memoria de Tilín y registro (no se sube)
```

El servidor solo escucha en `127.0.0.1`: nadie de tu red puede entrar en él.
