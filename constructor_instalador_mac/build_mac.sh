#!/bin/bash
# Fabrica "Cinema Reservas.app" y CinemaReservas-<version>-<arquitectura>.dmg  (SOLO en macOS).
# Requisitos (una vez):  brew install create-dmg  &&  python3 -m pip install PySide6 pyinstaller pywebview -r ../app_servidor/requirements.txt
# Interfaz: la misma web de Windows (../constructor_instalador/ui_web) sobre WKWebView (Safari).
# Uso:  ./build_mac.sh
# Firma (opcional, si tienes Apple Developer ID):  DEVELOPER_ID="Developer ID Application: Tu Nombre (TEAMID)" ./build_mac.sh
set -euo pipefail
cd "$(dirname "$0")"
SRV=../app_servidor
UI=../constructor_instalador
VER=$(tr -d '[:space:]' < "$SRV/version.txt")
ARCH=$(uname -m)                    # arm64 (Apple Silicon) | x86_64 (Intel)
OUT="${OUT_DIR:-../../INSTALADOR}"
APP="Cinema Reservas.app"
PY="${PYTHON:-python3}"

rm -rf build dist
"$PY" -m pip install -q pywebview        # interfaz web (por si el workflow no lo instala)
cp "$SRV/build/logo.png" "$UI/ui_web/logo.png"
# Proteccion: el servidor va COMPILADO (.pyc, no texto legible) con el mismo Python que
# empaqueta PyInstaller (misma version = el .app lo puede ejecutar).
rm -rf _app_src && mkdir -p _app_src
"$PY" - "$SRV" _app_src <<'PYEOF'
import py_compile, sys
from pathlib import Path
src, out = Path(sys.argv[1]), Path(sys.argv[2])
for n in ("app", "notificador", "sync_comprobantes"):
    py_compile.compile(str(src / (n + ".py")), cfile=str(out / (n + ".pyc")), dfile=n + ".py", doraise=True,
                       invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH)
print("servidor compilado a .pyc")
PYEOF
echo "[1/4] Empaquetando app + servidor + Python (PyInstaller)…"
"$PY" -m PyInstaller --noconfirm --windowed --name CinemaReservas \
  --icon icon.icns --osx-bundle-identifier com.cinemaproductions.reservas \
  --paths "$SRV" --paths "$UI" --paths . \
  --hidden-import server_deps --hidden-import webui --hidden-import web_launcher \
  --hidden-import webview.platforms.cocoa --collect-data webview \
  --add-data "$UI/ui_web/index.html:ui_web" --add-data "$UI/ui_web/app.css:ui_web" \
  --add-data "$UI/ui_web/logo.png:ui_web" \
  --collect-submodules uvicorn --collect-submodules mongomock_motor --collect-submodules motor \
  --collect-submodules pymongo --collect-submodules dns --collect-data certifi --collect-data tzdata \
  --add-data "$SRV/build:build" --add-data "$SRV/themes:themes" --add-data "$SRV/version.txt:." \
  --add-data "_app_src/app.pyc:app_src" --add-data "_app_src/notificador.pyc:app_src" \
  --add-data "_app_src/sync_comprobantes.pyc:app_src" --add-data "$SRV/comprobantes_ui.js:." \
  --add-data "$SRV/version.json:." --add-data "$UI/icono.ico:." --add-data "$SRV/build/logo.png:." \
  --exclude-module tkinter --exclude-module matplotlib --exclude-module numpy \
  --exclude-module PySide6.QtNetwork --exclude-module PySide6.QtQml --exclude-module PySide6.QtQuick \
  --exclude-module PySide6.QtWebEngineCore --exclude-module PySide6.QtPdf --exclude-module PySide6.QtMultimedia \
  launcher_mac.py
mv "dist/CinemaReservas.app" "dist/$APP"

# Datos de la app para macOS: nombre con espacio en la barra de menus, version real en
# "Obtener informacion", copyright, categoria y sistema minimo.
PL="dist/$APP/Contents/Info.plist"
pset() { /usr/libexec/PlistBuddy -c "Set :$1 $2" "$PL" 2>/dev/null || /usr/libexec/PlistBuddy -c "Add :$1 $3 $2" "$PL"; }
pset CFBundleName "Cinema Reservas" string
pset CFBundleDisplayName "Cinema Reservas" string
pset CFBundleShortVersionString "$VER" string
pset CFBundleVersion "$VER" string
pset NSHumanReadableCopyright "© $(date +%Y) Cinema Productions" string
pset LSApplicationCategoryType "public.app-category.business" string
# Sistema minimo: lo decide el ejecutable principal y el Python incluido (lo que macOS
# carga al abrir la app). Algunas librerias traen marcada una version muy nueva aunque
# funcionan en sistemas anteriores, por eso NO se usan para decidir; solo se informan.
minos_of() { otool -l "$1" 2>/dev/null | awk '/LC_BUILD_VERSION/{b=1} b&&/ minos /{print $2; b=0} /LC_VERSION_MIN_MACOSX/{v=1} v&&/ version /{print $2; v=0}' | sort -t. -k1,1n -k2,2n | tail -1; }
CORE=("dist/$APP/Contents/MacOS/CinemaReservas")
while IFS= read -r f; do CORE+=("$f"); done < <(find "dist/$APP" -type f \( -name "Python" -o -name "libpython3*.dylib" \) 2>/dev/null)
MINOS=""
for f in "${CORE[@]}"; do
  m=$(minos_of "$f"); [ -z "$m" ] && continue
  echo "   minimo de $(basename "$f"): $m"
  MINOS=$(printf '%s\n%s\n' "$MINOS" "$m" | sed '/^$/d' | sort -t. -k1,1n -k2,2n | tail -1)
