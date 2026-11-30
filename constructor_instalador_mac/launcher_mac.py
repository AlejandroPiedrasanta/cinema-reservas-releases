"""Cinema Reservas.app (macOS): licencia -> arranque del servidor -> ventana de la app.

Interfaz: la misma web que en Windows (ui_web + web_launcher.py) sobre WKWebView (Safari),
y la app se abre en su propia ventana de Mac. Si eso falla, vuelve a Qt + navegador.

Un solo ejecutable con cuatro modos:
  CinemaReservas             abre la app (pide licencia si falta)
  CinemaReservas --server    corre el servidor (app.py) dentro de este mismo ejecutable
  CinemaReservas --stop      cierra el servidor local
  CinemaReservas --selftest  comprueba que la interfaz web va incluida (lo usa build_mac.sh)
  CinemaReservas --uitest D  prueba completa con ventanas y capturas en D (workflow de GitHub)

Los datos del cliente viven FUERA del .app, en
  ~/Library/Application Support/CinemaProductions/app
(reservas, respaldos, .env, certificado), asi que arrastrar una version nueva del
.app a Aplicaciones nunca los pisa.
"""
from __future__ import annotations

import os
import runpy
import shutil
import signal
import socket
import ssl
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

SUPPORT = Path.home() / "Library" / "Application Support" / "CinemaProductions"
APP_DIR = SUPPORT / "app"
PORT = 8001
BUNDLE = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))


def port_open(timeout=0.4) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", PORT), timeout=timeout):
            return True
    except OSError:
        return False


def base_url() -> str:
    """El servidor usa HTTPS con certificado local si puede (ssl_bootstrap), si no HTTP."""
    try:
        ctx = ssl.create_default_context()
        ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE
        with socket.create_connection(("127.0.0.1", PORT), timeout=1.5) as s:
            with ctx.wrap_socket(s, server_hostname="localhost"):
                return "https://localhost:%d" % PORT
    except Exception:
        return "http://localhost:%d" % PORT


def version() -> str:
    try:
        return (BUNDLE / "version.txt").read_text(encoding="utf-8").strip()
    except Exception:
        return ""


SERVER_FILES = ("app", "notificador", "sync_comprobantes")


def server_script() -> Path:
    """app.pyc (compilado, como se entrega) o app.py (desarrollo)."""
    pyc = APP_DIR / "app.pyc"
    return pyc if pyc.exists() else APP_DIR / "app.py"


def ensure_app_files() -> None:
    """Copia el servidor a la carpeta de datos (asi ROOT_DIR = esa carpeta) y crea el .env local.
    Se entrega compilado (.pyc); se borra el codigo legible de versiones anteriores y
    cualquier modulo puesto a mano (p. ej. un license_core falso)."""
    APP_DIR.mkdir(parents=True, exist_ok=True)
    for base in SERVER_FILES:
        for ext in (".pyc", ".py"):
            src = BUNDLE / "app_src" / (base + ext)
            if not src.exists():
                continue
            dst = APP_DIR / src.name
            if not dst.exists() or dst.read_bytes() != src.read_bytes():
                shutil.copy2(src, dst)
            if ext == ".pyc":
                (APP_DIR / (base + ".py")).unlink(missing_ok=True)
            break
    for fake in ("license_core.py", "license_core.pyc", "ssl_bootstrap.py", "ssl_bootstrap.pyc"):
        (APP_DIR / fake).unlink(missing_ok=True)
    shutil.rmtree(APP_DIR / "__pycache__", ignore_errors=True)
    env = APP_DIR / ".env"
    if not env.exists():
        env.write_text("# Cinema Reservas - base de datos local (sin internet).\n"
                       "# Para usar MongoDB propio: Ajustes > Base de Datos dentro de la app.\n"
                       "MONGO_URL=embedded\nDB_NAME=cinema_productions\n", encoding="utf-8")
    for d in ("backups", "uploads", "logs"):
        (APP_DIR / d).mkdir(exist_ok=True)


def run_server() -> int:
    ensure_app_files()
    os.chdir(APP_DIR)
    # al FINAL: los modulos de la app (licencia, certificado) salen siempre del .app firmado
    sys.path.append(str(APP_DIR))
    script = server_script()
    sys.argv = [str(script)]
    runpy.run_path(str(script), run_name="__main__")
    return 0


