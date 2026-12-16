#!/data/data/com.termux/files/usr/bin/bash
# Instalador de Tilín para Termux (LG G5 / Android 8).  Uso:  bash instalar.sh
set -e
cd "$(dirname "$0")"
DIR="$(pwd)"
echo "== Tilín · instalación =="
echo "Puede tardar 15–30 minutos la primera vez (hay que compilar una pieza en Rust). Deja el móvil enchufado."

# actualiza todo primero: si Termux está a medias, git y python fallan ("CANNOT LINK EXECUTABLE")
pkg upgrade -y -o Dpkg::Options::="--force-confdef" -o Dpkg::Options::="--force-confold"
pkg install -y python rust git termux-api binutils
pip install --upgrade pip
# pydantic 1 es Python puro: evita compilar pydantic-core en el móvil
pip install "pydantic<2" anthropic

if [ ! -f config.env ]; then
  cp config.ejemplo.env config.env
  echo
  read -r -p "Clave de la API de Anthropic (Enter para dejarlo para luego): " K
  [ -n "$K" ] && sed -i "s|^ANTHROPIC_API_KEY=.*|ANTHROPIC_API_KEY=$K|" config.env
  read -r -p "Token del bot de Telegram (Enter para luego): " T
  [ -n "$T" ] && sed -i "s|^TELEGRAM_TOKEN=.*|TELEGRAM_TOKEN=$T|" config.env
  read -r -p "Teléfono para alertas por SMS, con +34 (Enter para ninguno): " P
  [ -n "$P" ] && sed -i "s|^TELEFONO_ALERTAS=.*|TELEFONO_ALERTAS=$P|" config.env
  chmod 600 config.env
fi

# arranque automático al encender el móvil (necesita la app Termux:Boot abierta una vez)
mkdir -p ~/.termux/boot
cat > ~/.termux/boot/tilin <<BOOT
#!/data/data/com.termux/files/usr/bin/bash
termux-wake-lock
sleep 20
bash "$DIR/arrancar.sh"
BOOT
chmod +x ~/.termux/boot/tilin arrancar.sh

# atajo: escribir "tilin" en Termux lo arranca
grep -q "alias tilin=" ~/.bashrc 2>/dev/null || echo "alias tilin='bash $DIR/arrancar.sh'" >> ~/.bashrc

echo
echo "Listo. Arrancando a Tilín…"
bash arrancar.sh
echo "En Chrome: menú ⋮ → «Añadir a pantalla de inicio» para tenerlo a pantalla completa."