done
MINOS=${MINOS:-11.0}
case "$MINOS" in 1[0-5]|1[0-5].*) ;; *) echo "   (valor raro: $MINOS, se usa 11.0)"; MINOS=11.0 ;; esac
echo "   macOS minimo de la app: $MINOS"
echo "   librerias marcadas con version alta (solo informativo):"
find "dist/$APP" -type f \( -name "*.so" -o -name "*.dylib" \) -print0 | while IFS= read -r -d '' f; do
  m=$(minos_of "$f"); case "$m" in 1[6-9]*|2*) echo "     $m  ${f#dist/}";; esac
done | head -10
pset LSMinimumSystemVersion "$MINOS" string
pset NSHighResolutionCapable true bool

echo "[2/4] Firmando…"
if [ -n "${DEVELOPER_ID:-}" ]; then
  codesign --force --deep --options runtime --timestamp --sign "$DEVELOPER_ID" "dist/$APP"
else
  codesign --force --deep --sign - "dist/$APP"      # firma ad-hoc (sin cuenta Apple): ver LEEME_MAC.md
fi

echo "[3/4] Prueba rapida de la interfaz web y del servidor empaquetados…"
"dist/$APP/Contents/MacOS/CinemaReservas" --selftest || { echo "FALTA la interfaz web en el .app"; exit 1; }
# el servidor solo arranca con licencia: en GitHub se crea una de prueba para ese Mac (y se
# borra al terminar). En tu Mac se usa la licencia que tengas activada.
ci_license() { "$PY" -c "import sys,time; sys.path.insert(0,'$SRV'); import license_core as l
if '$1'=='on':
    n=int(time.time()); l._save({'key':'CI-TEST-0000-0000-0000','machine':l.machine_id(),'email':'ci@test','activated_at':n,'last_check':n,'revoked':False})
else:
    l.deactivate_local(force=True)"; }
[ -n "${GITHUB_ACTIONS:-}" ] && ci_license on
CP_NO_BROWSER=1 "dist/$APP/Contents/MacOS/CinemaReservas" --server >/tmp/cr_smoke.log 2>&1 &
PID=$!
OK=0
for i in $(seq 1 60); do
  if curl -sk --max-time 3 https://localhost:8001/api/ | grep -q "Cinema Productions API"; then OK=1; break; fi
  sleep 1
done
kill $PID 2>/dev/null || true; pkill -f "CinemaReservas.*--server" 2>/dev/null || true
[ -n "${GITHUB_ACTIONS:-}" ] && ci_license off
if [ "$OK" != "1" ]; then echo "FALLO la prueba del servidor:"; tail -30 /tmp/cr_smoke.log; exit 1; fi
echo "   servidor OK"
# sin licencia NO debe arrancar (ni con el atajo de desarrollo)
if [ -n "${GITHUB_ACTIONS:-}" ]; then
  CP_DEV_NO_LICENSE=1 CP_NO_BROWSER=1 "dist/$APP/Contents/MacOS/CinemaReservas" --server >/tmp/cr_nolic.log 2>&1 && RC=0 || RC=$?
  [ "$RC" = "3" ] || { echo "FALLO: arranco sin licencia (codigo $RC)"; tail -20 /tmp/cr_nolic.log; exit 1; }
  echo "   sin licencia no arranca: OK"
fi

echo "[4/4] Creando el DMG…"
mkdir -p "$OUT"
cp "Detener Cinema Reservas.command" dist/ && chmod +x "dist/Detener Cinema Reservas.command"
cp "Si no abre - LEEME.txt" dist/
DMG="$OUT/CinemaReservas-$VER-$ARCH.dmg"
rm -f "$DMG"
create-dmg --volname "Cinema Reservas" --background dmg_background.png \
  --window-pos 200 120 --window-size 660 400 --icon-size 110 --text-size 13 \
  --icon "$APP" 180 200 --hide-extension "$APP" --app-drop-link 480 200 \
  --icon "Detener Cinema Reservas.command" 330 320 \
  --icon "Si no abre - LEEME.txt" 520 320 \
  "$DMG" "dist/"
if [ -n "${DEVELOPER_ID:-}" ]; then codesign --force --sign "$DEVELOPER_ID" --timestamp "$DMG"; fi
echo "LISTO -> $DMG"