_LISTENER = "lsof -nP -t -iTCP:%d -sTCP:LISTEN 2>/dev/null" % PORT   # solo quien ESCUCHA en el puerto


def stop_server() -> None:
    """Cierra el servidor: aviso normal (guarda datos) y, si sigue vivo a los 5 s, forzado."""
    subprocess.run(["pkill", "-f", "CinemaReservas.*--server"], check=False)
    subprocess.run(_LISTENER + " | xargs kill 2>/dev/null", shell=True, check=False)
    for _ in range(20):
        if not port_open():
            return
        time.sleep(0.25)
    subprocess.run(["pkill", "-9", "-f", "CinemaReservas.*--server"], check=False)
    subprocess.run(_LISTENER + " | xargs kill -9 2>/dev/null", shell=True, check=False)


def start_server(ui) -> None:
    """Arranca el servidor y avisa a la interfaz: ui.status(pct, titulo, detalle),
    ui.failed(titulo, detalle), ui.done() y, si existe, ui.open(url) (ventana propia)."""
    try:
        ensure_app_files()
    except Exception as e:
        ui.failed("No se pudo preparar la app", str(e))
        return
    ui.status(55, "Iniciando servidor…", "app.py")
    log = open(APP_DIR / "server_log.txt", "w", encoding="utf-8", errors="ignore")
    proc = subprocess.Popen([sys.executable, "--server"], cwd=str(APP_DIR), stdout=log,
                            stderr=subprocess.STDOUT, start_new_session=True,
                            env={**os.environ, "CP_NO_BROWSER": "1", "CP_MANAGED_INSTALL": "1"})
    # Rendimiento: revisar cada 0,1 s (antes 0,33 s + una pausa fija de 0,2 s al final)
    for i in range(400):
        if port_open():
            url = base_url()
            opener = getattr(ui, "open", None)
            ui.status(100, "Abriendo Cinema Reservas…" if opener else "Abriendo en tu navegador…", url)
            (opener or webbrowser.open)(url)
            ui.status(100, "Cinema Reservas esta corriendo", "Puedes cerrar esta ventana")
            ui.done()
            return
        if proc.poll() is not None:
            tail = ""
            try:
                tail = (APP_DIR / "server_log.txt").read_text(encoding="utf-8", errors="ignore")[-400:]
            except Exception:
                pass
            if proc.returncode == 3:
                ui.failed("Licencia no valida", "Abre Cinema Reservas de nuevo para activarla.")
            else:
                ui.failed("El servidor se cerro al iniciar", tail or "Revisa server_log.txt")
            return
        ui.status(55 + min(i * 0.1, 40), "", "esperando servidor (%ds)" % (i // 10 + 1))
        time.sleep(0.1)
    ui.failed("El servidor no respondio", "Revisa server_log.txt (¿puerto %d ocupado?)" % PORT)


# ── interfaz web (WKWebView) ─────────────────────────────────────────
def web_gui() -> int | None:
    """Flujo web comun con Windows. Devuelve None si no se puede usar (-> Qt)."""
    sys.path.insert(0, str(BUNDLE))
    try:
        import webui
        if not webui.available():
            return None
        import license_core as lic
        import web_launcher
    except Exception:
        return None
    st = lic.check_local()
    if not st.valid and st.key:                       # gracia vencida / licencia antigua
        lic.recheck_online()
        st = lic.check_local()
    elif st.valid and lic.needs_recheck():
        threading.Thread(target=lic.recheck_online, daemon=True).start()
    if st.valid and port_open():                      # ya esta corriendo: abrir ventana
        return web_launcher.open_running(base_url(), stop_server)
    return web_launcher.run("splash" if st.valid else "license", st.reason if st.key else "",
                            version=version, start_server=start_server, stop_server=stop_server)


# ── instalacion con doble clic (desde el .dmg) ─────────────────────────
# Si la app se abre desde fuera de Aplicaciones (el .dmg, Descargas…), se instala sola:
# se copia a /Applications (o ~/Applications si no hay permiso), se quita la cuarentena,
# se pone en el Dock, se expulsa el .dmg y se abre la app instalada. Los datos del cliente
# viven en ~/Library/Application Support, asi que reinstalar o actualizar no los toca.
APP_NAME = "Cinema Reservas.app"
MAC_STEPS = ["Copiar a Aplicaciones", "Autorizar la app (sin avisos)",
             "Añadir al Dock", "Abrir Cinema Reservas"]
DMG_VOLUME = Path("/Volumes/Cinema Reservas")


def this_bundle() -> Path | None:
    try:
        app = Path(sys.executable).resolve().parents[2]
        return app if app.suffix == ".app" else None
    except Exception:
        return None


def is_installed_copy(app: Path | None = None) -> bool:
    app = app or this_bundle()
    if app is None:
        return True                                   # sin empaquetar (desarrollo)
    p = str(app)
    dirs = [Path("/Applications"), Path.home() / "Applications"]
    if os.environ.get("CP_MAC_INSTALL_DIR"):          # pruebas: carpeta de instalacion falsa
        dirs.append(Path(os.environ["CP_MAC_INSTALL_DIR"]))
    return any(p.startswith(str(d) + "/") for d in dirs)


def install_target() -> Path:
    if os.environ.get("CP_MAC_INSTALL_DIR"):          # pruebas
        return Path(os.environ["CP_MAC_INSTALL_DIR"]) / APP_NAME
    apps = Path("/Applications")
    if os.access(apps, os.W_OK):
        return apps / APP_NAME
    home_apps = Path.home() / "Applications"
    home_apps.mkdir(exist_ok=True)
    return home_apps / APP_NAME


def bundle_version(app: Path) -> str:
    try:
        import plistlib
        return str(plistlib.loads((app / "Contents" / "Info.plist").read_bytes()).get("CFBundleShortVersionString", ""))
    except Exception:
        return ""


def _du_mb(p: Path) -> float:
    total = 0
    for root, _, files in os.walk(p):
        for f in files:
            try:
                total += os.lstat(os.path.join(root, f)).st_size
            except OSError:
                pass
    return total / 1048576


def dock_has(app: Path) -> bool:
    r = subprocess.run(["defaults", "read", "com.apple.dock", "persistent-apps"], capture_output=True, text=True)
    url = app.as_uri()
    return url in r.stdout or url.replace("%20", " ") in r.stdout


def add_to_dock(app: Path) -> bool:
    """Añade la app al Dock (si ya esta, no la duplica)."""
    if dock_has(app):
        return False
    tile = ("<dict><key>tile-data</key><dict><key>file-data</key><dict><key>_CFURLString</key>"
            "<string>%s/</string><key>_CFURLStringType</key><integer>15</integer></dict></dict></dict>"
            % app.as_uri())
    subprocess.run(["defaults", "write", "com.apple.dock", "persistent-apps", "-array-add", tile], check=False)
    subprocess.run(["killall", "Dock"], check=False)
    return True


def mac_install(dest: Path, step, progress, log, dock: bool = True) -> None:
    """Copia este .app a dest (reemplazando una version anterior) y lo deja listo."""
    src = this_bundle()
    if src is None:
        raise RuntimeError("Esta copia no es una app empaquetada.")
    step(0)
    log("Instalando en %s" % dest.parent)
    exe = str(dest / "Contents" / "MacOS" / "CinemaReservas")
    if dest.exists():                                 # version anterior abierta: cerrarla
        log("Cerrando la versión anterior…")
        stop_server()
        subprocess.run(["pkill", "-f", exe], check=False)
        time.sleep(0.8)
        subprocess.run(["pkill", "-9", "-f", exe], check=False)
    tmp = dest.with_name(dest.name + ".nuevo")
    shutil.rmtree(tmp, ignore_errors=True)
    total = max(1.0, _du_mb(src))
    proc = subprocess.Popen(["ditto", str(src), str(tmp)], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    while proc.poll() is None:
        progress(min(68.0, 68.0 * _du_mb(tmp) / total))
        time.sleep(0.25)
    if proc.returncode != 0:
        shutil.rmtree(tmp, ignore_errors=True)
        raise RuntimeError("No se pudo copiar la app: " + (proc.stderr.read() or b"").decode(errors="ignore")[-300:])
    shutil.rmtree(dest, ignore_errors=True)           # cambio rapido: si algo fallo, queda la vieja
    tmp.rename(dest)
    progress(72)
    log("Copiada (%d MB)." % total)

    step(1)
    subprocess.run(["xattr", "-dr", "com.apple.quarantine", str(dest)], check=False)
    log("Autorizada: macOS no volverá a preguntar al abrirla.")
    progress(82)

    step(2)
    if dock:
        log("Añadida al Dock." if add_to_dock(dest) else "Ya estaba en el Dock.")
    progress(94)
    step(3)
    progress(100)
    log("Listo.")


def relaunch_installed(dest: Path) -> None:
    """Cuando este proceso termine: abre la app instalada y expulsa el .dmg."""
    import shlex
    q = shlex.quote
    eject = ""
    if DMG_VOLUME.exists() and (DMG_VOLUME / APP_NAME).exists() and not str(dest).startswith(str(DMG_VOLUME)):
        eject = "hdiutil detach %s -quiet || hdiutil detach %s -force -quiet" % (q(str(DMG_VOLUME)), q(str(DMG_VOLUME)))
    # pruebas: "open" no pasa las variables de entorno, asi que se ejecuta directo
    run = (q(str(dest / "Contents" / "MacOS" / "CinemaReservas")) + " >/dev/null 2>&1 &"
           if os.environ.get("CP_MAC_INSTALL_DIR") else "open " + q(str(dest)))
    script = ("while kill -0 %d 2>/dev/null; do sleep 0.2; done; %s sleep 2; %s"
              % (os.getpid(), run + (" " if run.endswith("&") else ";"), eject))
    subprocess.Popen(["/bin/sh", "-c", script], start_new_session=True,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


class MacSetupApi:
    """Pantalla de instalacion (la misma web de Windows) para el doble clic en Mac."""

    def __init__(self):
        self._win = None
        self._busy = False
        self._dest = install_target()

    def init(self):
        try:
            need = int(_du_mb(this_bundle())) if this_bundle() else 0
        except Exception:
            need = 0
        try:
            free = int(shutil.disk_usage(self._dest.parent).free / 1048576)
        except Exception:
            free = 0
        return {"view": "setup", "platform": "mac", "version": version(), "path": str(self._dest),
                "steps": MAC_STEPS, "installed": bundle_version(self._dest) if self._dest.exists() else "",
                "needMB": need, "freeMB": free, "autoStart": True,
                "desktopExists": True}

    def install(self, options=None):
        if self._busy:
            return False
        self._busy = True
        w, opts = self._win, dict(options or {})

        def progress(v):
            w.push(throttle=0 if v >= 100 else 0.05, pct=v)

        def run():
            try:
                mac_install(self._dest, lambda i: w.push(step=i), progress, lambda s: w.push(log=s),
                            dock=opts.get("desktop", True))
                self._busy = False
                w.push(phase="done", autoOpen=bool(opts.get("open", True)))
                if opts.get("open", True):
                    threading.Timer(1.4, self.open_app).start()
            except Exception as e:
                import traceback
                self._busy = False
                w.push(log=traceback.format_exc())
                w.push(phase="error", error=str(e)[:400])

        threading.Thread(target=run, daemon=True).start()
        return True

    def open_app(self):
        relaunch_installed(self._dest)
        self._win.close()

    def copy(self, text):
        subprocess.run(["pbcopy"], input=str(text).encode("utf-8"))

    def minimize(self):
        self._win.minimize()

    def close(self):
        if not self._busy:
            self._win.close()


def setup_gui() -> int | None:
    """Instalador con doble clic. None si la interfaz web no esta disponible."""
    sys.path.insert(0, str(BUNDLE))
    try:
        import webui
        if not webui.available():
            return None
    except Exception:
        return None
    api = MacSetupApi()
    api._win = webui.Window(api, "setup", 920, 640, "Instalar Cinema Reservas")
    api._win.can_close = lambda: not api._busy
    webui.start()
    return 0


def installtest(out_dir: str) -> int:
    """Prueba del instalador sin ventana (workflow de GitHub): instala en una carpeta,
    comprueba la copia, la autorizacion y el Dock."""
    import json as _json
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    dest = install_target()
    pasos, logs = [], []
    res = {"destino": str(dest)}
    try:
        mac_install(dest, pasos.append, lambda v: None, logs.append, dock=True)
        res["pasos"] = pasos
        res["copiada"] = (dest / "Contents" / "MacOS" / "CinemaReservas").exists()
        res["version"] = bundle_version(dest)
        q = subprocess.run(["xattr", "-p", "com.apple.quarantine", str(dest)], capture_output=True)
        res["sin_cuarentena"] = q.returncode != 0
        res["en_dock"] = dock_has(dest)
        res["reinstalar"] = (mac_install(dest, lambda i: None, lambda v: None, logs.append, dock=True) is None
                             and dest.exists() and not dest.with_name(dest.name + ".nuevo").exists())
        res["un_solo_icono"] = subprocess.run(["defaults", "read", "com.apple.dock", "persistent-apps"],
                                              capture_output=True, text=True).stdout.count(dest.as_uri()) == 1
    except Exception as e:
        res["error"] = repr(e)
    res["log"] = logs
    res["ok"] = all(res.get(k) for k in ("copiada", "sin_cuarentena", "en_dock", "reinstalar", "un_solo_icono")) \
        and res.get("version") == version() and pasos == [0, 1, 2, 3]
    (out / "instalacion.json").write_text(_json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    print(_json.dumps(res, ensure_ascii=False, indent=2))
    print("RESULTADO INSTALACION:", "OK" if res["ok"] else "FALLO", flush=True)
    return 0 if res["ok"] else 1


def selftest() -> int:
    sys.path.insert(0, str(BUNDLE))
    import license_core  # noqa: F401
    import webui
    import webview  # noqa: F401
    import webview.platforms.cocoa  # noqa: F401
    ok = webui.available() and (BUNDLE / "ui_web" / "app.css").exists()
    print("interfaz web:", "OK" if ok else "FALTA")
    return 0 if ok else 1


def uitest(out_dir: str) -> int:
    """Prueba de punta a punta en un Mac (la usa el workflow de GitHub, que corre en Macs
    reales): pantalla de licencia -> licencia de prueba -> arranque -> ventana de la app ->
    cerrar -> servidor detenido. Guarda capturas y resultado.json en out_dir."""
    import json as _json
    from types import SimpleNamespace
    sys.path.insert(0, str(BUNDLE))
    import license_core as lic
    import web_launcher
    import webui
    import webview
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    res = {"pasos": []}

    def paso(nombre, ok, detalle=""):
        res["pasos"].append({"paso": nombre, "ok": bool(ok), "detalle": str(detalle)[:300]})
        print(("OK   " if ok else "FALLO"), nombre, detalle, flush=True)

    def captura(nombre):
        try:
            subprocess.run(["screencapture", "-x", str(out / nombre)], check=False, timeout=20)
        except Exception as e:
            print("captura no disponible:", e)

    lic.deactivate_local(force=True)
    stop_server()

    def drive(api):
        try:
            w = api._win.w
            # los Mac Intel de GitHub son lentos: se espera a que la ventana cargue (antes 6 s fijos)
            h1 = None
            for _ in range(60):
                time.sleep(0.5)
                try:
                    h1 = w.evaluate_js("document.querySelector('h1') && document.querySelector('h1').textContent")
                    if h1 and w.evaluate_js("!!document.querySelector('#lic-go')"):
                        break
                except Exception:
                    pass
            time.sleep(1)
            paso("pantalla de licencia", h1 == "Activa tu licencia", h1)
            paso("botones estilo Mac", w.evaluate_js("document.documentElement.classList.contains('is-mac')"))
            try:
                import plistlib
                info = plistlib.loads((Path(sys.executable).resolve().parent.parent / "Info.plist").read_bytes())
                paso("nombre y version de la app", info.get("CFBundleName") == "Cinema Reservas"
                     and info.get("CFBundleShortVersionString") == version(),
                     "%s %s" % (info.get("CFBundleName"), info.get("CFBundleShortVersionString")))
            except Exception as e:
                paso("nombre y version de la app", False, repr(e))
            paso("estilos cargados", w.evaluate_js(
                "getComputedStyle(document.querySelector('#lic-go')).borderRadius !== '0px'"))
            w.evaluate_js("document.querySelector('#lic-key').value='otra-clave-mala'; document.querySelector('#lic-go').click()")
            time.sleep(4)
            paso("clave invalida rechazada",
                 w.evaluate_js("document.querySelector('#lic-msg').className.indexOf('alert-error') >= 0"),
                 w.evaluate_js("document.querySelector('#lic-msg').textContent"))
            captura("1-licencia.png")
            # las licencias las firma solo el servidor: la prueba arranca el servidor con la clave
            # secreta de pruebas (CP_DEV_NO_LICENSE, secreto CP_CI_TOKEN del repositorio)
            if not lic.dev_bypass():
                # sin el secreto CP_CI_TOKEN no se puede arrancar el servidor (no hay licencia de prueba
                # posible: las firma solo cinemaproductions.shop). Se prueba que se NIEGA a arrancar.
                print("AVISO: falta el secreto CP_CI_TOKEN: se omite la parte con el servidor", flush=True)
                w.evaluate_js("show('splash', S)")
                time.sleep(15)
                paso("sin licencia el servidor no arranca (pide licencia)", not [x for x in webview.windows if x is not w]
                     and not port_open(), w.evaluate_js("(document.querySelector('#sp-title')||{}).textContent"))
                res["omitido_servidor"] = True
                return
            w.evaluate_js("show('splash', S)")
            app_w = None
            for _ in range(120):
                time.sleep(1)
                otras = [x for x in webview.windows if x is not w]
                if otras:
                    app_w = otras[0]
                    break
                if w.evaluate_js("(document.querySelector('#sp-retry')||{hidden:true}).hidden === false"):
                    break
            paso("servidor arranco y abrio la ventana de la app", app_w is not None,
                 w.evaluate_js("(document.querySelector('#sp-title')||{}).textContent") if app_w is None else "")
            if app_w is None:
                captura("2-error-arranque.png")
                try:
                    paso("log del servidor", False, (APP_DIR / "server_log.txt").read_text(errors="ignore")[-300:])
                except Exception:
                    pass
            else:
                time.sleep(10)
                titulo = app_w.evaluate_js("document.title") or ""
                paso("la app carga (certificado local aceptado)", "Cinema" in titulo, titulo)
                paso("la app tiene contenido", (app_w.evaluate_js("document.body.innerText.length") or 0) > 50)
                captura("2-app.png")
                res["app_abierta"] = True
                app_w.destroy()          # ultima ventana: termina el bucle y sigue abajo
        except Exception as e:
            paso("excepcion en la prueba", False, repr(e))
        finally:
            for x in list(webview.windows):
                try:
                    x.destroy()
                except Exception:
                    pass

    paradas = {"n": 0}

    def stop_contado():
        paradas["n"] += 1
        stop_server()

    api = web_launcher.LauncherApi("license", "", SimpleNamespace(
        version=version, start_server=start_server, stop_server=stop_contado))
    api._win = webui.Window(api, "license", *web_launcher.SIZES["license"])
    threading.Thread(target=drive, args=(api,), daemon=True).start()
    webui.start()
    if res.get("app_abierta"):
        por_ventana = paradas["n"] > 0
        if not por_ventana:              # igual que web_launcher.run al terminar el bucle
            stop_contado()
        for _ in range(20):
            if not port_open():
                break
            time.sleep(0.5)
        paso("al cerrar la ventana se detiene el servidor", not port_open(),
             "desde el cierre de la ventana" if por_ventana else "al terminar la app")
    stop_server()
    lic.deactivate_local(force=True)
    res["ok"] = all(p["ok"] for p in res["pasos"]) and len(res["pasos"]) >= (6 if res.get("omitido_servidor") else 8)
    (out / "resultado.json").write_text(_json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    print("RESULTADO:", "OK" if res["ok"] else "FALLO", flush=True)
    return 0 if res["ok"] else 1


# ── GUI Qt (respaldo) ────────────────────────────────────────────────
def gui() -> int:
    sys.path.insert(0, str(BUNDLE))
    from PySide6.QtCore import QRectF, Qt, QTimer, Signal
    from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter
    from PySide6.QtWidgets import QApplication, QLabel

    import license_core as lic
    from license_ui import ask_license
    from ui_common import Frameless, GradientButton, font, paint_bokeh

    TEAL, BRONZE = "#14808a", "#a97a4c"

    class Splash(Frameless):
        status = Signal(float, str, str)
        failed = Signal(str, str)
        done = Signal()

        def __init__(self):
            super().__init__()
            self.setFixedSize(600, 330)
            self.drag_height = 330
            self.pct = self.shown = 0.0
            self.bad = False
            self.t = QLabel("Iniciando…", self)
            self.t.setGeometry(0, 168, 600, 34)
            self.t.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.t.setFont(font(14, QFont.Weight.DemiBold))
            self.t.setStyleSheet("color:#fff;background:transparent;")
            self.d = QLabel("", self)
            self.d.setGeometry(40, 244, 520, 40)
            self.d.setWordWrap(True)
            self.d.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.d.setFont(font(9.5, QFont.Weight.Normal, "Consolas"))
            self.d.setStyleSheet("color:#8fa4ab;background:transparent;")
            self.retry = GradientButton("Reintentar", TEAL, BRONZE, self, 44)
            self.retry.setGeometry(220, 276, 160, 44)
            self.retry.hide()
            self.status.connect(self._status)
            self.failed.connect(self._failed)
            tm = QTimer(self)
            tm.timeout.connect(self._tick)
            tm.start(16)
            self.center()

        def paint_bg(self, p: QPainter, r: QRectF):
            g = QLinearGradient(r.topLeft(), r.bottomRight())
            g.setColorAt(0, QColor("#06222c"))
            g.setColorAt(1, QColor("#2c2926"))
            p.fillRect(r, g)
            paint_bokeh(p, r, 5, ["#7fe3ee", "#f1c28a", "#ffffff"], 18)
            p.setPen(QColor("#ffffff"))
            p.setFont(font(24, QFont.Weight.Black))
            p.drawText(QRectF(0, 40, r.width(), 44), Qt.AlignmentFlag.AlignCenter, "CINEMA RESERVAS")
            p.setPen(QColor("#8fa4ab"))
            p.setFont(font(9, QFont.Weight.DemiBold))
            p.drawText(QRectF(0, 86, r.width(), 22), Qt.AlignmentFlag.AlignCenter,
                       "G E S T O R   D E   R E S E R V A S")
            tr = QRectF(100, 218, 400, 10)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#1d3340"))
            p.drawRoundedRect(tr, 5, 5)
            w = max(10.0, tr.width() * self.shown / 100)
            p.setBrush(QColor("#ff6b6b") if self.bad else QColor("#2bb9c4"))
            p.drawRoundedRect(QRectF(tr.left(), tr.top(), w, tr.height()), 5, 5)

        def _status(self, pct, title, detail):
            if pct >= 0:
                self.pct = pct
            if title:
                self.t.setText(title)
                self.t.setStyleSheet("color:#fff;background:transparent;")
            self.d.setText(detail[:160])

        def _failed(self, title, detail):
            self.bad, self.pct = True, 100
            self.t.setText(title)
            self.t.setStyleSheet("color:#ff8f8f;background:transparent;")
            self.d.setText(detail)
            self.retry.show()

        def _tick(self):
            self.shown += (self.pct - self.shown) * 0.15
            self.update()

    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    if port_open():                                   # ya esta corriendo: solo abrir
        webbrowser.open(base_url())
        return 0

    st = lic.check_local()
    if not st.valid:
        if not ask_license(app, version(), st.reason if st.key else ""):
            return 0
    elif lic.needs_recheck():
        threading.Thread(target=lic.recheck_online, daemon=True).start()

    from types import SimpleNamespace
    splash = Splash()
    splash.show()
    ui = SimpleNamespace(status=splash.status.emit, failed=splash.failed.emit, done=splash.done.emit)

    def go():
        splash.retry.hide()
        splash.bad = False
        splash.pct = splash.shown = 0
        ui.status(20, "Preparando…", "")
        threading.Thread(target=start_server, args=(ui,), daemon=True).start()

    splash.retry.clicked.connect(go)
    splash.done.connect(lambda: QTimer.singleShot(1500, app.quit))
    QTimer.singleShot(250, go)
    return app.exec()


def main() -> int:
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    arg = sys.argv[1].lower() if len(sys.argv) > 1 else ""
    if arg == "--server":
        return run_server()
    if arg == "--stop":
        stop_server()
        return 0
    if arg == "--selftest":
        return selftest()
    if arg == "--uitest":
        return uitest(sys.argv[2] if len(sys.argv) > 2 else "/tmp/cr_uitest")
    if arg == "--installtest":
        return installtest(sys.argv[2] if len(sys.argv) > 2 else "/tmp/cr_installtest")
    # Doble clic desde el .dmg (o desde fuera de Aplicaciones): instalarse y abrir la copia
    # instalada. Si la interfaz web no esta, se sigue como antes (abrir desde donde este).
    if (arg == "" or arg.startswith("-psn")) and not is_installed_copy() \
            and not os.environ.get("CP_NO_SELF_INSTALL"):
        try:
            r = setup_gui()
            if r is not None:
                return r
        except Exception:
            import traceback
            traceback.print_exc()
    try:
        r = web_gui()
        if r is not None:
            return r
    except Exception:
        import traceback
        traceback.print_exc()                         # error en la interfaz web: Qt de respaldo
    return gui()


if __name__ == "__main__":
    sys.exit(main())
