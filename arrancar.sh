#!/data/data/com.termux/files/usr/bin/bash
# Arranca el cerebro de Tilín y abre su cara en Chrome.
cd "$(dirname "$0")"
mkdir -p datos
termux-wake-lock 2>/dev/null
PUERTO=$(grep -E '^TILIN_PUERTO=' config.env 2>/dev/null | cut -d= -f2); PUERTO=${PUERTO:-8080}
pkill -f "cerebro/tilin.py" 2>/dev/null; sleep 1
nohup python cerebro/tilin.py >> datos/tilin.log 2>&1 &
sleep 4
am start -a android.intent.action.VIEW -d "http://localhost:$PUERTO" com.android.chrome >/dev/null 2>&1 \
  || am start -a android.intent.action.VIEW -d "http://localhost:$PUERTO" >/dev/null 2>&1
echo "Tilín en marcha → http://localhost:$PUERTO  (registro: datos/tilin.log)"
