"""Cinema Productions - Licencia de Cinema Reservas (cinemaproductions.shop) ligada al ID del equipo.

Solo libreria estandar (la usan el launcher, el instalador y app.py).

Flujo:
  1. El cliente compra en https://cinemaproductions.shop/reservas/ (Recurrente) y le llega por
     correo su clave CR-XXXX-XXXX-XXXX-XXXX.
  2. La pega en la ventana "Activa tu licencia": el programa la activa en el servidor de
     licencias (reservas/pagos/licencia.php), que admite MAX_DEVICES equipos por clave.
  3. Cada respuesta "activa" del servidor va FIRMADA (Ed25519) sobre {codigo, clave, equipo,
     nonce, ts}. Aqui solo esta la clave PUBLICA: nadie puede fabricar una licencia aunque lea
     este codigo (es publico en GitHub). Esa respuesta firmada se guarda como comprobante.
  4. Sin internet funciona GRACE_DAYS dias desde la ultima respuesta firmada; cada RECHECK_DAYS
     revalida en segundo plano (reembolso/contracargo -> bloqueada).
Gumroad ya no se usa: sus claves dejaron de valer.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import platform
import re
import secrets
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

# ── Configuracion (fija en el codigo a proposito: no se cambia con archivos ni variables) ──
LIC_API = "https://cinemaproductions.shop/reservas/pagos/licencia.php"
BUY_URL = "https://cinemaproductions.shop/reservas/#precio"
WHATSAPP = "https://wa.me/50236573658"
# Clave PUBLICA del servidor de licencias. La privada la creo el propio servidor
# (reservas/pagos/llaves.php, protegido) y nunca sale de alli; licencia.php la muestra en "ping".
LIC_PUBLICA = "749588252d4efa72fcbf646e41ef98bfdaf8bf0c7143940dad4f7c7329b0e4b2"
MAX_DEVICES = 2          # equipos por licencia (lo decide el servidor; aqui solo se informa)
RECHECK_DAYS = 7
GRACE_DAYS = 30
CLOCK_TOLERANCE_DAYS = 2  # cuanto puede ir el reloj hacia atras (cambio de hora, zona) sin bloquear
TOKEN_MAX_S = 600         # una respuesta firmada al activar no puede tener mas de 10 min (ni venir del futuro)
APP_NAME = "Cinema Reservas"
KEY_RX = re.compile(r"^CR(-[A-Z2-9]{4}){4}$")   # alfabeto de la web: sin 0/O/1/I

# Secreto del archivo local: NO es la seguridad (la da la firma del servidor); solo protege
# los datos auxiliares ("seen", "revoked") de ediciones a mano.
_SECRET = b"cinema-productions/reservas/lic/v4"
# Licencias maestras (uso interno de Cinema Productions): entran sin servidor, sin limite de
# equipos y no se pueden borrar desde la app. Solo se guarda el hash.
_MASTER_SHA256 = (
    "916a36f6b82f980e30ccba0496fee1cfe3ac4871c07d8e6893100d89b4599896",   # clave larga
    "0cfc0f252156f2e5bfe4a88e7f9266b7e9b22227bc5f00eb80c65bb3508e9b10",   # clave de Cinema Productions
)


def is_master(key: str) -> bool:
    norm = "".join((key or "").split()).upper().replace("-", "").replace("_", "")
    h = hashlib.sha256(b"cinema-master|" + norm.encode()).hexdigest()
    return any(hmac.compare_digest(h, m) for m in _MASTER_SHA256)


def buy_url() -> str:
    return BUY_URL


def normalize(key: str) -> str:
    return re.sub(r"\s+", "", str(key or "")).strip("\"'").upper()


def license_path() -> Path:
    if sys.platform == "darwin":
        root = Path.home() / "Library" / "Application Support"
    else:
        root = Path(os.environ.get("APPDATA") or Path.home() / ".config")
    base = root / "CinemaProductions"
    base.mkdir(parents=True, exist_ok=True)
    return base / "license.json"


# ── Ed25519 (RFC 8032) en Python puro: verificar la firma del servidor sin librerias de fuera.
# Va DENTRO de este archivo a proposito: asi queda cubierto por la huella que comprueba app.py.
_P = 2 ** 255 - 19
_L = 2 ** 252 + 27742317777372353535851937790883648493
_D = -121665 * pow(121666, _P - 2, _P) % _P
_RAIZ_M1 = pow(2, (_P - 1) // 4, _P)


def _ed_add(a, b):
    x1, y1, z1, t1 = a
    x2, y2, z2, t2 = b
    pa = (y1 - x1) * (y2 - x2) % _P
    pb = (y1 + x1) * (y2 + x2) % _P
    pc = t1 * 2 * _D * t2 % _P
    pd = z1 * 2 * z2 % _P
    e, f, g, h = pb - pa, pd - pc, pd + pc, pb + pa
    return (e * f % _P, g * h % _P, f * g % _P, e * h % _P)


def _ed_mul(s, p):
    q = (0, 1, 1, 0)
    while s > 0:
        if s & 1:
            q = _ed_add(q, p)
        p = _ed_add(p, p)
        s >>= 1
    return q


def _ed_eq(a, b):
    return (a[0] * b[2] - b[0] * a[2]) % _P == 0 and (a[1] * b[2] - b[1] * a[2]) % _P == 0


def _ed_x(y, sign):
    if y >= _P:
        return None
    x2 = (y * y - 1) * pow(_D * y * y + 1, _P - 2, _P) % _P
    if x2 == 0:
        return None if sign else 0
    x = pow(x2, (_P + 3) // 8, _P)
    if (x * x - x2) % _P:
        x = x * _RAIZ_M1 % _P
    if (x * x - x2) % _P:
        return None
    if (x & 1) != sign:
        x = _P - x
    return x


_GY = 4 * pow(5, _P - 2, _P) % _P
_GX = _ed_x(_GY, 0)
_G = (_GX, _GY, 1, _GX * _GY % _P)


def _ed_point(b: bytes):
    if len(b) != 32:
        return None
    y = int.from_bytes(b, "little")
    sign, y = y >> 255, y & ((1 << 255) - 1)
    x = _ed_x(y, sign)
    return None if x is None else (x, y, 1, x * y % _P)


def ed25519_verify(public: bytes, message: bytes, signature: bytes) -> bool:
    try:
        public, signature = bytes(public), bytes(signature)
        if len(public) != 32 or len(signature) != 64:
            return False
        pa, pr = _ed_point(public), _ed_point(signature[:32])
        s = int.from_bytes(signature[32:], "little")
        if pa is None or pr is None or s >= _L:
            return False
        k = int.from_bytes(hashlib.sha512(signature[:32] + public + bytes(message)).digest(), "little") % _L
        return _ed_eq(_ed_mul(s, _G), _ed_add(pr, _ed_mul(k, pa)))
    except Exception:
        return False


# ── ID del equipo ────────────────────────────────────────────────────────
_MID = {"v": None}


def machine_id() -> str:
    """XXXX-XXXX-XXXX-XXXX estable por equipo (MachineGuid en Windows, IOPlatformUUID en macOS)."""
    if _MID["v"]:
        return _MID["v"]
    parts = []
    if sys.platform == "darwin":
        for cmd in ("/usr/sbin/ioreg", "ioreg"):
            try:
                out = subprocess.run([cmd, "-rd1", "-c", "IOPlatformExpertDevice"],
                                     capture_output=True, text=True, timeout=8).stdout
            except Exception:
                continue
            for line in out.splitlines():
                if "IOPlatformUUID" in line:
                    parts.append(line.split('"')[-2])
            if parts:
                break
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Cryptography",
                            0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as k:
            parts.append(str(winreg.QueryValueEx(k, "MachineGuid")[0]))
    except Exception:
        pass
    if not parts:
        import uuid
        parts.append(str(uuid.getnode()))
    h = hashlib.sha256(("|".join(parts) + "|cinema").encode()).hexdigest().upper()[:16]
    _MID["v"] = "-".join(h[i:i + 4] for i in range(0, 16, 4))
    return _MID["v"]


def _device_name() -> str:
    return ("%s · %s" % (platform.node() or "Equipo", machine_id()))[:100]


def _os_name() -> str:
    try:
        if sys.platform == "win32":
            v = sys.getwindowsversion()
            name = "Windows 11" if v.major == 10 and v.build >= 22000 else "Windows %s" % (platform.release() or v.major)
            return "%s (%d.%d.%d)" % (name, v.major, v.minor, v.build)
        if sys.platform == "darwin":
            return "macOS %s (%s)" % (platform.mac_ver()[0] or "?", platform.machine() or "?")
        return ("%s %s" % (platform.system(), platform.release())).strip()
    except Exception:
        return ""


def _app_version() -> str:
    for p in (Path(__file__).resolve().parent / "version.txt",
              Path(getattr(sys, "_MEIPASS", "")) / "version.txt" if getattr(sys, "_MEIPASS", None) else None,
              Path(sys.executable).resolve().parent / "version.txt"):
        try:
            if p and p.exists():
                return p.read_text(encoding="utf-8").strip()
        except Exception:
            pass
    return ""


# ── Archivo local ─────────────────────────────────────────────────────────
def _sign(d: dict, mid: str) -> str:
    """Protege los datos auxiliares del archivo (fechas vistas, revocada, maestra)."""
    msg = "v4|%s|%s|%d|%d|%d|%d|%s|%s" % (d.get("key", ""), mid, int(d.get("activated_at", 0)),
                                         int(d.get("last_check", 0)), 1 if d.get("revoked") else 0,
                                         1 if d.get("master") else 0, int(d.get("seen", 0)),
                                         hashlib.sha256((d.get("token") or "").encode()).hexdigest())
    return hmac.new(_SECRET + b"|" + mid.encode(), msg.encode(), hashlib.sha256).hexdigest()


def _save(d: dict) -> None:
    d["seen"] = int(max(float(d.get("seen", 0)), float(d.get("last_check", 0)), time.time()))
    d["sig4"] = _sign(d, d.get("machine", ""))
    p = license_path()
    tmp = p.with_suffix(".%d.tmp" % os.getpid())
    tmp.write_text(json.dumps(d), encoding="utf-8")
    os.replace(tmp, p)


def _load() -> dict | None:
    try:
        return json.loads(license_path().read_text(encoding="utf-8"))
    except Exception:
        return None


class Status:
    def __init__(self, valid: bool, reason: str = "", email: str = "", key: str = ""):
        self.valid, self.reason, self.email, self.key = valid, reason, email, key


def _token_ok(d: dict, mid: str, nonce: str | None = None) -> dict | None:
    """El comprobante firmado por el servidor, si es autentico y es de ESTA clave y ESTE equipo."""
    try:
        token = str(d.get("token") or "")
        firma = base64.b64decode(str(d.get("firma") or ""), validate=True)
        if not token or not ed25519_verify(bytes.fromhex(LIC_PUBLICA), token.encode("utf-8"), firma):
            return None
        t = json.loads(token)
        if t.get("codigo") != "activa" or normalize(t.get("clave")) != normalize(d.get("key")) \
                or t.get("equipo") != mid:
            return None
        if nonce is not None and t.get("nonce") != nonce:
            return None
        return t
    except Exception:
        return None


def check_local() -> Status:
    """Validacion sin internet: comprobante firmado por el servidor, mismo equipo, dias sin red."""
    d = _load()
    if not d:
        return Status(False, "No hay licencia activada.")
    mid = machine_id()
    key = d.get("key", "")
    if d.get("machine") != mid:
        return Status(False, "La licencia no corresponde a este equipo.")
    aux_ok = hmac.compare_digest(str(d.get("sig4", "")), _sign(d, mid))
    if d.get("master"):
        if aux_ok and is_master(key):
            return Status(True, "", "Licencia maestra", key)
        return Status(False, "La licencia no corresponde a este equipo.")
    if not KEY_RX.match(normalize(key)):
        return Status(False, "Tu licencia anterior (Gumroad) ya no es válida. Compra o pide tu clave nueva "
                             "en cinemaproductions.shop/reservas.", d.get("email", ""), "")
    if aux_ok and d.get("revoked"):
        return Status(False, "La licencia está bloqueada (reembolso o contracargo). Escríbenos por WhatsApp.",
                      d.get("email", ""), key)
    t = _token_ok(d, mid)
    if t is None:
        return Status(False, "La licencia no corresponde a este equipo.")
    last = float(t.get("ts") or 0)
    now = time.time()
    if last > now + 86400:                             # fecha futura: reloj adelantado
        return Status(False, "La fecha del equipo no es correcta. Ajusta el reloj y conéctate "
                             "a internet para verificar la licencia.", d.get("email", ""), key)
    seen = float(d.get("seen", last)) if aux_ok else last
    if now < seen - CLOCK_TOLERANCE_DAYS * 86400:      # el reloj se atraso (para estirar los dias sin red)
        return Status(False, "La fecha del equipo está atrasada. Ajusta el reloj (fecha y hora "
                             "automáticas) y vuelve a abrir Cinema Reservas.", d.get("email", ""), key)
    if not aux_ok or now > seen + 3600:                # recordar la fecha mas reciente vista
        try:
            d["seen"] = int(max(now, seen))
            d["last_check"] = int(last)
            _save(d)
        except Exception:
            pass
    if (now - last) / 86400 > GRACE_DAYS:
        return Status(False, "Hace más de %d días que no se verifica la licencia. "
                             "Conéctate a internet para verificarla." % GRACE_DAYS, d.get("email", ""), key)
    return Status(True, "", d.get("email", ""), key)


def needs_recheck() -> bool:
    d = _load()
    if not d or d.get("master"):
        return False
    return (time.time() - float(d.get("last_check", 0))) / 86400 >= RECHECK_DAYS


# ── Servidor de licencias ─────────────────────────────────────────────────
def _ssl_contexts() -> list:
    """En un .app de macOS (PyInstaller) Python no trae CAs del sistema: se usa certifi."""
    out = []
    try:
        import certifi
        out.append(ssl.create_default_context(cafile=certifi.where()))
    except Exception:
        pass
    out.append(ssl.create_default_context())
    for cafile in ("/etc/ssl/cert.pem", "/private/etc/ssl/cert.pem"):
        if os.path.exists(cafile):
            try:
                out.append(ssl.create_default_context(cafile=cafile))
            except Exception:
                pass
    return out


class _NoConnection(Exception):
    pass


def _post(data: dict, timeout: float = 12.0) -> dict:
    body = urllib.parse.urlencode(data).encode()
    last: Exception | None = None
    for ctx in _ssl_contexts():
        req = urllib.request.Request(LIC_API, data=body, method="POST", headers={
            "Accept": "application/json", "Content-Type": "application/x-www-form-urlencoded",
            "User-Agent": "CinemaReservas/%s" % (_app_version() or "1")})
        try:
            with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:
                d = json.loads(r.read() or b"{}")
                return d if isinstance(d, dict) else {}
        except urllib.error.HTTPError as e:
            if 400 <= e.code < 500 and e.code != 429:
                try:
                    d = json.loads(e.read() or b"{}")
                    if isinstance(d, dict):
                        d["_http"] = e.code
                        return d
                except ValueError:
                    pass
            raise _NoConnection("El servidor de licencias no está disponible ahora (%s). Intenta en unos minutos."
                                % e.code)
        except Exception as e:
            last = e
            if not (isinstance(getattr(e, "reason", e), ssl.SSLError) or "CERTIFICATE" in str(e).upper()):
                break
    raise _NoConnection("Sin conexión a internet (%s)." % (getattr(last, "reason", None) or last))


def _ask(action: str, key: str, timeout: float = 12.0):
    """Pregunta al servidor. Devuelve (respuesta, comprobante firmado o None)."""
    nonce = secrets.token_hex(16)
    r = _post({"accion": action, "clave": key, "equipo": machine_id(), "nombre_equipo": _device_name(),
               "version": _app_version(), "so": _os_name(), "nonce": nonce}, timeout)
    if r.get("codigo") == "activa":
        t = _token_ok({"token": r.get("token"), "firma": r.get("firma"), "key": key}, machine_id(), nonce)
        if t is None:
            return {"valida": False, "codigo": "error", "error": "La respuesta del servidor de licencias no es auténtica."}, None
        if abs(time.time() - float(t.get("ts") or 0)) > TOKEN_MAX_S:
            return {"valida": False, "codigo": "error",
                    "error": "La fecha y hora de este equipo no son correctas. Activa «fecha y hora automáticas» "
                             "y vuelve a intentarlo."}, None
        return r, t
    return r, None


def _reason(r: dict) -> str:
    c = str(r.get("codigo") or "")
    if c == "invalida":
        return "Clave no válida. Revisa que esté completa: te llegó por correo al comprar (CR-XXXX-XXXX-XXXX-XXXX)."
    if c == "bloqueada":
        return "Esta licencia está bloqueada (reembolso o contracargo). Escríbenos por WhatsApp."
    if c == "en_uso":
        return ("Esta licencia ya está activada en %d equipos. Desactívala en el otro (Ajustes › Licencia) "
                "o escríbenos por WhatsApp para moverla." % MAX_DEVICES)
    if c == "desactivada":
        return "Este equipo fue desactivado de la licencia. Vuelve a activarla con tu clave."
    return str(r.get("error") or "No se pudo verificar la licencia.")


def activate(key: str) -> Status:
    """Activa `key` en este equipo. Devuelve Status(valid, reason)."""
    key = (key or "").strip().strip('"\'')
    mid, now = machine_id(), int(time.time())
    if is_master(key):
        _save({"key": key, "machine": mid, "email": "Licencia maestra", "activated_at": now,
               "last_check": now, "revoked": False, "master": True})
        return Status(True, "", "Licencia maestra", key)
    key = normalize(key)
    if not key:
        return Status(False, "Escribe o pega tu clave de licencia.")
    if not KEY_RX.match(key):
        return Status(False, "La clave no tiene el formato correcto (CR-XXXX-XXXX-XXXX-XXXX). Cópiala tal cual "
                             "del correo de tu compra. Las claves de Gumroad ya no valen.")
    try:
        r, t = _ask("activar", key)
    except _NoConnection as e:
        return Status(False, "%s Para activar hace falta internet." % e)
    if t is None:
        return Status(False, _reason(r))
    lic = r.get("licencia") or {}
    _save({"key": key, "machine": mid, "email": str(lic.get("correo") or ""), "name": str(lic.get("cliente") or ""),
           "activated_at": now, "last_check": int(t["ts"]), "revoked": False,
           "used": lic.get("usados"), "limit": lic.get("limite"),
           "token": r.get("token"), "firma": r.get("firma")})
    return Status(True, "", str(lic.get("correo") or ""), key)


def recheck_online() -> None:
    """Verifica en linea (en segundo plano o al abrir si vencieron los dias sin red). Sin red no hace nada."""
    d = _load()
    if not d or d.get("master") or d.get("machine") != machine_id() or not KEY_RX.match(normalize(d.get("key"))):
        return
    try:
        r, t = _ask("verificar", normalize(d["key"]), timeout=8)
    except _NoConnection:
        return
    if t is not None:
        lic = r.get("licencia") or {}
        d.update(token=r.get("token"), firma=r.get("firma"), last_check=int(t["ts"]), revoked=False,
                 used=lic.get("usados", d.get("used")), limit=lic.get("limite", d.get("limit")))
    elif str(r.get("codigo") or "") in ("bloqueada", "desactivada", "invalida"):
        d["revoked"] = True
    else:
        return                                    # error del servidor: se conserva lo guardado
    try:
        _save(d)
    except Exception:
        pass


def deactivate_online() -> Status:
    """Libera este equipo en el servidor (para usar la clave en otra computadora) y borra la licencia local."""
    d = _load() or {}
    key = normalize(d.get("key"))
    if d.get("master") or not KEY_RX.match(key):
        deactivate_local()
        return Status(True, "Este equipo quedó sin licencia.")
    try:
        r, _ = _ask("desactivar", key)
    except _NoConnection as e:
        return Status(False, "%s Para liberar este equipo hace falta internet." % e)
    if str(r.get("codigo") or "") in ("desactivada", "invalida", "bloqueada"):
        deactivate_local(force=True)
        return Status(True, "Este equipo quedó libre: ya puedes activar tu clave en otro.")
    return Status(False, _reason(r))


def deactivate_local(force: bool = False) -> None:
    """Quita la licencia de este equipo. La licencia maestra NO se borra (solo con
    force=True, que usan las pruebas automaticas)."""
    try:
        d = _load() or {}
        if not force and d.get("master") and is_master(d.get("key", "")):
            return
        license_path().unlink()
    except Exception:
        pass


# Pruebas automaticas: CP_DEV_NO_LICENSE=<clave secreta> (solo se guarda el hash).
_CI_SHA256 = "0064b5967091580b712491459377eebede0fcc977fc2044ee79f84e9c7e88ae1"


def dev_bypass() -> bool:
    """CP_DEV_NO_LICENSE salta la licencia SOLO en la carpeta de desarrollo (codigo fuente
    junto a modo_desarrollo/) o con la clave secreta de las pruebas. En un programa
    instalado poner CP_DEV_NO_LICENSE=1 no sirve."""
    v = os.environ.get("CP_DEV_NO_LICENSE", "")
    if not v:
        return False
    h = hashlib.sha256(b"cinema-ci|" + v.encode()).hexdigest()
    if hmac.compare_digest(h, _CI_SHA256):
        return True
    if v != "1" or getattr(sys, "frozen", False):
        return False
    here = Path(__file__).resolve()
    return here.suffix == ".py" and (here.parent.parent / "modo_desarrollo").is_dir()


def require_valid_or_exit() -> None:
    """Para app.py: si no hay licencia valida en este equipo, no arranca."""
    if dev_bypass():
        return
    st = check_local()
    if not st.valid:
        sys.stderr.write("[licencia] %s Abre Cinema Reservas desde su acceso directo.\n" % st.reason)
        sys.exit(3)
