"""HTTPS para usar HomeThinks en la red local.

Crea, la primera vez, una autoridad certificadora propia de este equipo y, con ella, el certificado del servidor
para localhost, el nombre del equipo y sus direcciones en la red. Después activa HTTPS en la configuración de
Streamlit del usuario (~/.streamlit/config.toml), no en la del proyecto: las rutas de los certificados son de
este equipo, y en otro (o en Streamlit Community Cloud) la app no arrancaría si estuvieran en el repositorio.
Streamlit combina las dos configuraciones, así que vale para HomeThinks y para cualquier otra app de Streamlit
que este usuario ejecute.

    python configurar_https.py             genera o renueva los certificados (vuelve a ejecutarlo si cambia la IP)
    python configurar_https.py --confiar   además confía en la autoridad en este Windows (usuario actual)
    python configurar_https.py --desactivar  vuelve a HTTP (quita la sección de HTTPS de los config.toml)

Los demás equipos y teléfonos deben instalar el archivo de la autoridad (ca.crt) para que el navegador no
muestre la advertencia. La autoridad solo puede firmar certificados para nombres locales y direcciones privadas
(name constraints): aunque alguien obtuviera su clave, no le serviría para suplantar sitios de internet.

Usa OpenSSL (el que trae Git para Windows sirve). Los archivos quedan en ~/.homethinks/https.
"""
from __future__ import annotations

import ipaddress
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

CARPETA = Path(os.environ.get("HOMETHINKS_HTTPS") or Path.home() / ".homethinks" / "https")
CA_KEY, CA_CRT = CARPETA / "ca.key", CARPETA / "ca.crt"
SRV_KEY, SRV_CRT = CARPETA / "servidor.key", CARPETA / "servidor.crt"
# Configuración del usuario, fuera del repositorio. CONFIG_PROYECTO solo se limpia (versiones anteriores del script).
CONFIG = Path.home() / ".streamlit" / "config.toml"
CONFIG_PROYECTO = Path(__file__).resolve().parent / ".streamlit" / "config.toml"
DIAS_CA, DIAS_SERVIDOR = 3650, 397  # 397: el máximo que aceptan iPhone y Mac para un certificado de servidor
# Lo único que la autoridad puede firmar: nombres locales y rangos privados (RFC 1918) y de loopback.
REDES_PERMITIDAS = ["127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"]
INICIO_HTTPS, FIN_HTTPS = "# --- HTTPS (configurar_https.py) ---", "# --- fin HTTPS ---"


def _openssl() -> str:
    candidatos = [shutil.which("openssl")] + [str(Path(p) / "Git" / sub / "openssl.exe")
                                              for p in (os.environ.get("ProgramFiles", r"C:\Program Files"),
                                                        os.environ.get("LOCALAPPDATA", ""))
                                              for sub in (r"usr\bin", r"mingw64\bin", r"ucrt64\bin")]
    for c in candidatos:
        if c and Path(c).exists():
            return c
    sys.exit("No se encontró OpenSSL. Instala Git para Windows (lo incluye) o agrega openssl al PATH.")


def _ejecutar(*args: str) -> None:
    r = subprocess.run([_openssl(), *args], capture_output=True, text=True)
    if r.returncode != 0:
        sys.exit(f"OpenSSL falló:\n{r.stderr.strip()}")


def _nombre_equipo() -> str:
    return socket.gethostname().split(".")[0].lower()


def _ips_locales() -> list[str]:
    ips = {"127.0.0.1"}
    try:
        ips.update(info[4][0] for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET))
    except OSError:
        pass
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("10.255.255.255", 1))  # UDP: no envía nada, solo elige la interfaz de red
            ips.add(s.getsockname()[0])
        except OSError:
            pass
    redes = [ipaddress.ip_network(r) for r in REDES_PERMITIDAS]
    return sorted((ip for ip in ips if any(ipaddress.ip_address(ip) in red for red in redes)),
                  key=ipaddress.ip_address)


def _vence(certificado: Path) -> datetime | None:
    if not certificado.exists():
        return None
    r = subprocess.run([_openssl(), "x509", "-in", str(certificado), "-noout", "-enddate"],
                       capture_output=True, text=True)
    m = re.search(r"notAfter=(.+)", r.stdout)
    if not m:
        return None
    return datetime.strptime(m[1].strip().replace("  ", " "), "%b %d %H:%M:%S %Y %Z").replace(tzinfo=timezone.utc)


def _restringir(ruta: Path) -> None:
    """Clave privada: solo la lee el usuario de Windows actual."""
    if os.name == "nt":
        subprocess.run(["icacls", str(ruta), "/inheritance:r", "/grant:r", f"{os.environ['USERNAME']}:F"],
                       capture_output=True)
    else:
        ruta.chmod(0o600)


def crear_autoridad(equipo: str) -> None:
    permitidos = ["DNS:localhost", "DNS:local", f"DNS:{equipo}"] + [
        f"IP:{red.network_address}/{red.netmask}" for red in map(ipaddress.ip_network, REDES_PERMITIDAS)]
    config = ("[req]\ndistinguished_name = dn\n[dn]\n[ext]\n"
              "basicConstraints = critical, CA:TRUE, pathlen:0\n"
              "keyUsage = critical, keyCertSign, cRLSign\n"
              "subjectKeyIdentifier = hash\n"
              f"nameConstraints = critical, {', '.join('permitted;' + p for p in permitidos)}\n")
    with tempfile.TemporaryDirectory() as tmp:
        cnf = Path(tmp) / "ca.cnf"
        cnf.write_text(config, encoding="ascii")
        _ejecutar("req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-noenc",
                  "-keyout", str(CA_KEY), "-out", str(CA_CRT), "-days", str(DIAS_CA), "-sha256",
                  "-subj", f"/O=HomeThinks/CN=HomeThinks CA local ({equipo})",
                  "-config", str(cnf), "-extensions", "ext")
    _restringir(CA_KEY)


