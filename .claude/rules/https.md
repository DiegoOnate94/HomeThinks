---
paths:
  - "configurar_https.py"
  - ".streamlit/config.toml"
---

# HTTPS en la red local

## Certificado

- `python configurar_https.py` crea (una vez) una autoridad certificadora propia del equipo y con ella el certificado del servidor para `localhost`, el nombre del equipo (`<equipo>` y `<equipo>.local`) y sus IP privadas; luego pone en la sección `[server]` de la configuración de Streamlit del usuario, `~/.streamlit/config.toml` (la crea si falta, sin tocar sus otras opciones; Streamlit la combina con la del proyecto), `sslCertFile`/`sslKeyFile`, entre los comentarios `# --- HTTPS (configurar_https.py) ---` y `# --- fin HTTPS ---`. Archivos en `~/.homethinks/https` (`ca.crt`, `ca.key`, `servidor.crt`, `servidor.key`; las claves solo las lee el usuario de Windows). Usa OpenSSL (el de Git para Windows sirve).
- La autoridad tiene `nameConstraints`: solo firma `localhost`, `*.local`, el nombre del equipo y rangos privados (127/8, 10/8, 172.16/12, 192.168/16), así que su clave no sirve para suplantar sitios de internet. Dura 10 años; el certificado del servidor 397 días (límite de Apple).
- Nunca poner las rutas de HTTPS en `.streamlit/config.toml` del proyecto: está en el repositorio y, si el archivo no existe (otro equipo o Streamlit Community Cloud), Streamlit no arranca. El script quita de ahí el bloque que dejaban sus versiones anteriores.
- Volver a ejecutarlo si cambia la IP del equipo o vence el certificado. `--confiar` instala la autoridad en Windows (usuario actual, con `certutil`); en otros equipos y teléfonos se instala `ca.crt` a mano. `--desactivar` quita el bloque y la app vuelve a HTTP.
- Con HTTPS la cookie de sesión lleva `Secure` (`styles.guardar_cookie`) y los enlaces de invitación usan `https://` (`_url_invitacion()` conserva el esquema).
- Para verificar desde scripts, conectarse con `ssl.create_default_context(cafile=<ca.crt>)`; el navegador integrado muestra la advertencia mientras la autoridad no esté instalada.
