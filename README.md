# HomeThinks

Aplicación local para gestionar el hogar en familia: despensa, recetas, menú semanal, listas de compras, finanzas
(cuentas, tarjetas, presupuestos, recurrentes), créditos, préstamos, CDT y un calendario compartido.

Hecha con **Python**, **Streamlit**, **SQLAlchemy 2.0** y **SQLite**. Corre en tu equipo y los demás miembros de la
familia pueden entrar desde el navegador de su teléfono o computador en la misma red.

> **Estado:** prototipo.

## Requisitos

- **Python 3.10 o superior** (probado con 3.14). En Windows, al instalarlo marca «Add python.exe to PATH».
- **Git**, para clonar el proyecto. En Windows, Git para Windows también trae OpenSSL, necesario si vas a activar
  HTTPS.

## Instalación

1. Clona el repositorio y entra a la carpeta:

   ```powershell
   git clone https://github.com/DiegoOnate94/HomeThinks.git
   cd HomeThinks
   ```

2. (Opcional, recomendado) Crea y activa un entorno virtual:

   ```powershell
   python -m venv .venv
   .venv\Scripts\Activate.ps1
   ```

   En macOS o Linux: `python3 -m venv .venv` y `source .venv/bin/activate`.

3. Instala las dependencias:

   ```powershell
   python -m pip install -r requirements.txt
   ```

4. Elige cómo se sirve la app. `.streamlit/config.toml` trae las rutas de los certificados HTTPS del equipo
   donde se desarrolla, que en otro equipo no existen. Elige una opción:

   - **Sin HTTPS (lo más simple):** quita esas rutas.

     ```powershell
     python configurar_https.py --desactivar
     ```

   - **Con HTTPS** (recomendado si otros entrarán desde la red): genera tus propios certificados (ver
     [HTTPS en la red local](#https-en-la-red-local)).

     ```powershell
     python configurar_https.py
     ```

## Ejecutar

```powershell
python -m streamlit run app.py
```

La app abre en `http://localhost:8501`, o en `https://localhost:8501` si activaste HTTPS. Para detenerla, pulsa
`Ctrl+C` en la terminal.

Para que otros miembros entren desde la red, usa la dirección «Network URL» que Streamlit muestra al arrancar
(por ejemplo `http://192.168.1.20:8501`). Puede que tengas que permitir Python en el firewall de Windows.

## Primer uso

1. La primera vez que se ejecuta, la app crea sola la base de datos `homethinks.db` con una familia inicial
   («Hogar Principal»).
2. La pantalla **Bienvenido** pide tu nombre, un usuario y una contraseña (mínimo 8 caracteres). Ese usuario es
   el **administrador de la app**, que gestiona a los demás usuarios desde *Administrador › Usuarios*.
3. Para sumar a tu familia, ve a *Hogar › Familia y Miembros › Agregar persona*: puedes crearles el usuario o
   enviarles un enlace de invitación con QR.

Por seguridad, la app pide renovar la contraseña y el código de recuperación cada 3 meses. Cada persona define su
código de recuperación en *Mi Cuenta*.

### ¿Olvidaste la contraseña?

- Con tu código de recuperación: en la pantalla de inicio, pulsa «¿Olvidaste tu clave?».
- Sin código: pide ayuda al administrador desde esa misma pantalla.
- Si el olvido es del administrador, en el equipo donde corre la app:

  ```powershell
  python restablecer_clave.py <usuario>
  ```

## HTTPS en la red local

`configurar_https.py` crea una autoridad certificadora propia del equipo (válida solo para `localhost`, el nombre
del equipo y las IP privadas) y con ella el certificado del servidor. Los archivos quedan en `~/.homethinks/https`.

```powershell
python configurar_https.py            # crea los certificados y activa HTTPS
python configurar_https.py --confiar  # además confía en la autoridad en este Windows
python configurar_https.py --desactivar  # vuelve a HTTP
```

Vuelve a ejecutarlo si cambia la IP del equipo o vence el certificado (397 días). En los teléfonos y en otros
equipos, instala a mano `~/.homethinks/https/ca.crt` para que el navegador no muestre la advertencia.

## Tus datos

- Todo se guarda en `homethinks.db`, en la carpeta del proyecto. **Haz copias de ese archivo**: es tu información.
- La clave que firma las sesiones recordadas («Mantener sesión») está en `~/.homethinks/clave_sesion`. Si la
  borras, se cierran las sesiones recordadas de todos.
- Este repositorio es **privado** e incluye `homethinks.db` con los datos del hogar. Las carpetas de respaldos y
  los archivos temporales de SQLite (`-journal`, `-wal`) están en `.gitignore`.
- Para llevar los cambios de un equipo a otro: detén la app, haz `git add homethinks.db`, `git commit` y
  `git push`; en el otro equipo, `git pull` antes de abrirla. Usa la app en **un solo equipo a la vez**: Git no
  puede combinar dos versiones distintas de la base.
- Si alguna vez haces público el repositorio, quita antes la base del historial.

## Estructura

| Archivo | Contenido |
| --- | --- |
| `app.py` | Punto de entrada: acceso, menú lateral y navegación. |
| `views/` | Una vista por módulo (despensa, recetario, compras, finanzas, hogar…). |
| `services.py` | Lógica de negocio, validaciones y transacciones. |
| `models.py` | Modelos ORM (SQLAlchemy). |
| `database.py` | Conexión, creación de tablas y semilla (`init_db()`). |
| `styles.py` | Sistema de diseño (CSS) de la interfaz. |
| `configurar_https.py` | Certificados para HTTPS en la red local. |
| `restablecer_clave.py` | Recupera el acceso desde la terminal. |