def crear_certificado_servidor(equipo: str, ips: list[str]) -> list[str]:
    nombres = ["localhost", equipo, f"{equipo}.local"]
    san = [f"DNS:{n}" for n in nombres] + [f"IP:{ip}" for ip in ips]
    config = ("[ext]\nbasicConstraints = critical, CA:FALSE\n"
              "keyUsage = critical, digitalSignature\n"
              "extendedKeyUsage = serverAuth\n"
              "subjectKeyIdentifier = hash\nauthorityKeyIdentifier = keyid\n"
              f"subjectAltName = {', '.join(san)}\n")
    with tempfile.TemporaryDirectory() as tmp:
        cnf, csr = Path(tmp) / "srv.cnf", Path(tmp) / "srv.csr"
        cnf.write_text(config, encoding="ascii")
        _ejecutar("req", "-new", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-noenc",
                  "-keyout", str(SRV_KEY), "-out", str(csr), "-subj", f"/O=HomeThinks/CN={equipo}")
        _ejecutar("x509", "-req", "-in", str(csr), "-CA", str(CA_CRT), "-CAkey", str(CA_KEY),
                  "-set_serial", "0x" + secrets.token_hex(16), "-days", str(DIAS_SERVIDOR), "-sha256",
                  "-extfile", str(cnf), "-extensions", "ext", "-out", str(SRV_CRT))
    _restringir(SRV_KEY)
    return [n.split(":", 1)[1] for n in san]


def _quitar_bloque(texto: str) -> str:
    # Las versiones viejas del script escribían el bloque con su propio encabezado [server]; el patrón cubre ambos.
    texto = re.sub(rf"\n*{re.escape(INICIO_HTTPS)}.*?{re.escape(FIN_HTTPS)}\n?", "\n", texto, flags=re.S)
    return texto.rstrip("\n") + "\n"


def _escribir_config(activar: bool) -> None:
    """Pone (o quita) las líneas de HTTPS, entre los comentarios de marca, dentro de la sección [server] de la
    configuración del usuario. Quita también el bloque que versiones anteriores dejaban en la del proyecto."""
    if CONFIG_PROYECTO.exists():
        previo = CONFIG_PROYECTO.read_text(encoding="utf-8")
        if INICIO_HTTPS in previo:
            CONFIG_PROYECTO.write_text(_quitar_bloque(previo), encoding="utf-8")
    texto = _quitar_bloque(CONFIG.read_text(encoding="utf-8") if CONFIG.exists() else "")
    if activar:
        bloque = (f"{INICIO_HTTPS}\n"
                  f'sslCertFile = "{SRV_CRT.as_posix()}"\n'
                  f'sslKeyFile = "{SRV_KEY.as_posix()}"\n'
                  f"{FIN_HTTPS}\n")
        if re.search(r"^\[server\][ \t]*$", texto, flags=re.M):
            texto = re.sub(r"^\[server\][ \t]*\n", lambda m: m.group(0) + bloque, texto, count=1, flags=re.M)
        else:
            texto += f"\n[server]\n{bloque}"
    CONFIG.parent.mkdir(exist_ok=True)
    CONFIG.write_text(texto, encoding="utf-8")


def main() -> None:
    if "--desactivar" in sys.argv:
        _escribir_config(False)
        print("HTTPS desactivado. Reinicia la app: volverá a http://localhost:8501")
        return

    CARPETA.mkdir(parents=True, exist_ok=True)
    equipo = _nombre_equipo()
    ahora = datetime.now(timezone.utc)
    vence_ca = _vence(CA_CRT)
    if vence_ca is None or not CA_KEY.exists() or (vence_ca - ahora).days < DIAS_SERVIDOR:
        crear_autoridad(equipo)
        print(f"Autoridad nueva creada: {CA_CRT}")
        if vence_ca is not None:
            print("  Reemplaza a la anterior: instálala de nuevo en los equipos y teléfonos que ya la tenían.")
    ips = _ips_locales()
    nombres = crear_certificado_servidor(equipo, ips)
    _escribir_config(True)

    print(f"Certificado del servidor válido por {DIAS_SERVIDOR} días para: {', '.join(nombres)}")
    print(f"HTTPS activado en {CONFIG}. Reinicia la app y ábrela en https://localhost:8501")
    otros = [ip for ip in ips if not ip.startswith("127.")]
    if otros:
        print("Desde otros equipos de la red: " + ", ".join(f"https://{ip}:8501" for ip in otros))
    print("Si cambia la IP de este equipo, vuelve a ejecutar este script.")

    if "--confiar" in sys.argv:
        print("Windows pedirá confirmar que confías en la autoridad de HomeThinks…")
        r = subprocess.run(["certutil", "-user", "-addstore", "Root", str(CA_CRT)], capture_output=True, text=True)
        print("Autoridad instalada en este Windows." if r.returncode == 0 else
              f"No se instaló la autoridad: {(r.stdout + r.stderr).strip()}")
    else:
        print(f"Para que el navegador no muestre la advertencia, instala {CA_CRT} en cada equipo y teléfono "
              "(en este Windows: python configurar_https.py --confiar).")


if __name__ == "__main__":
    main()
