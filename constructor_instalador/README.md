# Instalador Cinema Reservas (Windows)

`build.ps1` genera `CinemaReservas-<versión>-Setup.exe` en `INSTALADOR`.
Requiere: `py -m pip install PySide6 pyinstaller pywebview` y
`python-embed\python-3.12.10-embed-amd64.zip`. Node.js es opcional (recompila `ui_web\app.css`).
`build.ps1` elige solo el Python que tenga esas librerías (el `py` por defecto puede ser una versión nueva sin ellas).

## Interfaz
- `ui_web\index.html` + `src.css` (Tailwind): instalador, licencia, arranque y desinstalar.
- `webui.py` la muestra con Edge WebView2; `web_launcher.py` es el flujo común con macOS.
- Sin WebView2 se usan las ventanas Qt de respaldo (`ui_common.py`, `license_ui.py`).

## Licencia (cinemaproductions.shop, sin Gumroad)
- Venta: https://cinemaproductions.shop/reservas/ (Recurrente, $29). Al pagar, el servidor crea la clave
  `CR-XXXX-XXXX-XXXX-XXXX` y la manda por correo (web: `E:\RECURSOS PREMIUN\WEB CINEMA PRODUCTIONS\web\reservas\pagos\`).
- El programa la activa en `reservas/pagos/licencia.php` (2 equipos). Cada respuesta «activa» va firmada (Ed25519):
  `license_core.py` solo trae la clave PÚBLICA (`LIC_PUBLICA`), así que nadie puede fabricar licencias aunque el
  código sea público. La privada está en `C:\Users\aleja\CinemaReservas_claves\licencias_servidor.key` y en el
  `config.php` del servidor. Revalida cada 7 días; 30 días sin internet.
- Las claves de Gumroad ya no valen. Las licencias maestras sí.
- Pruebas: `CP_DEV_NO_LICENSE=1` solo en la carpeta de desarrollo; instalado o en GitHub hace falta la clave
  secreta (`PROGRAMA\_archivo_NO_SUBIR\ci_token.txt`, secreto `CP_CI_TOKEN` del repositorio).
