"""Lógica de negocio de HomeThinks: Artículos (despensa), Recetario, Planificador de Menú,
Listas de Compras y Finanzas (cuentas, categorías y movimientos).

Todas las funciones reciben `db: Session` y filtran por `FamiliaId`.
Las operaciones de escritura confirman (commit) la transacción y hacen rollback ante error.
Solo se usa SQLAlchemy ORM (sin SQL crudo).
"""
from __future__ import annotations

import csv
import hashlib
import hmac
import io
import os
import re
import secrets
import threading
import time
import unicodedata
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass, replace
from datetime import date, datetime, time as hora_dia, timedelta
from decimal import ROUND_CEILING, Decimal, InvalidOperation
from pathlib import Path
from typing import Callable, Iterable, Optional

from sqlalchemy import (Integer, and_, case, cast, event, exists, false, func, inspect as sa_inspect, literal, null, or_, select,
                        true, union_all, update)
from sqlalchemy.orm import Session, aliased, contains_eager, joinedload, selectinload

import reloj
from database import (DEFAULT_MONEDA_ID, DEFAULT_USUARIO_ID, TIPO_MOVIMIENTO_GASTO_ID, TIPO_MOVIMIENTO_INGRESO_ID,
                      sembrar_familia)
from models import (Articulo, CalendarioNota, Categoria, CompraTarjeta, CompraTarjetaAplazada, CompraTarjetaEtiqueta, Cuenta, Etiqueta, EtiquetaSubCategoria, Familia, FamiliaGuiaOculta, FamiliaInvitacion, FamiliaMiembro, FamiliaUbicacion, ListaCompra, ListaCompraDetalle, ListaCompraMarca, MenuDia, MenuDiaDescuento, Moneda, PagoTarjetaCorte, PasilloSubCategoria, Supermercado,
                    Movimiento, Notificacion, MovimientoRecurrente, Presupuesto, Receta, RecetaArticulo, SubCategoria, Transferencia,
                    UsoVisita, Usuario)

COLOR_DEFECTO = "#BFA181"  # --muted-gold del Sistema de Diseño
COLOR_DEFECTO_ANTERIOR = "#4F8BF9"  # azul usado antes como defecto; las vistas lo muestran como COLOR_DEFECTO
# Frecuencia de compra: código -> (nombre, días que cubre la lista)
FRECUENCIAS = {"S": ("Semanal", 7), "Q": ("Quincenal", 15), "M": ("Mensual", 30)}
_HEX_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")
_CERO = Decimal("0")


class ServiceError(ValueError):
    """Error de validación o de regla de negocio, apto para mostrar al usuario."""


# ---------------------------------------------------------------------------
# Utilidades
# ---------------------------------------------------------------------------
# Función que devuelve (UsuarioId, FamiliaId) de quien usa la interfaz, o None si no ha iniciado sesión.
# La registra app.py; en scripts y pruebas sin interfaz queda en None y no se exige rol.
_sesion_activa: Optional[Callable[[], Optional[tuple[int, int]]]] = None


def definir_sesion_activa(fn: Optional[Callable[[], Optional[tuple[int, int]]]]) -> None:
    global _sesion_activa
    _sesion_activa = fn


def _exigir_escritura(db: Session) -> None:
    """Impide guardar sin sesión, fuera de la familia activa o con el rol de solo lectura."""
    if _sesion_activa is None:
        return
    sesion = _sesion_activa()
    if sesion is None:
        raise ServiceError("Inicia sesión para guardar cambios.")
    rol = rol_en_familia(db, *sesion)
    if rol is None:
        raise ServiceError("Ya no tienes acceso a esta familia.")
    if rol == ROL_LECTURA:
        raise ServiceError("Tu rol en esta familia es de solo lectura: no puedes guardar cambios.")


@contextmanager
def _transaccion(db: Session, *, exigir_rol: bool = True):
    """Confirma al salir y deshace ante error. Todas las escrituras pasan por aquí, así que es donde se exige
    el rol. `exigir_rol=False` es solo para usuarios y familias, que validan sus propios permisos."""
    try:
        if exigir_rol:
            _exigir_escritura(db)
        yield
        db.commit()
    except Exception:
        db.rollback()
        raise


def _memoria(db: Session) -> dict:
    """Datos ya consultados en esta sesión de base de datos (una por ejecución de la página), para no repetir la
    consulta: cada una es un viaje por la red. Se vacía al guardar o deshacer (`_olvidar_memoria`). También guarda
    objetos: mientras estén aquí, `db.get()` los devuelve sin consultar. Los permisos para escribir no se leen de aquí."""
    return db.info.setdefault("memoria", {})


@event.listens_for(Session, "after_flush")
def _olvidar_memoria_flush(session: Session, flush_context) -> None:
    session.info.pop("memoria", None)


@event.listens_for(Session, "after_commit")
@event.listens_for(Session, "after_rollback")
def _olvidar_memoria(session: Session) -> None:
    session.info.pop("memoria", None)


def _dec(valor, campo: str, *, permitir_none: bool = False, minimo: Decimal = _CERO,
         estricto: bool = False) -> Optional[Decimal]:
    """Convierte a Decimal validando que sea >= minimo (o > minimo si `estricto`)."""
    if valor is None or valor == "":
        if permitir_none:
            return None
        raise ServiceError(f"'{campo}' es obligatorio.")
    try:
        d = Decimal(str(valor))
    except (InvalidOperation, ValueError):
        raise ServiceError(f"'{campo}' debe ser numérico.") from None
    if (estricto and d <= minimo) or (not estricto and d < minimo):
        raise ServiceError(f"'{campo}' debe ser {'mayor' if estricto else 'mayor o igual'} que {minimo}.")
    return d


def _importe(valor, campo: str) -> Decimal:
    """Monto de dinero obligatorio y mayor que cero, también redondeado al centavo: 0,002 se vería como «0,00»."""
    importe = _dec(valor, campo, estricto=True).quantize(_Q4)
    if importe.quantize(_CENTAVO) <= 0:
        raise ServiceError(f"'{campo}' es demasiado pequeño: revisa la cifra que escribiste.")
    return importe


def _texto(valor: Optional[str], campo: str, largo: int, *, obligatorio: bool = False) -> Optional[str]:
    v = (valor or "").strip()
    if not v:
        if obligatorio:
            raise ServiceError(f"'{campo}' es obligatorio.")
        return None
    if len(v) > largo:
        raise ServiceError(f"'{campo}' admite máximo {largo} caracteres.")
    return v


_ENLACES = frozenset("a al con de del e el en la las los o para por sin u y".split())


def nombre_propio(texto: Optional[str]) -> Optional[str]:
    """Primera letra de cada palabra en mayúscula, menos los enlaces escritos en minúscula («Arroz con Pollo»); el resto se deja como se escribió (respeta siglas como
    'BBQ'). Normaliza los espacios repetidos. Se aplica a los nombres de artículos y recetas."""
    if texto is None:
        return None
    return " ".join(p if i and p in _ENLACES else p[:1].upper() + p[1:] for i, p in enumerate(texto.split()))


def clave_alfabetica(texto: Optional[str]) -> tuple:
    """Clave de orden alfabético sin distinguir mayúsculas ni tildes (la ñ va después de la n)."""
    base = (texto or "").casefold().replace("ñ", "n￿")
    sin_tildes = "".join(c for c in unicodedata.normalize("NFD", base) if unicodedata.category(c) != "Mn")
    return (sin_tildes, texto or "")


def _frecuencia(valor: Optional[str]) -> Optional[str]:
    v = (valor or "").strip().upper()
    if not v:
        return None
    if v not in FRECUENCIAS:
        raise ServiceError("Frecuencia de compra inválida (S=Semanal, Q=Quincenal, M=Mensual).")
    return v


def _color(valor: Optional[str]) -> str:
    v = (valor or COLOR_DEFECTO).strip()
    if not _HEX_RE.match(v):
        raise ServiceError("El color debe tener formato #RRGGBB.")
    return v.upper()


# ---------------------------------------------------------------------------
# Sesión / perfil
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class PerfilSesion:
    usuario_nombre: str
    usuario_user: str
    familia_nombre: str


def obtener_perfil_sesion(db: Session, usuario_id: int, familia_id: int) -> PerfilSesion:
    """Datos del usuario y la familia activos, para mostrarlos en la interfaz."""
    usuario = db.get(Usuario, usuario_id)
    familia = db.get(Familia, familia_id)
    return PerfilSesion(
        usuario_nombre=usuario.UsuarioNombre if usuario else f"Usuario #{usuario_id}",
        usuario_user=usuario.UsuarioUser if usuario else str(usuario_id),
        familia_nombre=familia.FamiliaNombre if familia else f"Familia #{familia_id}",
    )


# ---------------------------------------------------------------------------
# Usuarios: contraseñas y acceso
# ---------------------------------------------------------------------------
ROL_ADMIN, ROL_MIEMBRO, ROL_LECTURA = "A", "M", "L"
ROLES_FAMILIA = {ROL_ADMIN: "Administrador", ROL_MIEMBRO: "Miembro", ROL_LECTURA: "Solo lectura"}
CLAVE_MINIMA = 8
_USER_RE = re.compile(r"^[a-z0-9._-]{3,50}$")
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_SCRYPT = (2 ** 14, 8, 1)  # n, r, p


def _hash_clave(clave: Optional[str]) -> str:
    """scrypt$n$r$p$sal$hash. La contraseña nunca se guarda en texto plano."""
    if len(clave or "") < CLAVE_MINIMA:
        raise ServiceError(f"La contraseña debe tener al menos {CLAVE_MINIMA} caracteres.")
    n, r, p = _SCRYPT
    sal = secrets.token_bytes(16)
    resumen = hashlib.scrypt(clave.encode("utf-8"), salt=sal, n=n, r=r, p=p)
    return f"scrypt${n}${r}${p}${sal.hex()}${resumen.hex()}"


_hash_ficticio: Optional[str] = None


def _clave_correcta(clave: Optional[str], guardada: Optional[str]) -> bool:
    """¿`clave` corresponde al hash `guardada`? Sin hash (usuario inexistente, desactivado o sin clave) calcula
    igual un scrypt contra un hash ficticio: así la respuesta tarda lo mismo y no revela qué usuarios existen."""
    global _hash_ficticio
    if not clave or not guardada:
        if _hash_ficticio is None:
            _hash_ficticio = _hash_clave(secrets.token_hex(16))
        _clave_correcta("x", _hash_ficticio)
        return False
    try:
        _, n, r, p, sal, resumen = guardada.split("$")
        calculado = hashlib.scrypt(clave.encode("utf-8"), salt=bytes.fromhex(sal), n=int(n), r=int(r), p=int(p))
        return hmac.compare_digest(calculado, bytes.fromhex(resumen))
    except ValueError:
        return False


def _buscar_usuario(db: Session, user: Optional[str]) -> Optional[Usuario]:
    return db.scalars(select(Usuario).where(func.lower(Usuario.UsuarioUser) == (user or "").strip().lower())).first()


def _validar_user(db: Session, user: Optional[str], excluir_id: Optional[int] = None) -> str:
    v = (user or "").strip().lower()
    if not _USER_RE.match(v):
        raise ServiceError("El usuario debe tener entre 3 y 50 caracteres: letras sin tilde, números, punto, "
                           "guion o guion bajo, sin espacios.")
    existente = _buscar_usuario(db, v)
    if existente is not None and existente.UsuarioId != excluir_id:
        raise ServiceError(f"El usuario '{v}' ya existe.")
    return v


def _validar_email(email: Optional[str]) -> Optional[str]:
    v = _texto(email, "Correo", 150)
    if v and not _EMAIL_RE.match(v):
        raise ServiceError("El correo no es válido.")
    return v


def _usuario_activo(db: Session, usuario_id: int) -> Usuario:
    u = obtener_usuario_activo(db, usuario_id)
    if u is None:
        raise ServiceError("El usuario no existe o está desactivado.")
    return u


def obtener_usuario_activo(db: Session, usuario_id: int) -> Optional[Usuario]:
    u = _memoria(db)["usuario", usuario_id] = db.get(Usuario, usuario_id)
    return u if u is not None and u.UsuarioEstado == "A" else None


def requiere_configuracion_inicial(db: Session) -> bool:
    """True mientras nadie tenga contraseña: la app pide crear la del administrador antes de entrar."""
    return db.scalars(select(Usuario.UsuarioId).where(Usuario.UsuarioClave.is_not(None))).first() is None


def configurar_administrador(db: Session, nombre: str, user: str, clave: str) -> Usuario:
    """Primer uso: define nombre, usuario y contraseña del administrador que creó la semilla."""
    with _transaccion(db, exigir_rol=False):
        if not requiere_configuracion_inicial(db):
            raise ServiceError("La app ya está configurada. Inicia sesión.")
        admin = _usuario_activo(db, DEFAULT_USUARIO_ID)
        admin.UsuarioNombre = _texto(nombre, "Nombre", 150, obligatorio=True)
        admin.UsuarioUser = _validar_user(db, user, admin.UsuarioId)
        admin.UsuarioClave, admin.UsuarioClaveFecha = _hash_clave(clave), datetime.now()
    return admin


def iniciar_sesion(db: Session, user: str, clave: str) -> Usuario:
    """`user` es el nombre de usuario o el correo. Un nombre de usuario nunca lleva "@", así que no se confunden.

    Limita los intentos fallidos por lo que se escribió en «usuario» (exista o no), igual que la recuperación.
    """
    v = (user or "").strip().lower()
    _anotar_intento(_fallos_login, v, LOGIN_INTENTOS, LOGIN_BLOQUEO_MIN)
    columna = Usuario.UsuarioEmail if "@" in v else Usuario.UsuarioUser
    candidatos = db.scalars(select(Usuario).where(func.lower(columna) == v, Usuario.UsuarioEstado == "A")).all()
    # El correo puede repetirse entre usuarios: solo entra si la contraseña señala a uno.
    validos = [u for u in candidatos if _clave_correcta(clave, u.UsuarioClave)]
    if not candidatos:
        _clave_correcta(clave, None)  # mismo tiempo que con un usuario que existe
    if len(validos) != 1:
        raise ServiceError("Usuario o contraseña incorrectos.")
    with _fallos_lock:
        _fallos_login.pop(v, None)
    return validos[0]


# "Mantener sesión": el navegador guarda un token firmado con una clave secreta del equipo y el hash de la
# contraseña. No se guarda nada en la BD, y cambiar la contraseña invalida los tokens de todos los equipos.
# La clave secreta vive fuera de la BD (en la carpeta del usuario de Windows), así una copia de homethinks.db no
# basta para fabricar tokens. Si se borra, se crea otra y todos vuelven a iniciar sesión.
RECORDAR_DIAS = 30
_TOKEN_RE = re.compile(r"^(\d{1,10})\.(\d{1,12})\.([0-9a-f]{64})$")
ARCHIVO_CLAVE_SESION = Path(os.environ.get("HOMETHINKS_CLAVE_SESION")
                            or Path.home() / ".homethinks" / "clave_sesion")
_clave_sesion: Optional[bytes] = None
_clave_sesion_lock = threading.Lock()


def _secreto_sesion() -> bytes:
    """Clave aleatoria de 32 bytes para firmar los tokens; se crea la primera vez que hace falta.

    Con la variable HOMETHINKS_SECRETO_SESION (64 caracteres hexadecimales) se usa esa en lugar del archivo: en
    Streamlit Community Cloud el disco se reinicia con la app (al dormirse o reiniciarla), así que la clave del
    archivo cambiaría y se cerrarían las sesiones recordadas. Allí se pone en Settings › Secrets, que Streamlit
    expone como variable de entorno."""
    global _clave_sesion
    with _clave_sesion_lock:
        if _clave_sesion is None and (fija := os.environ.get("HOMETHINKS_SECRETO_SESION", "").strip()):
            try:
                clave = bytes.fromhex(fija)
            except ValueError:
                clave = b""
            if len(clave) < 32:
                raise RuntimeError("HOMETHINKS_SECRETO_SESION debe tener 64 caracteres hexadecimales.")
            _clave_sesion = clave
        if _clave_sesion is None:
            try:
                ARCHIVO_CLAVE_SESION.parent.mkdir(parents=True, exist_ok=True)
                with open(ARCHIVO_CLAVE_SESION, "x", encoding="ascii") as f:  # "x": no pisa una que ya exista
                    f.write(secrets.token_hex(32))
            except FileExistsError:
                pass
            clave = bytes.fromhex(ARCHIVO_CLAVE_SESION.read_text(encoding="ascii").strip())
            if len(clave) < 32:
                raise RuntimeError(f"La clave de sesión en {ARCHIVO_CLAVE_SESION} está dañada: bórrala para crear otra.")
            _clave_sesion = clave
        return _clave_sesion


def token_sesion(usuario: Usuario, vence: int) -> str:
    """Token para recordar a `usuario` hasta `vence` (segundos Unix)."""
    datos = f"{usuario.UsuarioId}.{vence}"
    # La versión de sesión va en la firma (no en el token): al subirla, los tokens anteriores dejan de servir.
    # En 0 no se agrega, para que los tokens emitidos antes de existir la versión sigan sirviendo.
    version = usuario.UsuarioSesionVersion or 0
    mensaje = (f"sesion.{datos}.{usuario.UsuarioClave or ''}" + (f".v{version}" if version else "")).encode()
    firma = hmac.new(_secreto_sesion(), mensaje, hashlib.sha256).hexdigest()
    return f"{datos}.{firma}"


def usuario_de_token(db: Session, token: Optional[str]) -> Optional[tuple[Usuario, int]]:
    """(usuario, vencimiento) si el token es auténtico y sigue vigente; si no, None."""
    m = _TOKEN_RE.match(token or "")
    if m is None or int(m[2]) <= time.time():
        return None
    u = obtener_usuario_activo(db, int(m[1]))
    if u is None or not u.UsuarioClave or not hmac.compare_digest(token_sesion(u, int(m[2])), token):
        return None
    return u, int(m[2])


def cerrar_sesiones(db: Session, actor_id: int, usuario_id: int) -> None:
    """Cierra la sesión de `usuario_id` en todos los equipos, también en el de quien lo pide: los tokens de
    «Mantener sesión» dejan de servir y las sesiones abiertas salen en su siguiente interacción (acceso.validar).

    Lo pide la persona misma (Mi Cuenta) o un administrador que pueda administrarla (Usuarios).
    """
    with _transaccion(db, exigir_rol=False):
        u = (_usuario_activo(db, usuario_id) if actor_id == usuario_id
             else _usuario_administrable(db, actor_id, usuario_id))
        u.UsuarioSesionVersion = (u.UsuarioSesionVersion or 0) + 1


def actualizar_perfil(db: Session, usuario_id: int, nombre: str, user: str, email: Optional[str] = None) -> Usuario:
    with _transaccion(db, exigir_rol=False):
        u = _usuario_activo(db, usuario_id)
        u.UsuarioNombre = _texto(nombre, "Nombre", 150, obligatorio=True)
        u.UsuarioUser = _validar_user(db, user, usuario_id)
        u.UsuarioEmail = _validar_email(email)
    return u


# Contraseña y código de recuperación: los elige cada persona y se renuevan cada VIGENCIA_MESES.
VIGENCIA_MESES = 3
CODIGO_MINIMO = 8


@dataclass(frozen=True)
class EstadoSeguridad:
    clave_vence: Optional[date]  # None = la puso un administrador y hay que cambiarla
    codigo_vence: Optional[date]  # None = no tiene código
    cambiar_clave: bool
    cambiar_codigo: bool

    @property
    def pendiente(self) -> bool:
        return self.cambiar_clave or self.cambiar_codigo


def _vence(desde: Optional[datetime]) -> Optional[date]:
    if desde is None:
        return None
    return _fecha_dia(*_mes_desplazado(desde.year, desde.month, VIGENCIA_MESES), desde.day)


def estado_seguridad(usuario: Usuario, hoy: Optional[date] = None) -> EstadoSeguridad:
    """Qué debe renovar el usuario antes de seguir usando la app."""
    hoy = hoy or date.today()  # como UsuarioClaveFecha: la hora del servidor
    clave = _vence(usuario.UsuarioClaveFecha)
    codigo = _vence(usuario.UsuarioCodigoFecha) if usuario.UsuarioCodigo else None
    return EstadoSeguridad(clave, codigo, clave is None or hoy >= clave, codigo is None or hoy >= codigo)


def _normalizar_codigo(codigo: Optional[str]) -> str:
    """Sin espacios ni mayúsculas: el código se suele anotar a mano."""
    return "".join((codigo or "").split()).casefold()


def verificar_clave_actual(db: Session, usuario_id: int, clave: str) -> Usuario:
    """Usuario activo, si `clave` es su contraseña actual."""
    u = _usuario_activo(db, usuario_id)
    if not _clave_correcta(clave, u.UsuarioClave):
        raise ServiceError("La contraseña actual no es correcta.")
    return u


def actualizar_seguridad(db: Session, usuario_id: int, actual: str, *, nueva: Optional[str] = None,
                         codigo: Optional[str] = None) -> None:
    """Cambia la contraseña, el código de recuperación o ambos (None = no cambiar). Exige la contraseña actual."""
    with _transaccion(db, exigir_rol=False):
        u = verificar_clave_actual(db, usuario_id, actual)
        if nueva is not None:
            if nueva == actual:
                raise ServiceError("La contraseña nueva debe ser distinta de la actual.")
            if codigo is None and _clave_correcta(_normalizar_codigo(nueva), u.UsuarioCodigo):
                raise ServiceError("La contraseña debe ser distinta de tu código de recuperación.")
            u.UsuarioClave, u.UsuarioClaveFecha = _hash_clave(nueva), datetime.now()
        if codigo is not None:
            c = _normalizar_codigo(codigo)
            if len(c) < CODIGO_MINIMO:
                raise ServiceError(f"El código debe tener al menos {CODIGO_MINIMO} caracteres, sin contar espacios.")
            if c == _normalizar_codigo(nueva if nueva is not None else actual):
                raise ServiceError("El código debe ser distinto de tu contraseña.")
            if _clave_correcta(c, u.UsuarioCodigo):
                raise ServiceError("El código nuevo debe ser distinto del anterior.")
            u.UsuarioCodigo, u.UsuarioCodigoFecha = _hash_clave(c), datetime.now()


def restablecer_clave_local(db: Session, user: str, nueva: str) -> None:
    """Recuperación desde la terminal del equipo (restablecer_clave.py). No exponer en la interfaz."""
    with _transaccion(db, exigir_rol=False):
        u = _buscar_usuario(db, user)
        if u is None:
            raise ServiceError(f"No existe el usuario '{user}'.")
        u.UsuarioClave, u.UsuarioClaveFecha = _hash_clave(nueva), datetime.now()
        _cerrar_solicitudes(db, u.UsuarioId)


# Fallos recientes al recuperar y al iniciar sesión, por lo que se escribió en «usuario» (exista o no).
# En memoria: duran minutos y se pierden al reiniciar la app.
RECUPERAR_INTENTOS = 5
RECUPERAR_BLOQUEO_MIN = 15
LOGIN_INTENTOS = 5
LOGIN_BLOQUEO_MIN = 15
_fallos_recuperar: dict[str, list[float]] = {}
_fallos_login: dict[str, list[float]] = {}
_fallos_lock = threading.Lock()


def _anotar_intento(registro: dict[str, list[float]], nombre: str, intentos: int, minutos: int) -> None:
    """Anota un intento de `nombre` o, si ya agotó `intentos` en los últimos `minutos`, lo rechaza.

    El intento se anota antes de comprobarlo, para que varios simultáneos no superen el límite; quien acierta
    borra los suyos.
    """
    ahora = time.monotonic()
    with _fallos_lock:
        for k in list(registro):
            registro[k] = [t for t in registro[k] if ahora - t < minutos * 60]
            if not registro[k]:
                del registro[k]
        fallos = registro.setdefault(nombre, [])
        if len(fallos) >= intentos:
            raise ServiceError(f"Demasiados intentos. Espera {minutos} minutos y vuelve a probar.")
        fallos.append(ahora)


def _bloqueado(registro: dict[str, list[float]], nombre: Optional[str], intentos: int, minutos: int) -> bool:
    ahora = time.monotonic()
    with _fallos_lock:
        fallos = registro.get((nombre or "").strip().lower(), [])
        return sum(ahora - t < minutos * 60 for t in fallos) >= intentos


def _olvidar_fallos_login(u: Usuario) -> None:
    """Borra los intentos fallidos de entrar con el usuario o el correo de `u` (p. ej., al cambiar su contraseña)."""
    with _fallos_lock:
        for nombre in (u.UsuarioUser, u.UsuarioEmail):
            if nombre:
                _fallos_login.pop(nombre.strip().lower(), None)


def verificar_codigo(db: Session, user: str, codigo: str) -> Usuario:
    """Usuario activo al que pertenece el código de recuperación. Limita los intentos fallidos por nombre escrito.

    No gasta el código. Uno vencido también sirve, porque quien no entró en esos meses no tuvo ocasión de renovarlo.
    """
    nombre = (user or "").strip().lower()
    _anotar_intento(_fallos_recuperar, nombre, RECUPERAR_INTENTOS, RECUPERAR_BLOQUEO_MIN)
    u = _buscar_usuario(db, nombre)
    # El código se comprueba siempre (contra un hash ficticio si no hay usuario): mismo tiempo exista o no.
    guardado = u.UsuarioCodigo if u is not None and u.UsuarioEstado == "A" else None
    if not _clave_correcta(_normalizar_codigo(codigo), guardado):
        raise ServiceError("El usuario o el código no son correctos.")
    with _fallos_lock:
        _fallos_recuperar.pop(nombre, None)
    return u


def recuperar_clave(db: Session, user: str, codigo: str, nueva: str) -> None:
    """Crea una contraseña nueva con el código de recuperación del usuario, que se vuelve a comprobar aquí.

    El código sirve una vez: al entrar, la app pide crear otro.
    """
    resumen = _hash_clave(nueva)  # primero: una contraseña corta no cuenta como intento
    with _transaccion(db, exigir_rol=False):
        u = verificar_codigo(db, user, codigo)
        if _normalizar_codigo(nueva) == _normalizar_codigo(codigo):
            raise ServiceError("La contraseña debe ser distinta de tu código de recuperación.")
        u.UsuarioClave, u.UsuarioClaveFecha = resumen, datetime.now()
        u.UsuarioCodigo = u.UsuarioCodigoFecha = None
        u.UsuarioSesionVersion = (u.UsuarioSesionVersion or 0) + 1  # saca a quien siga dentro con la anterior
        _cerrar_solicitudes(db, u.UsuarioId)
    _olvidar_fallos_login(u)  # entra ya con la contraseña nueva


# ---------------------------------------------------------------------------
# Familias y miembros
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class FamiliaVista:
    familia_id: int
    nombre: str
    rol: str
    es_personal: bool
    es_propietario: bool
    zona: str = reloj.ZONA_DEFECTO


@dataclass(frozen=True)
class MiembroVista:
    usuario_id: int
    nombre: str
    user: str
    rol: str
    es_propietario: bool
    activo: bool  # la cuenta del usuario puede entrar a la app


def _membresia(db: Session, usuario_id: int, familia_id: int) -> Optional[FamiliaMiembro]:
    return db.scalars(select(FamiliaMiembro).where(
        FamiliaMiembro.FamiliaId == familia_id, FamiliaMiembro.UsuarioMiembroFamiliaId == usuario_id)).first()


def rol_en_familia(db: Session, usuario_id: int, familia_id: int) -> Optional[str]:
    """Rol vigente (A/M/L), o None si el usuario, la familia o la membresía no están activos."""
    return db.scalar(
        select(FamiliaMiembro.RolFamilia)
        .join(Familia, Familia.FamiliaId == FamiliaMiembro.FamiliaId)
        .join(Usuario, Usuario.UsuarioId == FamiliaMiembro.UsuarioMiembroFamiliaId)
        .where(FamiliaMiembro.FamiliaId == familia_id, FamiliaMiembro.UsuarioMiembroFamiliaId == usuario_id,
               FamiliaMiembro.FamiliaMiembroEstado == "A", Familia.FamiliaEstado == "A",
               Usuario.UsuarioEstado == "A"))


def rol_para_mostrar(db: Session, usuario_id: int, familia_id: int) -> Optional[str]:
    """`rol_en_familia` para decidir qué se dibuja: usa el que ya trajo `listar_familias` en esta sesión. Para
    autorizar una escritura, siempre `rol_en_familia`."""
    rol = _memoria(db).get(("rol", usuario_id, familia_id))
    return rol or rol_en_familia(db, usuario_id, familia_id)


def _exigir_admin(db: Session, actor_id: int, familia_id: int) -> Familia:
    if rol_en_familia(db, actor_id, familia_id) != ROL_ADMIN:
        raise ServiceError("Solo un administrador de la familia puede hacer esto.")
    return db.get(Familia, familia_id)


def _exigir_propietario(db: Session, actor_id: int, familia_id: int) -> Familia:
    familia = db.get(Familia, familia_id)
    if familia is None or familia.UsuarioId != actor_id or obtener_usuario_activo(db, actor_id) is None:
        raise ServiceError("Solo el propietario de la familia puede hacer esto.")
    return familia


def _exigir_puede_invitar(db: Session, actor_id: int, familia_id: Optional[int],
                          rol=rol_en_familia) -> Familia:
    """Solo el propietario suma personas (invitación, usuario nuevo o existente), y siempre a una familia activa.
    `rol`: `rol_para_mostrar` si solo se va a dibujar."""
    familia = db.get(Familia, familia_id) if familia_id is not None else None
    if familia is None or familia.FamiliaEstado != "A":
        raise ServiceError("Para invitar a alguien necesitas una familia activa.")
    if familia.UsuarioId != actor_id or rol(db, actor_id, familia_id) is None:
        raise ServiceError("Solo el propietario de la familia puede invitar o agregar personas.")
    return familia


def _rol(valor: str) -> str:
    if valor not in ROLES_FAMILIA:
        raise ServiceError("Rol inválido.")
    return valor


def _miembro_editable(db: Session, familia: Familia, usuario_id: int) -> FamiliaMiembro:
    """Membresía activa de alguien distinto del propietario, que siempre es administrador."""
    m = _membresia(db, usuario_id, familia.FamiliaId)
    if m is None or m.FamiliaMiembroEstado != "A":
        raise ServiceError("Esa persona no pertenece a la familia.")
    if usuario_id == familia.UsuarioId:
        raise ServiceError("El propietario siempre es administrador. Transfiere la propiedad primero.")
    return m


def listar_familias(db: Session, usuario_id: int, *, archivadas: bool = False) -> list[FamiliaVista]:
    """Familias a las que pertenece el usuario. Con `archivadas`, solo las archivadas de las que es propietario.
    Ambas listas salen de la misma consulta, que trae también al usuario: después, la otra lista y
    `obtener_usuario_activo` no consultan en esta sesión."""
    memoria, clave = _memoria(db), ("familias", usuario_id, archivadas)
    if clave in memoria:
        return list(memoria[clave])
    # Desde el usuario y con outerjoin: así llega aunque no tenga familias (una fila, con la familia en None).
    q = (select(Usuario, Familia, FamiliaMiembro.RolFamilia, FamiliaUbicacion.ZonaHoraria)
         .outerjoin(FamiliaMiembro, and_(FamiliaMiembro.UsuarioMiembroFamiliaId == Usuario.UsuarioId,
                                         FamiliaMiembro.FamiliaMiembroEstado == "A"))
         .outerjoin(Familia, and_(Familia.FamiliaId == FamiliaMiembro.FamiliaId,
                                  or_(Familia.FamiliaEstado == "A",
                                      and_(Familia.FamiliaEstado == "I", Familia.UsuarioId == Usuario.UsuarioId))))
         .outerjoin(FamiliaUbicacion, FamiliaUbicacion.FamiliaId == Familia.FamiliaId)
         .where(Usuario.UsuarioId == usuario_id)
         .order_by(Familia.FamiliaId))
    activas, inactivas = [], []
    for u, f, rol, zona in db.execute(q):
        memoria["usuario", usuario_id] = u  # mientras esté aquí, db.get(Usuario) no consulta
        if f is None:
            continue
        memoria["familia", f.FamiliaId] = f
        activa = f.FamiliaEstado == "A"
        if activa:
            memoria["rol", usuario_id, f.FamiliaId] = rol
        (activas if activa else inactivas).append(
            FamiliaVista(f.FamiliaId, f.FamiliaNombre, rol, f.FamiliaEsPersonal, f.UsuarioId == usuario_id,
                         zona or reloj.ZONA_DEFECTO))
    memoria["familias", usuario_id, False], memoria["familias", usuario_id, True] = activas, inactivas
    return list(memoria[clave])


def listar_miembros(db: Session, familia_id: int) -> list[MiembroVista]:
    """Miembros vigentes: primero el propietario y luego por nombre."""
    filas = db.execute(
        select(Usuario, FamiliaMiembro.RolFamilia, Familia.UsuarioId)
        .join(FamiliaMiembro, FamiliaMiembro.UsuarioMiembroFamiliaId == Usuario.UsuarioId)
        .join(Familia, Familia.FamiliaId == FamiliaMiembro.FamiliaId)
        .where(FamiliaMiembro.FamiliaId == familia_id, FamiliaMiembro.FamiliaMiembroEstado == "A")).all()
    miembros = [MiembroVista(u.UsuarioId, u.UsuarioNombre, u.UsuarioUser, rol, u.UsuarioId == dueno,
                             u.UsuarioEstado == "A") for u, rol, dueno in filas]
    return sorted(miembros, key=lambda m: (not m.es_propietario, clave_alfabetica(m.nombre)))


def _validar_nombre_familia(db: Session, propietario_id: int, nombre: str, excluir_id: Optional[int] = None) -> str:
    nombre = _texto(nombre, "Nombre de la familia", 100, obligatorio=True)
    for fid, otro in db.execute(select(Familia.FamiliaId, Familia.FamiliaNombre).where(
            Familia.UsuarioId == propietario_id)).all():
        if fid != excluir_id and otro.casefold() == nombre.casefold():
            raise ServiceError(f"Ya existe una familia llamada '{nombre}' (puede estar archivada).")
    return nombre


def _fijar_zona(db: Session, familia_id: int, zona: str) -> None:
    pais = reloj.pais_de_zona(zona)
    if pais is None:
        raise ServiceError("Elige un país de la lista.")
    ubicacion = db.get(FamiliaUbicacion, familia_id)
    if ubicacion is None:
        db.add(FamiliaUbicacion(FamiliaId=familia_id, PaisCodigo=pais, ZonaHoraria=zona))
    else:
        ubicacion.PaisCodigo, ubicacion.ZonaHoraria = pais, zona


def crear_familia(db: Session, usuario_id: int, nombre: str, personal: bool = False,
                  zona: str = reloj.ZONA_DEFECTO) -> Familia:
    """Crea la familia con el usuario como propietario y administrador, la cuenta principal en $ 0 y sin
    categorías (las arma en «Primeros pasos»). Una familia personal no admite más miembros. `zona`: una de `reloj.ZONAS`."""
    with _transaccion(db, exigir_rol=False):
        _usuario_activo(db, usuario_id)
        familia = Familia(UsuarioId=usuario_id, FamiliaNombre=_validar_nombre_familia(db, usuario_id, nombre),
                          FamiliaEstado="A", FamiliaEsPersonal=bool(personal))
        db.add(familia)
        db.flush()
        db.add(FamiliaMiembro(FamiliaId=familia.FamiliaId, UsuarioMiembroFamiliaId=usuario_id, RolFamilia=ROL_ADMIN,
                              FamiliaMiembroEstado="A"))
        _fijar_zona(db, familia.FamiliaId, zona)
        sembrar_familia(db, familia.FamiliaId, usuario_id)
    return familia


def actualizar_familia(db: Session, actor_id: int, familia_id: int, nombre: str, zona: str) -> None:
    """Cambia el nombre y el país (`zona`: una de `reloj.ZONAS`). Las fechas ya guardadas no cambian."""
    with _transaccion(db, exigir_rol=False):
        familia = _exigir_admin(db, actor_id, familia_id)
        familia.FamiliaNombre = _validar_nombre_familia(db, familia.UsuarioId, nombre, familia_id)
        _fijar_zona(db, familia_id, zona)


def archivar_familia(db: Session, actor_id: int, familia_id: int) -> None:
    """Nadie puede entrar a la familia hasta que su propietario la reactive. No borra ningún dato."""
    with _transaccion(db, exigir_rol=False):
        _exigir_propietario(db, actor_id, familia_id).FamiliaEstado = "I"


def reactivar_familia(db: Session, actor_id: int, familia_id: int) -> None:
    with _transaccion(db, exigir_rol=False):
        _exigir_propietario(db, actor_id, familia_id).FamiliaEstado = "A"


def _vincular(db: Session, familia: Familia, usuario_id: int, rol: str) -> None:
    if familia.FamiliaEsPersonal:
        raise ServiceError("Esta familia es personal: no admite más miembros.")
    m = _membresia(db, usuario_id, familia.FamiliaId)
    if m is None:
        db.add(FamiliaMiembro(FamiliaId=familia.FamiliaId, UsuarioMiembroFamiliaId=usuario_id, RolFamilia=_rol(rol),
                              FamiliaMiembroEstado="A"))
    elif m.FamiliaMiembroEstado == "A":
        raise ServiceError("Esa persona ya pertenece a la familia.")
    else:  # ya había pertenecido: se reactiva su membresía
        m.FamiliaMiembroEstado, m.RolFamilia = "A", _rol(rol)


def crear_usuario(db: Session, actor_id: int, familia_id: int, nombre: str, user: str, clave: str,
                  rol: str = ROL_MIEMBRO, email: Optional[str] = None) -> Usuario:
    """Crea el usuario y lo agrega a la familia. `clave` es inicial: la persona debe cambiarla al entrar."""
    with _transaccion(db, exigir_rol=False):
        familia = _exigir_puede_invitar(db, actor_id, familia_id)
        u = Usuario(UsuarioUser=_validar_user(db, user),
                    UsuarioNombre=_texto(nombre, "Nombre", 150, obligatorio=True),
                    UsuarioEmail=_validar_email(email), UsuarioClave=_hash_clave(clave), UsuarioEstado="A",
                    UsuarioInvitadoPorId=actor_id)
        db.add(u)
        db.flush()
        _vincular(db, familia, u.UsuarioId, rol)
    return u


def agregar_miembro(db: Session, actor_id: int, familia_id: int, user: str, rol: str = ROL_MIEMBRO) -> None:
    """Agrega a la familia a alguien que ya tiene usuario."""
    with _transaccion(db, exigir_rol=False):
        familia = _exigir_puede_invitar(db, actor_id, familia_id)
        u = _buscar_usuario(db, user)
        if u is None or u.UsuarioEstado != "A":
            raise ServiceError("No hay ningún usuario activo con ese nombre de usuario.")
        _vincular(db, familia, u.UsuarioId, rol)


# Invitaciones: enlace o QR de un solo uso. En la BD solo queda el hash del token, así que el enlace se ve al crearla.
INVITACION_DIAS = 7
# Quien tenga el enlace puede usarlo: no da permisos de administrador (se pueden dar después, en Opciones).
ROLES_INVITACION = (ROL_MIEMBRO, ROL_LECTURA)


@dataclass(frozen=True)
class InvitacionVista:
    invitacion_id: int
    familia_id: int
    familia: str
    rol: str
    invita: str
    para: Optional[str]
    vence: datetime


def _hash_token(token: Optional[str]) -> str:
    return hashlib.sha256((token or "").encode()).hexdigest()


def crear_invitacion(db: Session, actor_id: int, familia_id: int, rol: str = ROL_MIEMBRO,
                     para: Optional[str] = None) -> str:
    """Crea la invitación y devuelve su token, que no se puede volver a consultar."""
    token = secrets.token_urlsafe(24)
    with _transaccion(db, exigir_rol=False):
        familia = _exigir_puede_invitar(db, actor_id, familia_id)
        if familia.FamiliaEsPersonal:
            raise ServiceError("Esta familia es personal: no admite más miembros.")
        if rol not in ROLES_INVITACION:
            raise ServiceError("Una invitación no puede dar el rol de administrador.")
        db.add(FamiliaInvitacion(FamiliaId=familia_id, InvitacionToken=_hash_token(token), RolFamilia=rol,
                                 InvitacionPara=_texto(para, "Para quién es", 150), InvitacionEstado="P",
                                 InvitacionFechaVence=datetime.now() + timedelta(days=INVITACION_DIAS),
                                 InvitacionUsuCrea=actor_id))
    return token


def _invitaciones_vigentes(db: Session, *filtros) -> list[InvitacionVista]:
    """Pendientes y sin vencer, de familias activas y creadas por quien sigue siendo su propietario (y administrador,
    con su usuario activo): todo va en la misma consulta, sin pedir el rol invitación por invitación."""
    filas = db.execute(
        select(FamiliaInvitacion, Familia.FamiliaNombre, Usuario.UsuarioNombre)
        .join(Familia, Familia.FamiliaId == FamiliaInvitacion.FamiliaId)
        .join(Usuario, Usuario.UsuarioId == FamiliaInvitacion.InvitacionUsuCrea)
        .join(FamiliaMiembro, and_(FamiliaMiembro.FamiliaId == FamiliaInvitacion.FamiliaId,
                                   FamiliaMiembro.UsuarioMiembroFamiliaId == FamiliaInvitacion.InvitacionUsuCrea))
        .where(FamiliaInvitacion.InvitacionEstado == "P", FamiliaInvitacion.InvitacionFechaVence > datetime.now(),
               Familia.UsuarioId == FamiliaInvitacion.InvitacionUsuCrea, Familia.FamiliaEstado == "A",
               Usuario.UsuarioEstado == "A", FamiliaMiembro.FamiliaMiembroEstado == "A",
               FamiliaMiembro.RolFamilia == ROL_ADMIN, *filtros)
        .order_by(FamiliaInvitacion.InvitacionId.desc())).all()
    return [InvitacionVista(i.InvitacionId, i.FamiliaId, familia, i.RolFamilia, invita, i.InvitacionPara,
                            i.InvitacionFechaVence) for i, familia, invita in filas]


def listar_invitaciones(db: Session, actor_id: int, familia_id: int) -> list[InvitacionVista]:
    _exigir_puede_invitar(db, actor_id, familia_id, rol_para_mostrar)
    return _invitaciones_vigentes(db, FamiliaInvitacion.FamiliaId == familia_id)


def anular_invitacion(db: Session, actor_id: int, familia_id: int, invitacion_id: int) -> None:
    with _transaccion(db, exigir_rol=False):
        _exigir_puede_invitar(db, actor_id, familia_id)
        i = db.get(FamiliaInvitacion, invitacion_id)
        if i is None or i.FamiliaId != familia_id or i.InvitacionEstado != "P":
            raise ServiceError("Esa invitación ya no está pendiente.")
        i.InvitacionEstado = "I"


def leer_invitacion(db: Session, token: Optional[str]) -> InvitacionVista:
    vigentes = _invitaciones_vigentes(db, FamiliaInvitacion.InvitacionToken == _hash_token(token))
    if not vigentes:
        raise ServiceError("La invitación no es válida: venció, se anuló o ya se usó. Pide otra.")
    return vigentes[0]


def _usar_invitacion(db: Session, token: str, usuario_id: int) -> InvitacionVista:
    """Gasta la invitación y vincula al usuario. Va dentro de la transacción de quien llama."""
    inv = leer_invitacion(db, token)
    # La condición va en el propio UPDATE: si dos personas abren el mismo enlace a la vez, solo entra una.
    usada = db.execute(update(FamiliaInvitacion).where(
        FamiliaInvitacion.InvitacionId == inv.invitacion_id, FamiliaInvitacion.InvitacionEstado == "P"
    ).values(InvitacionEstado="A", InvitacionUsuAcepta=usuario_id, InvitacionFechaAcepta=datetime.now()))
    if usada.rowcount != 1:
        raise ServiceError("La invitación ya se usó. Pide otra.")
    _vincular(db, db.get(Familia, inv.familia_id), usuario_id, inv.rol)
    return inv


def aceptar_invitacion(db: Session, usuario_id: int, token: str) -> InvitacionVista:
    """Une a la familia a alguien que ya tiene usuario."""
    with _transaccion(db, exigir_rol=False):
        _usuario_activo(db, usuario_id)
        return _usar_invitacion(db, token, usuario_id)


def validar_usuario_invitado(db: Session, token: str, nombre: str, user: str) -> None:
    """Primer paso del registro: comprueba los datos antes de pedir la contraseña."""
    leer_invitacion(db, token)
    _texto(nombre, "Tu nombre", 150, obligatorio=True)
    _validar_user(db, user)


def registrar_invitado(db: Session, token: str, nombre: str, user: str, clave: str) -> Usuario:
    """Crea el usuario de la persona invitada, con la contraseña que eligió, y lo une a la familia."""
    with _transaccion(db, exigir_rol=False):
        inv = leer_invitacion(db, token)  # antes de crear nada: sin invitación vigente no hay registro
        u = Usuario(UsuarioUser=_validar_user(db, user),
                    UsuarioNombre=_texto(nombre, "Tu nombre", 150, obligatorio=True),
                    UsuarioClave=_hash_clave(clave), UsuarioClaveFecha=datetime.now(), UsuarioEstado="A",
                    UsuarioInvitadoPorId=db.get(FamiliaInvitacion, inv.invitacion_id).InvitacionUsuCrea)
        db.add(u)
        db.flush()
        _usar_invitacion(db, token, u.UsuarioId)
    return u


def cambiar_rol_miembro(db: Session, actor_id: int, familia_id: int, usuario_id: int, rol: str) -> None:
    with _transaccion(db, exigir_rol=False):
        familia = _exigir_admin(db, actor_id, familia_id)
        _miembro_editable(db, familia, usuario_id).RolFamilia = _rol(rol)


def quitar_miembro(db: Session, actor_id: int, familia_id: int, usuario_id: int) -> None:
    """Un administrador quita a alguien, o la persona sale por su cuenta. Lo que registró se conserva."""
    with _transaccion(db, exigir_rol=False):
        if actor_id == usuario_id and rol_en_familia(db, actor_id, familia_id) is not None:
            familia = db.get(Familia, familia_id)
        else:
            familia = _exigir_admin(db, actor_id, familia_id)
        _miembro_editable(db, familia, usuario_id).FamiliaMiembroEstado = "I"


def transferir_familia(db: Session, actor_id: int, familia_id: int, usuario_id: int) -> None:
    """Cambia el propietario. El anterior sigue en la familia como administrador."""
    with _transaccion(db, exigir_rol=False):
        familia = _exigir_propietario(db, actor_id, familia_id)
        miembro = _miembro_editable(db, familia, usuario_id)
        _usuario_activo(db, usuario_id)
        _validar_nombre_familia(db, usuario_id, familia.FamiliaNombre, familia_id)
        miembro.RolFamilia = ROL_ADMIN
        familia.UsuarioId = usuario_id


def puede_administrar_usuario(db: Session, actor_id: int, usuario_id: int) -> bool:
    """¿Puede `actor_id` restablecer la contraseña de otro usuario o desactivarlo?

    El administrador de la app (usuario 1) puede con todos. El de una familia, solo si administra TODAS las
    familias de esa persona: si no, al cambiarle la contraseña entraría a familias ajenas.
    """
    if actor_id == usuario_id or usuario_id == DEFAULT_USUARIO_ID or obtener_usuario_activo(db, actor_id) is None:
        return False
    if actor_id == DEFAULT_USUARIO_ID:
        return True
    # Una fila por familia de esa persona, con el rol de `actor_id` en ella (None si no pertenece o está archivada).
    actor = aliased(FamiliaMiembro)
    roles = db.scalars(
        select(actor.RolFamilia).select_from(FamiliaMiembro)
        .join(Familia, Familia.FamiliaId == FamiliaMiembro.FamiliaId)
        .outerjoin(actor, and_(actor.FamiliaId == FamiliaMiembro.FamiliaId, actor.UsuarioMiembroFamiliaId == actor_id,
                               actor.FamiliaMiembroEstado == "A", Familia.FamiliaEstado == "A"))
        .where(FamiliaMiembro.UsuarioMiembroFamiliaId == usuario_id, FamiliaMiembro.FamiliaMiembroEstado == "A")).all()
    return bool(roles) and all(r == ROL_ADMIN for r in roles)


def _usuario_administrable(db: Session, actor_id: int, usuario_id: int) -> Usuario:
    if not puede_administrar_usuario(db, actor_id, usuario_id):
        raise ServiceError("No tienes permiso para administrar la cuenta de esa persona.")
    u = db.get(Usuario, usuario_id)
    if u is None:
        raise ServiceError("El usuario no existe.")
    return u


def restablecer_clave(db: Session, actor_id: int, usuario_id: int, nueva: str) -> None:
    """Contraseña temporal: la persona debe cambiarla al entrar."""
    with _transaccion(db, exigir_rol=False):
        u = _usuario_administrable(db, actor_id, usuario_id)
        u.UsuarioClave, u.UsuarioClaveFecha = _hash_clave(nueva), None
        u.UsuarioSesionVersion = (u.UsuarioSesionVersion or 0) + 1  # saca a quien siga dentro con la anterior
        _cerrar_solicitudes(db, usuario_id)
    _olvidar_fallos_login(u)  # con la contraseña temporal puede entrar ya


def cambiar_estado_usuario(db: Session, actor_id: int, usuario_id: int, activo: bool) -> None:
    """Desactivado, el usuario no puede entrar a ninguna familia. Lo que registró se conserva."""
    with _transaccion(db, exigir_rol=False):
        u = _usuario_administrable(db, actor_id, usuario_id)
        if not activo:
            # Una familia compartida no puede quedar con un propietario que no entra.
            for familia in db.scalars(select(Familia).where(Familia.UsuarioId == usuario_id,
                                                            Familia.FamiliaEstado == "A",
                                                            Familia.FamiliaEsPersonal.is_(False))):
                if len(listar_miembros(db, familia.FamiliaId)) > 1:
                    raise ServiceError(f"{u.UsuarioNombre} es propietario de '{familia.FamiliaNombre}'. "
                                       "Primero debe transferir la propiedad.")
        u.UsuarioEstado = "A" if activo else "I"


# ---------------------------------------------------------------------------
# Administrador de usuarios (solo el administrador de la app, usuario 1)
# ---------------------------------------------------------------------------
# Sin letras ni números que se confundan al dictarla o copiarla a mano (0/O, 1/l/I).
_ALFABETO_TEMPORAL = "abcdefghjkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789"


@dataclass(frozen=True)
class RolFamiliaVista:
    """Una familia activa de un usuario y el rol que tiene en ella."""
    familia_id: int
    nombre: str
    rol: str
    es_propietario: bool  # siempre es administrador: su rol no se cambia


@dataclass(frozen=True)
class UsuarioAdminVista:
    usuario_id: int
    nombre: str
    user: str
    email: Optional[str]
    activo: bool
    es_admin_app: bool
    sin_clave: bool  # nunca definió contraseña (solo el administrador antes del primer uso)
    clave_temporal: bool  # la puso un administrador: debe cambiarla al entrar
    clave_vence: Optional[date]
    codigo_vence: Optional[date]  # None = no tiene código
    pendiente: bool  # al entrar, la app le pedirá renovar contraseña o código
    recuperacion_bloqueada: bool
    familias: tuple[RolFamiliaVista, ...]
    creado: datetime
    pidio_ayuda: bool = False  # tiene una solicitud de ayuda con la contraseña sin atender
    invitado_por: Optional[str] = None  # nombre de quien lo trajo a la app (Usuario.UsuarioInvitadoPorId)
    login_bloqueado: bool = False  # agotó los intentos de iniciar sesión
    ultima_conexion: Optional[datetime] = None  # última actividad (hora del servidor); None = sin registro


def es_admin_app(db: Session, usuario_id: Optional[int]) -> bool:
    return usuario_id == DEFAULT_USUARIO_ID and obtener_usuario_activo(db, usuario_id) is not None


def _exigir_admin_app(db: Session, actor_id: int) -> None:
    if not es_admin_app(db, actor_id):
        raise ServiceError("Solo el administrador de la app puede hacer esto.")


def recuperacion_bloqueada(user: Optional[str]) -> bool:
    """¿Agotó los intentos de «¿Olvidaste tu clave?» en los últimos RECUPERAR_BLOQUEO_MIN minutos?"""
    return _bloqueado(_fallos_recuperar, user, RECUPERAR_INTENTOS, RECUPERAR_BLOQUEO_MIN)


def login_bloqueado(u: Usuario) -> bool:
    """¿Agotó los intentos de entrar, con su usuario o con su correo, en los últimos LOGIN_BLOQUEO_MIN minutos?"""
    return any(_bloqueado(_fallos_login, nombre, LOGIN_INTENTOS, LOGIN_BLOQUEO_MIN)
               for nombre in (u.UsuarioUser, u.UsuarioEmail) if nombre)


def listar_usuarios_admin(db: Session, actor_id: int, hoy: Optional[date] = None) -> list[UsuarioAdminVista]:
    """Todos los usuarios de la app con el estado de su contraseña y su código. Activos primero, por nombre.

    Una sola consulta con sus familias y sus solicitudes de ayuda: después, `listar_solicitudes_clave` no consulta en
    esta sesión. Cada usuario llega una vez por familia y solicitud; los diccionarios quitan lo repetido."""
    _exigir_admin_app(db, actor_id)
    usuarios: dict[int, Usuario] = {}
    familias: dict[int, dict[int, RolFamiliaVista]] = {}
    solicitudes: dict[int, tuple[Notificacion, Usuario]] = {}
    ultimas: dict[int, Optional[datetime]] = {}
    for u, rol, fid, nombre, dueno, aviso, ultima in db.execute(
            select(Usuario, FamiliaMiembro.RolFamilia, Familia.FamiliaId, Familia.FamiliaNombre, Familia.UsuarioId,
                   Notificacion, _ultima_conexion())
            .outerjoin(FamiliaMiembro, and_(FamiliaMiembro.UsuarioMiembroFamiliaId == Usuario.UsuarioId,
                                            FamiliaMiembro.FamiliaMiembroEstado == "A"))
            .outerjoin(Familia, and_(Familia.FamiliaId == FamiliaMiembro.FamiliaId, Familia.FamiliaEstado == "A"))
            .outerjoin(Notificacion, and_(Notificacion.NotificacionRefId == Usuario.UsuarioId, *_es_solicitud()))
            .order_by(Usuario.UsuarioId, FamiliaMiembro.FamiliaMiembroId)):
        usuarios[u.UsuarioId], ultimas[u.UsuarioId] = u, ultima
        if fid is not None:
            familias.setdefault(u.UsuarioId, {})[fid] = RolFamiliaVista(fid, nombre, rol, u.UsuarioId == dueno)
        if aviso is not None:
            solicitudes[aviso.NotificacionId] = (aviso, u)
    con_solicitud = {v.usuario_id for v in _recordar_solicitudes(db, solicitudes.values())}
    nombres = {uid: u.UsuarioNombre for uid, u in usuarios.items()}
    vistas = []
    for u in usuarios.values():
        estado = estado_seguridad(u, hoy)
        vistas.append(UsuarioAdminVista(
            u.UsuarioId, u.UsuarioNombre, u.UsuarioUser, u.UsuarioEmail, u.UsuarioEstado == "A",
            u.UsuarioId == DEFAULT_USUARIO_ID, not u.UsuarioClave, bool(u.UsuarioClave) and u.UsuarioClaveFecha is None,
            estado.clave_vence, estado.codigo_vence, estado.pendiente, recuperacion_bloqueada(u.UsuarioUser),
            tuple(sorted(familias.get(u.UsuarioId, {}).values(), key=lambda f: clave_alfabetica(f.nombre))),
            u.UsuarioFechaCrea, u.UsuarioId in con_solicitud, nombres.get(u.UsuarioInvitadoPorId), login_bloqueado(u),
            ultimas[u.UsuarioId]))
    return sorted(vistas, key=lambda v: (not v.activo, not v.es_admin_app, clave_alfabetica(v.nombre)))


# ---------------------------------------------------------------------------
# Uso de la app: última conexión y opciones más usadas (solo el administrador de la app)
# ---------------------------------------------------------------------------
USO_INACTIVIDAD = timedelta(minutes=30)  # sin actividad por más tiempo, lo siguiente es otra conexión
PERIODOS_USO = {7: "Últimos 7 días", 30: "Últimos 30 días", 90: "Últimos 90 días"}


def _ultima_conexion():
    """Columna con la última actividad de cada `Usuario` de la consulta."""
    return (select(func.max(UsoVisita.VisitaUltima)).where(UsoVisita.UsuarioId == Usuario.UsuarioId)
            .correlate(Usuario).scalar_subquery())


def registrar_visita(db: Session, usuario_id: int, opcion: str, inicio: datetime, entrada: bool, movil: bool) -> None:
    """Anota que la persona abrió una opción del menú. No es un dato de la familia: también con rol de solo lectura."""
    with _transaccion(db, exigir_rol=False):
        db.add(UsoVisita(UsuarioId=usuario_id, VisitaOpcion=opcion[:50], VisitaInicio=inicio, VisitaUltima=inicio,
                         VisitaEntrada=entrada, VisitaMovil=movil))


def prolongar_visita(db: Session, usuario_id: int, inicio: datetime, ultima: datetime) -> None:
    """La persona sigue en la opción que abrió en `inicio`."""
    with _transaccion(db, exigir_rol=False):
        db.execute(update(UsoVisita).where(UsoVisita.UsuarioId == usuario_id, UsoVisita.VisitaInicio == inicio)
                   .values(VisitaUltima=ultima))


@dataclass
class UsoOpcion:
    nombre: str
    veces: int = 0  # veces que alguien la eligió (sin contar cuando la app la muestra sola al entrar)
    tiempo: timedelta = timedelta()
    personas: int = 0
    ultima: Optional[datetime] = None  # hora de la familia activa


@dataclass
class UsoPersona:
    usuario_id: int
    nombre: str
    activo: bool
    ultima: Optional[datetime]  # última conexión de siempre, no solo del periodo; hora de la familia activa
    conexiones: int = 0
    dias: int = 0
    tiempo: timedelta = timedelta()
    favorita: Optional[str] = None


@dataclass
class UsoApp:
    desde: date
    hasta: date
    medido_desde: Optional[date]  # primera visita registrada; None = aún no hay
    opciones: list[UsoOpcion]  # las del menú, de la más a la menos abierta
    personas: list[UsoPersona]  # la conexión más reciente primero
    por_dia: dict[date, int]  # conexiones de cada día del periodo
    por_hora: dict[tuple[int, int], int]  # (día de la semana, hora) -> opciones abiertas
    conexiones: int
    conexiones_movil: int
    duracion_media: timedelta
    registros: list[tuple[str, int]]  # qué se guardó en el periodo, de más a menos


def _contar_registros(db: Session, desde: datetime) -> list[tuple[int, str, datetime]]:
    """(usuario, qué registró, cuándo) desde `desde`. Sin lo que crea la app: copias en cuentas compartidas, movimientos
    de recurrentes y espejos de transferencias."""
    fuentes = (
        ("Movimientos", Movimiento.MovimientoUsuCrea, Movimiento.MovimientoFechaCrea,
         (Movimiento.MovimientoOrigenId.is_(None), Movimiento.MovimientoRecurrenteId.is_(None),
          Movimiento.TransferenciaId.is_(None))),
        ("Transferencias", Transferencia.TransferenciaUsuCrea, Transferencia.TransferenciaFechaCrea, ()),
        ("Recetas", Receta.RecetaUsuCrea, Receta.RecetaFechaCrea, ()),
        ("Comidas del menú", MenuDia.MenuDiaUsuCrea, MenuDia.MenuDiaFechaCrea, ()),
        ("Listas de compras", ListaCompra.ListaCompraUsuCrea, ListaCompra.ListaCompraFechaCrea, ()),
        ("Notas y eventos", CalendarioNota.CalendarioNotaUsuCrea, CalendarioNota.CalendarioNotaFechaCrea, ()),
    )
    return [tuple(f) for f in db.execute(union_all(*(
        select(usuario.label("usuario"), literal(nombre).label("tipo"), fecha.label("fecha"))
        .where(fecha >= desde, usuario.is_not(None), *filtros) for nombre, usuario, fecha, filtros in fuentes)))]


def _usuarios_uso(db: Session) -> list[tuple]:
    """(id, nombre, estado, última y primera conexión) de todos los usuarios: una consulta por sesión."""
    memoria = _memoria(db)
    if "usuarios_uso" not in memoria:
        primera = (select(func.min(UsoVisita.VisitaInicio)).where(UsoVisita.UsuarioId == Usuario.UsuarioId)
                   .correlate(Usuario).scalar_subquery())
        memoria["usuarios_uso"] = [tuple(f) for f in db.execute(select(
            Usuario.UsuarioId, Usuario.UsuarioNombre, Usuario.UsuarioEstado, _ultima_conexion(), primera))]
    return memoria["usuarios_uso"]


def nombres_usuarios(db: Session, actor_id: int) -> dict[int, str]:
    """Todos los usuarios de la app, en orden alfabético, para el filtro de «Uso de la App»."""
    _exigir_admin_app(db, actor_id)
    return {f[0]: f[1] for f in sorted(_usuarios_uso(db), key=lambda f: clave_alfabetica(f[1]))}


def analizar_uso(db: Session, actor_id: int, opciones: Iterable[str], dias: int = 30,
                 usuarios: Optional[Callable[[int], bool]] = None) -> UsoApp:
    """Uso de la app en los últimos `dias` (contando hoy), en tres consultas. `opciones`: las del menú que se comparan;
    las demás (Administrador) solo cuentan como conexión. `usuarios`: a quiénes incluir (None = todos).

    Conexión: visitas seguidas de una persona sin más de USO_INACTIVIDAD entre ellas, en cualquier equipo. El tiempo en
    una opción va hasta la siguiente que abrió en la misma conexión; en la última, hasta su última actividad."""
    _exigir_admin_app(db, actor_id)
    incluir = usuarios or (lambda _: True)
    hasta = reloj.hoy()
    desde = hasta - timedelta(days=dias - 1)
    corte = datetime.now() - timedelta(days=dias + 1)  # un día de más: el servidor puede estar en otra zona horaria

    personas: dict[int, UsoPersona] = {}
    primeras = []
    for uid, nombre, estado, ultima, inicio in _usuarios_uso(db):
        if inicio:
            primeras.append(reloj.de_servidor(inicio).date())
        if incluir(uid):
            personas[uid] = UsoPersona(uid, nombre, estado == "A", reloj.de_servidor(ultima) if ultima else None)

    por_opcion = {o: UsoOpcion(o) for o in opciones}
    quienes: dict[str, set[int]] = {}
    veces: dict[int, dict[str, int]] = {}
    dias_persona: dict[int, set[date]] = {}
    por_dia = {desde + timedelta(days=i): 0 for i in range(dias)}
    por_hora: dict[tuple[int, int], int] = {}
    total = movil = 0
    duracion = timedelta()
    filas = [f for f in db.execute(
        select(UsoVisita.UsuarioId, UsoVisita.VisitaOpcion, UsoVisita.VisitaInicio, UsoVisita.VisitaUltima,
               UsoVisita.VisitaEntrada, UsoVisita.VisitaMovil)
        .where(UsoVisita.VisitaInicio >= corte)
        .order_by(UsoVisita.UsuarioId, UsoVisita.VisitaInicio, UsoVisita.UsoVisitaId)) if f.UsuarioId in personas]
    fin_anterior: dict[int, datetime] = {}  # última actividad de la conexión en curso de cada persona
    for i, f in enumerate(filas):
        uid, persona = f.UsuarioId, personas[f.UsuarioId]
        siguiente = filas[i + 1] if i + 1 < len(filas) and filas[i + 1].UsuarioId == uid else None
        fin = max(f.VisitaUltima, f.VisitaInicio)
        if siguiente is not None and siguiente.VisitaInicio - fin <= USO_INACTIVIDAD:
            fin = siguiente.VisitaInicio
        nueva = uid not in fin_anterior or f.VisitaInicio - fin_anterior[uid] > USO_INACTIVIDAD
        fin_anterior[uid] = fin
        local = reloj.de_servidor(f.VisitaInicio)
        if not desde <= local.date() <= hasta:
            continue
        tiempo = fin - f.VisitaInicio
        duracion += tiempo
        persona.tiempo += tiempo
        dias_persona.setdefault(uid, set()).add(local.date())
        if nueva:
            total += 1
            movil += bool(f.VisitaMovil)
            persona.conexiones += 1
            por_dia[local.date()] += 1
        clave = (local.weekday(), local.hour)
        por_hora[clave] = por_hora.get(clave, 0) + 1
        opcion = por_opcion.get(f.VisitaOpcion)
        if opcion is None:
            continue
        opcion.tiempo += tiempo
        opcion.ultima = max(opcion.ultima or local, local)
        if not f.VisitaEntrada:
            opcion.veces += 1
            quienes.setdefault(opcion.nombre, set()).add(uid)
            cuenta = veces.setdefault(uid, {})
            cuenta[opcion.nombre] = cuenta.get(opcion.nombre, 0) + 1
    for nombre, uids in quienes.items():
        por_opcion[nombre].personas = len(uids)
    for uid, p in personas.items():
        p.dias = len(dias_persona.get(uid, ()))
        p.favorita = max(veces[uid], key=veces[uid].get) if uid in veces else None

    registros: dict[str, int] = {}
    for uid, tipo, fecha in _contar_registros(db, corte):
        if uid in personas and desde <= reloj.de_servidor(fecha).date() <= hasta:
            registros[tipo] = registros.get(tipo, 0) + 1
    return UsoApp(
        desde, hasta, min(primeras, default=None),
        sorted(por_opcion.values(), key=lambda o: (-o.veces, -o.tiempo, clave_alfabetica(o.nombre))),
        sorted(personas.values(), key=lambda p: (p.ultima is None, -(p.ultima.timestamp() if p.ultima else 0),
                                                 clave_alfabetica(p.nombre))),
        por_dia, por_hora, total, movil, duracion / total if total else timedelta(),
        sorted(registros.items(), key=lambda r: -r[1]))


def cambiar_roles_usuario(db: Session, actor_id: int, usuario_id: int, roles: dict[int, str]) -> None:
    """El administrador de la app cambia el rol de una persona en una o varias familias ({familia_id: rol}), aunque
    él no pertenezca a ellas. Todo o nada. El propietario de una familia siempre es su administrador."""
    with _transaccion(db, exigir_rol=False):
        _exigir_admin_app(db, actor_id)
        _usuario_administrable(db, actor_id, usuario_id)
        for familia_id, rol in roles.items():
            familia = db.get(Familia, familia_id)
            if familia is None or familia.FamiliaEstado != "A":
                raise ServiceError("Esa familia ya no está activa.")
            _miembro_editable(db, familia, usuario_id).RolFamilia = _rol(rol)


def generar_clave_temporal(largo: int = 12) -> str:
    return "".join(secrets.choice(_ALFABETO_TEMPORAL) for _ in range(max(largo, CLAVE_MINIMA)))


def restablecer_clave_generada(db: Session, actor_id: int, usuario_id: int) -> str:
    """Asigna una contraseña temporal al azar y la devuelve: solo se conoce en este momento."""
    clave = generar_clave_temporal()
    restablecer_clave(db, actor_id, usuario_id, clave)
    return clave


def familias_para_nuevo_usuario(db: Session, actor_id: int) -> list[FamiliaVista]:
    """Familias a las que el administrador de la app puede sumar a un usuario nuevo: aquellas de las que
    es propietario y admiten miembros (no personales)."""
    _exigir_admin_app(db, actor_id)
    return [f for f in listar_familias(db, actor_id) if f.es_propietario and not f.es_personal]


def crear_usuario_admin(db: Session, actor_id: int, nombre: str, user: str, email: Optional[str] = None,
                        clave: Optional[str] = None, familia_id: Optional[int] = None,
                        rol: str = ROL_MIEMBRO) -> tuple[Usuario, Optional[str]]:
    """El administrador de la app crea un usuario, con o sin familia (sin familia, al entrar crea la suya o
    usa una invitación). La contraseña es temporal: sin `clave` se genera una al azar, que se devuelve para
    mostrarla una sola vez. Queda registrado como invitado por el administrador."""
    generada = None if clave else generar_clave_temporal()
    with _transaccion(db, exigir_rol=False):
        _exigir_admin_app(db, actor_id)
        familia = _exigir_puede_invitar(db, actor_id, familia_id) if familia_id is not None else None
        u = Usuario(UsuarioUser=_validar_user(db, user),
                    UsuarioNombre=_texto(nombre, "Nombre", 150, obligatorio=True),
                    UsuarioEmail=_validar_email(email), UsuarioClave=_hash_clave(clave or generada),
                    UsuarioClaveFecha=None, UsuarioEstado="A", UsuarioInvitadoPorId=actor_id)
        db.add(u)
        db.flush()
        if familia is not None:
            _vincular(db, familia, u.UsuarioId, rol)
    return u, generada


def forzar_cambio_clave(db: Session, actor_id: int, usuario_id: int) -> None:
    """La persona debe elegir otra contraseña al entrar (sigue entrando con la actual)."""
    with _transaccion(db, exigir_rol=False):
        u = _usuario_administrable(db, actor_id, usuario_id)
        if not u.UsuarioClave:
            raise ServiceError(f"{u.UsuarioNombre} aún no tiene contraseña.")
        u.UsuarioClaveFecha = None


def anular_codigo_recuperacion(db: Session, actor_id: int, usuario_id: int) -> None:
    """El código deja de servir y la app pide crear otro al entrar. Útil si alguien más lo conoce."""
    with _transaccion(db, exigir_rol=False):
        u = _usuario_administrable(db, actor_id, usuario_id)
        if not u.UsuarioCodigo:
            raise ServiceError(f"{u.UsuarioNombre} no tiene código de recuperación.")
        u.UsuarioCodigo = u.UsuarioCodigoFecha = None


# Solicitudes de ayuda con la contraseña: quien no tiene código la pide desde «Recuperar acceso» sin iniciar sesión.
# Se guardan en Notificacion para el administrador de la app; se cierran (leída) al cambiar la contraseña o al
# descartarlas. Límites en memoria, para que nadie llene la lista.
TIPO_AYUDA_CLAVE = "AYUDA_CLAVE"
AYUDA_POR_USUARIO = 3  # por nombre escrito, en AYUDA_VENTANA_MIN
AYUDA_TOTAL = 30  # entre todos, en AYUDA_VENTANA_MIN
AYUDA_VENTANA_MIN = 60
_envios_ayuda: list[tuple[float, str]] = []


@dataclass(frozen=True)
class SolicitudClaveVista:
    solicitud_id: int
    usuario_id: int
    nombre: str
    user: str
    activo: bool
    nota: Optional[str]
    fecha: datetime


def _es_solicitud() -> tuple:
    """Condiciones de una solicitud de ayuda sin atender."""
    return (Notificacion.NotificacionTipo == TIPO_AYUDA_CLAVE, Notificacion.NotificacionRefTabla == "Usuario",
            Notificacion.NotificacionLeida.is_(False))


def _recordar_solicitudes(db: Session, filas) -> list[SolicitudClaveVista]:
    """Guarda en la sesión las solicitudes ya consultadas (`filas`: aviso y usuario), la más reciente primero."""
    vistas = [SolicitudClaveVista(n.NotificacionId, u.UsuarioId, u.UsuarioNombre, u.UsuarioUser, u.UsuarioEstado == "A",
                                  n.NotificacionMensaje, n.NotificacionFecha) for n, u in filas]
    _memoria(db)["solicitudes"] = sorted(vistas, key=lambda v: v.fecha, reverse=True)
    return list(_memoria(db)["solicitudes"])


def _solicitudes_pendientes(db: Session) -> list[SolicitudClaveVista]:
    memoria = _memoria(db)
    if "solicitudes" in memoria:
        return list(memoria["solicitudes"])
    return _recordar_solicitudes(db, db.execute(
        select(Notificacion, Usuario).join(Usuario, Usuario.UsuarioId == Notificacion.NotificacionRefId)
        .where(*_es_solicitud())).all())


def _cerrar_solicitudes(db: Session, usuario_id: int) -> None:
    """Marca atendidas las solicitudes del usuario. Va dentro de la transacción de quien llama."""
    db.execute(update(Notificacion).where(
        Notificacion.NotificacionTipo == TIPO_AYUDA_CLAVE, Notificacion.NotificacionRefTabla == "Usuario",
        Notificacion.NotificacionRefId == usuario_id, Notificacion.NotificacionLeida.is_(False)
    ).values(NotificacionLeida=True))


def solicitar_ayuda_clave(db: Session, user: str, nota: Optional[str] = None) -> None:
    """Pide al administrador de la app una contraseña temporal. No dice si el usuario existe: con uno que no
    existe, está desactivado o es el propio administrador, no guarda nada y responde igual."""
    nombre = (user or "").strip().lower()
    if not nombre:
        raise ServiceError("Escribe tu nombre de usuario.")
    nota = _texto(nota, "Mensaje", 500)
    ahora = time.monotonic()
    with _fallos_lock:
        _envios_ayuda[:] = [(t, n) for t, n in _envios_ayuda if ahora - t < AYUDA_VENTANA_MIN * 60]
        if len(_envios_ayuda) >= AYUDA_TOTAL or sum(n == nombre for _, n in _envios_ayuda) >= AYUDA_POR_USUARIO:
            raise ServiceError("Ya se enviaron varias solicitudes. Espera un rato antes de volver a intentarlo.")
        _envios_ayuda.append((ahora, nombre))
    u = _buscar_usuario(db, nombre)
    if u is None or u.UsuarioEstado != "A" or u.UsuarioId == DEFAULT_USUARIO_ID:
        return
    with _transaccion(db, exigir_rol=False):
        previa = db.scalars(select(Notificacion).where(
            Notificacion.NotificacionTipo == TIPO_AYUDA_CLAVE, Notificacion.NotificacionRefTabla == "Usuario",
            Notificacion.NotificacionRefId == u.UsuarioId, Notificacion.NotificacionLeida.is_(False))).first()
        if previa is not None:  # una sola pendiente por persona: se actualiza
            previa.NotificacionFecha, previa.NotificacionMensaje = datetime.now(), nota or previa.NotificacionMensaje
            return
        db.add(Notificacion(UsuarioId=DEFAULT_USUARIO_ID, NotificacionTipo=TIPO_AYUDA_CLAVE,
                            NotificacionTitulo=f"{u.UsuarioNombre} pide ayuda con su contraseña"[:150],
                            NotificacionMensaje=nota, NotificacionLeida=False,
                            NotificacionRefTabla="Usuario", NotificacionRefId=u.UsuarioId))


def listar_solicitudes_clave(db: Session, actor_id: int) -> list[SolicitudClaveVista]:
    _exigir_admin_app(db, actor_id)
    return _solicitudes_pendientes(db)


def descartar_solicitud_clave(db: Session, actor_id: int, solicitud_id: int) -> None:
    with _transaccion(db, exigir_rol=False):
        _exigir_admin_app(db, actor_id)
        n = db.get(Notificacion, solicitud_id)
        if n is None or n.NotificacionTipo != TIPO_AYUDA_CLAVE or n.NotificacionLeida:
            raise ServiceError("Esa solicitud ya no está pendiente.")
        n.NotificacionLeida = True


def desbloquear_intentos(db: Session, actor_id: int, usuario_id: int) -> None:
    """Borra los intentos fallidos de entrar y de recuperar la contraseña, para que pueda volver a probar ya."""
    u = _usuario_administrable(db, actor_id, usuario_id)
    with _fallos_lock:
        _fallos_recuperar.pop(u.UsuarioUser.strip().lower(), None)
    _olvidar_fallos_login(u)


# ---------------------------------------------------------------------------
# Recálculo de costos
# ---------------------------------------------------------------------------
def calcular_costo_receta(db: Session, receta_id: int) -> Decimal:
    """SUM(RecetaArticuloCantidad * ArticuloPrecioReferencia), nulos como 0."""
    total = db.scalar(
        select(
            func.coalesce(
                func.sum(
                    func.coalesce(RecetaArticulo.RecetaArticuloCantidad, 0)
                    * func.coalesce(Articulo.ArticuloPrecioReferencia, 0)
                ),
                0,
            )
        )
        .select_from(RecetaArticulo)
        .join(Articulo, Articulo.ArticuloId == RecetaArticulo.ArticuloId)
        .where(RecetaArticulo.RecetaId == receta_id)
    )
    return Decimal(str(total or 0)).quantize(Decimal("0.0001"))


def _recalcular_recetas(db: Session, receta_ids: Iterable[int]) -> None:
    db.flush()
    for rid in set(receta_ids):
        receta = db.get(Receta, rid)
        if receta is not None:
            receta.RecetaCostoEstimado = calcular_costo_receta(db, rid)


def _recetas_que_usan(db: Session, articulo_id: int) -> list[int]:
    return list(
        db.scalars(
            select(RecetaArticulo.RecetaId).where(RecetaArticulo.ArticuloId == articulo_id).distinct()
        )
    )


def recalcular_todas_las_recetas(db: Session, familia_id: int) -> int:
    """Recalcula el costo de todas las recetas de la familia. Devuelve cuántas se actualizaron."""
    with _transaccion(db):
        ids = list(db.scalars(select(Receta.RecetaId).where(Receta.FamiliaId == familia_id)))
        _recalcular_recetas(db, ids)
    return len(ids)


# ---------------------------------------------------------------------------
# Artículos
# ---------------------------------------------------------------------------
@dataclass
class ArticuloVista:
    articulo: Articulo
    bajo_stock: bool
    usos_en_recetas: int


def es_bajo_stock(articulo: Articulo) -> bool:
    minimo = articulo.ArticuloStockMinimo or _CERO
    return minimo > 0 and (articulo.ArticuloStock or _CERO) <= minimo


def _get_articulo(db: Session, familia_id: int, articulo_id: int) -> Articulo:
    art = db.scalars(
        select(Articulo).where(Articulo.ArticuloId == articulo_id, Articulo.FamiliaId == familia_id)
    ).first()
    if art is None:
        raise ServiceError("El artículo no existe en esta familia.")
    return art


def _validar_nombre_articulo(db: Session, familia_id: int, nombre: str, excluir_id: Optional[int] = None):
    q = select(Articulo.ArticuloId).where(
        Articulo.FamiliaId == familia_id, func.lower(Articulo.ArticuloNombre) == nombre.lower()
    )
    if excluir_id is not None:
        q = q.where(Articulo.ArticuloId != excluir_id)
    if db.scalars(q).first() is not None:
        raise ServiceError(f"Ya existe un artículo llamado '{nombre}'.")


def crear_articulo(
    db: Session,
    familia_id: int,
    nombre: str,
    unidad: str = "und",
    pasillo: Optional[str] = None,
    precio_referencia=None,
    stock=0,
    stock_minimo=0,
    maneja_inventario: bool = True,
    unidad_compra: Optional[str] = None,
    frecuencia: Optional[str] = None,
    confirmar: bool = True,
    comestible: bool = True,
) -> Articulo:
    """`confirmar=False` solo hace flush (lo usa la importación masiva, que maneja la transacción)."""
    nombre = nombre_propio(_texto(nombre, "Nombre", 100, obligatorio=True))
    _validar_nombre_articulo(db, familia_id, nombre)
    art = Articulo(
        FamiliaId=familia_id,
        ArticuloNombre=nombre,
        ArticuloUnidad=_texto(unidad, "Unidad", 20) or "und",
        ArticuloPasillo=_texto(pasillo, "Pasillo", 50),
        ArticuloPrecioReferencia=_dec(precio_referencia, "Precio de referencia", permitir_none=True),
        ArticuloStock=_dec(stock or 0, "Stock"),
        ArticuloStockMinimo=_dec(stock_minimo or 0, "Stock mínimo"),
        ArticuloManejaInventario=bool(maneja_inventario),
        ArticuloUnidadCompra=_texto(unidad_compra, "Unidad de compra", 20),
        ArticuloFrecuenciaCompra=_frecuencia(frecuencia),
        ArticuloComestible=bool(comestible),
        ArticuloEstado="A",
    )
    with (_transaccion(db) if confirmar else nullcontext()):
        db.add(art)
        db.flush()
    return art


@dataclass(frozen=True)
class ProductosComunes:
    """Productos que se proponen en «Elige tus productos» para un pasillo."""
    clave: str
    pasillo: str
    frecuencia: str  # la de los productos que la persona escriba en este grupo
    productos: dict[str, tuple[str, str]]  # nombre: (unidad, frecuencia de compra)
    comestible: bool = True


def _con(unidad: str, frecuencia: str, *nombres: str) -> dict[str, tuple[str, str]]:
    return {n: (unidad, frecuencia) for n in nombres}


# Los pasillos son los de Mercado en GRUPOS_SUGERIDOS. Nombres como los deja `nombre_propio`.
PRODUCTOS_COMUNES = (
    ProductosComunes("carnes", "Carnes", "Q", {
        **_con("lb", "Q", "Pechuga de Pollo", "Carne de Res", "Carne Molida", "Carne de Cerdo", "Pescado"),
        **_con("paquete", "Q", "Jamón", "Salchichas")}),
    ProductosComunes("verduras", "Frutas y verduras", "S", {
        **_con("lb", "S", "Tomate", "Cebolla Cabezona", "Papa", "Zanahoria", "Limón"),
        **_con("und", "S", "Cebolla Larga", "Cilantro", "Lechuga", "Aguacate", "Plátano", "Banano", "Manzana")}),
    ProductosComunes("despensa", "Despensa", "M", {
        **_con("l", "S", "Leche"), **_con("und", "S", "Huevos"), **_con("paquete", "S", "Pan Tajado"),
        **_con("lb", "S", "Queso"), **_con("lb", "M", "Arroz", "Lentejas", "Frijoles", "Azúcar", "Sal"),
        **_con("l", "M", "Aceite"), **_con("paquete", "M", "Pasta", "Café", "Chocolate", "Harina de Maíz", "Avena"),
        **_con("und", "M", "Panela", "Atún", "Mantequilla")}),
    ProductosComunes("aseo", "Aseo", "M", {
        **_con("paquete", "M", "Papel Higiénico", "Bolsas de Basura", "Detergente"),
        **_con("und", "M", "Crema de Dientes", "Jabón de Baño", "Shampoo", "Desodorante", "Jabón de Loza", "Límpido",
               "Esponja")}, comestible=False),
    ProductosComunes("snacks", "Snacks", "M", {
        **_con("paquete", "M", "Galletas", "Papas de Paquete"), **_con("und", "M", "Gaseosa")}),
)


def _nombres_articulos(db: Session, familia_id: int) -> set[str]:
    """Nombres (casefold) de los artículos de la familia, también los eliminados: no se pueden repetir."""
    return {n.casefold() for n in db.scalars(select(Articulo.ArticuloNombre).where(Articulo.FamiliaId == familia_id))}


def productos_sugeridos(db: Session, familia_id: int) -> list[tuple[ProductosComunes, list[str]]]:
    """(grupo, productos que la familia no tiene) de los pasillos que tiene la familia. Si no tiene ninguno de ellos
    (no armó sus categorías o les cambió el nombre), de todos."""
    pasillos = {clave_pasillo(p) for p in listar_pasillos(db, familia_id)}
    grupos = [g for g in PRODUCTOS_COMUNES if clave_pasillo(g.pasillo) in pasillos] or PRODUCTOS_COMUNES
    existentes = _nombres_articulos(db, familia_id)
    sugeridos = [(g, [n for n in g.productos if n.casefold() not in existentes]) for g in grupos]
    return [(g, nombres) for g, nombres in sugeridos if nombres]


def crear_productos_comunes(db: Session, familia_id: int, elegidos: list[tuple[ProductosComunes, list[str]]]) -> int:
    """Crea los productos elegidos (o escritos) de cada grupo en una transacción: sin precio, existencias ni mínimo.
    Omite los que ya existen. Devuelve cuántos creó."""
    creados = 0
    with _transaccion(db):
        existentes = _nombres_articulos(db, familia_id)
        pasillos = {clave_pasillo(p): p for p in listar_pasillos(db, familia_id)}  # como los escribió la familia
        for grupo, nombres in elegidos:
            comunes = {n.casefold(): datos for n, datos in grupo.productos.items()}
            for texto in nombres:
                nombre = nombre_propio(_texto(texto, "Producto", 100))
                if not nombre or nombre.casefold() in existentes:
                    continue
                existentes.add(nombre.casefold())
                unidad, frecuencia = comunes.get(nombre.casefold(), ("und", grupo.frecuencia))
                db.add(Articulo(FamiliaId=familia_id, ArticuloNombre=nombre, ArticuloUnidad=unidad,
                                ArticuloPasillo=pasillos.get(clave_pasillo(grupo.pasillo), grupo.pasillo),
                                ArticuloFrecuenciaCompra=frecuencia, ArticuloComestible=grupo.comestible,
                                ArticuloEstado="A"))
                creados += 1
        if not creados:
            raise ServiceError("Elige al menos un producto que aún no tengas.")
    return creados


def listar_articulos(
    db: Session,
    familia_id: int,
    pasillo: Optional[str] = None,
    solo_bajo_stock: bool = False,
    incluir_inactivos: bool = False,
    frecuencia: Optional[str] = None,
    orden: str = "nombre",
    descendente: bool = False,
    nombre: Optional[str] = None,
    solo_comestibles: bool = False,
    solo_con_inventario: bool = False,
    solo_compra_manual: bool = False,
) -> list[ArticuloVista]:
    """`frecuencia`: None = todas, "" = sin frecuencia, o un código de FRECUENCIAS.
    `solo_comestibles`: solo los que se pueden usar como ingredientes de recetas.
    `solo_con_inventario`: solo los que manejan stock (no los de compra manual).
    `solo_compra_manual`: lo contrario, solo los que no manejan inventario.
    `orden`: nombre | pasillo | stock | frecuencia | precio | minimo (ver `ordenar_articulos`).
    `nombre`: texto que debe contener el nombre del artículo (sin distinguir mayúsculas)."""
    usos = (
        select(RecetaArticulo.ArticuloId, func.count(RecetaArticulo.RecetaArticuloId).label("n"))
        .group_by(RecetaArticulo.ArticuloId)
        .subquery()
    )
    q = (
        select(Articulo, func.coalesce(usos.c.n, 0))
        .outerjoin(usos, usos.c.ArticuloId == Articulo.ArticuloId)
        .where(Articulo.FamiliaId == familia_id)
        .order_by(func.lower(Articulo.ArticuloNombre))
    )
    if not incluir_inactivos:
        q = q.where(Articulo.ArticuloEstado == "A")
    if pasillo == "":  # "Sin pasillo"
        q = q.where(Articulo.ArticuloPasillo.is_(None))
    elif pasillo is not None:
        q = q.where(Articulo.ArticuloPasillo == pasillo)
    if frecuencia == "":
        q = q.where(Articulo.ArticuloFrecuenciaCompra.is_(None))
    elif frecuencia is not None:
        q = q.where(Articulo.ArticuloFrecuenciaCompra == _frecuencia(frecuencia))
    if solo_bajo_stock:
        q = q.where(
            Articulo.ArticuloStockMinimo > 0, Articulo.ArticuloStock <= Articulo.ArticuloStockMinimo
        )
    if solo_comestibles:
        q = q.where(Articulo.ArticuloComestible.is_(True))
    if solo_con_inventario:
        q = q.where(Articulo.ArticuloManejaInventario.is_(True))
    if solo_compra_manual:
        q = q.where(Articulo.ArticuloManejaInventario.is_(False))
    texto = (nombre or "").strip()
    if texto:
        q = q.where(Articulo.ArticuloNombre.icontains(texto, autoescape=True))
    vistas = [ArticuloVista(a, es_bajo_stock(a), int(n)) for a, n in db.execute(q).all()]
    return ordenar_articulos(vistas, orden, descendente)


_ORDEN_FRECUENCIA = {c: i for i, c in enumerate(FRECUENCIAS)}  # Semanal, Quincenal, Mensual
ORDENES_ARTICULO = {
    "nombre": lambda a: clave_alfabetica(a.ArticuloNombre),
    "pasillo": lambda a: clave_alfabetica(a.ArticuloPasillo) if a.ArticuloPasillo else None,
    "stock": lambda a: Decimal(a.ArticuloStock or 0) if a.ArticuloManejaInventario else None,
    "frecuencia": lambda a: _ORDEN_FRECUENCIA.get(a.ArticuloFrecuenciaCompra),
    "precio": lambda a: Decimal(a.ArticuloPrecioReferencia) if a.ArticuloPrecioReferencia else None,
    "minimo": lambda a: Decimal(a.ArticuloStockMinimo or 0) if a.ArticuloManejaInventario else None,
}


def ordenar_articulos(vistas: list[ArticuloVista], orden: str = "nombre",
                      descendente: bool = False) -> list[ArticuloVista]:
    """Ordena por nombre, pasillo, stock, frecuencia (Semanal→Quincenal→Mensual), precio o mínimo.

    Los empates se resuelven por nombre y los artículos sin valor (sin pasillo, sin frecuencia, sin
    precio o sin inventario al ordenar por stock o mínimo) quedan siempre al final.
    """
    if orden not in ORDENES_ARTICULO:
        raise ServiceError(f"Orden inválido: {orden}.")
    clave = ORDENES_ARTICULO[orden]
    por_nombre = sorted(vistas, key=lambda v: clave_alfabetica(v.articulo.ArticuloNombre))
    con_valor = [v for v in por_nombre if clave(v.articulo) is not None]
    sin_valor = [v for v in por_nombre if clave(v.articulo) is None]
    # sorted es estable: dentro de cada valor se conserva el orden por nombre (también con reverse).
    return sorted(con_valor, key=lambda v: clave(v.articulo), reverse=descendente) + sin_valor


def filtrar_articulos(vistas: list[ArticuloVista], *, pasillo: Optional[str] = None, solo_bajo_stock: bool = False,
                      solo_con_inventario: bool = False, frecuencia: Optional[str] = None,
                      nombre: Optional[str] = None) -> list[ArticuloVista]:
    """Los mismos filtros de `listar_articulos` sobre una lista ya cargada (sin consultar la BD)."""
    texto = (nombre or "").strip().casefold()

    def pasa(v: ArticuloVista) -> bool:
        a = v.articulo
        return ((pasillo is None or a.ArticuloPasillo == (pasillo or None))
                and (frecuencia is None or a.ArticuloFrecuenciaCompra == (frecuencia or None))
                and (not solo_bajo_stock or v.bajo_stock)
                and (not solo_con_inventario or bool(a.ArticuloManejaInventario))
                and texto in a.ArticuloNombre.casefold())

    return [v for v in vistas if pasa(v)]


def pasillos_de_articulos(vistas: list[ArticuloVista]) -> list[str]:
    """Los pasillos que tienen artículos, a partir de `listar_articulos(incluir_inactivos=True)`, sin consultar la BD.
    Sirve para filtrar; para elegir el pasillo de un artículo, `listar_pasillos`, que ofrece también los vacíos."""
    return sorted({v.articulo.ArticuloPasillo for v in vistas if v.articulo.ArticuloPasillo is not None},
                  key=clave_alfabetica)


def listar_pasillos(db: Session, familia_id: int) -> list[str]:
    """Los pasillos de los artículos y los que ya tienen subcategoría del presupuesto aunque aún no tengan artículos
    (los de «Arma tus categorías»)."""
    return [p for p, _ in pasillos_con_subcategoria(db, familia_id)]


def actualizar_articulo(
    db: Session,
    familia_id: int,
    articulo_id: int,
    *,
    stock=None,
    precio_referencia=...,
    stock_minimo=None,
    nombre: Optional[str] = None,
    unidad: Optional[str] = None,
    pasillo=...,
    maneja_inventario: Optional[bool] = None,
    unidad_compra=...,
    frecuencia=...,
    comestible: Optional[bool] = None,
) -> Articulo:
    """Actualiza campos del artículo. `...` significa "no tocar" en los campos que admiten None.

    Si cambia `ArticuloPrecioReferencia`, recalcula el costo de todas las recetas que lo usan.
    Un artículo que es ingrediente de alguna receta no se puede marcar como no comestible.
    """
    art = _get_articulo(db, familia_id, articulo_id)
    if comestible is False and art.ArticuloComestible:
        recetas = recetas_con_articulo(db, familia_id, articulo_id)
        if recetas:
            raise ServiceError(f"'{art.ArticuloNombre}' es ingrediente de {len(recetas)} receta(s) "
                               f"({', '.join(recetas[:3])}{'…' if len(recetas) > 3 else ''}); "
                               "quítalo de ellas antes de marcarlo como no comestible.")
    precio_cambio = False
    with _transaccion(db):
        if comestible is not None:
            art.ArticuloComestible = bool(comestible)
        if nombre is not None:
            nombre = nombre_propio(_texto(nombre, "Nombre", 100, obligatorio=True))
            _validar_nombre_articulo(db, familia_id, nombre, excluir_id=articulo_id)
            art.ArticuloNombre = nombre
        if unidad is not None:
            art.ArticuloUnidad = _texto(unidad, "Unidad", 20) or "und"
        if pasillo is not ...:
            art.ArticuloPasillo = _texto(pasillo, "Pasillo", 50)
        if stock is not None:
            art.ArticuloStock = _dec(stock, "Stock")
        if stock_minimo is not None:
            art.ArticuloStockMinimo = _dec(stock_minimo, "Stock mínimo")
        if maneja_inventario is not None:
            art.ArticuloManejaInventario = bool(maneja_inventario)
        if unidad_compra is not ...:
            art.ArticuloUnidadCompra = _texto(unidad_compra, "Unidad de compra", 20)
        if frecuencia is not ...:
            art.ArticuloFrecuenciaCompra = _frecuencia(frecuencia)
        if precio_referencia is not ...:
            nuevo = _dec(precio_referencia, "Precio de referencia", permitir_none=True)
            if nuevo != art.ArticuloPrecioReferencia:
                art.ArticuloPrecioReferencia = nuevo
                precio_cambio = True
        if precio_cambio:
            _recalcular_recetas(db, _recetas_que_usan(db, articulo_id))
    return art


def recetas_con_articulo(db: Session, familia_id: int, articulo_id: int) -> list[str]:
    """Nombres de las recetas (de la familia) que usan el artículo como ingrediente."""
    return sorted(db.scalars(
        select(Receta.RecetaNombre).join(RecetaArticulo, RecetaArticulo.RecetaId == Receta.RecetaId)
        .where(Receta.FamiliaId == familia_id, RecetaArticulo.ArticuloId == articulo_id)
    ), key=clave_alfabetica)


def actualizar_stock_y_precio(db: Session, familia_id: int, articulo_id: int, stock, precio_referencia) -> Articulo:
    """Atajo para la edición rápida de la despensa."""
    return actualizar_articulo(
        db, familia_id, articulo_id, stock=stock, precio_referencia=precio_referencia
    )


def eliminar_articulo(db: Session, familia_id: int, articulo_id: int, forzar: bool = False) -> None:
    """Elimina un artículo.

    - Si aparece en listas de compra, no se permite (se debe inactivar).
    - Si es ingrediente de recetas, requiere `forzar=True`: se quita de esas recetas y se recalcula su costo.
    """
    art = _get_articulo(db, familia_id, articulo_id)
    en_listas = db.scalar(
        select(func.count()).select_from(ListaCompraDetalle).where(ListaCompraDetalle.ArticuloId == articulo_id)
    )
    if en_listas:
        raise ServiceError("El artículo está en listas de compra; no se puede eliminar.")
    recetas = _recetas_que_usan(db, articulo_id)
    if recetas and not forzar:
        nombres = db.scalars(select(Receta.RecetaNombre).where(Receta.RecetaId.in_(recetas))).all()
        raise ServiceError("El artículo se usa en: " + ", ".join(nombres) + ".")
    with _transaccion(db):
        for ing in db.scalars(select(RecetaArticulo).where(RecetaArticulo.ArticuloId == articulo_id)):
            db.delete(ing)
        for desc in db.scalars(select(MenuDiaDescuento).where(MenuDiaDescuento.ArticuloId == articulo_id)):
            db.delete(desc)
        db.flush()
        db.delete(art)
        _recalcular_recetas(db, recetas)


# ---------------------------------------------------------------------------
# Recetas
# ---------------------------------------------------------------------------
def _get_receta(db: Session, familia_id: int, receta_id: int) -> Receta:
    receta = db.scalars(
        select(Receta)
        .options(joinedload(Receta.ingredientes).joinedload(RecetaArticulo.articulo))
        .where(Receta.RecetaId == receta_id, Receta.FamiliaId == familia_id)
        .execution_options(populate_existing=True)
    ).unique().first()
    if receta is None:
        raise ServiceError("La receta no existe en esta familia.")
    return receta


def obtener_receta(db: Session, familia_id: int, receta_id: int) -> Receta:
    return _get_receta(db, familia_id, receta_id)


def _porciones(valor) -> int:
    try:
        p = int(valor)
    except (TypeError, ValueError):
        raise ServiceError("Las porciones deben ser un número entero.") from None
    if p < 1:
        raise ServiceError("Las porciones deben ser al menos 1.")
    return p


def crear_receta(
    db: Session,
    familia_id: int,
    nombre: str,
    porciones_base: int = 1,
    color_ui: Optional[str] = None,
    descripcion: Optional[str] = None,
    instrucciones: Optional[str] = None,
    tiempo_min: Optional[int] = None,
    usuario_id: Optional[int] = None,
    confirmar: bool = True,
) -> Receta:
    """`confirmar=False` solo hace flush (lo usa la importación masiva, que maneja la transacción)."""
    receta = Receta(
        FamiliaId=familia_id,
        RecetaNombre=nombre_propio(_texto(nombre, "Nombre", 150, obligatorio=True)),
        RecetaPorcionesBase=_porciones(porciones_base),
        RecetaColorUI=_color(color_ui),
        RecetaDescripcion=_texto(descripcion, "Descripción", 500),
        RecetaInstrucciones=_texto(instrucciones, "Instrucciones", 4000),
        RecetaTiempoMin=int(tiempo_min) if tiempo_min else None,
        RecetaCostoEstimado=_CERO,
        RecetaEstado="A",
        RecetaUsuCrea=usuario_id,
    )
    with (_transaccion(db) if confirmar else nullcontext()):
        db.add(receta)
        db.flush()
    return receta


def listar_recetas(db: Session, familia_id: int, incluir_inactivas: bool = False,
                   nombre: Optional[str] = None, *, con_ingredientes: bool = True) -> list[Receta]:
    """`nombre`: texto que debe contener el nombre de la receta (sin distinguir mayúsculas).
    Los ingredientes y sus artículos van en la misma consulta: son pocos por receta. `con_ingredientes=False`
    no los trae: para elegir una receta por su nombre."""
    q = (
        select(Receta)
        .where(Receta.FamiliaId == familia_id)
        .order_by(Receta.RecetaNombre, Receta.RecetaId)
        .execution_options(populate_existing=True)
    )
    if con_ingredientes:
        q = (q.outerjoin(Receta.ingredientes).outerjoin(RecetaArticulo.articulo)
             .options(contains_eager(Receta.ingredientes).contains_eager(RecetaArticulo.articulo))
             .order_by(RecetaArticulo.RecetaArticuloId))
    if not incluir_inactivas:
        q = q.where(Receta.RecetaEstado == "A")
    texto = (nombre or "").strip()
    if texto:
        q = q.where(Receta.RecetaNombre.icontains(texto, autoescape=True))
    # SQLite ordena por bytes ("Sándwich" quedaría después de "Sopa"): orden final sin tildes en Python.
    return sorted(db.scalars(q).unique(), key=lambda r: clave_alfabetica(r.RecetaNombre))


def hay_recetas(db: Session, familia_id: int) -> bool:
    """True si la familia tiene alguna receta activa."""
    return db.scalar(select(Receta.RecetaId).where(Receta.FamiliaId == familia_id, Receta.RecetaEstado == "A")
                     .limit(1)) is not None


def actualizar_receta(
    db: Session,
    familia_id: int,
    receta_id: int,
    *,
    nombre: Optional[str] = None,
    porciones_base: Optional[int] = None,
    color_ui: Optional[str] = None,
    descripcion=...,
    instrucciones=...,
    tiempo_min=...,
) -> Receta:
    receta = _get_receta(db, familia_id, receta_id)
    with _transaccion(db):
        if nombre is not None:
            receta.RecetaNombre = nombre_propio(_texto(nombre, "Nombre", 150, obligatorio=True))
        if porciones_base is not None:
            receta.RecetaPorcionesBase = _porciones(porciones_base)
        if color_ui is not None:
            receta.RecetaColorUI = _color(color_ui)
        if descripcion is not ...:
            receta.RecetaDescripcion = _texto(descripcion, "Descripción", 500)
        if instrucciones is not ...:
            receta.RecetaInstrucciones = _texto(instrucciones, "Instrucciones", 4000)
        if tiempo_min is not ...:
            receta.RecetaTiempoMin = int(tiempo_min) if tiempo_min else None
    return receta


def eliminar_receta(db: Session, familia_id: int, receta_id: int) -> None:
    receta = _get_receta(db, familia_id, receta_id)
    en_menu = db.scalar(select(func.count()).select_from(MenuDia).where(MenuDia.RecetaId == receta_id))
    if en_menu:
        raise ServiceError("La receta está programada en el menú; no se puede eliminar.")
    with _transaccion(db):
        db.delete(receta)  # cascade elimina sus RecetaArticulo


# ---------------------------------------------------------------------------
# Ingredientes (RecetaArticulo)
# ---------------------------------------------------------------------------
def _get_ingrediente(db: Session, familia_id: int, receta_articulo_id: int) -> RecetaArticulo:
    ing = db.scalars(
        select(RecetaArticulo)
        .join(Receta, Receta.RecetaId == RecetaArticulo.RecetaId)
        .where(RecetaArticulo.RecetaArticuloId == receta_articulo_id, Receta.FamiliaId == familia_id)
    ).first()
    if ing is None:
        raise ServiceError("El ingrediente no existe en esta familia.")
    return ing


def agregar_ingrediente(
    db: Session,
    familia_id: int,
    receta_id: int,
    articulo_id: int,
    cantidad,
    unidad: Optional[str] = None,
    nota: Optional[str] = None,
    confirmar: bool = True,
) -> RecetaArticulo:
    """`confirmar=False` solo hace flush (lo usa la importación masiva, que maneja la transacción)."""
    receta = _get_receta(db, familia_id, receta_id)
    art = _get_articulo(db, familia_id, articulo_id)
    if not art.ArticuloComestible:
        raise ServiceError(f"'{art.ArticuloNombre}' no es comestible; solo los artículos comestibles pueden "
                           "ser ingredientes de una receta.")
    existe = db.scalars(
        select(RecetaArticulo.RecetaArticuloId).where(
            RecetaArticulo.RecetaId == receta_id, RecetaArticulo.ArticuloId == articulo_id
        )
    ).first()
    if existe is not None:
        raise ServiceError(f"'{art.ArticuloNombre}' ya es ingrediente de esta receta; edita su cantidad.")
    ing = RecetaArticulo(
        RecetaId=receta.RecetaId,
        ArticuloId=art.ArticuloId,
        RecetaArticuloCantidad=_dec(cantidad, "Cantidad", estricto=True),
        RecetaArticuloUnidad=_texto(unidad, "Unidad", 20) or art.ArticuloUnidad,
        RecetaArticuloNota=_texto(nota, "Nota", 150),
    )
    with (_transaccion(db) if confirmar else nullcontext()):
        db.add(ing)
        _recalcular_recetas(db, [receta_id])
    return ing


def crear_articulo_ingrediente(
    db: Session,
    familia_id: int,
    receta_id: int,
    nombre: str,
    cantidad,
    nota: Optional[str] = None,
    **datos,
) -> RecetaArticulo:
    """Crea un artículo comestible y lo agrega a la receta en una sola transacción: si algo falla (por ejemplo,
    la cantidad), tampoco queda creado el artículo. `datos`: los demás campos de `crear_articulo`."""
    with _transaccion(db):
        art = crear_articulo(db, familia_id, nombre, comestible=True, confirmar=False, **datos)
        return agregar_ingrediente(db, familia_id, receta_id, art.ArticuloId, cantidad, nota=nota,
                                   confirmar=False)


def actualizar_ingrediente(
    db: Session,
    familia_id: int,
    receta_articulo_id: int,
    *,
    cantidad=None,
    unidad: Optional[str] = None,
    nota=...,
) -> RecetaArticulo:
    ing = _get_ingrediente(db, familia_id, receta_articulo_id)
    with _transaccion(db):
        if cantidad is not None:
            ing.RecetaArticuloCantidad = _dec(cantidad, "Cantidad", estricto=True)
        if unidad is not None:
            ing.RecetaArticuloUnidad = _texto(unidad, "Unidad", 20)
        if nota is not ...:
            ing.RecetaArticuloNota = _texto(nota, "Nota", 150)
        _recalcular_recetas(db, [ing.RecetaId])
    return ing


def actualizar_cantidades_ingredientes(db: Session, familia_id: int, cambios: Iterable) -> int:
    """Guarda varias cantidades de ingredientes en una sola transacción.

    `cambios`: pares (RecetaArticuloId, cantidad). Recalcula el costo de las recetas afectadas.
    """
    pares = [(int(i), _dec(c, "Cantidad", estricto=True)) for i, c in (cambios or [])]
    if not pares:
        raise ServiceError("No hay cantidades para guardar.")
    ingredientes = [(_get_ingrediente(db, familia_id, i), c) for i, c in pares]
    with _transaccion(db):
        for ing, cant in ingredientes:
            ing.RecetaArticuloCantidad = cant
        _recalcular_recetas(db, {ing.RecetaId for ing, _ in ingredientes})
    return len(pares)


def quitar_ingrediente(db: Session, familia_id: int, receta_articulo_id: int) -> None:
    ing = _get_ingrediente(db, familia_id, receta_articulo_id)
    receta_id = ing.RecetaId
    with _transaccion(db):
        db.delete(ing)
        _recalcular_recetas(db, [receta_id])


# ---------------------------------------------------------------------------
# Carga masiva desde plantilla (artículos y recetas)
# ---------------------------------------------------------------------------
# Las plantillas son libros de Excel (.xlsx, con openpyxl): la hoja 'Datos' trae los encabezados (con su
# instrucción como comentario y listas desplegables donde aplica) y la hoja 'Instrucciones' explica cada
# columna con un ejemplo. Al cargar se lee solo la hoja 'Datos' (o la primera hoja si no existe).
# Por compatibilidad con plantillas descargadas antes, también se aceptan CSV (';', ',' o tabulador; UTF-8
# o ANSI). En ambos formatos las filas cuyo primer valor empieza por '#' se ignoran.
PLANTILLA_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
MAX_FILAS_PLANTILLA = 5000
HOJA_DATOS_PLANTILLA = "Datos"

# (clave interna, encabezado en el archivo, instrucción)
COLUMNAS_PLANTILLA_ARTICULOS = [
    ("nombre", "Nombre", "Obligatorio. Máx. 100 caracteres. Si ya existe un artículo con ese nombre, la fila se omite."),
    ("unidad", "Unidad", "Unidad de stock (und, g, kg, ml, l, lb, paquete…). Vacío = und."),
    ("pasillo", "Pasillo", "Opcional. Sección del supermercado (ej. Lácteos, Aseo); si es nuevo, se crea. Agrupa las "
                           "listas de compras y, si le asignas una categoría en «Pasillos», reparte el gasto en el "
                           "presupuesto."),
    ("precio", "PrecioReferencia", "Opcional. Precio por unidad, sin separador de miles (ej. 4500 o 12,5)."),
    ("stock", "Stock", "Opcional. Cantidad en casa. Vacío = 0."),
    ("stock_minimo", "StockMinimo", "Opcional. Cantidad mínima a mantener. Vacío = 0."),
    ("maneja_inventario", "ManejaInventario", "S o N. Vacío = S."),
    ("unidad_compra", "UnidadCompra", "Opcional (bolsa, paquete…), para artículos sin inventario."),
    ("frecuencia", "Frecuencia", "S = Semanal, Q = Quincenal, M = Mensual. Vacío = sin frecuencia."),
]
COLUMNAS_PLANTILLA_RECETAS = [
    ("receta", "Receta", "Obligatorio. Usa una fila por ingrediente repitiendo el nombre de la receta. "
                         "Si ya existe una receta con ese nombre, se omite."),
    ("porciones", "Porciones", "Porciones base (entero >= 1). Basta en la primera fila de la receta. Vacío = 1."),
    ("tiempo", "TiempoMin", "Opcional. Minutos de preparación (entero)."),
    ("color", "Color", "Opcional. Formato #RRGGBB."),
    ("descripcion", "Descripcion", "Opcional. Máx. 500 caracteres."),
    ("instrucciones", "Instrucciones", "Opcional. Máx. 4000 caracteres."),
    ("ingrediente", "Ingrediente", "Nombre de un artículo existente en Artículos y Despensa. "
                                   "Vacío = fila solo con datos de la receta."),
    ("cantidad", "Cantidad", "Obligatoria si hay ingrediente (> 0), para las porciones base."),
    ("unidad", "Unidad", "Opcional. Vacío = unidad del artículo."),
    ("nota", "Nota", "Opcional. Máx. 150 caracteres."),
]
_EJEMPLOS_ARTICULOS = [
    ["Leche", "l", "Lácteos", "Lácteos", "4200", "2", "1", "S", "", "S"],
    ["Arroz", "g", "Granos", "Granos", "6,5", "0", "0", "N", "bolsa", "M"],
]
_EJEMPLOS_RECETAS = [
    ["Arroz con leche", "4", "40", "#BFA181", "Postre casero", "Cocinar el arroz en la leche a fuego bajo.",
     "Arroz", "250", "g", ""],
    ["Arroz con leche", "", "", "", "", "", "Leche", "1", "l", "entera"],
]
_SI = {"s", "si", "y", "yes", "1", "true", "verdadero", "x"}
_NO = {"n", "no", "0", "false", "falso"}
_NUM_RE = re.compile(r"[-+]?(\d+\.?\d*|\.\d+)")


@dataclass
class AnalisisImportacion:
    """Resultado de validar un archivo: `validos` listos para crear; (fila, motivo) de lo que se omite."""
    validos: list[dict]
    duplicados: list[tuple[int, str]]
    errores: list[tuple[int, str]]


@dataclass
class ResultadoImportacion:
    creados: list[str]
    duplicados: list[tuple[int, str]]
    errores: list[tuple[int, str]]


def _normalizar_clave(texto: Optional[str]) -> str:
    """Minúsculas, sin tildes, espacios ni signos: compara encabezados y valores tipo S/N."""
    base = unicodedata.normalize("NFD", (texto or "").casefold())
    return "".join(c for c in base if c.isalnum())


def _clave_nombre(texto: Optional[str]) -> str:
    """Clave para detectar nombres repetidos: sin distinguir mayúsculas ni espacios extra."""
    return " ".join((texto or "").casefold().split())


def _num_plantilla(valor: Optional[str], campo: str) -> str:
    """Normaliza un número escrito en la plantilla (acepta coma o punto decimal) a texto para `_dec`."""
    v = (valor or "").replace(" ", "").replace("\xa0", "").replace("$", "")
    if "," in v and "." in v:  # el último separador es el decimal
        v = v.replace(".", "").replace(",", ".") if v.rfind(",") > v.rfind(".") else v.replace(",", "")
    elif "," in v:
        v = v.replace(",", ".")
    if v and not _NUM_RE.fullmatch(v):
        raise ServiceError(f"'{campo}' debe ser numérico (sin separador de miles).")
    return v


def _bool_plantilla(valor: Optional[str], campo: str, defecto: bool = True) -> bool:
    v = _normalizar_clave(valor)
    if not v:
        return defecto
    if v in _SI:
        return True
    if v in _NO:
        return False
    raise ServiceError(f"'{campo}' debe ser S o N.")


def _frecuencia_plantilla(valor: Optional[str]) -> Optional[str]:
    v = _normalizar_clave(valor)
    if not v:
        return None
    for codigo, (nombre, _) in FRECUENCIAS.items():
        if v in (codigo.casefold(), _normalizar_clave(nombre)):
            return codigo
    raise ServiceError("Frecuencia inválida (S = Semanal, Q = Quincenal, M = Mensual).")


def _tiempo_plantilla(valor: str) -> Optional[int]:
    try:
        t = int(valor)
    except ValueError:
        raise ServiceError("'TiempoMin' debe ser un número entero de minutos.") from None
    if t < 0:
        raise ServiceError("'TiempoMin' no puede ser negativo.")
    return t or None


# Listas desplegables de la hoja 'Datos': clave de columna -> valores permitidos.
_LISTAS_PLANTILLA = {"maneja_inventario": ["S", "N"], "frecuencia": ["S", "Q", "M"]}
# Columnas que se escriben como número en Excel (el resto queda como texto para no perder ceros ni formatos).
_NUMERICAS_PLANTILLA = {"precio", "stock", "stock_minimo", "porciones", "tiempo", "cantidad"}


def _openpyxl():
    try:
        import openpyxl
    except ImportError:  # pragma: no cover - dependencia en requirements.txt
        raise ServiceError("Falta la librería openpyxl para usar plantillas de Excel "
                           "(python -m pip install openpyxl).") from None
    return openpyxl


def _xlsx_plantilla(titulo: str, columnas: list, ejemplos: list[list[str]], notas: list[str]) -> bytes:
    """Libro .xlsx con la hoja 'Datos' (encabezados vacíos para llenar) y la hoja 'Instrucciones'."""
    openpyxl = _openpyxl()
    from openpyxl.comments import Comment
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.datavalidation import DataValidation

    oscuro, dorado = "1E293B", "BFA181"
    encabezado_font = Font(name="Inter", bold=True, color="FFFFFF")
    encabezado_fill = PatternFill("solid", fgColor=oscuro)
    wb = openpyxl.Workbook()

    datos = wb.active
    datos.title = HOJA_DATOS_PLANTILLA
    for i, (clave, encabezado, ayuda) in enumerate(columnas, start=1):
        celda = datos.cell(row=1, column=i, value=encabezado)
        celda.font, celda.fill = encabezado_font, encabezado_fill
        celda.alignment = Alignment(horizontal="center", vertical="center")
        celda.comment = Comment(ayuda, "HomeThinks", width=320, height=110)
        letra = get_column_letter(i)
        datos.column_dimensions[letra].width = max(14, len(encabezado) + 4)
        rango = f"{letra}2:{letra}{MAX_FILAS_PLANTILLA + 1}"
        if clave in _LISTAS_PLANTILLA:
            dv = DataValidation(type="list", formula1='"' + ",".join(_LISTAS_PLANTILLA[clave]) + '"',
                                allow_blank=True, showErrorMessage=True, errorTitle=encabezado,
                                error=ayuda)
            datos.add_data_validation(dv)
            dv.add(rango)
        elif clave not in _NUMERICAS_PLANTILLA:
            for fila in range(2, 202):  # formato texto en las primeras filas para que Excel no convierta valores
                datos.cell(row=fila, column=i).number_format = "@"
    datos.freeze_panes = "A2"
    datos.row_dimensions[1].height = 22

    ins = wb.create_sheet("Instrucciones")
    ins["A1"] = titulo
    ins["A1"].font = Font(name="Playfair Display", bold=True, size=14, color=oscuro)
    ins["A2"] = (f"Llena la hoja '{HOJA_DATOS_PLANTILLA}' desde la fila 2 (no cambies los encabezados) y carga "
                 "el archivo en la app. Esta hoja no se importa.")
    fila = 4
    for nota in notas:
        ins.cell(row=fila, column=1, value=f"• {nota}")
        fila += 1
    fila += 1
    for col, texto in enumerate(("Columna", "Instrucción"), start=1):
        c = ins.cell(row=fila, column=col, value=texto)
        c.font, c.fill = encabezado_font, encabezado_fill
    for _, encabezado, ayuda in columnas:
        fila += 1
        ins.cell(row=fila, column=1, value=encabezado).font = Font(bold=True)
        ins.cell(row=fila, column=2, value=ayuda).alignment = Alignment(wrap_text=True, vertical="top")
    fila += 2
    ins.cell(row=fila, column=1, value="Ejemplo (cópialo a la hoja Datos si te sirve)").font = Font(
        bold=True, color=dorado)
    fila += 1
    for col, (_, encabezado, _) in enumerate(columnas, start=1):
        c = ins.cell(row=fila, column=col, value=encabezado)
        c.font, c.fill = encabezado_font, encabezado_fill
    for ejemplo in ejemplos:
        fila += 1
        for col, valor in enumerate(ejemplo, start=1):
            ins.cell(row=fila, column=col, value=valor)
    ins.column_dimensions["A"].width = 22
    ins.column_dimensions["B"].width = 70
    for col in range(3, len(columnas) + 1):
        ins.column_dimensions[get_column_letter(col)].width = 16

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def plantilla_articulos() -> tuple[bytes, str]:
    """Plantilla Excel para crear artículos de forma masiva: (contenido, nombre de archivo)."""
    notas = ["Una fila por artículo.",
             "Los artículos que ya existen (mismo nombre) se omiten; las filas con errores no se importan.",
             "Pasa el cursor sobre cada encabezado de la hoja Datos para ver su instrucción."]
    return (_xlsx_plantilla("Plantilla de artículos · HomeThinks", COLUMNAS_PLANTILLA_ARTICULOS,
                            _EJEMPLOS_ARTICULOS, notas), "plantilla_articulos.xlsx")


def plantilla_recetas() -> tuple[bytes, str]:
    """Plantilla Excel para crear recetas con sus ingredientes: (contenido, nombre de archivo)."""
    notas = ["Una fila por ingrediente, repitiendo el nombre de la receta en cada fila.",
             "Porciones, tiempo, color, descripción e instrucciones basta escribirlos en la primera fila de la receta.",
             "Los ingredientes deben existir en 'Artículos y Despensa' (puedes crearlos con su propia plantilla).",
             "Una receta con un error en cualquiera de sus filas no se importa (las demás sí).",
             "Pasa el cursor sobre cada encabezado de la hoja Datos para ver su instrucción."]
    return (_xlsx_plantilla("Plantilla de recetas · HomeThinks", COLUMNAS_PLANTILLA_RECETAS,
                            _EJEMPLOS_RECETAS, notas), "plantilla_recetas.xlsx")


def _texto_celda(valor) -> str:
    """Valor de una celda de Excel como texto que entienden los validadores de la plantilla."""
    if valor is None:
        return ""
    if isinstance(valor, bool):
        return "S" if valor else "N"
    if isinstance(valor, int):
        return str(valor)
    if isinstance(valor, float):
        return format(Decimal(repr(valor)).normalize(), "f")
    if isinstance(valor, datetime):
        return valor.date().isoformat() if valor.time() == datetime.min.time() else valor.isoformat()
    if isinstance(valor, date):
        return valor.isoformat()
    return str(valor).strip()


def _celdas_xlsx(contenido: bytes) -> Iterable[tuple[int, list[str]]]:
    openpyxl = _openpyxl()
    try:
        wb = openpyxl.load_workbook(io.BytesIO(contenido), read_only=True, data_only=True)
    except Exception:  # archivo dañado o que no es un .xlsx válido
        raise ServiceError("No se pudo leer el archivo de Excel: usa la plantilla descargada (.xlsx).") from None
    try:
        hoja = wb[HOJA_DATOS_PLANTILLA] if HOJA_DATOS_PLANTILLA in wb.sheetnames else wb.worksheets[0]
        filas = [(n, [_texto_celda(v) for v in fila])
                 for n, fila in enumerate(hoja.iter_rows(values_only=True), start=1)]
    finally:
        wb.close()
    return filas


def _celdas_csv(contenido: bytes) -> Iterable[tuple[int, list[str]]]:
    for codificacion in ("utf-8-sig", "cp1252"):
        try:
            texto = contenido.decode(codificacion)
            break
        except UnicodeDecodeError:
            continue
    else:  # pragma: no cover - cp1252 decodifica casi todo
        raise ServiceError("No se pudo leer el archivo: usa la plantilla de Excel descargada.")

    def es_comentario(linea: str) -> bool:
        return linea.lstrip().lstrip('"').startswith("#")

    primera = next((l for l in texto.splitlines() if l.strip() and not es_comentario(l)), "")
    separador = max((";", ",", "\t"), key=primera.count)
    return enumerate(csv.reader(io.StringIO(texto, newline=""), delimiter=separador), start=1)


def _filas_plantilla(contenido: bytes, columnas: list) -> list[tuple[int, dict[str, str]]]:
    """Lee la plantilla (.xlsx, o CSV por compatibilidad) y devuelve (número de fila, {clave: texto}).

    La primera fila no vacía que no sea comentario (#) es la de encabezados; se reconocen sin
    distinguir mayúsculas, tildes ni espacios. La primera columna de `columnas` es obligatoria.
    """
    if not contenido:
        raise ServiceError("El archivo está vacío.")
    celdas_por_fila = _celdas_xlsx(contenido) if contenido[:2] == b"PK" else _celdas_csv(contenido)

    alias = {}
    for clave, encabezado, _ in columnas:
        alias[_normalizar_clave(encabezado)] = clave
        alias.setdefault(_normalizar_clave(clave), clave)
    mapa: Optional[dict[int, str]] = None
    filas: list[tuple[int, dict[str, str]]] = []
    for numero, celdas in celdas_por_fila:
        if not any(c.strip() for c in celdas) or celdas[0].lstrip().startswith("#"):
            continue
        if mapa is None:
            mapa = {}
            for i, celda in enumerate(celdas):
                clave = alias.get(_normalizar_clave(celda))
                if clave and clave not in mapa.values():
                    mapa[i] = clave
            if columnas[0][0] not in mapa.values():
                raise ServiceError(
                    f"No se encontró la columna '{columnas[0][1]}'. Usa la plantilla descargada: la primera "
                    "fila sin # debe ser la de encabezados.")
            continue
        filas.append((numero, {clave: (celdas[i].strip() if i < len(celdas) else "") for i, clave in mapa.items()}))
        if len(filas) > MAX_FILAS_PLANTILLA:
            raise ServiceError(f"El archivo supera el máximo de {MAX_FILAS_PLANTILLA} filas.")
    if mapa is None:
        raise ServiceError("El archivo no tiene la fila de encabezados de la plantilla.")
    return filas


def analizar_importacion_articulos(db: Session, familia_id: int, contenido: bytes) -> AnalisisImportacion:
    """Valida la plantilla de artículos sin escribir en la BD (vista previa).

    Omite y reporta los nombres que ya existen en la familia o que se repiten dentro del archivo.
    """
    filas = _filas_plantilla(contenido, COLUMNAS_PLANTILLA_ARTICULOS)
    existentes = {_clave_nombre(n) for n in db.scalars(
        select(Articulo.ArticuloNombre).where(Articulo.FamiliaId == familia_id))}
    vistos: dict[str, int] = {}
    res = AnalisisImportacion([], [], [])
    for n, f in filas:
        try:
            nombre = _texto(f.get("nombre"), "Nombre", 100, obligatorio=True)
            datos = dict(
                fila=n,
                nombre=nombre,
                unidad=_texto(f.get("unidad"), "Unidad", 20) or "und",
                pasillo=_texto(f.get("pasillo"), "Pasillo", 50),
                precio_referencia=_dec(_num_plantilla(f.get("precio"), "PrecioReferencia"),
                                       "PrecioReferencia", permitir_none=True),
                stock=_dec(_num_plantilla(f.get("stock"), "Stock") or 0, "Stock"),
                stock_minimo=_dec(_num_plantilla(f.get("stock_minimo"), "StockMinimo") or 0, "StockMinimo"),
                maneja_inventario=_bool_plantilla(f.get("maneja_inventario"), "ManejaInventario"),
                unidad_compra=_texto(f.get("unidad_compra"), "UnidadCompra", 20),
                frecuencia=_frecuencia_plantilla(f.get("frecuencia")),
            )
        except ServiceError as e:
            res.errores.append((n, str(e)))
            continue
        clave = _clave_nombre(nombre)
        if clave in existentes:
            res.duplicados.append((n, f"El artículo '{nombre}' ya existe; se omite."))
        elif clave in vistos:
            res.duplicados.append((n, f"'{nombre}' está repetido (fila {vistos[clave]}); se omite."))
        else:
            vistos[clave] = n
            res.validos.append(datos)
    return res


def importar_articulos(db: Session, familia_id: int, contenido: bytes) -> ResultadoImportacion:
    """Crea en una sola transacción los artículos válidos de la plantilla (todo o nada).

    Las filas con errores o duplicadas se omiten y se devuelven en el resultado.
    """
    analisis = analizar_importacion_articulos(db, familia_id, contenido)
    if not analisis.validos:
        raise ServiceError("No hay artículos válidos para importar.")
    creados: list[str] = []
    with _transaccion(db):
        for d in analisis.validos:
            datos = {k: v for k, v in d.items() if k != "fila"}
            try:
                crear_articulo(db, familia_id, confirmar=False, **datos)
            except ServiceError as e:
                raise ServiceError(f"Fila {d['fila']}: {e} No se importó ningún artículo.") from None
            creados.append(d["nombre"])
    return ResultadoImportacion(creados, analisis.duplicados, analisis.errores)


# Datos de la receta que pueden ir en cualquiera de sus filas: clave -> (encabezado, conversor)
_CAMPOS_RECETA_PLANTILLA = {
    "porciones": ("Porciones", _porciones),
    "tiempo": ("TiempoMin", _tiempo_plantilla),
    "color": ("Color", _color),
    "descripcion": ("Descripcion", lambda v: _texto(v, "Descripcion", 500)),
    "instrucciones": ("Instrucciones", lambda v: _texto(v, "Instrucciones", 4000)),
}


def analizar_importacion_recetas(db: Session, familia_id: int, contenido: bytes) -> AnalisisImportacion:
    """Valida la plantilla de recetas sin escribir en la BD (vista previa).

    Agrupa las filas por nombre de receta; cada `Ingrediente` se resuelve por nombre contra los artículos
    de la familia. Una receta con cualquier fila inválida no se importa; las que ya existen se omiten.
    """
    filas = _filas_plantilla(contenido, COLUMNAS_PLANTILLA_RECETAS)
    existentes = {_clave_nombre(n) for n in db.scalars(
        select(Receta.RecetaNombre).where(Receta.FamiliaId == familia_id))}
    articulos: dict[str, Articulo] = {}
    for a in db.scalars(select(Articulo).where(Articulo.FamiliaId == familia_id)):
        articulos.setdefault(_clave_nombre(a.ArticuloNombre), a)

    res = AnalisisImportacion([], [], [])
    grupos: dict[str, list[tuple[int, str, dict]]] = {}
    for n, f in filas:
        try:
            nombre = _texto(f.get("receta"), "Receta", 150, obligatorio=True)
        except ServiceError as e:
            res.errores.append((n, str(e)))
            continue
        grupos.setdefault(_clave_nombre(nombre), []).append((n, nombre, f))

    for clave, grupo in grupos.items():
        n0, nombre = grupo[0][0], grupo[0][1]
        if clave in existentes:
            res.duplicados.append((n0, f"La receta '{nombre}' ya existe; se omiten sus {len(grupo)} fila(s)."))
            continue
        campos: dict[str, tuple] = {}  # clave -> (valor, fila donde se definió)
        usados: dict[int, int] = {}  # ArticuloId -> fila
        ingredientes: list[dict] = []
        errores: list[tuple[int, str]] = []
        for n, _, f in grupo:
            try:
                for campo, (encabezado, convertir) in _CAMPOS_RECETA_PLANTILLA.items():
                    crudo = f.get(campo, "")
                    if not crudo:
                        continue
                    valor = convertir(crudo)
                    if campo not in campos:
                        campos[campo] = (valor, n)
                    elif campos[campo][0] != valor:
                        raise ServiceError(f"'{encabezado}' es distinto al de la fila {campos[campo][1]}.")
                ing_nombre = f.get("ingrediente", "")
                if ing_nombre:
                    art = articulos.get(_clave_nombre(ing_nombre))
                    if art is None:
                        raise ServiceError(f"El artículo '{ing_nombre}' no existe; créalo primero en "
                                           "Artículos y Despensa (también por plantilla).")
                    if not art.ArticuloComestible:
                        raise ServiceError(f"'{art.ArticuloNombre}' no es comestible; no puede ser ingrediente.")
                    if art.ArticuloId in usados:
                        raise ServiceError(f"'{art.ArticuloNombre}' ya es ingrediente en la fila "
                                           f"{usados[art.ArticuloId]}.")
                    ingredientes.append(dict(
                        fila=n,
                        articulo_id=art.ArticuloId,
                        articulo=art.ArticuloNombre,
                        cantidad=_dec(_num_plantilla(f.get("cantidad"), "Cantidad"), "Cantidad", estricto=True),
                        unidad=_texto(f.get("unidad"), "Unidad", 20) or art.ArticuloUnidad,
                        nota=_texto(f.get("nota"), "Nota", 150),
                    ))
                    usados[art.ArticuloId] = n
                elif f.get("cantidad") or f.get("unidad") or f.get("nota"):
                    raise ServiceError("Hay cantidad, unidad o nota pero falta el 'Ingrediente'.")
            except ServiceError as e:
                errores.append((n, f"Receta '{nombre}': {e}"))
        if errores:
            res.errores.extend(errores)
            continue
        receta = dict(fila=n0, nombre=nombre, porciones=1, tiempo=None, color=None, descripcion=None,
                      instrucciones=None, ingredientes=ingredientes)
        receta.update({c: v for c, (v, _) in campos.items()})
        res.validos.append(receta)
    return res


def importar_recetas(db: Session, familia_id: int, contenido: bytes,
                     usuario_id: Optional[int] = None) -> ResultadoImportacion:
    """Crea en una sola transacción las recetas válidas de la plantilla con sus ingredientes (todo o nada)."""
    analisis = analizar_importacion_recetas(db, familia_id, contenido)
    if not analisis.validos:
        raise ServiceError("No hay recetas válidas para importar.")
    creados: list[str] = []
    with _transaccion(db):
        for r in analisis.validos:
            try:
                receta = crear_receta(
                    db, familia_id, r["nombre"], porciones_base=r["porciones"], color_ui=r["color"],
                    descripcion=r["descripcion"], instrucciones=r["instrucciones"], tiempo_min=r["tiempo"],
                    usuario_id=usuario_id, confirmar=False)
                for ing in r["ingredientes"]:
                    agregar_ingrediente(db, familia_id, receta.RecetaId, ing["articulo_id"], ing["cantidad"],
                                        unidad=ing["unidad"], nota=ing["nota"], confirmar=False)
            except ServiceError as e:
                raise ServiceError(f"Receta '{r['nombre']}' (fila {r['fila']}): {e} "
                                   "No se importó ninguna receta.") from None
            creados.append(r["nombre"])
    return ResultadoImportacion(creados, analisis.duplicados, analisis.errores)


# ---------------------------------------------------------------------------
# Planificador de Menú (MenuDia)
# ---------------------------------------------------------------------------
MOMENTOS = {"D": "Desayuno", "A": "Almuerzo", "C": "Cena", "S": "Snack"}
# Orden de los momentos dentro del día (el mismo que usa listar_menu).
ORDEN_MOMENTO = {"D": 1, "A": 2, "S": 3, "C": 4}


def dentro_de_momentos(menu: MenuDia, desde: date, hasta: date,
                       momento_desde: Optional[str] = None, momento_hasta: Optional[str] = None) -> bool:
    """True si la comida cae entre (desde, momento_desde) y (hasta, momento_hasta), inclusive."""
    f, orden = menu.MenuDiaFecha, ORDEN_MOMENTO.get(menu.MenuMomento, 9)
    if f < desde or f > hasta:
        return False
    if momento_desde and f == desde and orden < ORDEN_MOMENTO[momento_desde]:
        return False
    if momento_hasta and f == hasta and orden > ORDEN_MOMENTO[momento_hasta]:
        return False
    return True


def _momento(valor: str) -> str:
    m = (valor or "").strip().upper()
    if m not in MOMENTOS:
        raise ServiceError("Momento inválido: use D (Desayuno), A (Almuerzo), C (Cena) o S (Snack).")
    return m


def _comensales(valor) -> int:
    try:
        n = int(valor)
    except (TypeError, ValueError):
        raise ServiceError("Los comensales deben ser un número entero.") from None
    if n < 1:
        raise ServiceError("Debe haber al menos 1 comensal.")
    return n


def _fecha(valor) -> date:
    if isinstance(valor, datetime):
        return valor.date()
    if isinstance(valor, date):
        return valor
    try:
        return date.fromisoformat(str(valor))
    except ValueError:
        raise ServiceError("Fecha inválida (use AAAA-MM-DD).") from None


def _get_menu_dia(db: Session, menu_dia_id: int, familia_id: Optional[int] = None) -> MenuDia:
    q = (
        select(MenuDia)
        .options(joinedload(MenuDia.receta).joinedload(Receta.ingredientes).joinedload(RecetaArticulo.articulo))
        .where(MenuDia.MenuDiaId == menu_dia_id)
        .execution_options(populate_existing=True)
    )
    if familia_id is not None:
        q = q.where(MenuDia.FamiliaId == familia_id)
    menu = db.scalars(q).unique().first()
    if menu is None:
        raise ServiceError("La comida planificada no existe.")
    return menu


def obtener_menu_dia(db: Session, familia_id: int, menu_dia_id: int) -> MenuDia:
    return _get_menu_dia(db, menu_dia_id, familia_id)


def crear_menu_dia(
    db: Session,
    familia_id: int,
    receta_id: int,
    fecha,
    momento: str,
    comensales: int = 1,
    nota: Optional[str] = None,
    usuario_id: Optional[int] = None,
) -> MenuDia:
    receta = _get_receta(db, familia_id, receta_id)
    menu = MenuDia(
        FamiliaId=familia_id,
        RecetaId=receta.RecetaId,
        MenuDiaFecha=_fecha(fecha),
        MenuMomento=_momento(momento),
        MenuComensales=_comensales(comensales),
        MenuDiaNota=_texto(nota, "Nota", 250),
        MenuDiaPreparado=False,
        MenuDiaUsuCrea=usuario_id,
    )
    with _transaccion(db):
        db.add(menu)
    return menu


def crear_menu_dias(
    db: Session,
    familia_id: int,
    receta_id: int,
    fechas: Iterable,
    momento: str,
    comensales: int = 1,
    nota: Optional[str] = None,
    usuario_id: Optional[int] = None,
) -> list[MenuDia]:
    """Asigna la misma receta a varias fechas (mismo momento, comensales y nota) en una sola transacción.

    Las fechas repetidas se ignoran; se devuelven las comidas creadas ordenadas por fecha.
    """
    receta = _get_receta(db, familia_id, receta_id)
    dias = sorted({_fecha(f) for f in (fechas or [])})
    if not dias:
        raise ServiceError("Selecciona al menos un día.")
    mom, com, txt = _momento(momento), _comensales(comensales), _texto(nota, "Nota", 250)
    menus = [
        MenuDia(
            FamiliaId=familia_id,
            RecetaId=receta.RecetaId,
            MenuDiaFecha=d,
            MenuMomento=mom,
            MenuComensales=com,
            MenuDiaNota=txt,
            MenuDiaPreparado=False,
            MenuDiaUsuCrea=usuario_id,
        )
        for d in dias
    ]
    with _transaccion(db):
        db.add_all(menus)
    return menus


def lunes_de(fecha) -> date:
    """Lunes de la semana (lunes a domingo) que contiene `fecha`."""
    d = _fecha(fecha)
    return d - timedelta(days=d.weekday())


def comidas_en_rango(db: Session, familia_id: int, desde, hasta, momento: Optional[str] = None) -> list[MenuDia]:
    """Comidas entre `desde` y `hasta` (inclusive); con `momento`, solo las de ese momento."""
    menu = listar_menu(db, familia_id, desde, hasta)
    if momento:
        m = _momento(momento)
        menu = [x for x in menu if x.MenuMomento == m]
    return menu


def eliminar_comidas_rango(db: Session, familia_id: int, desde, hasta, momento: Optional[str] = None) -> int:
    """Elimina las comidas del rango (todas o solo las de `momento`). Devuelve cuántas eliminó.

    Si alguna ya fue preparada, el stock descontado NO se repone (igual que `eliminar_menu_dia`).
    """
    menu = comidas_en_rango(db, familia_id, desde, hasta, momento)
    if not menu:
        raise ServiceError("No hay comidas para eliminar en ese rango.")
    with _transaccion(db):
        for m in menu:
            db.delete(m)
    return len(menu)


@dataclass
class CopiaMenu:
    origen_desde: date
    origen_hasta: date
    destino_desde: date
    destino_hasta: date
    nuevas: list[tuple[MenuDia, date]]   # (comida de origen, fecha destino)
    omitidas: list[tuple[MenuDia, date]]  # el momento ya estaba ocupado en el destino

    @property
    def dias(self) -> int:
        return (self.origen_hasta - self.origen_desde).days + 1

    @property
    def mismo_dia_semana(self) -> bool:
        return self.origen_desde.weekday() == self.destino_desde.weekday()


def _rango(desde, hasta, nombre: str) -> tuple[date, date]:
    d, h = _fecha(desde), _fecha(hasta)
    if d > h:
        raise ServiceError(f"En el rango de {nombre}, la fecha inicial no puede ser posterior a la final.")
    return d, h


def planificar_copia_rango(db: Session, familia_id: int, origen_desde, origen_hasta, destino_desde, destino_hasta,
                           momento: Optional[str] = None, omitir_ocupados: bool = True) -> CopiaMenu:
    """Calcula (sin guardar) qué comidas del rango de origen se copiarían al rango de destino.

    - Ambos rangos deben tener la misma cantidad de días y no pueden solaparse.
    - Cada comida se copia al día equivalente (1.º día del origen → 1.º día del destino, etc.)
      con su momento, receta, comensales y nota, y queda pendiente.
    - Con `momento` solo copia ese momento (p. ej. solo los almuerzos).
    - Con `omitir_ocupados`, no copia a un día cuyo momento ya tenga una comida en el destino.
    """
    od, oh = _rango(origen_desde, origen_hasta, "origen")
    dd, dh = _rango(destino_desde, destino_hasta, "destino")
    dias_o, dias_d = (oh - od).days + 1, (dh - dd).days + 1
    if dias_o != dias_d:
        raise ServiceError(f"El rango de destino debe tener los mismos días que el de origen: el origen tiene "
                           f"{dias_o} día(s) y el destino {dias_d}.")
    if od <= dh and dd <= oh:
        raise ServiceError("Los rangos de origen y destino no pueden solaparse.")
    desplazamiento = dd - od
    origen_menu = comidas_en_rango(db, familia_id, od, oh, momento)
    ocupados = {(m.MenuDiaFecha, m.MenuMomento) for m in listar_menu(db, familia_id, dd, dh)}
    nuevas, omitidas = [], []
    for m in origen_menu:
        fecha = m.MenuDiaFecha + desplazamiento
        if omitir_ocupados and (fecha, m.MenuMomento) in ocupados:
            omitidas.append((m, fecha))
        else:
            nuevas.append((m, fecha))
    return CopiaMenu(od, oh, dd, dh, nuevas, omitidas)


def copiar_menu_rango(db: Session, familia_id: int, origen_desde, origen_hasta, destino_desde, destino_hasta,
                      momento: Optional[str] = None, omitir_ocupados: bool = True,
                      usuario_id: Optional[int] = None) -> CopiaMenu:
    """Copia la planificación de un rango a otro en una sola transacción (ver `planificar_copia_rango`)."""
    plan = planificar_copia_rango(db, familia_id, origen_desde, origen_hasta, destino_desde, destino_hasta,
                                  momento, omitir_ocupados)
    if not plan.nuevas:
        raise ServiceError("No hay comidas para copiar"
                           + (" (las de origen ya están ocupadas en el destino)." if plan.omitidas else
                              " en el rango de origen."))
    with _transaccion(db):
        db.add_all(
            MenuDia(
                FamiliaId=familia_id,
                RecetaId=m.RecetaId,
                MenuDiaFecha=fecha,
                MenuMomento=m.MenuMomento,
                MenuComensales=m.MenuComensales,
                MenuDiaNota=m.MenuDiaNota,
                MenuDiaPreparado=False,
                MenuDiaUsuCrea=usuario_id,
            )
            for m, fecha in plan.nuevas
        )
    return plan


def comidas_en_momento(db: Session, familia_id: int, fechas: Iterable, momento: str) -> list[MenuDia]:
    """Comidas ya planificadas en esas fechas para el mismo momento (para avisar duplicados)."""
    dias = {_fecha(f) for f in (fechas or [])}
    if not dias:
        return []
    return list(
        db.scalars(
            select(MenuDia)
            .options(joinedload(MenuDia.receta))
            .where(
                MenuDia.FamiliaId == familia_id,
                MenuDia.MenuDiaFecha.in_(dias),
                MenuDia.MenuMomento == _momento(momento),
            )
            .order_by(MenuDia.MenuDiaFecha, MenuDia.MenuDiaId)
        )
    )


def listar_menu(db: Session, familia_id: int, desde, hasta) -> list[MenuDia]:
    """Comidas planificadas entre `desde` y `hasta` (inclusive), ordenadas por fecha y momento, con su receta (sin
    los ingredientes)."""
    d, h = _fecha(desde), _fecha(hasta)
    if d > h:
        raise ServiceError("La fecha inicial no puede ser posterior a la final.")
    orden_momento = case({"D": 1, "A": 2, "S": 3, "C": 4}, value=MenuDia.MenuMomento, else_=9)
    return list(
        db.scalars(
            select(MenuDia)
            .options(joinedload(MenuDia.receta))
            .where(MenuDia.FamiliaId == familia_id, MenuDia.MenuDiaFecha.between(d, h))
            .order_by(MenuDia.MenuDiaFecha, orden_momento, MenuDia.MenuDiaId)
            .execution_options(populate_existing=True)
        )
    )


def actualizar_menu_dia(
    db: Session,
    familia_id: int,
    menu_dia_id: int,
    *,
    receta_id: Optional[int] = None,
    fecha=None,
    momento: Optional[str] = None,
    comensales: Optional[int] = None,
    nota=...,
) -> MenuDia:
    menu = _get_menu_dia(db, menu_dia_id, familia_id)
    if menu.MenuDiaPreparado and (receta_id is not None or comensales is not None):
        raise ServiceError("La comida ya fue preparada; no se puede cambiar la receta ni los comensales.")
    with _transaccion(db):
        if receta_id is not None:
            menu.RecetaId = _get_receta(db, familia_id, receta_id).RecetaId
        if fecha is not None:
            menu.MenuDiaFecha = _fecha(fecha)
        if momento is not None:
            menu.MenuMomento = _momento(momento)
        if comensales is not None:
            menu.MenuComensales = _comensales(comensales)
        if nota is not ...:
            menu.MenuDiaNota = _texto(nota, "Nota", 250)
    return menu


def eliminar_menu_dia(db: Session, familia_id: int, menu_dia_id: int) -> None:
    """Elimina la comida planificada. Si ya fue preparada, el stock descontado NO se repone."""
    menu = _get_menu_dia(db, menu_dia_id, familia_id)
    with _transaccion(db):
        db.delete(menu)


@dataclass
class DescuentoStock:
    articulo_id: int
    articulo_nombre: str
    cantidad_necesaria: Decimal
    stock_anterior: Optional[Decimal]
    stock_nuevo: Optional[Decimal]
    maneja_inventario: bool

    @property
    def faltante(self) -> Decimal:
        """Cantidad que no se pudo cubrir con el stock disponible."""
        if not self.maneja_inventario or self.stock_anterior is None:
            return _CERO
        return max(self.cantidad_necesaria - self.stock_anterior, _CERO)


def calcular_necesidades_menu(menu: MenuDia, ingredientes: Optional[list[RecetaArticulo]] = None
                              ) -> list[tuple[RecetaArticulo, Decimal]]:
    """CantidadNecesaria = RecetaArticuloCantidad * (MenuComensales / RecetaPorcionesBase), de todos los
    ingredientes de la receta o solo de `ingredientes` (los que la página ya cargó)."""
    receta = menu.receta
    base = Decimal(max(receta.RecetaPorcionesBase or 1, 1))
    factor = Decimal(menu.MenuComensales) / base
    return [
        (ing, (Decimal(ing.RecetaArticuloCantidad or 0) * factor).quantize(Decimal("0.0001")))
        for ing in (receta.ingredientes if ingredientes is None else ingredientes)
    ]


def preparar_menu_dia(db: Session, menu_dia_id: int, familia_id: Optional[int] = None) -> list[DescuentoStock]:
    """Marca la comida como preparada y descuenta el stock proporcional a los comensales.

    Para cada ingrediente de la receta calcula
    `CantidadNecesaria = RecetaArticuloCantidad * (MenuComensales / RecetaPorcionesBase)` y, si el
    artículo tiene `ArticuloManejaInventario`, la resta de `ArticuloStock` sin bajar de 0.
    Lo descontado de verdad queda en `MenuDiaDescuento`, para reponer solo eso al desmarcarla.
    Una comida ya preparada no puede descontarse de nuevo.
    """
    menu = _get_menu_dia(db, menu_dia_id, familia_id)
    if menu.MenuDiaPreparado:
        raise ServiceError("Esta comida ya fue marcada como preparada; el stock ya se descontó.")
    resultado: list[DescuentoStock] = []
    with _transaccion(db):
        for ing, necesaria in calcular_necesidades_menu(menu):
            art = ing.articulo
            descontado = _CERO
            if art.ArticuloManejaInventario:
                anterior = Decimal(art.ArticuloStock or 0)
                nuevo = max(anterior - necesaria, _CERO)
                # Un stock negativo (ajuste manual) pasa a 0: ahí no se descontó nada.
                descontado = max(anterior - nuevo, _CERO)
                art.ArticuloStock = nuevo
                resultado.append(DescuentoStock(art.ArticuloId, art.ArticuloNombre, necesaria, anterior, nuevo, True))
            else:
                resultado.append(DescuentoStock(art.ArticuloId, art.ArticuloNombre, necesaria, None, None, False))
            menu.descuentos.append(MenuDiaDescuento(ArticuloId=art.ArticuloId, MenuDiaDescuentoCantidad=descontado))
        menu.MenuDiaPreparado = True
        menu.MenuDiaFechaPreparado = reloj.ahora()
    return resultado


def desmarcar_preparado_menu_dia(
    db: Session, menu_dia_id: int, familia_id: Optional[int] = None
) -> list[DescuentoStock]:
    """Revierte `preparar_menu_dia`: deja la comida como pendiente y repone el stock.

    Suma de vuelta a `ArticuloStock` lo que se descontó de verdad (`MenuDiaDescuento`), que es menos que lo
    que pide la receta si faltó stock. Las comidas preparadas antes de existir ese registro no lo tienen:
    en ellas se repone la cantidad calculada con la receta actual. En cada `DescuentoStock` devuelto,
    `cantidad_necesaria` es lo repuesto y `stock_nuevo` el stock tras la reposición.
    """
    menu = _get_menu_dia(db, menu_dia_id, familia_id)
    if not menu.MenuDiaPreparado:
        raise ServiceError("Esta comida no está marcada como preparada.")
    resultado: list[DescuentoStock] = []
    with _transaccion(db):
        if menu.descuentos:
            a_reponer = [(d.articulo, Decimal(d.MenuDiaDescuentoCantidad or 0)) for d in menu.descuentos]
        else:
            a_reponer = [(ing.articulo, necesaria) for ing, necesaria in calcular_necesidades_menu(menu)]
        for art, cantidad in a_reponer:
            if art.ArticuloManejaInventario:
                anterior = Decimal(art.ArticuloStock or 0)
                nuevo = anterior + cantidad
                art.ArticuloStock = nuevo
                resultado.append(DescuentoStock(art.ArticuloId, art.ArticuloNombre, cantidad, anterior, nuevo, True))
            else:
                resultado.append(DescuentoStock(art.ArticuloId, art.ArticuloNombre, cantidad, None, None, False))
        menu.descuentos.clear()
        menu.MenuDiaPreparado = False
        menu.MenuDiaFechaPreparado = None
    return resultado


# ---------------------------------------------------------------------------
# Listas de Compras (ListaCompra / ListaCompraDetalle)
# ---------------------------------------------------------------------------
# Correspondencia con los nombres funcionales:
#   DetalleCantidadSugerida -> ListaCompraDetalleCantidad
#   DetalleCantidadComprada -> ListaCompraDetalleCantidadComprada
#   DetalleComprado         -> ListaCompraDetalleComprado
#   ListaCostoReal          -> ListaCompraCostoReal
#   ArticuloStockActual     -> ArticuloStock
ESTADOS_LISTA = {"P": "Pendiente", "C": "Comprada"}
_Q4 = Decimal("0.0001")
# Unidades que solo se venden enteras (no venden medio tomate): la cantidad a comprar se redondea hacia arriba.
UNIDADES_ENTERAS = {"und", "unidad", "unidades", "paquete", "paquetes", "bolsa", "bolsas", "caja", "cajas",
                    "lata", "latas", "botella", "botellas", "frasco", "frascos", "docena", "docenas"}


def _cantidad_texto(valor) -> str:
    d = Decimal(str(valor or 0))
    if d == d.to_integral_value():
        return f"{int(d)}"
    return f"{d.normalize():f}".replace(".", ",")


def lista_como_texto(lista: ListaCompra, agrupar_por_pasillo: bool = True, solo_pendientes: bool = False) -> str:
    """Texto plano de la lista para pegar en WhatsApp o en un correo."""
    dets = [d for d in lista.detalles if not (solo_pendientes and d.ListaCompraDetalleComprado)]
    dets.sort(key=lambda d: clave_alfabetica(d.articulo.ArticuloNombre))
    lineas = [f"🛒 {lista.ListaCompraNombre}"]
    if lista.ListaCompraFechaDesde and lista.ListaCompraFechaHasta:
        lineas.append(f"Menú del {lista.ListaCompraFechaDesde.strftime('%d/%m/%Y')} "
                      f"al {lista.ListaCompraFechaHasta.strftime('%d/%m/%Y')}")

    def linea(d: ListaCompraDetalle) -> str:
        unidad = d.ListaCompraDetalleUnidad or d.articulo.ArticuloUnidad
        marca = "✅" if d.ListaCompraDetalleComprado else "▫️"
        return f"{marca} {d.articulo.ArticuloNombre} — {_cantidad_texto(d.ListaCompraDetalleCantidad)} {unidad}"

    if agrupar_por_pasillo:
        grupos: dict[str, list] = {}
        for d in sorted(dets, key=lambda d: (d.articulo.ArticuloPasillo is None,
                                             clave_alfabetica(d.articulo.ArticuloPasillo))):
            grupos.setdefault(d.articulo.ArticuloPasillo or "Sin pasillo", []).append(d)
        for pasillo, items in grupos.items():
            lineas += ["", f"*{pasillo}*", *(linea(d) for d in items)]
    else:
        lineas += ["", *(linea(d) for d in dets)]
    lineas += ["", f"{len(dets)} artículo(s)"]
    return "\n".join(lineas)


def es_unidad_entera(unidad: Optional[str]) -> bool:
    return (unidad or "").strip().casefold() in UNIDADES_ENTERAS


def redondear_compra(cantidad, unidad: Optional[str]) -> Decimal:
    """Cantidad a comprar: hacia arriba al entero si la unidad es entera (2,3 und → 3), si no a 4 decimales."""
    c = Decimal(str(cantidad))
    if es_unidad_entera(unidad):
        return c.to_integral_value(rounding=ROUND_CEILING).quantize(_Q4)
    return c.quantize(_Q4)


def _get_lista(db: Session, lista_id: int, familia_id: Optional[int] = None) -> ListaCompra:
    q = (
        select(ListaCompra)
        .options(selectinload(ListaCompra.detalles).options(selectinload(ListaCompraDetalle.articulo),
                                                            joinedload(ListaCompraDetalle.marca)))
        .where(ListaCompra.ListaCompraId == lista_id)
        .execution_options(populate_existing=True)
    )
    if familia_id is not None:
        q = q.where(ListaCompra.FamiliaId == familia_id)
    lista = db.scalars(q).first()
    if lista is None:
        raise ServiceError("La lista de compras no existe.")
    return lista


def obtener_lista_compra(db: Session, familia_id: int, lista_id: int) -> ListaCompra:
    return _get_lista(db, lista_id, familia_id)


def listar_listas_compra(db: Session, familia_id: int, estado: Optional[str] = None, *,
                         resumen: bool = False) -> list[ListaCompra]:
    """Listas de la familia: pendientes primero, luego las más recientes. Con `resumen` solo carga los detalles
    (para contarlos), sin sus artículos. Todo va en una consulta; los gastos de una lista los da
    `movimientos_lista()`."""
    orden_estado = case({"P": 0, "C": 1}, value=ListaCompra.ListaEstado, else_=9)
    q = (
        select(ListaCompra)
        .options(joinedload(ListaCompra.detalles) if resumen
                 else joinedload(ListaCompra.detalles).options(joinedload(ListaCompraDetalle.articulo),
                                                               joinedload(ListaCompraDetalle.marca)))
        .where(ListaCompra.FamiliaId == familia_id)
        .order_by(orden_estado, ListaCompra.ListaCompraFechaCrea.desc(), ListaCompra.ListaCompraId.desc())
        .execution_options(populate_existing=True)
    )
    if estado is not None:
        q = q.where(ListaCompra.ListaEstado == estado)
    return list(db.scalars(q).unique())


@dataclass
class ComidaUso:
    fecha: date
    momento: str  # D/A/S/C
    comensales: int
    cantidad: Decimal  # necesaria para esa comida
    preparada: bool


@dataclass
class UsoReceta:
    receta_id: int
    receta_nombre: str
    cantidad: Decimal  # por RecetaPorcionesBase
    unidad: str
    porciones_base: int
    comidas: list[ComidaUso]  # del rango de menú de la lista

    @property
    def cantidad_menu(self) -> Decimal:
        return sum((c.cantidad for c in self.comidas if not c.preparada), _CERO)


def recetas_por_articulo_lista(db: Session, familia_id: int, lista: ListaCompra) -> dict[int, list[UsoReceta]]:
    """Por cada artículo de la lista, las recetas activas que lo usan como ingrediente.

    Si la lista nació de un rango de menú, cada receta trae las comidas de ese rango (y momentos)
    en que aparece, con la cantidad necesaria. Orden: primero las recetas del menú, luego alfabético.
    """
    art_ids = {d.ArticuloId for d in lista.detalles}
    if not art_ids:
        return {}
    ingredientes = db.scalars(
        select(RecetaArticulo)
        .join(Receta, Receta.RecetaId == RecetaArticulo.RecetaId)
        .options(joinedload(RecetaArticulo.receta), joinedload(RecetaArticulo.articulo))
        .where(Receta.FamiliaId == familia_id, RecetaArticulo.ArticuloId.in_(art_ids))
        .order_by(RecetaArticulo.RecetaArticuloId)
    ).all()
    por_receta: dict[int, list[RecetaArticulo]] = {}  # también de recetas inactivas que sigan en el menú
    for ing in ingredientes:
        por_receta.setdefault(ing.RecetaId, []).append(ing)

    comidas: dict[tuple[int, int], list[ComidaUso]] = {}
    d, h = lista.ListaCompraFechaDesde, lista.ListaCompraFechaHasta
    if d is not None and h is not None:
        menus = db.scalars(
            select(MenuDia)
            .options(joinedload(MenuDia.receta))
            .where(MenuDia.FamiliaId == familia_id, MenuDia.MenuDiaFecha.between(d, h))
            .order_by(MenuDia.MenuDiaFecha)
        ).all()
        menus = [m for m in menus
                 if dentro_de_momentos(m, d, h, lista.ListaCompraMomentoDesde, lista.ListaCompraMomentoHasta)]
        menus.sort(key=lambda m: (m.MenuDiaFecha, ORDEN_MOMENTO.get(m.MenuMomento, 9)))
        for menu in menus:
            for ing, necesaria in calcular_necesidades_menu(menu, por_receta.get(menu.RecetaId, [])):
                comidas.setdefault((ing.ArticuloId, menu.RecetaId), []).append(ComidaUso(
                    menu.MenuDiaFecha, menu.MenuMomento, menu.MenuComensales, necesaria,
                    bool(menu.MenuDiaPreparado)))

    resultado: dict[int, list[UsoReceta]] = {}
    for ing in ingredientes:
        r = ing.receta
        if r.RecetaEstado != "A":
            continue
        resultado.setdefault(ing.ArticuloId, []).append(UsoReceta(
            r.RecetaId, r.RecetaNombre, Decimal(ing.RecetaArticuloCantidad or 0),
            ing.RecetaArticuloUnidad or ing.articulo.ArticuloUnidad, r.RecetaPorcionesBase or 1,
            comidas.get((ing.ArticuloId, r.RecetaId), [])))
    for usos in resultado.values():
        usos.sort(key=lambda u: (not u.comidas, clave_alfabetica(u.receta_nombre)))
    return resultado


def generar_lista_compra(
    db: Session,
    familia_id: int,
    fecha_inicio,
    fecha_fin,
    nombre: Optional[str] = None,
    usuario_id: Optional[int] = None,
    frecuencia: Optional[str] = None,
    momento_desde: Optional[str] = None,
    momento_hasta: Optional[str] = None,
    incluir_marcados: bool = True,
) -> ListaCompra:
    """Genera una lista de compras para el rango (inclusive) y, opcionalmente, una frecuencia.

    `momento_desde` / `momento_hasta` acotan el primer y el último día: p. ej. desde la cena del
    domingo hasta el almuerzo del domingo siguiente (orden del día: desayuno, almuerzo, snack, cena).
    Las cantidades de artículos en unidades enteras (und, paquete) se redondean hacia arriba.

    Consolida `CantidadNecesaria = RecetaArticuloCantidad * (MenuComensales / RecetaPorcionesBase)`
    por `ArticuloId` sobre las comidas aún no preparadas (las preparadas ya consumieron su stock).
    - Solo artículos que manejan inventario:
      sugerida = max(0, requerida_menu + ArticuloStockMinimo - ArticuloStock); se omite si es 0.
      Así también entran artículos que no están en recetas (aseo, café…) cuando su stock cae
      por debajo del mínimo que se quiere tener en casa.
    - Los que no manejan inventario (p. ej. arroz por bolsa) NO se incluyen: se agregan
      manualmente con `agregar_item_lista` cuando se acaban.
    - Con `frecuencia` (S/Q/M) solo incluye artículos con esa `ArticuloFrecuenciaCompra`.
    - Con `incluir_marcados`, agrega los artículos marcados para comprar (de cualquier frecuencia, con o
      sin inventario) como parte manual y les quita la marca.
    """
    d, h = _fecha(fecha_inicio), _fecha(fecha_fin)
    if d > h:
        raise ServiceError("La fecha inicial no puede ser posterior a la final.")
    frecuencia = _frecuencia(frecuencia)
    m_desde = _momento(momento_desde) if momento_desde else None
    m_hasta = _momento(momento_hasta) if momento_hasta else None
    if d == h and m_desde and m_hasta and ORDEN_MOMENTO[m_desde] > ORDEN_MOMENTO[m_hasta]:
        raise ServiceError("En un mismo día, el momento inicial no puede ser posterior al final.")

    necesidades, hay_menus = _necesidades_compra(db, familia_id, d, h, frecuencia, m_desde, m_hasta)
    marcados = listar_por_comprar(db, familia_id) if incluir_marcados else []
    if not necesidades and not marcados:
        if not hay_menus:
            raise ServiceError("No hay comidas pendientes en ese rango, ni artículos por debajo del stock mínimo, "
                               "ni artículos marcados para comprar.")
        raise ServiceError("El inventario actual cubre todo el menú del rango; no hay nada que comprar. "
                           "Marca artículos para comprar o agrégalos manualmente.")

    prefijo = f"Compras {FRECUENCIAS[frecuencia][0]}" if frecuencia else "Compras"
    ini = d.strftime("%d/%m") + (f" {MOMENTOS[m_desde].lower()}" if m_desde else "")
    fin = h.strftime("%d/%m/%Y") + (f" {MOMENTOS[m_hasta].lower()}" if m_hasta else "")
    lista = ListaCompra(
        FamiliaId=familia_id,
        ListaCompraNombre=_texto(nombre, "Nombre", 100) or f"{prefijo} {ini} - {fin}"[:100],
        ListaCompraFecha=reloj.hoy(),
        ListaCompraFechaDesde=d,
        ListaCompraFechaHasta=h,
        ListaCompraFrecuencia=frecuencia,
        ListaCompraMomentoDesde=m_desde,
        ListaCompraMomentoHasta=m_hasta,
        ListaEstado="P",
        ListaCompraTotal=_CERO,
        ListaCompraUsuCrea=usuario_id,
    )
    with _transaccion(db):
        db.add(lista)
        for art, sugerida in necesidades.values():
            lista.detalles.append(ListaCompraDetalle(
                ArticuloId=art.ArticuloId, ListaCompraDetalleCantidad=sugerida,
                ListaCompraDetalleCantidadManual=_CERO, ListaCompraDetalleCantidadComprada=sugerida,
                ListaCompraDetalleUnidad=art.ArticuloUnidad, ListaCompraDetallePrecio=art.ArticuloPrecioReferencia,
                ListaCompraDetalleComprado=False))
        for art in marcados:
            _sumar_manual(lista, art, art.ArticuloCantidadPorComprar or 1)
            art.ArticuloPorComprar, art.ArticuloCantidadPorComprar = False, None
        db.flush()
        _recalcular_total_lista(lista)
    return _get_lista(db, lista.ListaCompraId)


@dataclass
class VistaPreviaLista:
    """Lo que incluiría `generar_lista_compra` con los mismos parámetros, sin guardar nada."""
    incluidos: int            # artículos distintos que tendría la lista
    por_menu: int             # calculados por menú y stock mínimo
    marcados: int             # marcados para comprar
    manuales: list[str]       # de compra manual que usa el menú y quedan fuera
    hay_menus: bool           # hay comidas pendientes en el rango
    otra_frecuencia: list[str]  # hacen falta, pero quedan fuera por no ser de la frecuencia elegida


def previsualizar_lista_compra(db: Session, familia_id: int, fecha_inicio, fecha_fin,
                               frecuencia: Optional[str] = None, momento_desde: Optional[str] = None,
                               momento_hasta: Optional[str] = None,
                               incluir_marcados: bool = True,
                               activos: Optional[list[Articulo]] = None) -> VistaPreviaLista:
    """Cuenta qué artículos entrarían en la lista (para mostrarlo antes de generarla). Con `activos` (todos los
    artículos activos de la familia, ya cargados) solo consulta el menú."""
    d, h = _fecha(fecha_inicio), _fecha(fecha_fin)
    if d > h:
        raise ServiceError("La fecha inicial no puede ser posterior a la final.")
    frecuencia = _frecuencia(frecuencia)
    m_desde = _momento(momento_desde) if momento_desde else None
    m_hasta = _momento(momento_hasta) if momento_hasta else None
    manuales: dict[int, Articulo] = {}
    # Se calculan todas las frecuencias y se separan aquí: así se avisa de lo que falta y queda fuera sin otra consulta.
    todas, hay_menus = _necesidades_compra(db, familia_id, d, h, None, m_desde, m_hasta,
                                           manuales=manuales, activos=activos)

    def es_de_la_lista(art: Articulo) -> bool:
        return frecuencia is None or art.ArticuloFrecuenciaCompra == frecuencia

    necesidades = {i for i, (a, _) in todas.items() if es_de_la_lista(a)}
    marcados = ({a.ArticuloId for a in listar_por_comprar(db, familia_id, activos=activos)}
                if incluir_marcados else set())
    fuera = sorted((a.ArticuloNombre for i, a in manuales.items() if i not in marcados and es_de_la_lista(a)),
                   key=str.casefold)
    otra = sorted((a.ArticuloNombre for i, (a, _) in todas.items() if i not in necesidades | marcados), key=str.casefold)
    return VistaPreviaLista(incluidos=len(necesidades | marcados), por_menu=len(necesidades),
                            marcados=len(marcados), manuales=fuera, hay_menus=hay_menus, otra_frecuencia=otra)


def _necesidades_compra(db: Session, familia_id: int, d: Optional[date], h: Optional[date],
                        frecuencia: Optional[str], m_desde: Optional[str], m_hasta: Optional[str],
                        incluir_minimo: bool = True,
                        manuales: Optional[dict[int, Articulo]] = None,
                        activos: Optional[list[Articulo]] = None) -> tuple[dict[int, tuple[Articulo, Decimal]], bool]:
    """Cantidad calculada por artículo con inventario: max(0, requerida_menu + mínimo − stock), redondeada.

    Devuelve ({ArticuloId: (artículo, cantidad > 0)}, hubo_comidas_en_el_rango). Sin rango (d/h None)
    solo considera la reposición del stock mínimo (si `incluir_minimo`). Si se pasa `manuales`, lo llena con
    los artículos de compra manual (sin inventario) que usa el menú del rango y que por eso no se incluyen.
    `activos`: todos los artículos activos, si ya se cargaron, para no consultar los que están bajo el mínimo.
    """
    menus = [] if d is None or h is None else db.scalars(
        select(MenuDia)
        .options(
            joinedload(MenuDia.receta).joinedload(Receta.ingredientes).joinedload(RecetaArticulo.articulo)
        )
        .where(
            MenuDia.FamiliaId == familia_id,
            MenuDia.MenuDiaFecha.between(d, h),
            MenuDia.MenuDiaPreparado.is_(False),
        )
        .execution_options(populate_existing=True)
    ).unique().all()
    menus = [m for m in menus if dentro_de_momentos(m, d, h, m_desde, m_hasta)]

    def aplica(art: Articulo) -> bool:
        return art.ArticuloManejaInventario and (frecuencia is None or art.ArticuloFrecuenciaCompra == frecuencia)

    requerido: dict[int, Decimal] = {}
    articulos: dict[int, Articulo] = {}
    for menu in menus:
        for ing, necesaria in calcular_necesidades_menu(menu):
            if not aplica(ing.articulo):
                art = ing.articulo
                if (manuales is not None and not art.ArticuloManejaInventario and art.ArticuloEstado == "A"
                        and (frecuencia is None or art.ArticuloFrecuenciaCompra == frecuencia)):
                    manuales[art.ArticuloId] = art
                continue
            requerido[ing.ArticuloId] = requerido.get(ing.ArticuloId, _CERO) + necesaria
            articulos[ing.ArticuloId] = ing.articulo

    # Reposición de stock mínimo para artículos de la frecuencia aunque el menú no los use.
    q_min = select(Articulo).where(
        Articulo.FamiliaId == familia_id,
        Articulo.ArticuloEstado == "A",
        Articulo.ArticuloManejaInventario.is_(True),
        Articulo.ArticuloStockMinimo > 0,
        Articulo.ArticuloStock < Articulo.ArticuloStockMinimo,
    )
    if frecuencia is not None:
        q_min = q_min.where(Articulo.ArticuloFrecuenciaCompra == frecuencia)
    if incluir_minimo:
        bajo_minimo = db.scalars(q_min) if activos is None else [
            a for a in activos if a.ArticuloManejaInventario and (a.ArticuloStockMinimo or 0) > 0
            and a.ArticuloStock is not None and a.ArticuloStock < a.ArticuloStockMinimo
            and (frecuencia is None or a.ArticuloFrecuenciaCompra == frecuencia)]
        for art in bajo_minimo:
            requerido.setdefault(art.ArticuloId, _CERO)
            articulos[art.ArticuloId] = art

    resultado: dict[int, tuple[Articulo, Decimal]] = {}
    for art_id, req in requerido.items():
        art = articulos[art_id]
        if art.ArticuloEstado != "A":
            continue
        sugerida = redondear_compra(
            max(req + Decimal(art.ArticuloStockMinimo or 0) - Decimal(art.ArticuloStock or 0), _CERO),
            art.ArticuloUnidad)
        if sugerida > 0:
            resultado[art_id] = (art, sugerida)
    return resultado, bool(menus)


def _sumar_manual(lista: ListaCompra, art: Articulo, cantidad, unidad: Optional[str] = None,
                  precio=None) -> ListaCompraDetalle:
    """Suma `cantidad` como parte manual del artículo en la lista (crea el detalle si no existe)."""
    if art.ArticuloManejaInventario:
        unidad_final = art.ArticuloUnidad
    else:
        unidad_final = _texto(unidad, "Unidad", 20) or unidad_compra_articulo(art)
    cant = redondear_compra(_dec(cantidad, "Cantidad", estricto=True).quantize(_Q4), unidad_final)
    precio_dec = _dec(precio, "Precio", permitir_none=True)
    if precio_dec is None and art.ArticuloManejaInventario:
        precio_dec = art.ArticuloPrecioReferencia  # precio por ArticuloUnidad
    existente = next((x for x in lista.detalles if x.ArticuloId == art.ArticuloId), None)
    if existente is not None:
        if (existente.ListaCompraDetalleUnidad or art.ArticuloUnidad) != unidad_final:
            raise ServiceError(
                f"'{art.ArticuloNombre}' ya está en la lista en '{existente.ListaCompraDetalleUnidad}'; "
                "quítalo de la lista y vuelve a agregarlo con la unidad que quieras.")
        existente.ListaCompraDetalleCantidad = Decimal(existente.ListaCompraDetalleCantidad) + cant
        existente.ListaCompraDetalleCantidadManual = Decimal(existente.ListaCompraDetalleCantidadManual or 0) + cant
        existente.ListaCompraDetalleCantidadComprada = existente.ListaCompraDetalleCantidad
        if precio_dec is not None:
            existente.ListaCompraDetallePrecio = precio_dec
        return existente
    det = ListaCompraDetalle(
        ArticuloId=art.ArticuloId, ListaCompraDetalleCantidad=cant, ListaCompraDetalleCantidadManual=cant,
        ListaCompraDetalleCantidadComprada=cant, ListaCompraDetalleUnidad=unidad_final,
        ListaCompraDetallePrecio=precio_dec, ListaCompraDetalleComprado=False)
    det.articulo = art
    lista.detalles.append(det)
    return det


def _recalcular_total_lista(lista: ListaCompra) -> None:
    total = sum(
        (Decimal(d.ListaCompraDetalleCantidad) * Decimal(d.ListaCompraDetallePrecio)
         for d in lista.detalles if d.ListaCompraDetallePrecio is not None),
        _CERO,
    )
    lista.ListaCompraTotal = total.quantize(_Q4)


def unidad_compra_articulo(art: Articulo) -> str:
    """Unidad con que se agrega a la lista: la de compra si no maneja inventario, si no la del stock."""
    if not art.ArticuloManejaInventario and art.ArticuloUnidadCompra:
        return art.ArticuloUnidadCompra
    return art.ArticuloUnidad


def agregar_item_lista(
    db: Session,
    familia_id: int,
    articulo_id: int,
    cantidad=1,
    *,
    lista_id: Optional[int] = None,
    unidad: Optional[str] = None,
    precio=None,
    usuario_id: Optional[int] = None,
) -> ListaCompra:
    """Agrega manualmente un artículo a una lista pendiente (p. ej. "1 bolsa de arroz" cuando se acaba).

    - Sin `lista_id` crea una lista nueva "Compras dd/mm/aaaa".
    - Si el artículo maneja inventario, la unidad es siempre `ArticuloUnidad` (lo comprado se suma al
      stock en esa unidad). Si no, la unidad es libre y por defecto `ArticuloUnidadCompra`.
    - Si el artículo ya está en la lista con la misma unidad, suma la cantidad.
    """
    art = _get_articulo(db, familia_id, articulo_id)
    _dec(cantidad, "Cantidad", estricto=True)
    _dec(precio, "Precio", permitir_none=True)

    if lista_id is None:
        lista = ListaCompra(
            FamiliaId=familia_id,
            ListaCompraNombre=f"Compras {reloj.hoy().strftime('%d/%m/%Y')}",
            ListaCompraFecha=reloj.hoy(),
            ListaEstado="P",
            ListaCompraTotal=_CERO,
            ListaCompraUsuCrea=usuario_id,
        )
        db.add(lista)
    else:
        lista = _get_lista(db, lista_id, familia_id)
        if lista.ListaEstado != "P":
            raise ServiceError("Solo se pueden agregar artículos a listas pendientes.")

    with _transaccion(db):
        _sumar_manual(lista, art, cantidad, unidad, precio)
        db.flush()
        _recalcular_total_lista(lista)
    return _get_lista(db, lista.ListaCompraId)


# ---------------------------------------------------------------------------
# Artículos marcados para comprar
# ---------------------------------------------------------------------------
def marcar_para_comprar(db: Session, familia_id: int, articulo_id: int, cantidad=None) -> Articulo:
    """Marca el artículo para la próxima lista (cantidad en su unidad de compra; por defecto 1)."""
    art = _get_articulo(db, familia_id, articulo_id)
    if art.ArticuloEstado != "A":
        raise ServiceError(f"'{art.ArticuloNombre}' está inactivo.")
    cant = None if cantidad in (None, "", 0) else _dec(cantidad, "Cantidad", estricto=True).quantize(_Q4)
    with _transaccion(db):
        art.ArticuloPorComprar, art.ArticuloCantidadPorComprar = True, cant
    return art


def desmarcar_para_comprar(db: Session, familia_id: int, articulo_id: int) -> Articulo:
    art = _get_articulo(db, familia_id, articulo_id)
    with _transaccion(db):
        art.ArticuloPorComprar, art.ArticuloCantidadPorComprar = False, None
    return art


def articulos_por_atender(db: Session, familia_id: int) -> tuple[list[Articulo], list[Articulo]]:
    """(con bajo stock, por nombre; marcados para comprar, como `listar_por_comprar`), en una sola consulta."""
    arts = list(db.scalars(
        select(Articulo).where(
            Articulo.FamiliaId == familia_id, Articulo.ArticuloEstado == "A",
            or_(Articulo.ArticuloPorComprar.is_(True),
                and_(Articulo.ArticuloStockMinimo > 0, Articulo.ArticuloStock <= Articulo.ArticuloStockMinimo)))
        .order_by(func.lower(Articulo.ArticuloNombre))))
    return (sorted((a for a in arts if es_bajo_stock(a)), key=lambda a: clave_alfabetica(a.ArticuloNombre)),
            listar_por_comprar(db, familia_id, activos=arts))


def listar_por_comprar(db: Session, familia_id: int, *, activos: Optional[list[Articulo]] = None) -> list[Articulo]:
    """Artículos activos marcados para comprar, por pasillo y nombre. Si la página ya cargó todos los artículos
    activos, pasarlos en `activos` evita otra consulta."""
    if activos is None:
        activos = db.scalars(select(Articulo).where(Articulo.FamiliaId == familia_id, Articulo.ArticuloEstado == "A",
                                                    Articulo.ArticuloPorComprar.is_(True)))
    arts = [a for a in activos if a.ArticuloPorComprar]
    return sorted(arts, key=lambda a: (a.ArticuloPasillo is None, clave_alfabetica(a.ArticuloPasillo or ""),
                                       clave_alfabetica(a.ArticuloNombre)))


def agregar_marcados_a_lista(db: Session, familia_id: int, lista_id: Optional[int] = None,
                             usuario_id: Optional[int] = None) -> ListaCompra:
    """Agrega los artículos marcados a una lista pendiente (o a una nueva sin `lista_id`) y quita la marca."""
    marcados = listar_por_comprar(db, familia_id)
    if not marcados:
        raise ServiceError("No hay artículos marcados para comprar.")
    if lista_id is None:
        lista = ListaCompra(FamiliaId=familia_id, ListaCompraNombre=f"Compras {reloj.hoy().strftime('%d/%m/%Y')}",
                            ListaCompraFecha=reloj.hoy(), ListaEstado="P", ListaCompraTotal=_CERO,
                            ListaCompraUsuCrea=usuario_id)
        db.add(lista)
    else:
        lista = _get_lista(db, lista_id, familia_id)
        if lista.ListaEstado != "P":
            raise ServiceError("Solo se pueden agregar artículos a listas pendientes.")
    with _transaccion(db):
        for art in marcados:
            _sumar_manual(lista, art, art.ArticuloCantidadPorComprar or 1)
            art.ArticuloPorComprar, art.ArticuloCantidadPorComprar = False, None
        db.flush()
        _recalcular_total_lista(lista)
    return _get_lista(db, lista.ListaCompraId)


# ---------------------------------------------------------------------------
# Recalcular una lista pendiente
# ---------------------------------------------------------------------------
@dataclass
class CambioLista:
    articulo: str
    antes: Decimal
    despues: Decimal
    unidad: str
    motivo: str


@dataclass
class ResultadoRecalculo:
    cambios: list[CambioLista]
    avisos: list[str]  # manuales que el stock ya cubre (si no se quitaron)


def recalcular_lista_compra(db: Session, familia_id: int, lista_id: int, *, incluir_stock_minimo: bool = True,
                            quitar_manuales_cubiertos: bool = False) -> ResultadoRecalculo:
    """Recalcula una lista pendiente con el stock y el menú actuales, conservando lo agregado a mano.

    - Parte calculada: se vuelve a calcular con los mismos criterios de la lista (rango, momentos y
      frecuencia; sin rango solo reposición de stock mínimo si `incluir_stock_minimo`). Si el stock ya
      cubre un artículo calculado, se quita; si ahora falta otro, se agrega.
    - Parte manual: se conserva. Se quita si el artículo ya no está activo. Si el artículo maneja
      inventario, no lo pide el cálculo y su stock está por encima del mínimo, se avisa (o se quita
      con `quitar_manuales_cubiertos`).
    - Las cantidades compradas vuelven a la cantidad sugerida y se recalcula el total estimado.
    """
    lista = _get_lista(db, lista_id, familia_id)
    if lista.ListaEstado != "P":
        raise ServiceError("Solo se pueden recalcular listas pendientes.")
    d, h = lista.ListaCompraFechaDesde, lista.ListaCompraFechaHasta
    necesidades, _ = _necesidades_compra(db, familia_id, d, h, lista.ListaCompraFrecuencia,
                                         lista.ListaCompraMomentoDesde, lista.ListaCompraMomentoHasta,
                                         incluir_minimo=incluir_stock_minimo or d is not None)
    cambios: list[CambioLista] = []
    avisos: list[str] = []
    with _transaccion(db):
        for det in list(lista.detalles):
            art = det.articulo
            unidad = det.ListaCompraDetalleUnidad or art.ArticuloUnidad
            antes = Decimal(det.ListaCompraDetalleCantidad)
            manual = min(Decimal(det.ListaCompraDetalleCantidadManual or 0), antes)
            if art.ArticuloEstado != "A":
                lista.detalles.remove(det)
                cambios.append(CambioLista(art.ArticuloNombre, antes, _CERO, unidad, "artículo inactivo"))
                continue
            calc = necesidades.pop(art.ArticuloId, (art, _CERO))[1] if unidad == art.ArticuloUnidad else _CERO
            if manual > 0 and art.ArticuloManejaInventario and calc == 0 and \
                    Decimal(art.ArticuloStock or 0) > Decimal(art.ArticuloStockMinimo or 0):
                texto = (f"{art.ArticuloNombre}: tienes {fmt_cantidad(art.ArticuloStock)} {art.ArticuloUnidad} "
                         f"(mínimo {fmt_cantidad(art.ArticuloStockMinimo)})")
                if quitar_manuales_cubiertos:
                    manual = _CERO
                else:
                    avisos.append(texto)
            despues = calc + manual
            if despues <= 0:
                lista.detalles.remove(det)
                motivo = "el stock ya lo cubre" if art.ArticuloManejaInventario else "sin cantidad"
                cambios.append(CambioLista(art.ArticuloNombre, antes, _CERO, unidad, motivo))
                continue
            if despues != antes:
                cambios.append(CambioLista(art.ArticuloNombre, antes, despues, unidad,
                                           "más necesidad" if despues > antes else "menos necesidad"))
            det.ListaCompraDetalleCantidad = despues
            det.ListaCompraDetalleCantidadManual = manual
            det.ListaCompraDetalleCantidadComprada = despues
            if det.ListaCompraDetallePrecio is None and art.ArticuloManejaInventario:
                det.ListaCompraDetallePrecio = art.ArticuloPrecioReferencia
        for art, sugerida in necesidades.values():  # lo que ahora falta y no estaba
            nuevo = ListaCompraDetalle(
                ArticuloId=art.ArticuloId, ListaCompraDetalleCantidad=sugerida, ListaCompraDetalleCantidadManual=_CERO,
                ListaCompraDetalleCantidadComprada=sugerida, ListaCompraDetalleUnidad=art.ArticuloUnidad,
                ListaCompraDetallePrecio=art.ArticuloPrecioReferencia, ListaCompraDetalleComprado=False)
            nuevo.articulo = art
            lista.detalles.append(nuevo)
            cambios.append(CambioLista(art.ArticuloNombre, _CERO, sugerida, art.ArticuloUnidad, "nuevo faltante"))
        db.flush()
        _recalcular_total_lista(lista)
    return ResultadoRecalculo(cambios, avisos)


def redondear_lista_compra(db: Session, familia_id: int, lista_id: int) -> list[tuple[str, Decimal, Decimal, str]]:
    """Redondea hacia arriba las cantidades en unidades enteras de una lista pendiente.

    Útil para listas generadas antes de que existiera el redondeo. Devuelve
    [(artículo, cantidad_anterior, cantidad_nueva, unidad)] de lo que cambió.
    """
    lista = _get_lista(db, lista_id, familia_id)
    if lista.ListaEstado != "P":
        raise ServiceError("Solo se pueden modificar listas pendientes.")
    cambios = []
    with _transaccion(db):
        for d in lista.detalles:
            unidad = d.ListaCompraDetalleUnidad or d.articulo.ArticuloUnidad
            nueva = redondear_compra(d.ListaCompraDetalleCantidad, unidad)
            if nueva != Decimal(d.ListaCompraDetalleCantidad):
                cambios.append((d.articulo.ArticuloNombre, Decimal(d.ListaCompraDetalleCantidad), nueva, unidad))
                d.ListaCompraDetalleCantidad = nueva
            if d.ListaCompraDetalleCantidadComprada is not None:
                d.ListaCompraDetalleCantidadComprada = redondear_compra(d.ListaCompraDetalleCantidadComprada, unidad)
        _recalcular_total_lista(lista)
    return cambios


@dataclass(frozen=True)
class ItemQuitado:
    """Lo necesario para devolver a su lista un artículo quitado (`restaurar_item_lista`)."""
    lista_id: int
    articulo_id: int
    articulo_nombre: str
    pasillo: Optional[str]
    cantidad: Decimal
    cantidad_manual: Decimal
    cantidad_comprada: Optional[Decimal]
    unidad: Optional[str]
    precio: Optional[Decimal]
    marca: Optional[MarcaCompra]


def quitar_item_lista(db: Session, familia_id: int, detalle_id: int) -> ItemQuitado:
    """Quita un ítem de una lista pendiente y recalcula su total estimado. Devuelve lo que hace falta para deshacerlo."""
    det = db.scalars(
        select(ListaCompraDetalle)
        .join(ListaCompra, ListaCompra.ListaCompraId == ListaCompraDetalle.ListaCompraId)
        .where(ListaCompraDetalle.ListaCompraDetalleId == detalle_id, ListaCompra.FamiliaId == familia_id)
    ).first()
    if det is None:
        raise ServiceError("El artículo ya no está en la lista.")
    lista = _get_lista(db, det.ListaCompraId, familia_id)
    if lista.ListaEstado != "P":
        raise ServiceError("Solo se pueden modificar listas pendientes.")
    quitado = ItemQuitado(
        lista.ListaCompraId, det.ArticuloId, det.articulo.ArticuloNombre, det.articulo.ArticuloPasillo,
        det.ListaCompraDetalleCantidad,
        det.ListaCompraDetalleCantidadManual, det.ListaCompraDetalleCantidadComprada, det.ListaCompraDetalleUnidad,
        det.ListaCompraDetallePrecio, marca_de_detalle(det))
    with _transaccion(db):
        lista.detalles.remove(det)  # delete-orphan
        db.flush()
        _recalcular_total_lista(lista)
    return quitado


def restaurar_item_lista(db: Session, familia_id: int, item: ItemQuitado) -> None:
    """Deshace `quitar_item_lista`: devuelve el artículo a su lista como estaba, también lo marcado y escrito."""
    lista = _get_lista(db, item.lista_id, familia_id)
    if lista.ListaEstado != "P":
        raise ServiceError("Solo se pueden modificar listas pendientes.")
    if any(d.ArticuloId == item.articulo_id for d in lista.detalles):
        raise ServiceError(f"'{item.articulo_nombre}' ya está otra vez en la lista.")
    _get_articulo(db, familia_id, item.articulo_id)
    m = item.marca
    with _transaccion(db):
        lista.detalles.append(ListaCompraDetalle(
            ArticuloId=item.articulo_id, ListaCompraDetalleCantidad=item.cantidad,
            ListaCompraDetalleCantidadManual=item.cantidad_manual,
            ListaCompraDetalleCantidadComprada=item.cantidad_comprada, ListaCompraDetalleUnidad=item.unidad,
            ListaCompraDetallePrecio=item.precio, ListaCompraDetalleComprado=False,
            marca=None if m is None else ListaCompraMarca(
                MarcaComprado=m.comprado, MarcaTotal=_dec(m.total, "Total pagado", permitir_none=True),
                MarcaCantidad=_dec(m.cantidad, "Cantidad comprada"),
                MarcaCantidadLista=_dec(m.cantidad_lista, "Cantidad de la lista"))))
        db.flush()
        _recalcular_total_lista(lista)


@dataclass(frozen=True)
class MarcaCompra:
    """Lo marcado y escrito en un artículo de una lista pendiente (ver `ListaCompraMarca`)."""
    comprado: bool
    total: Optional[float]
    cantidad: float
    cantidad_lista: float


def marca_de_detalle(det: ListaCompraDetalle) -> Optional[MarcaCompra]:
    """La marca guardada del artículo (None = sin marcar)."""
    m = det.marca
    if m is None:
        return None
    return MarcaCompra(m.MarcaComprado, None if m.MarcaTotal is None else float(m.MarcaTotal),
                       float(m.MarcaCantidad), float(m.MarcaCantidadLista))


def guardar_marcas_lista(db: Session, familia_id: int, lista_id: int,
                         marcas: dict[int, Optional[MarcaCompra]]) -> None:
    """Guarda lo marcado en una lista pendiente ({ListaCompraDetalleId: marca, o None para borrarla}). Solo toca esos
    artículos, así dos personas pueden marcar a la vez; se omiten los que ya no están en la lista."""
    if not marcas:
        return
    with _transaccion(db):
        detalles = db.scalars(
            select(ListaCompraDetalle)
            .join(ListaCompra, ListaCompra.ListaCompraId == ListaCompraDetalle.ListaCompraId)
            .options(joinedload(ListaCompraDetalle.marca))
            .where(ListaCompra.ListaCompraId == lista_id, ListaCompra.FamiliaId == familia_id,
                   ListaCompra.ListaEstado == "P", ListaCompraDetalle.ListaCompraDetalleId.in_(list(marcas))))
        for det in detalles:
            marca = marcas[det.ListaCompraDetalleId]
            if marca is None:
                det.marca = None  # delete-orphan
                continue
            if det.marca is None:
                det.marca = ListaCompraMarca()
            det.marca.MarcaComprado = bool(marca.comprado)
            det.marca.MarcaTotal = _dec(marca.total, "Total pagado", permitir_none=True)
            det.marca.MarcaCantidad = _dec(marca.cantidad, "Cantidad comprada")
            det.marca.MarcaCantidadLista = _dec(marca.cantidad_lista, "Cantidad de la lista")


@dataclass
class Abastecimiento:
    articulo_id: int
    articulo_nombre: str
    cantidad: Decimal
    stock_anterior: Optional[Decimal]
    stock_nuevo: Optional[Decimal]
    maneja_inventario: bool
    precio_unitario: Optional[Decimal] = None  # pagado, calculado desde el total del ítem
    precio_referencia_anterior: Optional[Decimal] = None
    precio_referencia_actualizado: bool = False


# ---------------------------------------------------------------------------
# Precios pagados y comparación
# ---------------------------------------------------------------------------
# Al cerrar una lista, ListaCompraDetallePrecio guarda el precio por unidad realmente pagado
# (total del ítem / cantidad comprada) cuando se registra el total; si no, conserva el precio de
# referencia con que se generó la lista.
def precio_unitario(total, cantidad) -> Optional[Decimal]:
    """Total pagado / cantidad comprada; None si falta alguno o la cantidad es 0."""
    if total is None or cantidad is None:
        return None
    t, c = Decimal(str(total)), Decimal(str(cantidad))
    if t <= 0 or c <= 0:
        return None
    return (t / c).quantize(_Q4)


def variacion_precio(nuevo, anterior) -> Optional[Decimal]:
    """Variación porcentual de `nuevo` frente a `anterior` (positiva = subió)."""
    if nuevo is None or anterior is None or Decimal(str(anterior)) <= 0:
        return None
    return ((Decimal(str(nuevo)) - Decimal(str(anterior))) / Decimal(str(anterior)) * 100).quantize(Decimal("0.1"))


@dataclass(frozen=True)
class PrecioPagado:
    articulo_id: int
    precio_unitario: Decimal
    unidad: str
    fecha: Optional[datetime]
    lista_nombre: str
    lista_id: int
    supermercado: Optional[str] = None


def _detalles_pagados(listas: list[ListaCompra], articulo_ids: Iterable[int]) -> list[tuple[ListaCompraDetalle, ListaCompra]]:
    """Artículos comprados con precio registrado, de la compra más reciente a la más antigua."""
    ids = set(articulo_ids)
    compradas = sorted((l for l in listas if l.ListaEstado == "C"), reverse=True,
                       key=lambda l: (l.ListaCompraFechaCompra or datetime.min, l.ListaCompraId))
    return [(d, l) for l in compradas for d in l.detalles
            if d.ArticuloId in ids and d.ListaCompraDetalleComprado and d.ListaCompraDetallePrecio is not None]


def ultimos_precios_pagados(listas: list[ListaCompra], articulo_ids: Iterable[int],
                            antes_de: Optional[ListaCompra] = None) -> dict[int, PrecioPagado]:
    """Último precio unitario pagado por artículo en listas ya compradas.

    `listas`: todas las de la familia (`listar_listas_compra`). No consulta la base si los supermercados ya están
    cargados en la sesión. Con `antes_de` solo considera compras anteriores a esa lista (para comparar el
    histórico de una lista cerrada con la compra previa, y no consigo misma).
    """
    if antes_de is not None:
        limite = antes_de.ListaCompraFechaCompra
        listas = [l for l in listas if l.ListaCompraId != antes_de.ListaCompraId and (
            limite is None or (l.ListaCompraFechaCompra is not None and l.ListaCompraFechaCompra < limite))]
    res: dict[int, PrecioPagado] = {}
    for det, lista in _detalles_pagados(listas, articulo_ids):
        if det.ArticuloId in res:
            continue
        res[det.ArticuloId] = PrecioPagado(
            det.ArticuloId, Decimal(det.ListaCompraDetallePrecio),
            det.ListaCompraDetalleUnidad or det.articulo.ArticuloUnidad,
            lista.ListaCompraFechaCompra, lista.ListaCompraNombre, lista.ListaCompraId,
            det.supermercado.SupermercadoNombre if det.supermercado else None,
        )
    return res


# ---------------------------------------------------------------------------
# Supermercados: dónde se compra cada artículo y comparación de precios
# ---------------------------------------------------------------------------
SUPERMERCADO_NOMBRE_MAX = 60


def listar_supermercados(db: Session, familia_id: int, incluir_inactivos: bool = False) -> list[Supermercado]:
    """Supermercados de la familia por nombre (solo los activos, salvo `incluir_inactivos`)."""
    q = select(Supermercado).where(Supermercado.FamiliaId == familia_id)
    if not incluir_inactivos:
        q = q.where(Supermercado.SupermercadoEstado == "A")
    return list(db.scalars(q.order_by(func.lower(Supermercado.SupermercadoNombre))))


def _get_supermercado(db: Session, familia_id: int, supermercado_id: int, solo_activo: bool = False) -> Supermercado:
    sup = db.scalars(select(Supermercado).where(Supermercado.SupermercadoId == int(supermercado_id),
                                                Supermercado.FamiliaId == familia_id)).first()
    if sup is None:
        raise ServiceError("El supermercado no existe.")
    if solo_activo and sup.SupermercadoEstado != "A":
        raise ServiceError(f"El supermercado '{sup.SupermercadoNombre}' está inactivo.")
    return sup


def _nombre_supermercado(db: Session, familia_id: int, nombre: str, excluir_id: Optional[int] = None) -> str:
    nombre = _texto(nombre, "Nombre del supermercado", SUPERMERCADO_NOMBRE_MAX, obligatorio=True)
    # En Python: lower() de SQLite solo pasa a minúsculas el ASCII (Éxito ≠ éxito).
    otro = next((x for x in listar_supermercados(db, familia_id, incluir_inactivos=True)
                 if x.SupermercadoNombre.casefold() == nombre.casefold() and x.SupermercadoId != excluir_id), None)
    if otro is not None:
        estado = "" if otro.SupermercadoEstado == "A" else " (inactivo: reactívalo)"
        raise ServiceError(f"Ya existe el supermercado '{otro.SupermercadoNombre}'{estado}.")
    return nombre


def crear_supermercado(db: Session, familia_id: int, nombre: str) -> Supermercado:
    sup = Supermercado(FamiliaId=familia_id, SupermercadoNombre=_nombre_supermercado(db, familia_id, nombre),
                       SupermercadoEstado="A")
    with _transaccion(db):
        db.add(sup)
    return sup


def actualizar_supermercado(db: Session, familia_id: int, supermercado_id: int, *, nombre: Optional[str] = None,
                            activo: Optional[bool] = None) -> Supermercado:
    """Renombra (`nombre`) o desactiva/reactiva (`activo`) un supermercado; el historial de compras se conserva."""
    sup = _get_supermercado(db, familia_id, supermercado_id)
    nuevo = None if nombre is None else _nombre_supermercado(db, familia_id, nombre, excluir_id=sup.SupermercadoId)
    with _transaccion(db):
        if nuevo is not None:
            sup.SupermercadoNombre = nuevo
        if activo is not None:
            sup.SupermercadoEstado = "A" if activo else "I"
    return sup


def compras_por_supermercado(db: Session, familia_id: int) -> dict[int, int]:
    """{SupermercadoId: `compras_supermercado`} de los que tienen compras, en una sola consulta."""
    return {sup_id: n for sup_id, n in db.execute(
        select(ListaCompraDetalle.SupermercadoId, func.count())
        .join(ListaCompra, ListaCompra.ListaCompraId == ListaCompraDetalle.ListaCompraId)
        .where(ListaCompra.FamiliaId == familia_id, ListaCompraDetalle.SupermercadoId.is_not(None))
        .group_by(ListaCompraDetalle.SupermercadoId)).all()}


def compras_supermercado(db: Session, familia_id: int, supermercado_id: int) -> int:
    """Número de artículos comprados registrados en ese supermercado."""
    return db.scalar(select(func.count()).select_from(ListaCompraDetalle)
                     .join(ListaCompra, ListaCompra.ListaCompraId == ListaCompraDetalle.ListaCompraId)
                     .where(ListaCompra.FamiliaId == familia_id,
                            ListaCompraDetalle.SupermercadoId == int(supermercado_id))) or 0


def eliminar_supermercado(db: Session, familia_id: int, supermercado_id: int) -> bool:
    """Elimina el supermercado si no tiene compras; si las tiene lo desactiva para no perder el historial
    de precios. Devuelve True si se eliminó, False si se desactivó."""
    sup = _get_supermercado(db, familia_id, supermercado_id)
    usado = compras_supermercado(db, familia_id, sup.SupermercadoId) > 0
    with _transaccion(db):
        if usado:
            sup.SupermercadoEstado = "I"
        else:
            db.delete(sup)
    return not usado


def asignar_supermercados_lista(db: Session, familia_id: int, lista_id: int,
                                cambios: dict[int, Optional[int]]) -> int:
    """Cambia dónde se compró cada artículo de una lista ({detalle_id: supermercado_id o None = sin indicar}),
    p. ej. en compras pasadas. Devuelve cuántos cambiaron."""
    lista = _get_lista(db, lista_id, familia_id)
    por_id = {d.ListaCompraDetalleId: d for d in lista.detalles}
    ajenos = {int(k) for k in cambios} - set(por_id)
    if ajenos:
        raise ServiceError(f"Ítems que no pertenecen a la lista: {sorted(ajenos)}.")
    for sup_id in {v for v in cambios.values() if v not in (None, "")}:
        _get_supermercado(db, familia_id, sup_id)
    n = 0
    with _transaccion(db):
        for det_id, sup_id in cambios.items():
            det = por_id[int(det_id)]
            nuevo = None if sup_id in (None, "") else int(sup_id)
            if det.SupermercadoId != nuevo:
                det.SupermercadoId = nuevo
                n += 1
    return n


@dataclass(frozen=True)
class PrecioSupermercado:
    supermercado_id: int
    supermercado: str
    precio_unitario: Decimal
    unidad: str
    fecha: Optional[datetime]
    lista_id: int


def precios_por_supermercado(listas: list[ListaCompra],
                             articulo_ids: Iterable[int]) -> dict[int, list[PrecioSupermercado]]:
    """Último precio unitario pagado por artículo en cada supermercado (listas compradas, con precio y
    supermercado registrados), del más barato al más caro. Solo son comparables los de la misma unidad.
    `listas`: como en `ultimos_precios_pagados`."""
    vistos: set = set()
    res: dict[int, list[PrecioSupermercado]] = {}
    for det, lista in _detalles_pagados(listas, articulo_ids):
        sup = det.supermercado
        if sup is None:
            continue
        unidad = det.ListaCompraDetalleUnidad or det.articulo.ArticuloUnidad
        clave = (det.ArticuloId, sup.SupermercadoId, unidad)
        if clave in vistos:
            continue
        vistos.add(clave)
        res.setdefault(det.ArticuloId, []).append(PrecioSupermercado(
            sup.SupermercadoId, sup.SupermercadoNombre, Decimal(det.ListaCompraDetallePrecio), unidad,
            lista.ListaCompraFechaCompra, lista.ListaCompraId))
    for precios in res.values():
        precios.sort(key=lambda p: (p.unidad, p.precio_unitario, p.supermercado.casefold()))
    return res


def mas_barato(precios: list[PrecioSupermercado], unidad: str) -> Optional[PrecioSupermercado]:
    """El precio más bajo en esa unidad (None si no hay)."""
    return next((p for p in precios if p.unidad == unidad), None)


@dataclass
class _ItemComprado:
    cantidad: Optional[Decimal]
    total: Optional[Decimal]
    supermercado_id: Optional[int] = None


def _normalizar_items(items_comprados: Iterable) -> dict[int, _ItemComprado]:
    """Acepta IDs de detalle o dicts {"detalle_id", "cantidad"?, "total"?, "supermercado_id"?, "comprado"?}.

    Devuelve {detalle_id: _ItemComprado} solo para los ítems marcados como comprados.
    `total` es lo pagado por ese ítem (opcional; 0 o None = no registrado); `supermercado_id`, dónde se compró.
    """
    res: dict[int, _ItemComprado] = {}
    for item in items_comprados or []:
        if isinstance(item, dict):
            if not item.get("comprado", True):
                continue
            det_id = int(item["detalle_id"])
            cant = item.get("cantidad")
            total = _dec(item.get("total"), "Total pagado", permitir_none=True)
            sup = item.get("supermercado_id")
            res[det_id] = _ItemComprado(
                None if cant is None else _dec(cant, "Cantidad comprada", estricto=True),
                total if total else None,
                None if sup in (None, "") else int(sup),
            )
        else:
            res[int(item)] = _ItemComprado(None, None)
    return res


@dataclass
class RepartoGasto:
    """Porción del costo real de una compra asignada a una subcategoría (por el pasillo de sus artículos)."""
    subcategoria: Optional[SubCategoria]
    monto: Decimal
    articulos: list[str]
    por_pasillo: bool  # False = artículos sin pasillo asociado (van a la subcategoría elegida)

    @property
    def subcategoria_id(self) -> Optional[int]:
        return self.subcategoria.SubCategoriaId if self.subcategoria else None

    @property
    def nombre(self) -> str:
        if self.subcategoria is None:
            return "Sin subcategoría"
        return f"{self.subcategoria.categoria.CategoriaNombre} › {self.subcategoria.SubCategoriaNombre}"


def repartir_gasto_lista(detalles: Iterable[ListaCompraDetalle], costo, mapa: dict[str, SubCategoria],
                         defecto: Optional[SubCategoria] = None, items: Optional[dict] = None) -> list[RepartoGasto]:
    """Reparte `costo` entre subcategorías según el pasillo de cada artículo comprado (sin tocar la BD).

    - `mapa`: {pasillo casefold: subcategoría} (ver `mapa_pasillos`).
    - El peso de cada artículo es su total pagado o, si no se informó, cantidad × precio (de la lista o
      de referencia). El costo se distribuye proporcional a esos pesos, en pesos enteros, y el residuo
      va a la porción mayor para que la suma sea exactamente `costo`.
    - Artículos sin pasillo asociado (o si ningún artículo tiene precio) van a `defecto`.
    - `items` = {detalle_id: {"cantidad", "total"}} para previsualizar antes de cerrar; si se omite,
      usa los detalles marcados como comprados con sus valores guardados.
    """
    costo = Decimal(str(costo or 0))
    if costo <= 0:
        return []
    grupos: dict[Optional[int], RepartoGasto] = {}
    pesos: dict[Optional[int], Decimal] = {}
    for det in detalles:
        if items is not None:
            if det.ListaCompraDetalleId not in items:
                continue
            it = items[det.ListaCompraDetalleId]
            cant = Decimal(str(it.get("cantidad") or 0))
            total = Decimal(str(it.get("total") or 0))
        else:
            if not det.ListaCompraDetalleComprado:
                continue
            cant = Decimal(det.ListaCompraDetalleCantidadComprada or det.ListaCompraDetalleCantidad or 0)
            total = _CERO
        art = det.articulo
        precio = Decimal(det.ListaCompraDetallePrecio or art.ArticuloPrecioReferencia or 0)
        peso = total if total > 0 else cant * precio
        sub = mapa.get((art.ArticuloPasillo or "").strip().casefold()) if art.ArticuloPasillo else None
        destino = sub or defecto
        clave = destino.SubCategoriaId if destino else None
        grupo = grupos.setdefault(clave, RepartoGasto(destino, _CERO, [], sub is not None))
        grupo.por_pasillo = grupo.por_pasillo or sub is not None
        grupo.articulos.append(art.ArticuloNombre)
        pesos[clave] = pesos.get(clave, _CERO) + peso
    total_pesos = sum(pesos.values(), _CERO)
    if not grupos or total_pesos <= 0:
        return [RepartoGasto(defecto, costo, [a for g in grupos.values() for a in g.articulos], False)]
    for clave, grupo in grupos.items():
        grupo.monto = (costo * pesos[clave] / total_pesos).quantize(Decimal("1"))
    resultado = sorted((g for g in grupos.values()), key=lambda g: g.monto, reverse=True)
    resultado[0].monto += costo - sum((g.monto for g in resultado), _CERO)
    return [g for g in resultado if g.monto > 0]


def _asentar_reparto(db: Session, lista: ListaCompra, cuenta_id: int, reparto: list[RepartoGasto],
                     fecha: date, usuario_id: Optional[int], tarjeta: Optional[dict] = None,
                     monto_cuenta=None) -> list[Movimiento]:
    """Registra un Gasto por porción del reparto, los enlaza a la lista y deja el mayor en `MovimientoId`.
    Debe llamarse dentro de una transacción (si alguno falla, p. ej. por cupo, no se registra ninguno).

    Si la cuenta es una tarjeta de crédito, cada Gasto queda además como compra con tarjeta
    (`CompraTarjeta`, como en Tarjetas › Nueva compra) con las opciones de `tarjeta`:
    `{"cuotas": int, "tasa": % M.V., "etiquetas": [(nombre, monto)]}` (todo opcional; por defecto 1 cuota
    sin interés). El reparto entre etiquetas es sobre el costo total y se prorratea entre los gastos.

    El costo de la lista es en pesos. Si la cuenta es en otra moneda, `monto_cuenta` es lo que salió de ella: se
    reparte en la misma proporción, y las etiquetas van en esa moneda."""
    from models import ListaCompraMovimiento

    cuenta = _get_cuenta(db, lista.FamiliaId, cuenta_id, solo_activa=True)
    es_tarjeta = cuenta.CuentaTipo == "TCR"
    opciones = tarjeta or {}
    cuotas = _cuotas(opciones.get("cuotas") or 1) if es_tarjeta else None
    tasa = _tasa(opciones.get("tasa") or 0) if es_tarjeta else None
    unidad = unidad_moneda(cuenta)
    total = sum((Decimal(r.monto) for r in reparto), _CERO)
    sale = _importe_en_cuenta(cuenta, total, monto_cuenta)
    if sale != total:
        partes_cuenta = [(sale * Decimal(r.monto) / total).quantize(unidad) for r in reparto]
        partes_cuenta[0] += sale - sum(partes_cuenta, _CERO)  # el primero es el mayor: recibe el redondeo
        reparto = [replace(r, monto=p) for r, p in zip(reparto, partes_cuenta) if p > 0]
        total = sale
    etiquetas = (_distribucion_etiquetas(db, lista.FamiliaId, opciones.get("etiquetas"), total)
                 if es_tarjeta else [])
    partes = _prorratear_etiquetas(etiquetas, [Decimal(r.monto) for r in reparto], total, unidad)
    movs = []
    for r, parte in zip(reparto, partes):
        sufijo = f" · {r.subcategoria.SubCategoriaNombre}" if len(reparto) > 1 and r.subcategoria else ""
        descripcion = f"Compra despensa #{lista.ListaCompraId}{sufijo}"
        mov = registrar_movimiento(db, lista.FamiliaId, cuenta_id, "Gasto", r.monto, fecha=fecha,
                                   subcategoria_id=r.subcategoria_id,
                                   descripcion=(f"💳 {descripcion} ({cuotas} cuota(s))" if es_tarjeta
                                                else descripcion),
                                   usuario_id=usuario_id, confirmar=False)
        db.add(ListaCompraMovimiento(ListaCompraId=lista.ListaCompraId, MovimientoId=mov.MovimientoId))
        if es_tarjeta:
            _compra_de_gasto(db, mov, descripcion, cuotas, tasa, parte)
        movs.append(mov)
    lista.MovimientoId = movs[0].MovimientoId if movs else None
    return movs


def _compra_de_gasto(db: Session, mov: Movimiento, descripcion: str, cuotas: int, tasa: Decimal, reparto: list,
                     guardar: bool = True):
    """Crea la compra con tarjeta (`CompraTarjeta`) de un Gasto ya registrado en una tarjeta de crédito, para que
    salga en Tarjetas. `reparto`: [(Etiqueta, monto)]. No confirma: va dentro de la transacción del Gasto. Con
    `guardar=False` tampoco la envía a la base: lo hace quien llama, con varias a la vez."""
    from models import CompraTarjeta

    compra = CompraTarjeta(
        FamiliaId=mov.FamiliaId, CuentaId=mov.CuentaId, CompraTarjetaDescripcion=descripcion,
        CompraTarjetaFecha=mov.MovimientoFecha, CompraTarjetaValorTotal=mov.MovimientoMonto,
        CompraTarjetaSaldo=mov.MovimientoMonto, CompraTarjetaCuotas=cuotas, CompraTarjetaTasa=tasa,
        CompraTarjetaEstado="A", CompraTarjetaUsuCrea=mov.MovimientoUsuCrea, MovimientoId=mov.MovimientoId,
    )
    _asignar_distribucion(db, compra, reparto)
    db.add(compra)
    if guardar:
        db.flush()
    return compra


def _prorratear_etiquetas(etiquetas: list, montos: list[Decimal], total: Decimal,
                          unidad: Decimal = Decimal(1)) -> list[list]:
    """Reparte [(Etiqueta, monto)] del total entre varias porciones en proporción a `montos`:
    una lista [(Etiqueta, parte)] por porción. La última porción recibe el redondeo y ninguna supera su monto."""
    if not etiquetas or total <= 0:
        return [[] for _ in montos]
    partes: list[list] = []
    asignado = {e.EtiquetaId: _CERO for e, _ in etiquetas}
    for i, monto in enumerate(montos):
        fila = []
        for etiqueta, importe in etiquetas:
            if i == len(montos) - 1:
                parte = Decimal(importe) - asignado[etiqueta.EtiquetaId]
            else:
                parte = (Decimal(importe) * monto / total).quantize(unidad)
            asignado[etiqueta.EtiquetaId] += parte
            fila.append([etiqueta, parte])
        exceso = sum((p for _, p in fila), _CERO) - monto
        for par in sorted(fila, key=lambda x: -x[1]):  # redondeo: nunca más que el valor de la porción
            if exceso <= 0:
                break
            quita = min(exceso, par[1])
            par[1] -= quita
            exceso -= quita
        partes.append([(e, p) for e, p in fila if p > 0])
    return partes


def _reparto_para(db: Session, lista: ListaCompra, costo: Decimal, subcategoria_id: Optional[int],
                  repartir_por_pasillo: bool) -> list[RepartoGasto]:
    defecto = _get_subcategoria(db, lista.FamiliaId, subcategoria_id) if subcategoria_id else None
    mapa = mapa_pasillos(db, lista.FamiliaId) if repartir_por_pasillo else {}
    if not mapa:
        return [RepartoGasto(defecto, costo, [], False)]
    return repartir_gasto_lista(lista.detalles, costo, mapa, defecto)


def movimientos_lista(db: Session, lista_id: int, solo_activos: bool = True) -> list[Movimiento]:
    """Gastos en Finanzas enlazados a la lista (activos por defecto), del mayor al menor."""
    from models import ListaCompraMovimiento

    q = (
        select(Movimiento)
        .join(ListaCompraMovimiento, ListaCompraMovimiento.MovimientoId == Movimiento.MovimientoId)
        .options(joinedload(Movimiento.cuenta).joinedload(Cuenta.moneda),
                 joinedload(Movimiento.subcategoria).joinedload(SubCategoria.categoria))
        .where(ListaCompraMovimiento.ListaCompraId == lista_id)
        .order_by(Movimiento.MovimientoMonto.desc(), Movimiento.MovimientoId)
    )
    if solo_activos:
        q = q.where(Movimiento.MovimientoEstado == "A")
    return list(db.scalars(q))


def finalizar_lista_compra(
    db: Session,
    lista_id: int,
    costo_real,
    items_comprados: list,
    familia_id: Optional[int] = None,
    actualizar_precio_referencia: bool = False,
    cuenta_id: int | None = None,
    subcategoria_id: int | None = None,
    usuario_id: Optional[int] = None,
    repartir_por_pasillo: bool = True,
    tarjeta: Optional[dict] = None,
    parcial: bool = False,
    monto_cuenta=None,
) -> "ResultadoCompra":
    """Cierra la compra en una única transacción atómica.

    - Con `parcial` (compra parcial) solo se compra lo marcado: esos artículos pasan a una lista nueva ya
      comprada (`<nombre> · compra parcial <dd/mm>`, con los mismos criterios de la original) y la lista
      original sigue pendiente con lo que falta, con su total estimado recalculado. Si se marcó todo, es igual
      a cerrar la lista. Todo lo demás (stock, precios, supermercado, gasto) aplica a la lista comprada.

    - Con `cuenta_id` y `costo_real > 0`, asienta en Finanzas el costo real como "Gasto"
      ("Compra despensa #<lista_id>"). Con `repartir_por_pasillo` y pasillos asociados a subcategorías
      del presupuesto, crea un Gasto por subcategoría según el pasillo de los artículos (ver
      `repartir_gasto_lista`); lo que no tenga pasillo asociado va a `subcategoria_id`. Cada gasto queda
      enlazado en `ListaCompraMovimiento` y el mayor en `ListaCompra.MovimientoId`. Si alguno falla
      (p. ej. cupo insuficiente) no se cierra nada. Si la cuenta es una tarjeta de crédito, cada Gasto queda
      también como compra con tarjeta con las cuotas, tasa y etiquetas de `tarjeta` (ver `_asentar_reparto`). El costo real
      es en pesos: si la cuenta es en otra moneda, `monto_cuenta` es lo que salió de ella.

    - `items_comprados`: IDs de `ListaCompraDetalle` comprados, o dicts
      `{"detalle_id": int, "cantidad": Decimal, "total": Decimal}` con la cantidad real comprada y,
      opcionalmente, lo pagado por el ítem. Los detalles no incluidos quedan como no comprados.
    - Si se informa `total`, guarda en `ListaCompraDetallePrecio` el precio por unidad pagado.
    - Con `actualizar_precio_referencia`, copia ese precio a `ArticuloPrecioReferencia` cuando la
      unidad comprada es la del artículo, y recalcula el costo de las recetas que lo usan.
    - Cambia `ListaEstado` a "C" y guarda el costo real.
    - Por cada detalle comprado cuyo artículo maneja inventario, suma la cantidad comprada al stock.
    Devuelve el abastecimiento, la lista que quedó comprada y cuántos artículos siguen pendientes.
    """
    lista = _get_lista(db, lista_id, familia_id)
    if lista.ListaEstado != "P":
        raise ServiceError("La lista ya fue cerrada.")
    costo = _dec(costo_real, "Costo real")
    comprados = _normalizar_items(items_comprados)
    por_id = {det.ListaCompraDetalleId: det for det in lista.detalles}
    ajenos = set(comprados) - set(por_id)
    if ajenos:
        raise ServiceError(f"Ítems que no pertenecen a la lista: {sorted(ajenos)}.")
    if not comprados:
        raise ServiceError("Marca al menos un artículo como comprado.")
    for sup_id in {i.supermercado_id for i in comprados.values() if i.supermercado_id is not None}:
        _get_supermercado(db, lista.FamiliaId, sup_id, solo_activo=True)

    resultado: list[Abastecimiento] = []
    recetas: set[int] = set()
    pendientes = len(por_id) - len(comprados) if parcial else 0
    with _transaccion(db):
        if pendientes:
            lista = _separar_compra_parcial(db, lista, [por_id[i] for i in comprados], usuario_id)
            por_id = {i: por_id[i] for i in comprados}
        for det_id, det in por_id.items():
            det.marca = None  # delete-orphan: lo marcado solo vale mientras la lista está pendiente
            det.ListaCompraDetalleComprado = det_id in comprados
            if not det.ListaCompraDetalleComprado:
                continue
            item = comprados[det_id]
            det.SupermercadoId = item.supermercado_id
            if item.cantidad is not None:
                det.ListaCompraDetalleCantidadComprada = item.cantidad
            cant = Decimal(det.ListaCompraDetalleCantidadComprada or det.ListaCompraDetalleCantidad)
            det.ListaCompraDetalleCantidadComprada = cant
            art = det.articulo
            ab = Abastecimiento(art.ArticuloId, art.ArticuloNombre, cant, None, None, art.ArticuloManejaInventario)
            pu = precio_unitario(item.total, cant)
            if pu is not None:
                det.ListaCompraDetallePrecio = pu
                ab.precio_unitario = pu
                ab.precio_referencia_anterior = art.ArticuloPrecioReferencia
                misma_unidad = (det.ListaCompraDetalleUnidad or art.ArticuloUnidad) == art.ArticuloUnidad
                if actualizar_precio_referencia and misma_unidad and pu != art.ArticuloPrecioReferencia:
                    art.ArticuloPrecioReferencia = pu
                    ab.precio_referencia_actualizado = True
                    recetas.update(_recetas_que_usan(db, art.ArticuloId))
            if art.ArticuloManejaInventario:
                ab.stock_anterior = Decimal(art.ArticuloStock or 0)
                art.ArticuloStock = ab.stock_anterior + cant
                ab.stock_nuevo = art.ArticuloStock
            resultado.append(ab)
        if recetas:
            _recalcular_recetas(db, recetas)
        lista.ListaEstado = "C"
        lista.ListaCompraCostoReal = costo
        lista.ListaCompraFechaCompra = reloj.ahora()
        if cuenta_id is not None and costo > 0:
            reparto = _reparto_para(db, lista, costo, subcategoria_id, repartir_por_pasillo)
            _asentar_reparto(db, lista, cuenta_id, reparto, lista.ListaCompraFechaCompra.date(), usuario_id,
                             tarjeta, monto_cuenta)
    return ResultadoCompra(resultado, lista.ListaCompraId, pendientes)


@dataclass
class ResultadoCompra:
    abastecidos: list  # [Abastecimiento]
    lista_id: int  # lista que quedó comprada (la nueva si fue compra parcial)
    pendientes: int  # artículos que siguen en la lista original (0 = se cerró toda)


def _separar_compra_parcial(db: Session, lista: ListaCompra, comprados: list, usuario_id: Optional[int]) -> ListaCompra:
    """Mueve los detalles comprados a una lista nueva (pendiente hasta que se cierre en la misma transacción) con
    los criterios de la original, y recalcula el estimado de ambas. Debe llamarse dentro de una transacción."""
    sufijo = f" · compra parcial {reloj.hoy().strftime('%d/%m')}"
    nueva = ListaCompra(
        FamiliaId=lista.FamiliaId, ListaCompraNombre=lista.ListaCompraNombre[:100 - len(sufijo)] + sufijo,
        ListaCompraFecha=lista.ListaCompraFecha, ListaCompraFechaDesde=lista.ListaCompraFechaDesde,
        ListaCompraFechaHasta=lista.ListaCompraFechaHasta, ListaCompraFrecuencia=lista.ListaCompraFrecuencia,
        ListaCompraMomentoDesde=lista.ListaCompraMomentoDesde, ListaCompraMomentoHasta=lista.ListaCompraMomentoHasta,
        ListaEstado="P", ListaCompraUsuCrea=usuario_id, ListaCompraOrigenId=lista.ListaCompraId,
    )
    db.add(nueva)
    db.flush()
    for det in comprados:
        det.lista = nueva  # back_populates lo saca de la lista original (no es huérfano: no se borra)
    _recalcular_total_lista(lista)
    _recalcular_total_lista(nueva)
    return nueva


def eliminar_lista_compra(db: Session, familia_id: int, lista_id: int) -> None:
    """Elimina una lista pendiente (las compradas se conservan como histórico). Sus compras parciales quedan
    sin lista de origen (al anularlas vuelven a quedar pendientes por sí mismas)."""
    lista = _get_lista(db, lista_id, familia_id)
    if lista.ListaEstado != "P":
        raise ServiceError("Solo se pueden eliminar listas pendientes.")
    with _transaccion(db):
        for parcial in db.scalars(select(ListaCompra).where(ListaCompra.ListaCompraOrigenId == lista.ListaCompraId)):
            parcial.ListaCompraOrigenId = None
        db.delete(lista)  # cascade elimina sus detalles


def origen_pendiente(db: Session, lista: ListaCompra) -> Optional[ListaCompra]:
    """Lista pendiente de la que salió una compra parcial (None si no fue parcial o su origen ya no está pendiente)."""
    if lista.ListaCompraOrigenId is None:
        return None
    origen = db.get(ListaCompra, lista.ListaCompraOrigenId)
    return origen if origen is not None and origen.ListaEstado == "P" else None


@dataclass
class AnulacionCompra:
    lista_id: int  # lista pendiente donde quedaron los artículos
    a_origen: bool  # True = era una compra parcial y sus artículos volvieron a la lista de origen
    gastos: int  # gastos (o compras con tarjeta) anulados en Finanzas
    stock_insuficiente: list[str]  # artículos cuyo stock no alcanzaba para descontar lo comprado (quedan en 0)


def anular_compra_lista(db: Session, familia_id: int, lista_id: int) -> AnulacionCompra:
    """Deshace la compra de una lista comprada, en una transacción:

    - Descuenta del stock lo que se compró (sin bajar de 0; avisa en `stock_insuficiente`).
    - Anula sus gastos en Finanzas (devuelve el saldo o el cupo); si un gasto es una compra con tarjeta, anula la
      compra (`_anular_compra_tarjeta`).
    - Si fue una compra parcial y su lista de origen sigue pendiente, los artículos vuelven a ella (sumando la
      cantidad si el artículo ya estaba) y la lista parcial se elimina. Si no, la lista vuelve a quedar pendiente
      con sus artículos sin marcar.
    - Los precios de referencia que se hubieran actualizado al comprar no se revierten.
    """
    from models import CompraTarjeta

    lista = _get_lista(db, lista_id, familia_id)
    if lista.ListaEstado != "C":
        raise ServiceError("Solo se puede anular la compra de una lista comprada.")
    origen = origen_pendiente(db, lista)
    movs = movimientos_lista(db, lista.ListaCompraId)
    insuficiente: list[str] = []
    with _transaccion(db):
        for mov in movs:
            compra = db.scalars(select(CompraTarjeta).where(CompraTarjeta.MovimientoId == mov.MovimientoId,
                                                            CompraTarjeta.CompraTarjetaEstado == "A")).first()
            if compra is not None:
                _anular_compra_tarjeta(db, compra)
            else:
                _anular_movimiento(db, mov)
        for det in list(lista.detalles):
            art = det.articulo
            if det.ListaCompraDetalleComprado and art.ArticuloManejaInventario:
                cant = Decimal(det.ListaCompraDetalleCantidadComprada or 0)
                stock = Decimal(art.ArticuloStock or 0)
                if cant > stock:
                    insuficiente.append(art.ArticuloNombre)
                art.ArticuloStock = max(stock - cant, _CERO)
            det.ListaCompraDetalleComprado = False
            det.ListaCompraDetalleCantidadComprada = det.ListaCompraDetalleCantidad
            det.SupermercadoId = None
        lista.MovimientoId = None
        if origen is not None:
            por_articulo = {d.ArticuloId: d for d in origen.detalles}
            for det in list(lista.detalles):
                existente = por_articulo.get(det.ArticuloId)
                if existente is not None and (existente.ListaCompraDetalleUnidad or "") == (det.ListaCompraDetalleUnidad or ""):
                    existente.ListaCompraDetalleCantidad = (Decimal(existente.ListaCompraDetalleCantidad)
                                                            + Decimal(det.ListaCompraDetalleCantidad))
                    existente.ListaCompraDetalleCantidadManual = (
                        Decimal(existente.ListaCompraDetalleCantidadManual or 0)
                        + Decimal(det.ListaCompraDetalleCantidadManual or 0))
                    existente.ListaCompraDetalleCantidadComprada = existente.ListaCompraDetalleCantidad
                    lista.detalles.remove(det)  # delete-orphan: se borra
                elif existente is None:
                    det.lista = origen
                    por_articulo[det.ArticuloId] = det
                else:
                    raise ServiceError(f"'{det.articulo.ArticuloNombre}' ya está en la lista de origen en otra "
                                       "unidad; quítalo de allá y vuelve a intentarlo.")
            _recalcular_total_lista(origen)
            db.flush()
            db.delete(lista)  # sus enlaces a los gastos anulados se van con ella
            destino = origen.ListaCompraId
        else:
            lista.ListaEstado = "P"
            lista.ListaCompraCostoReal = None
            lista.ListaCompraFechaCompra = None
            _recalcular_total_lista(lista)
            destino = lista.ListaCompraId
    return AnulacionCompra(destino, origen is not None, len(movs), insuficiente)


# ---------------------------------------------------------------------------
# Finanzas: Cuentas
# ---------------------------------------------------------------------------
# CuentaTipo: AHO = débito/ahorros (mueve CuentaSaldoActual); TCR = tarjeta de crédito (mueve
# CuentaCupoDisponible: los gastos lo restan y los pagos/abonos, registrados como Ingreso, lo suman).
TIPOS_CUENTA = {"AHO": "Débito / Ahorros", "TCR": "Tarjeta de crédito"}
TIPOS_MOVIMIENTO = {"Ingreso": TIPO_MOVIMIENTO_INGRESO_ID, "Gasto": TIPO_MOVIMIENTO_GASTO_ID}
NOMBRE_TIPO_MOVIMIENTO = {v: k for k, v in TIPOS_MOVIMIENTO.items()}
SUBCATEGORIA_DESPENSA = "Supermercado y Despensa"


def _fmt_moneda(valor) -> str:
    # Espacio sin corte (\u00a0): el símbolo nunca queda al final de una línea separado del número.
    # El signo va antes del símbolo (así st.metric reconoce un delta negativo); lo que redondea a cero no lo lleva.
    d = round(Decimal(valor or 0), 0)
    return f"{'-' if d < 0 else ''}$\u00a0{abs(d):,.0f}".replace(",", ".")


def fmt_cantidad(valor) -> str:
    """Cantidad con formato es-CO, hasta 4 decimales y sin ceros sobrantes: 3 · 1.500 · 0,25."""
    d = round(Decimal(str(valor or 0)), 4)
    texto = f"{abs(d):,.4f}".rstrip("0").rstrip(".")
    return ("-" if d < 0 else "") + texto.replace(",", "X").replace(".", ",").replace("X", ".")


def fmt_monto(valor, moneda: Optional[Moneda] = None) -> str:
    """Monto con el símbolo de la moneda: '$ 1.250.000' (COP, sin decimales) o 'US$ 1.250,50'."""
    if moneda is None or moneda.MonedaId == DEFAULT_MONEDA_ID:
        return _fmt_moneda(valor)
    simbolo = moneda.MonedaSimbolo or moneda.MonedaCodigo
    d = round(Decimal(valor or 0), 2)
    texto = f"{abs(d):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{'-' if d < 0 else ''}{simbolo}\u00a0{texto}"


def codigo_moneda(cuenta: Cuenta) -> str:
    return cuenta.moneda.MonedaCodigo if cuenta.moneda else "COP"


def monto_destino_transferencia(t: Transferencia) -> Decimal:
    """Lo que llegó a la cuenta destino, en su moneda (igual al monto de origen si no hubo cambio)."""
    return Decimal(t.TransferenciaMontoDestino if t.TransferenciaMontoDestino is not None
                   else t.TransferenciaMonto)


def fmt_monto_movimiento(mov: Movimiento) -> str:
    """Monto del movimiento en la moneda de su cuenta (un movimiento siempre está en la moneda de su cuenta)."""
    return fmt_monto(mov.MovimientoMonto, mov.cuenta.moneda if mov.cuenta else None)


def listar_monedas(db: Session, incluir_inactivas: bool = False) -> list[Moneda]:
    """Monedas del catálogo; la moneda por defecto (COP) primero y luego por código."""
    q = select(Moneda).order_by((Moneda.MonedaId != DEFAULT_MONEDA_ID), Moneda.MonedaCodigo)
    if not incluir_inactivas:
        q = q.where(Moneda.MonedaEstado == "A")
    return list(db.scalars(q))


def _validar_moneda(db: Session, moneda_id) -> int:
    moneda = db.get(Moneda, int(moneda_id)) if moneda_id not in (None, "") else None
    if moneda is None or moneda.MonedaEstado != "A":
        raise ServiceError("La moneda seleccionada no existe o está inactiva.")
    return moneda.MonedaId


def _tipo_cuenta(valor: Optional[str]) -> str:
    v = (valor or "").strip().upper()
    if v not in TIPOS_CUENTA:
        raise ServiceError("Tipo de cuenta inválido: use AHO (Débito / Ahorros) o TCR (Tarjeta de crédito).")
    return v


def _tipo_movimiento(valor) -> int:
    if valor in NOMBRE_TIPO_MOVIMIENTO:  # ya es un TipoMovimientoId
        return int(valor)
    v = str(valor or "").strip().capitalize()
    if v not in TIPOS_MOVIMIENTO:
        raise ServiceError("Tipo de movimiento inválido: use 'Ingreso' o 'Gasto'.")
    return TIPOS_MOVIMIENTO[v]


def _get_cuenta(db: Session, familia_id: int, cuenta_id: int, *, solo_activa: bool = False) -> Cuenta:
    cuenta = db.scalars(
        select(Cuenta).where(Cuenta.CuentaId == cuenta_id, Cuenta.FamiliaId == familia_id)
    ).first()
    return _exigir_cuenta(cuenta, familia_id, solo_activa=solo_activa)


def _exigir_cuenta(cuenta: Optional[Cuenta], familia_id: int, *, solo_activa: bool = False) -> Cuenta:
    """Comprueba una cuenta ya cargada (sin consultar)."""
    if cuenta is None or cuenta.FamiliaId != familia_id:
        raise ServiceError("La cuenta no existe en esta familia.")
    if solo_activa and cuenta.CuentaEstado != "A":
        raise ServiceError(f"La cuenta '{cuenta.CuentaNombre}' está inactiva.")
    return cuenta


def obtener_cuenta(db: Session, familia_id: int, cuenta_id: int) -> Cuenta:
    return _get_cuenta(db, familia_id, cuenta_id)


def _columnas_uso(familia_id: int) -> list:
    """Columnas 1 / 0: si la familia tiene créditos, CDT, préstamos y recurrentes de los que muestran `listar_creditos`,
    `listar_cdts`, `listar_prestamos` y `listar_recurrentes` (los mismos filtros de estado: si cambian allá, cambiar
    aquí), y los pasos de la guía de Inicio (`_guia_inicio`). Con `case` y no el EXISTS solo, que SQL Server no admite como columna."""
    from models import CDT, Credito, Prestamo

    condiciones = {
        "creditos": (Credito.FamiliaId == familia_id, Credito.CreditoEstado == "ACT"),
        "cdts": (CDT.FamiliaId == familia_id, CDT.CDTEstado == "A"),
        "prestamos": (Prestamo.FamiliaId == familia_id, Prestamo.PrestamoEstado == "A"),
        "recurrentes": (MovimientoRecurrente.FamiliaId == familia_id,
                        MovimientoRecurrente.MovimientoRecurrenteEstado != "I"),
        # Guía de Inicio. La cuenta con que nace la familia no cuenta mientras siga en cero.
        "guia_oculta": (FamiliaGuiaOculta.FamiliaId == familia_id,),
        "guia_cuentas": (Cuenta.FamiliaId == familia_id, Cuenta.CuentaEstado == "A",
                         or_(Cuenta.CuentaSaldoActual != 0, Cuenta.CuentaTipo == "TCR",
                             Cuenta.CuentaEsPrincipal.is_(False))),
        "guia_categorias": (SubCategoria.CategoriaId == Categoria.CategoriaId, Categoria.FamiliaId == familia_id,
                            Categoria.CategoriaEstado == "A", SubCategoria.SubCategoriaEstado == "A"),
        "guia_movimientos": (Movimiento.FamiliaId == familia_id,),
        "guia_presupuestos": (Presupuesto.FamiliaId == familia_id,),
        "guia_articulos": (Articulo.FamiliaId == familia_id, Articulo.ArticuloEstado == "A"),
        "guia_recetas": (Receta.FamiliaId == familia_id,),
        "guia_menu": (MenuDia.FamiliaId == familia_id,),
        "guia_compras": (ListaCompra.FamiliaId == familia_id,),
    }
    return [case((exists().where(*c), 1), else_=0).label(f"uso_{n}") for n, c in condiciones.items()]


def _anotar_uso(db: Session, familia_id: int, fila) -> None:
    _memoria(db)[("uso", familia_id)] = {n.removeprefix("uso_"): bool(v) for n, v in fila._mapping.items()
                                         if n.startswith("uso_")}


PASOS_GUIA = ("cuentas", "categorias", "movimientos", "presupuestos", "articulos", "menu", "compras")


def _guia_inicio(db: Session, familia_id: int) -> Optional[dict[str, bool]]:
    """Primeros pasos de la familia y si ya los hizo (más «recetas», que decide a dónde lleva el del menú); None si
    ya están todos o los ocultó. No consulta: lo trae `listar_cuentas(con_uso=True)`, salvo sin ninguna cuenta."""
    if ("uso", familia_id) not in _memoria(db):
        _anotar_uso(db, familia_id, db.execute(select(*_columnas_uso(familia_id))).one())
    uso = _memoria(db)[("uso", familia_id)]
    pasos = {p: uso[f"guia_{p}"] for p in (*PASOS_GUIA, "recetas")}
    pasos["cuentas"] = pasos["cuentas"] or pasos["movimientos"]
    return None if uso["guia_oculta"] or all(pasos[p] for p in PASOS_GUIA) else pasos


def ocultar_guia(db: Session, familia_id: int, usuario_id: int) -> None:
    """Quita los «Primeros pasos» de Inicio para toda la familia."""
    with _transaccion(db):
        if db.get(FamiliaGuiaOculta, familia_id) is None:
            db.add(FamiliaGuiaOculta(FamiliaId=familia_id, UsuarioId=usuario_id))


def _en_uso(db: Session, familia_id: int, nombre: str) -> bool:
    """Si la familia usa esa sección, según lo que anotó `listar_cuentas(con_uso=True)`. Sin ese dato (no lo pidió, o
    la familia no tiene cuentas) responde que sí: se consulta."""
    return _memoria(db).get(("uso", familia_id), {}).get(nombre, True)


def listar_cuentas(db: Session, familia_id: int, incluir_inactivas: bool = False,
                   tipo: Optional[str] = None, incluir_tarjetas_ocultas: bool = False,
                   con_bolsillos: bool = True, con_uso: bool = False) -> list[Cuenta]:
    """Cuentas de la familia en el orden personalizado (`CuentaOrden`); a igual orden, la principal
    primero, luego débito/ahorros y tarjetas, por nombre; cada bolsillo va justo después de su cuenta
    (con `padre` y `bolsillos` ya cargados). Sin `incluir_tarjetas_ocultas` omite las tarjetas de crédito
    privadas de otra persona (las cuentas de ahorro privadas sí salen, sin saldo), salvo para el administrador
    si el titular ya no está en la familia. `con_bolsillos=False` no carga `bolsillos` (una consulta menos): solo
    si no se van a usar. `con_uso` averigua en la misma consulta qué otras secciones usa la familia (`_en_uso`)."""
    q = (
        select(Cuenta, *(_columnas_uso(familia_id) if con_uso else []))
        .options(joinedload(Cuenta.padre), joinedload(Cuenta.moneda), joinedload(Cuenta.titular),
                 *([selectinload(Cuenta.bolsillos)] if con_bolsillos else []))
        .where(Cuenta.FamiliaId == familia_id)
        .order_by(Cuenta.CuentaOrden, Cuenta.CuentaEsPrincipal.desc(), Cuenta.CuentaTipo,
                  func.lower(Cuenta.CuentaNombre))
        .execution_options(populate_existing=True)
    )
    if not incluir_inactivas:
        q = q.where(Cuenta.CuentaEstado == "A")
    if tipo is not None:
        q = q.where(Cuenta.CuentaTipo == _tipo_cuenta(tipo))
    if con_uso:
        filas = db.execute(q).all()
        cuentas = [f.Cuenta for f in filas]
        if filas:
            _anotar_uso(db, familia_id, filas[0])
    else:
        cuentas = list(db.scalars(q))
    if incluir_inactivas and tipo is None:  # están todas: evita la consulta de `_ids_cuentas_ocultas`
        _anotar_cuentas_ocultas(db, familia_id, [(c.CuentaId, c.CuentaPadreId, c.CuentaPrivada, c.CuentaTitularId)
                                                 for c in cuentas])
    if not incluir_tarjetas_ocultas:
        cuentas = sin_tarjetas_ocultas(db, familia_id, cuentas)
    ids = {c.CuentaId for c in cuentas}
    hijos: dict[int, list[Cuenta]] = {}
    for c in cuentas:
        if c.CuentaPadreId in ids:
            hijos.setdefault(c.CuentaPadreId, []).append(c)
    ordenadas = []
    for c in cuentas:
        if c.CuentaPadreId in ids:
            continue
        ordenadas.append(c)
        ordenadas.extend(sorted(hijos.get(c.CuentaId, []), key=lambda b: clave_alfabetica(b.CuentaNombre)))
    return ordenadas


def sin_tarjetas_ocultas(db: Session, familia_id: int, cuentas: list[Cuenta]) -> list[Cuenta]:
    """Quita las tarjetas de crédito privadas de otra persona. Con la lista completa
    (`incluir_tarjetas_ocultas=True`) evita consultar las cuentas dos veces."""
    # Si el titular ya no está en la familia, el administrador la sigue viendo para quitarle la privacidad.
    return [c for c in cuentas if c.CuentaTipo != "TCR" or saldo_visible(c)
            or puede_liberar_cuenta(db, familia_id, c)]


CRITERIOS_ORDEN_CUENTA = {
    "nombre": "Nombre (A-Z)",
    "saldo": "Saldo / cupo disponible (mayor primero)",
    "tipo": "Tipo (ahorro primero, luego tarjetas)",
    "entidad": "Entidad (A-Z)",
}


def _cuentas_raiz(db: Session, familia_id: int) -> list[Cuenta]:
    return [c for c in listar_cuentas(db, familia_id, incluir_tarjetas_ocultas=True) if c.CuentaPadreId is None]


def _siguiente_orden(db: Session, familia_id: int) -> int:
    """Orden para una cuenta raíz nueva: al final si ya hay orden personalizado; 0 si no."""
    maximo = db.scalar(select(func.max(Cuenta.CuentaOrden)).where(Cuenta.FamiliaId == familia_id)) or 0
    return maximo + 1 if maximo > 0 else 0


def _guardar_orden(db: Session, cuentas: list[Cuenta]) -> None:
    with _transaccion(db):
        for i, c in enumerate(cuentas, start=1):
            c.CuentaOrden = i


def mover_orden_cuenta(db: Session, familia_id: int, cuenta_id: int, desplazamiento: int) -> None:
    """Sube (`-1`) o baja (`+1`) una cuenta raíz en el orden de 'Mis Cuentas'."""
    cuentas = _cuentas_raiz(db, familia_id)
    idx = next((i for i, c in enumerate(cuentas) if c.CuentaId == cuenta_id), None)
    if idx is None:
        raise ServiceError("La cuenta no existe, está inactiva o es un bolsillo.")
    destino = min(max(idx + desplazamiento, 0), len(cuentas) - 1)
    cuentas.insert(destino, cuentas.pop(idx))
    _guardar_orden(db, cuentas)


def ordenar_cuentas(db: Session, familia_id: int, criterio: str) -> None:
    """Reordena las cuentas raíz por un criterio de `CRITERIOS_ORDEN_CUENTA` y lo guarda como orden
    personalizado (después se puede ajustar a mano)."""
    cuentas = _cuentas_raiz(db, familia_id)
    if criterio == "nombre":
        cuentas.sort(key=lambda c: clave_alfabetica(c.CuentaNombre))
    elif criterio == "saldo":
        # Las privadas van al final: el orden lo ve toda la familia y no debe revelar su saldo.
        cuentas.sort(key=lambda c: (c.CuentaPrivada, _CERO) if c.CuentaPrivada else (False, -(Decimal(c.CuentaCupoDisponible or 0) if c.CuentaTipo == "TCR"
                                     else saldo_total_cuenta(c))))
    elif criterio == "tipo":
        cuentas.sort(key=lambda c: (c.CuentaTipo != "AHO", clave_alfabetica(c.CuentaNombre)))
    elif criterio == "entidad":
        cuentas.sort(key=lambda c: (not c.CuentaEntidad, clave_alfabetica(c.CuentaEntidad),
                                    clave_alfabetica(c.CuentaNombre)))
    else:
        raise ServiceError("Criterio de orden inválido.")
    _guardar_orden(db, cuentas)


def obtener_cuenta_principal(db: Session, familia_id: int) -> Optional[Cuenta]:
    """La cuenta activa marcada como principal (o la primera activa si ninguna lo está)."""
    return cuenta_principal(listar_cuentas(db, familia_id))


def cuenta_principal(cuentas: list[Cuenta]) -> Optional[Cuenta]:
    """`obtener_cuenta_principal` con las cuentas ya cargadas (`listar_cuentas`)."""
    return next((c for c in cuentas if c.CuentaEsPrincipal), cuentas[0] if cuentas else None)


def _marcar_principal(db: Session, cuenta: Cuenta) -> None:
    for otra in db.scalars(
        select(Cuenta).where(Cuenta.FamiliaId == cuenta.FamiliaId, Cuenta.CuentaEsPrincipal.is_(True),
                             Cuenta.CuentaId != cuenta.CuentaId)
    ):
        otra.CuentaEsPrincipal = False
    cuenta.CuentaEsPrincipal = True


def _validar_nombre_cuenta(db: Session, familia_id: int, nombre: str, excluir_id: Optional[int] = None,
                           padre_id: Optional[int] = None) -> None:
    """Nombre único entre las cuentas activas del mismo nivel: cuentas raíz, o bolsillos de la misma cuenta."""
    q = select(Cuenta.CuentaId).where(
        Cuenta.FamiliaId == familia_id, Cuenta.CuentaEstado == "A",
        func.lower(Cuenta.CuentaNombre) == nombre.lower(),
        Cuenta.CuentaPadreId.is_(None) if padre_id is None else Cuenta.CuentaPadreId == padre_id,
    )
    if excluir_id is not None:
        q = q.where(Cuenta.CuentaId != excluir_id)
    if db.scalars(q).first() is not None:
        raise ServiceError(f"Ya existe un bolsillo activo llamado '{nombre}' en esta cuenta." if padre_id
                           else f"Ya existe una cuenta activa llamada '{nombre}'.")


TITULAR_FAMILIA = "Toda la familia"  # CuentaTitularId en NULL


def _validar_titular(db: Session, familia_id: int, titular_id: Optional[int]) -> Optional[int]:
    """El titular es un miembro vigente de la familia, o None para toda la familia."""
    if titular_id is None:
        return None
    m = _membresia(db, titular_id, familia_id)
    if m is None or m.FamiliaMiembroEstado != "A":
        raise ServiceError("El titular debe ser un miembro de la familia.")
    return titular_id


def _cuenta_raiz(cuenta: Cuenta) -> Cuenta:
    """La cuenta de un bolsillo, o la misma cuenta si no es un bolsillo."""
    return cuenta if cuenta.CuentaPadreId is None else cuenta.padre


def cuenta_privada(cuenta: Cuenta) -> bool:
    """Un bolsillo es privado si lo es su cuenta."""
    return bool(_cuenta_raiz(cuenta).CuentaPrivada)


def saldo_visible(cuenta: Cuenta) -> bool:
    """False si la cuenta es privada y quien usa la app no es su titular. Toda vista o mensaje que muestre un
    saldo, cupo o deuda de una cuenta debe consultarlo. Sin interfaz (scripts y pruebas) siempre es visible."""
    if _sesion_activa is None or not cuenta_privada(cuenta):
        return True
    sesion = _sesion_activa()
    return sesion is not None and sesion[0] == _cuenta_raiz(cuenta).CuentaTitularId


def _ids_cuentas_ocultas(db: Session, familia_id: int) -> list[int]:
    """Cuentas (y bolsillos) privadas de otra persona, también las inactivas, que conservan su historial."""
    # Mismo criterio que `saldo_visible`, con una sola consulta: se usa en casi todas las listas y totales.
    if _sesion_activa is None:
        return []
    sesion = _sesion_activa()
    memoria, clave = _memoria(db), ("cuentas_ocultas", familia_id, sesion and sesion[0])
    if clave in memoria:
        return list(memoria[clave])
    return _anotar_cuentas_ocultas(db, familia_id, db.execute(select(Cuenta.CuentaId, Cuenta.CuentaPadreId, Cuenta.CuentaPrivada, Cuenta.CuentaTitularId)
                       .where(Cuenta.FamiliaId == familia_id)).all())


def _anotar_cuentas_ocultas(db: Session, familia_id: int, filas: list) -> list[int]:
    """Guarda en la memoria de la sesión las cuentas ocultas. `filas`: (CuentaId, CuentaPadreId, CuentaPrivada,
    CuentaTitularId) de todas las cuentas de la familia, también las inactivas."""
    if _sesion_activa is None:
        return []
    sesion = _sesion_activa()
    ocultas = {cuenta_id for cuenta_id, padre_id, privada, titular_id in filas
               if padre_id is None and privada and (sesion is None or titular_id != sesion[0])}
    ids = [cuenta_id for cuenta_id, padre_id, _, _ in filas if (padre_id or cuenta_id) in ocultas]
    _memoria(db)[("cuentas_ocultas", familia_id, sesion and sesion[0])] = ids
    return list(ids)


def _en_cuenta_visible(familia_id: int):
    """Condición para los `Movimiento` de cuentas que ve quien usa la app (el criterio de `_ids_cuentas_ocultas`
    dentro de la misma consulta). No basta para listas ni totales: esos usan `_filtro_movimientos`."""
    if _sesion_activa is None:
        return true()
    sesion = _sesion_activa()
    ajena = (true() if sesion is None
             else or_(Cuenta.CuentaTitularId.is_(None), Cuenta.CuentaTitularId != sesion[0]))
    raices = select(Cuenta.CuentaId).where(Cuenta.FamiliaId == familia_id, Cuenta.CuentaPadreId.is_(None),
                                           Cuenta.CuentaPrivada.is_(True), ajena)
    bolsillo = aliased(Cuenta)
    return Movimiento.CuentaId.not_in(select(bolsillo.CuentaId).where(
        bolsillo.FamiliaId == familia_id, func.coalesce(bolsillo.CuentaPadreId, bolsillo.CuentaId).in_(raices)))


def _topes_presupuesto(db: Session, familia_id: int) -> set[tuple[int, int, int]]:
    """(año, mes, SubCategoriaId) de los topes activos de la familia, consultados una vez por sesión."""
    memoria, clave = _memoria(db), ("topes_presupuesto", familia_id)
    if clave not in memoria:
        memoria[clave] = {tuple(f) for f in db.execute(
            select(Presupuesto.PresupuestoAnio, Presupuesto.PresupuestoMes, Presupuesto.SubCategoriaId)
            .where(Presupuesto.FamiliaId == familia_id, Presupuesto.PresupuestoEstado == "A",
                   Presupuesto.SubCategoriaId.is_not(None)))}
    return memoria[clave]


def _asignado_a_etiquetas():
    """Subconsulta para un `Movimiento`: cuánto de su compra con tarjeta va a la subcategoría propia de una etiqueta."""
    return func.coalesce(
        select(func.sum(CompraTarjetaEtiqueta.CompraTarjetaEtiquetaMonto))
        .join(CompraTarjeta, CompraTarjeta.CompraTarjetaId == CompraTarjetaEtiqueta.CompraTarjetaId)
        .where(CompraTarjeta.MovimientoId == Movimiento.MovimientoId, CompraTarjetaEtiqueta.SubCategoriaId.is_not(None))
        .correlate(Movimiento).scalar_subquery(), 0)


def _parte_en_subcategorias(subs: list[int]):
    """Condición para un `Movimiento`: alguna etiqueta de su compra con tarjeta cuenta en una de esas subcategorías."""
    return (
        select(CompraTarjetaEtiqueta.CompraTarjetaEtiquetaId)
        .join(CompraTarjeta, CompraTarjeta.CompraTarjetaId == CompraTarjetaEtiqueta.CompraTarjetaId)
        .where(CompraTarjeta.MovimientoId == Movimiento.MovimientoId, CompraTarjetaEtiqueta.SubCategoriaId.in_(subs))
        .correlate(Movimiento).exists())


def _en_moneda_base(familia_id: int):
    """Condición para los `Movimiento` de cuentas en pesos (COP). Los de otra moneda no suman en los totales del mes
    ni en el presupuesto: no hay tasa de cambio para convertirlos."""
    return Movimiento.CuentaId.not_in(
        select(Cuenta.CuentaId).where(Cuenta.FamiliaId == familia_id, Cuenta.MonedaId != DEFAULT_MONEDA_ID))


def _partes_movimientos(familia_id: int, *condiciones):
    """Subconsulta con los `Movimiento` que cumplen `condiciones`, separando de las compras con tarjeta la parte de
    cada etiqueta que tiene subcategoría propia. Columnas: mov_id, fecha, tipo_id, categoria_id, sub_id, afecta y
    monto; las partes de un movimiento suman su monto. Toda suma por categoría o subcategoría debe salir de aquí.
    Solo incluye los de cuentas en pesos."""
    condiciones = (*condiciones, _en_moneda_base(familia_id))
    asignado = (
        select(CompraTarjeta.MovimientoId.label("mov_id"),
               func.sum(CompraTarjetaEtiqueta.CompraTarjetaEtiquetaMonto).label("total"))
        .join(CompraTarjetaEtiqueta, CompraTarjetaEtiqueta.CompraTarjetaId == CompraTarjeta.CompraTarjetaId)
        .where(CompraTarjeta.FamiliaId == familia_id, CompraTarjeta.MovimientoId.is_not(None),
               CompraTarjetaEtiqueta.SubCategoriaId.is_not(None))
        .group_by(CompraTarjeta.MovimientoId)
        .subquery()
    )
    comunes = (Movimiento.MovimientoId.label("mov_id"), Movimiento.MovimientoFecha.label("fecha"),
               Movimiento.TipoMovimientoId.label("tipo_id"), Movimiento.MovimientoAfectaPresupuesto.label("afecta"))
    resto = Movimiento.MovimientoMonto - func.coalesce(asignado.c.total, 0)
    return union_all(
        select(*comunes, Movimiento.CategoriaId.label("categoria_id"), Movimiento.SubCategoriaId.label("sub_id"),
               resto.label("monto"))
        .select_from(Movimiento).outerjoin(asignado, asignado.c.mov_id == Movimiento.MovimientoId)
        .where(or_(asignado.c.total.is_(None), resto > 0), *condiciones),
        select(*comunes, SubCategoria.CategoriaId, CompraTarjetaEtiqueta.SubCategoriaId,
               CompraTarjetaEtiqueta.CompraTarjetaEtiquetaMonto)
        .select_from(Movimiento)
        .join(CompraTarjeta, CompraTarjeta.MovimientoId == Movimiento.MovimientoId)
        .join(CompraTarjetaEtiqueta, CompraTarjetaEtiqueta.CompraTarjetaId == CompraTarjeta.CompraTarjetaId)
        .join(SubCategoria, SubCategoria.SubCategoriaId == CompraTarjetaEtiqueta.SubCategoriaId)
        .where(*condiciones),
    ).subquery()


def _filtro_movimientos(db: Session, familia_id: int):
    """Condición para los `Movimiento` que puede ver quien usa la app: todos los de las cuentas que ve y, de las
    privadas de otra persona, solo los gastos que cuentan en un presupuesto (en pesos y de una subcategoría con tope
    en ese mes).
    La deben usar las listas y también los totales: si no, lo oculto se deduciría de la suma."""
    ocultas = _ids_cuentas_ocultas(db, familia_id)
    if not ocultas:
        return true()
    memoria, clave = _memoria(db), ("filtro_movimientos", familia_id, tuple(ocultas))
    if clave in memoria:
        return memoria[clave]
    subs_por_mes: dict[tuple[int, int], list[int]] = {}
    for anio, mes, sub_id in sorted(_topes_presupuesto(db, familia_id)):
        subs_por_mes.setdefault((anio, mes), []).append(sub_id)
    en_presupuesto = []
    for (anio, mes), subs in subs_por_mes.items():
        inicio, fin = _rango_mes(db, familia_id, anio, mes)
        en_presupuesto.append(and_(Movimiento.MovimientoFecha >= inicio, Movimiento.MovimientoFecha < fin,
                                   or_(and_(Movimiento.SubCategoriaId.in_(subs),
                                            Movimiento.MovimientoMonto > _asignado_a_etiquetas()),
                                       _parte_en_subcategorias(subs)),
                                   Movimiento.MovimientoAfectaPresupuesto.is_(True)))
    memoria[clave] = or_(
        Movimiento.CuentaId.not_in(ocultas),
        and_(Movimiento.TipoMovimientoId == TIPO_MOVIMIENTO_GASTO_ID, Movimiento.TransferenciaId.is_(None),
             _en_moneda_base(familia_id), or_(false(), *en_presupuesto)))
    return memoria[clave]


def recurrentes_visibles(db: Session, familia_id: int) -> list[MovimientoRecurrente]:
    """`listar_recurrentes` sin los de cuentas privadas de otra persona, salvo los gastos cuya subcategoría tiene
    tope en el presupuesto del mes en curso. Para mostrar; el registro automático usa la lista completa."""
    recs = listar_recurrentes(db, familia_id)
    if all(saldo_visible(r.cuenta) for r in recs):
        return recs
    periodo = periodo_de_fecha(reloj.hoy(), dia_inicio_mes(db, familia_id))
    subs = {sub_id for anio, mes, sub_id in _topes_presupuesto(db, familia_id)
            if (anio, mes) == (periodo.anio, periodo.mes)}
    return [r for r in recs if saldo_visible(r.cuenta)
            or (r.TipoMovimientoId == TIPO_MOVIMIENTO_GASTO_ID and r.cuenta.MonedaId == DEFAULT_MONEDA_ID
                and r.SubCategoriaId is not None
                and r.SubCategoriaId in subs)]


def _fmt_saldo(cuenta: Cuenta, valor) -> str:
    """Saldo de la cuenta para un mensaje de error, sin revelarlo si es privada para quien usa la app."""
    return fmt_monto(valor, cuenta.moneda) if saldo_visible(cuenta) else "un monto privado"


def _exigir_gestion_cuenta(cuenta: Cuenta) -> None:
    if not saldo_visible(cuenta):
        raise ServiceError(f"'{nombre_cuenta(cuenta)}' es una cuenta privada: solo su titular puede administrarla.")


def _validar_privada(privada: bool, titular_id: Optional[int]) -> bool:
    """Una cuenta privada necesita titular, y solo esa persona puede marcarla: nadie oculta saldos a su dueño."""
    if not privada:
        return False
    if titular_id is None:
        raise ServiceError("Una cuenta privada necesita un titular: elige a una persona en lugar de toda la familia.")
    if _sesion_activa is not None:
        sesion = _sesion_activa()
        if sesion is None or sesion[0] != titular_id:
            raise ServiceError("Solo el titular puede tener la cuenta como privada: elígete como titular o quita "
                               "la marca de privada.")
    return True


def puede_liberar_cuenta(db: Session, familia_id: int, cuenta: Cuenta) -> bool:
    """True si la cuenta es privada, su titular ya no está en la familia y quien usa la app es administrador:
    sin esto, nadie podría volver a ver ni administrar la cuenta."""
    if saldo_visible(cuenta) or _sesion_activa is None:
        return False
    sesion = _sesion_activa()
    return (sesion is not None and rol_en_familia(db, sesion[0], familia_id) == ROL_ADMIN
            and rol_en_familia(db, _cuenta_raiz(cuenta).CuentaTitularId, familia_id) is None)


def liberar_cuenta_privada(db: Session, familia_id: int, cuenta_id: int) -> None:
    """Un administrador quita la privacidad de una cuenta cuyo titular ya no está en la familia."""
    cuenta = _get_cuenta(db, familia_id, cuenta_id)
    if not puede_liberar_cuenta(db, familia_id, cuenta):
        raise ServiceError("Solo el titular puede quitar la privacidad de esta cuenta.")
    with _transaccion(db):
        cuenta.CuentaPrivada = False


def opciones_titular(db: Session, familia_id: int, cuenta: Optional[Cuenta] = None, *,
                     miembros: Optional[list[MiembroVista]] = None) -> dict[Optional[int], str]:
    """{UsuarioId | None: texto} para elegir titular. Incluye al titular actual de `cuenta` aunque ya no sea
    miembro. Si dos personas se llaman igual, se distinguen por su usuario. Para varias cuentas, pasar
    `miembros` (`listar_miembros`) para no consultarlos en cada una."""
    miembros = listar_miembros(db, familia_id) if miembros is None else miembros
    personas = {m.usuario_id: (m.nombre, m.user) for m in miembros}
    if cuenta is not None and cuenta.titular is not None:
        personas.setdefault(cuenta.CuentaTitularId, (cuenta.titular.UsuarioNombre, cuenta.titular.UsuarioUser))
    nombres = [nombre for nombre, _ in personas.values()]
    return {None: TITULAR_FAMILIA, **{uid: f"{nombre} ({user})" if nombres.count(nombre) > 1 else nombre
                                      for uid, (nombre, user) in personas.items()}}


def nombre_cuenta(cuenta: Cuenta) -> str:
    """'Nu Alex › Boda' para un bolsillo; el nombre tal cual para una cuenta raíz."""
    return f"{cuenta.padre.CuentaNombre} › {cuenta.CuentaNombre}" if cuenta.padre else cuenta.CuentaNombre


def bolsillos_activos(cuenta: Cuenta) -> list[Cuenta]:
    return sorted((b for b in cuenta.bolsillos if b.CuentaEstado == "A"),
                  key=lambda b: clave_alfabetica(b.CuentaNombre))


def saldo_total_cuenta(cuenta: Cuenta, bolsillos: Optional[list[Cuenta]] = None) -> Decimal:
    """Saldo libre de la cuenta más el de sus bolsillos activos (`bolsillos`, si la página ya los tiene)."""
    return Decimal(cuenta.CuentaSaldoActual or 0) + sum(
        (Decimal(b.CuentaSaldoActual or 0) for b in (bolsillos_activos(cuenta) if bolsillos is None else bolsillos)), _CERO)


def _validar_padre(db: Session, familia_id: int, padre_id: int, cuenta_id: Optional[int] = None) -> Cuenta:
    padre = _get_cuenta(db, familia_id, padre_id, solo_activa=True)
    if padre.CuentaTipo != "AHO":
        raise ServiceError("Solo las cuentas de ahorro / efectivo pueden tener bolsillos.")
    if padre.CuentaPadreId is not None:
        raise ServiceError(f"'{nombre_cuenta(padre)}' ya es un bolsillo: no puede tener bolsillos propios.")
    if cuenta_id is not None and padre.CuentaId == cuenta_id:
        raise ServiceError("Una cuenta no puede ser bolsillo de sí misma.")
    return padre


def _dia_mes(valor, campo: str) -> int:
    """Día del mes obligatorio entre 1 y 31 (corte o pago de una tarjeta de crédito)."""
    try:
        numero = Decimal(str(valor).strip())
    except (InvalidOperation, ValueError):
        raise ServiceError(f"{campo}: indique un día entre 1 y 31.") from None
    if valor is None or numero != numero.to_integral_value():
        raise ServiceError(f"{campo}: debe ser un número entero entre 1 y 31.")
    dia = int(numero)
    if not 1 <= dia <= 31:
        raise ServiceError(f"{campo}: debe estar entre 1 y 31.")
    return dia


def etiqueta_cuenta_corta(cuenta: Cuenta) -> str:
    """Texto para selectores angostos: nombre y, si no es en pesos, la moneda. El saldo va debajo del campo."""
    mon = cuenta.moneda
    cod = f" ({mon.MonedaCodigo})" if mon is not None and mon.MonedaId != DEFAULT_MONEDA_ID else ""
    return f"{'★ ' if cuenta.CuentaEsPrincipal else ''}{nombre_cuenta(cuenta)}{cod}"


def etiqueta_cuenta(cuenta: Cuenta) -> str:
    """Texto para selectores: nombre, tipo (Ahorro/Crédito) y disponible (saldo o cupo)."""
    principal = "★ " if cuenta.CuentaEsPrincipal else ""
    mon = cuenta.moneda
    cod = f" {mon.MonedaCodigo}" if mon is not None and mon.MonedaId != DEFAULT_MONEDA_ID else ""
    if not saldo_visible(cuenta):
        tipo = "Crédito" if cuenta.CuentaTipo == "TCR" else "Ahorro" if cuenta.CuentaPadreId is None else "Bolsillo"
        return f"{principal}{nombre_cuenta(cuenta)} ({tipo}{' ·' + cod if cod else ''} · privada)"
    if cuenta.CuentaTipo == "TCR":
        return (f"{principal}{cuenta.CuentaNombre} (Crédito · disponible "
                f"{fmt_monto(cuenta.CuentaCupoDisponible, mon)})")
    if cuenta.CuentaPadreId is not None:
        return (f"{principal}{nombre_cuenta(cuenta)} (Bolsillo · disponible "
                f"{fmt_monto(cuenta.CuentaSaldoActual, mon)})")
    return (f"{principal}{cuenta.CuentaNombre} (Ahorro · disponible "
            f"{fmt_monto(cuenta.CuentaSaldoActual, mon)})")


def crear_cuenta(
    db: Session,
    familia_id: int,
    nombre: str,
    tipo: str = "AHO",
    *,
    saldo_inicial=0,
    cupo_total=None,
    cupo_disponible=None,
    dia_corte=None,
    dia_pago=None,
    entidad: Optional[str] = None,
    es_principal: bool = False,
    moneda_id: int = DEFAULT_MONEDA_ID,
    usuario_id: Optional[int] = None,
    padre_id: Optional[int] = None,
    cuota_manejo=None,
    titular_id: Optional[int] = None,
    privada: bool = False,
) -> Cuenta:
    """Crea una cuenta de débito/ahorros (`AHO`, con saldo inicial) o una tarjeta de crédito
    (`TCR`, con cupo total, cupo disponible actual —por defecto el total—, días de corte y de pago y
    cuota de manejo mensual).

    Con `padre_id` crea un bolsillo (siempre `AHO`, con saldo propio) dentro de esa cuenta de ahorro;
    hereda su entidad si no se indica. La primera cuenta activa de la familia queda como principal.
    `titular_id` es el miembro titular (None = toda la familia); un bolsillo usa el de su cuenta.
    Con `privada`, solo el titular ve los saldos.
    """
    tipo = _tipo_cuenta(tipo)
    nombre = _texto(nombre, "Nombre", 100, obligatorio=True)
    padre = None
    if padre_id is not None:
        if tipo != "AHO":
            raise ServiceError("Los bolsillos son de ahorro: no pueden ser tarjetas de crédito.")
        padre = _validar_padre(db, familia_id, padre_id)
        entidad = entidad or padre.CuentaEntidad
        moneda_id = padre.MonedaId  # el bolsillo siempre está en la moneda de su cuenta
        _exigir_gestion_cuenta(padre)
        titular_id, privada = None, False
    titular_id = _validar_titular(db, familia_id, titular_id)
    privada = _validar_privada(privada, titular_id)
    moneda_id = _validar_moneda(db, moneda_id)
    _validar_nombre_cuenta(db, familia_id, nombre, padre_id=padre_id)
    corte = pago = None
    manejo = _CERO
    if tipo == "AHO":
        saldo = _dec(saldo_inicial or 0, "Saldo inicial").quantize(_Q4)
        total, disponible = None, _CERO
    else:
        manejo = _dec(cuota_manejo or 0, "Cuota de manejo").quantize(_Q4)
        corte = _dia_mes(dia_corte, "Día de corte")
        pago = _dia_mes(dia_pago, "Día de pago")
        saldo = _CERO
        total = _dec(cupo_total, "Cupo total", estricto=True).quantize(_Q4)
        disponible = (total if cupo_disponible in (None, "")
                      else _dec(cupo_disponible, "Cupo disponible").quantize(_Q4))
        if disponible > total:
            raise ServiceError("El cupo disponible no puede superar el cupo total.")
    cuenta = Cuenta(
        FamiliaId=familia_id,
        MonedaId=moneda_id,
        CuentaNombre=nombre,
        CuentaTipo=tipo,
        CuentaEntidad=_texto(entidad, "Entidad", 100),
        CuentaSaldoInicial=saldo,
        CuentaSaldoActual=saldo,
        CuentaCupoTotal=total,
        CuentaCupoDisponible=disponible,
        CuentaDiaCorte=corte,
        CuentaDiaPago=pago,
        CuentaCuotaManejo=manejo,
        CuentaPadreId=padre.CuentaId if padre else None,
        CuentaTitularId=titular_id,
        CuentaPrivada=privada,
        CuentaEsPrincipal=False,
        CuentaOrden=0 if padre else _siguiente_orden(db, familia_id),
        CuentaEstado="A",
        CuentaUsuCrea=usuario_id,
    )
    primera = obtener_cuenta_principal(db, familia_id) is None
    with _transaccion(db):
        db.add(cuenta)
        db.flush()
        if es_principal or primera:
            _marcar_principal(db, cuenta)
    return cuenta


def actualizar_cuenta(
    db: Session,
    familia_id: int,
    cuenta_id: int,
    *,
    nombre: Optional[str] = None,
    entidad=...,
    cupo_total=None,
    dia_corte=None,
    dia_pago=None,
    es_principal: Optional[bool] = None,
    cuota_manejo=None,
    moneda_id: Optional[int] = None,
    titular_id=...,
    privada: Optional[bool] = None,
) -> Cuenta:
    """Edita datos de la cuenta. Cambiar el cupo total de una TCR ajusta el disponible en la misma diferencia.
    La moneda solo puede cambiarse en una cuenta raíz sin movimientos, transferencias ni bolsillos.
    `titular_id=None` deja la cuenta a nombre de toda la familia. Una cuenta privada solo la edita su titular."""
    cuenta = _get_cuenta(db, familia_id, cuenta_id, solo_activa=True)
    _exigir_gestion_cuenta(cuenta)
    if titular_id is not ... and titular_id != cuenta.CuentaTitularId:
        if cuenta.CuentaPadreId is not None:
            raise ServiceError("Un bolsillo tiene el titular de su cuenta: no se puede cambiar por separado.")
        _validar_titular(db, familia_id, titular_id)
    if privada and cuenta.CuentaPadreId is not None:
        raise ServiceError("Un bolsillo es privado si lo es su cuenta: no se puede cambiar por separado.")
    if titular_id is not ... or privada is not None:
        privada = _validar_privada(cuenta.CuentaPrivada if privada is None else privada,
                                   cuenta.CuentaTitularId if titular_id is ... else titular_id)
    if moneda_id is not None and int(moneda_id) != cuenta.MonedaId:
        moneda_id = _validar_moneda(db, moneda_id)
        if cuenta.CuentaPadreId is not None:
            raise ServiceError("Un bolsillo usa la moneda de su cuenta: no se puede cambiar por separado.")
        if _cuenta_en_uso(db, cuenta_id):
            raise ServiceError(f"'{cuenta.CuentaNombre}' ya tiene movimientos o bolsillos: no se puede cambiar "
                               "su moneda.")
        if cuenta.CuentaGrupoId is not None:
            raise ServiceError(f"'{cuenta.CuentaNombre}' está compartida con otra familia: no se puede cambiar "
                               "su moneda.")
    else:
        moneda_id = None
    if (dia_corte is not None or dia_pago is not None) and cuenta.CuentaTipo != "TCR":
        raise ServiceError("Solo las tarjetas de crédito tienen día de corte y de pago.")
    if cuota_manejo is not None and cuenta.CuentaTipo != "TCR":
        raise ServiceError("Solo las tarjetas de crédito tienen cuota de manejo.")
    manejo = _dec(cuota_manejo, "Cuota de manejo").quantize(_Q4) if cuota_manejo is not None else None
    corte = _dia_mes(dia_corte, "Día de corte") if dia_corte is not None else None
    pago = _dia_mes(dia_pago, "Día de pago") if dia_pago is not None else None
    with _transaccion(db):
        if moneda_id is not None:
            cuenta.MonedaId = moneda_id
        if corte is not None:
            cuenta.CuentaDiaCorte = corte
        if pago is not None:
            cuenta.CuentaDiaPago = pago
        if manejo is not None:
            cuenta.CuentaCuotaManejo = manejo
        if nombre is not None:
            nombre = _texto(nombre, "Nombre", 100, obligatorio=True)
            _validar_nombre_cuenta(db, familia_id, nombre, excluir_id=cuenta_id, padre_id=cuenta.CuentaPadreId)
            cuenta.CuentaNombre = nombre
        if titular_id is not ...:
            cuenta.CuentaTitularId = titular_id
        if privada is not None:
            cuenta.CuentaPrivada = privada
        if entidad is not ...:
            cuenta.CuentaEntidad = _texto(entidad, "Entidad", 100)
        if cupo_total is not None:
            if cuenta.CuentaTipo != "TCR":
                raise ServiceError("Solo las tarjetas de crédito tienen cupo.")
            nuevo = _dec(cupo_total, "Cupo total", estricto=True).quantize(_Q4)
            disponible = Decimal(cuenta.CuentaCupoDisponible or 0) + nuevo - Decimal(cuenta.CuentaCupoTotal or 0)
            if disponible < 0:
                raise ServiceError("El nuevo cupo total es menor que la deuda actual de la tarjeta.")
            cuenta.CuentaCupoTotal, cuenta.CuentaCupoDisponible = nuevo, disponible
        if es_principal:
            _marcar_principal(db, cuenta)
        elif es_principal is False:
            cuenta.CuentaEsPrincipal = False
    return cuenta


def mover_cuenta(db: Session, familia_id: int, cuenta_id: int, padre_id: Optional[int],
                 nombre: Optional[str] = None) -> Cuenta:
    """Convierte una cuenta de ahorro en bolsillo de `padre_id` (con su saldo e historial), o la vuelve
    cuenta independiente con `padre_id=None`. `nombre` permite renombrarla en el mismo paso.
    El bolsillo toma el titular y la privacidad de su cuenta y los conserva al volverse independiente."""
    cuenta = _get_cuenta(db, familia_id, cuenta_id, solo_activa=True)
    _exigir_gestion_cuenta(cuenta)
    if padre_id is not None:
        if cuenta.CuentaTipo != "AHO":
            raise ServiceError("Solo una cuenta de ahorro / efectivo puede ser bolsillo.")
        if cuenta.CuentaGrupoId is not None:
            raise ServiceError(f"'{cuenta.CuentaNombre}' está compartida con otra familia: deja de compartirla "
                               "antes de convertirla en bolsillo.")
        if bolsillos_activos(cuenta):
            raise ServiceError(f"'{cuenta.CuentaNombre}' tiene bolsillos propios: no puede ser bolsillo de otra.")
        padre = _validar_padre(db, familia_id, padre_id, cuenta_id)
        _exigir_gestion_cuenta(padre)
        if padre.MonedaId != cuenta.MonedaId:
            raise ServiceError(f"'{cuenta.CuentaNombre}' y '{padre.CuentaNombre}' tienen monedas distintas: "
                               "un bolsillo debe estar en la moneda de su cuenta.")
    nombre = _texto(nombre, "Nombre", 100, obligatorio=True) if nombre else cuenta.CuentaNombre
    _validar_nombre_cuenta(db, familia_id, nombre, excluir_id=cuenta_id, padre_id=padre_id)
    orden = 0 if padre_id is not None else _siguiente_orden(db, familia_id)
    titular_id = None if padre_id is not None else _cuenta_raiz(cuenta).CuentaTitularId
    privada = padre_id is None and cuenta_privada(cuenta)
    with _transaccion(db):
        cuenta.CuentaPadreId = padre_id
        cuenta.CuentaTitularId = titular_id
        cuenta.CuentaPrivada = privada
        cuenta.CuentaNombre = nombre
        cuenta.CuentaOrden = orden
    return cuenta


# Tablas que pueden referenciar una cuenta (si hay alguna referencia, se inactiva en vez de borrarse).
def _cuenta_en_uso(db: Session, cuenta_id: int) -> bool:
    from models import CDT, Ahorro, CompraTarjeta, Credito, Inversion, Prestamo, PrestamoAbono, Transferencia

    referencias = [Movimiento.CuentaId, MovimientoRecurrente.CuentaId, Ahorro.CuentaId, CDT.CuentaId,
                   Credito.CuentaId, Inversion.CuentaId, Prestamo.CuentaId, PrestamoAbono.CuentaId,
                   Transferencia.CuentaOrigenId, Transferencia.CuentaDestinoId, Cuenta.CuentaPadreId,
                   CompraTarjeta.CuentaId]
    return any(db.scalar(select(func.count()).where(col == cuenta_id)) for col in referencias)


def eliminar_cuenta(db: Session, familia_id: int, cuenta_id: int) -> bool:
    """Elimina la cuenta si no tiene movimientos; si los tiene, la inactiva para conservar el histórico.
    Un bolsillo debe estar en cero, y la cuenta no puede tener CDT activos.

    Devuelve True si se eliminó y False si se inactivó. Si era la principal, pasa a serlo otra activa.
    """
    from models import CDT

    cuenta = _get_cuenta(db, familia_id, cuenta_id)
    _exigir_gestion_cuenta(cuenta)
    activos = [b.CuentaNombre for b in bolsillos_activos(cuenta)]
    if activos:
        raise ServiceError(f"'{cuenta.CuentaNombre}' tiene bolsillos ({', '.join(activos)}): elimínalos o "
                           "conviértelos en cuentas independientes primero.")
    saldo = Decimal(cuenta.CuentaSaldoActual or 0)
    if cuenta.CuentaPadreId is not None and saldo:
        # Sin esto, su dinero desaparecería del total de la cuenta.
        raise ServiceError(f"El bolsillo '{cuenta.CuentaNombre}' tiene {_fmt_saldo(cuenta, saldo)}: déjalo en cero con "
                           "«Mover dinero» antes de eliminarlo.")
    cdts = db.scalars(select(CDT).where(CDT.CuentaId == cuenta_id, CDT.CDTEstado == "A").order_by(CDT.CDTId)).all()
    if cdts:
        # Su capital y sus intereses solo pueden llegar a esta cuenta: cerrada, el CDT no se podría liquidar.
        raise ServiceError(f"'{cuenta.CuentaNombre}' tiene CDT sin liquidar ({', '.join(map(nombre_cdt, cdts))}): "
                           "liquídalos o cancélalos en «CDT» antes de eliminarla.")
    eliminada = not _cuenta_en_uso(db, cuenta_id)
    with _transaccion(db):
        _desvincular_cuenta(db, cuenta)  # si estaba compartida, las otras familias la conservan
        era_principal = cuenta.CuentaEsPrincipal
        cuenta.CuentaEsPrincipal = False
        if eliminada:
            db.delete(cuenta)
        else:
            cuenta.CuentaEstado = "I"
        db.flush()
        if era_principal:
            otra = db.scalars(
                select(Cuenta).where(Cuenta.FamiliaId == familia_id, Cuenta.CuentaEstado == "A")
                .order_by(Cuenta.CuentaTipo, Cuenta.CuentaId)
            ).first()
            if otra is not None:
                otra.CuentaEsPrincipal = True
    return eliminada


# ---------------------------------------------------------------------------
# Finanzas: cuentas compartidas entre familias
# ---------------------------------------------------------------------------
# Una cuenta compartida es una copia por familia (mismo `CuentaGrupoId`). Cada movimiento que entra en una se
# duplica en las demás (`MovimientoOrigenId` apunta al original), y el saldo de todas es siempre el mismo: lo
# hace `_sincronizar_compartidas` al guardar, para cualquier servicio que cree, anule, edite o borre movimientos
# o cambie el saldo. La clasificación es de cada familia: la copia toma la categoría y subcategoría del mismo
# nombre si existen allí.
_CAMPOS_SALDO_COMPARTIDO = ("CuentaSaldoInicial", "CuentaSaldoActual", "CuentaCupoTotal", "CuentaCupoDisponible",
                            "CuentaUltimoCargoCorte", "CuentaDiaCorte", "CuentaDiaPago", "CuentaCuotaManejo")
_CAMPOS_MOV_COMPARTIDO = ("MovimientoFecha", "MovimientoMonto", "MovimientoDescripcion", "MovimientoEstado",
                          "ImagenId")
_CAMPOS_COMPRA_COMPARTIDA = ("CompraTarjetaDescripcion", "CompraTarjetaFecha", "CompraTarjetaValorTotal",
                             "CompraTarjetaSaldo", "CompraTarjetaCuotas", "CompraTarjetaTasa", "CompraTarjetaEstado",
                             "CompraTarjetaDescontoCupo")


@dataclass(frozen=True)
class CuentaCompartidaVista:
    cuenta_id: int
    familia_id: int
    familia_nombre: str
    cuenta_nombre: str


def _cuentas_del_grupo(db: Session, grupo_id: int, *, excluir_id: Optional[int] = None,
                       solo_activas: bool = True) -> list[Cuenta]:
    q = select(Cuenta).where(Cuenta.CuentaGrupoId == grupo_id).order_by(Cuenta.CuentaId)
    if solo_activas:
        q = q.where(Cuenta.CuentaEstado == "A")
    if excluir_id is not None:
        q = q.where(Cuenta.CuentaId != excluir_id)
    return list(db.scalars(q))


def familias_compartidas(db: Session, cuenta: Cuenta) -> list[CuentaCompartidaVista]:
    """Las otras familias que tienen esta cuenta, con el nombre que lleva en cada una."""
    return familias_compartidas_de(db, [cuenta])[cuenta.CuentaId]


def familias_compartidas_de(db: Session, cuentas: list[Cuenta]) -> dict[int, list[CuentaCompartidaVista]]:
    """{CuentaId: `familias_compartidas`} de varias cuentas, con una sola consulta (ninguna si no hay compartidas)."""
    grupos = {c.CuentaGrupoId for c in cuentas if c.CuentaGrupoId is not None}
    filas = db.execute(
        select(Cuenta.CuentaGrupoId, Cuenta.CuentaId, Cuenta.FamiliaId, Familia.FamiliaNombre, Cuenta.CuentaNombre)
        .join(Familia, Familia.FamiliaId == Cuenta.FamiliaId)
        .where(Cuenta.CuentaGrupoId.in_(grupos), Cuenta.CuentaEstado == "A")
        .order_by(Cuenta.CuentaId)).all() if grupos else []
    return {c.CuentaId: [CuentaCompartidaVista(cuenta_id, familia_id, familia, nombre)
                         for grupo, cuenta_id, familia_id, familia, nombre in filas
                         if grupo == c.CuentaGrupoId and cuenta_id != c.CuentaId] for c in cuentas}


def familias_para_compartir(db: Session, familia_id: int, cuenta: Cuenta, usuario_id: int) -> list[FamiliaVista]:
    """Familias del usuario (con rol de administrador o miembro) que aún no tienen la cuenta."""
    if cuenta.CuentaPadreId is not None:
        return []
    ya = {familia_id} | {v.familia_id for v in familias_compartidas(db, cuenta)}
    return [f for f in listar_familias(db, usuario_id)
            if f.familia_id not in ya and f.rol in (ROL_ADMIN, ROL_MIEMBRO)]


def _clasificacion_equivalente(db: Session, mov: Movimiento, familia_id: int) -> tuple[Optional[int], Optional[int]]:
    """(CategoriaId, SubCategoriaId) de la familia `familia_id` con el mismo nombre y tipo que los del movimiento,
    o None si allá no existen."""
    cat = db.get(Categoria, mov.CategoriaId) if mov.CategoriaId is not None else mov.categoria
    if cat is None:
        return None, None
    sub = db.get(SubCategoria, mov.SubCategoriaId) if mov.SubCategoriaId is not None else mov.subcategoria
    if cat.FamiliaId == familia_id:
        return cat.CategoriaId, sub.SubCategoriaId if sub else None
    nombre = cat.CategoriaNombre.strip().casefold()
    cat2 = next((c for c in db.scalars(select(Categoria).where(
        Categoria.FamiliaId == familia_id, Categoria.CategoriaEstado == "A",
        Categoria.TipoMovimientoId == cat.TipoMovimientoId)) if c.CategoriaNombre.strip().casefold() == nombre), None)
    if cat2 is None:
        return None, None
    if sub is None:
        return cat2.CategoriaId, None
    nombre_sub = sub.SubCategoriaNombre.strip().casefold()
    sub2 = next((s for s in subcategorias_activas(cat2) if s.SubCategoriaNombre.strip().casefold() == nombre_sub), None)
    return cat2.CategoriaId, sub2.SubCategoriaId if sub2 else None


def _copia_movimiento(db: Session, mov: Movimiento, cuenta: Cuenta, origen: Movimiento) -> Movimiento:
    """Copia de `mov` en la cuenta compartida `cuenta` (de otra familia). Las transferencias, compras y demás
    módulos quedan allá como un ingreso o gasto simple, con el mismo efecto en el saldo."""
    categoria_id, subcategoria_id = _clasificacion_equivalente(db, mov, cuenta.FamiliaId)
    return Movimiento(
        FamiliaId=cuenta.FamiliaId,
        CuentaId=cuenta.CuentaId,
        TipoMovimientoId=mov.TipoMovimientoId,
        CategoriaId=categoria_id,
        SubCategoriaId=subcategoria_id,
        ImagenId=mov.ImagenId,
        MovimientoFecha=mov.MovimientoFecha,
        MovimientoMonto=mov.MovimientoMonto,
        TransferenciaId=mov.TransferenciaId,  # espejo de una transferencia: se reversa con ella
        MovimientoDescripcion=mov.MovimientoDescripcion,
        MovimientoEstado=mov.MovimientoEstado or "A",
        MovimientoUsuCrea=mov.MovimientoUsuCrea,
        origen=origen,
    )


def _espejo_transferencia(t: Transferencia, cuenta: Cuenta, sale: bool, origen: Cuenta, destino: Cuenta) -> Movimiento:
    """Las transferencias no crean movimientos: en la copia de una cuenta compartida que es su origen (`sale`) o su
    destino, se ven como un gasto o un ingreso enlazado a la transferencia (no suma en los totales del mes y solo
    se reversa desde la familia donde se hizo)."""
    otra = destino if sale else origen
    texto = f"Transferencia {'a' if sale else 'desde'} {otra.CuentaNombre}"
    if t.TransferenciaDescripcion:
        texto += f": {t.TransferenciaDescripcion}"
    return Movimiento(
        FamiliaId=cuenta.FamiliaId,
        CuentaId=cuenta.CuentaId,
        TipoMovimientoId=TIPO_MOVIMIENTO_GASTO_ID if sale else TIPO_MOVIMIENTO_INGRESO_ID,
        MovimientoFecha=t.TransferenciaFecha,
        MovimientoMonto=t.TransferenciaMonto if sale else (t.TransferenciaMontoDestino or t.TransferenciaMonto),
        MovimientoDescripcion=texto[:250],
        MovimientoEstado="A" if (t.TransferenciaEstado or "A") == "A" else "I",
        MovimientoUsuCrea=t.TransferenciaUsuCrea,
        transferencia=t,
    )


def _copia_del_movimiento(db: Session, movimiento_id: int, cuenta: Cuenta) -> Optional[Movimiento]:
    """La copia en `cuenta` del movimiento `movimiento_id` (o el mismo, si está allí), también si aún no se guardó."""
    mov = db.get(Movimiento, movimiento_id)
    if mov is None:
        return None
    raiz = mov.MovimientoOrigenId or mov.MovimientoId
    for m in db.new:
        if isinstance(m, Movimiento) and m.CuentaId == cuenta.CuentaId and m.origen is not None and (
                m.origen.MovimientoId == raiz):
            return m
    return db.scalars(select(Movimiento).where(
        Movimiento.CuentaId == cuenta.CuentaId,
        or_(Movimiento.MovimientoId == raiz, Movimiento.MovimientoOrigenId == raiz))).first()


def _copia_compra(db: Session, compra: CompraTarjeta, cuenta: Cuenta, origen: CompraTarjeta, *,
                  crear_etiquetas: bool = False) -> CompraTarjeta:
    """Copia de una compra con tarjeta en la tarjeta compartida `cuenta` (de otra familia), enlazada a la copia de
    su gasto. El reparto entre etiquetas usa las del mismo nombre allá; con `crear_etiquetas` crea las que falten
    (no se puede dentro de un flush)."""
    mov = _copia_del_movimiento(db, compra.MovimientoId, cuenta) if compra.MovimientoId is not None else None
    copia = CompraTarjeta(
        FamiliaId=cuenta.FamiliaId,
        CuentaId=cuenta.CuentaId,
        movimiento=mov,
        CompraTarjetaDescripcion=compra.CompraTarjetaDescripcion,
        CompraTarjetaFecha=compra.CompraTarjetaFecha,
        CompraTarjetaValorTotal=compra.CompraTarjetaValorTotal,
        CompraTarjetaSaldo=compra.CompraTarjetaSaldo,
        CompraTarjetaCuotas=compra.CompraTarjetaCuotas,
        CompraTarjetaTasa=compra.CompraTarjetaTasa,
        CompraTarjetaEstado=compra.CompraTarjetaEstado or "A",
        CompraTarjetaDescontoCupo=bool(compra.CompraTarjetaDescontoCupo),
        CompraTarjetaUsuCrea=compra.CompraTarjetaUsuCrea,
        origen=origen,
    )
    if compra.aplazada is not None:
        copia.aplazada = CompraTarjetaAplazada(AplazadaCorte=compra.aplazada.AplazadaCorte)
    existentes = {e.EtiquetaNombre.casefold(): e for e in db.scalars(
        select(Etiqueta).where(Etiqueta.FamiliaId == cuenta.FamiliaId))}
    for d in compra.distribucion:
        nombre = (d.etiqueta or db.get(Etiqueta, d.EtiquetaId)).EtiquetaNombre
        etiqueta = (_resolver_etiqueta(db, cuenta.FamiliaId, nombre) if crear_etiquetas
                    else existentes.get(nombre.casefold()))
        if etiqueta is not None:
            copia.distribucion.append(CompraTarjetaEtiqueta(EtiquetaId=etiqueta.EtiquetaId, etiqueta=etiqueta,
                                                            CompraTarjetaEtiquetaMonto=d.CompraTarjetaEtiquetaMonto))
    return copia


def _grupo_compra(db: Session, compra: CompraTarjeta) -> list[CompraTarjeta]:
    """La compra con sus copias en otras familias (o solo ella si no tiene)."""
    raiz = compra.CompraTarjetaOrigenId or compra.CompraTarjetaId
    return list(db.scalars(select(CompraTarjeta).where(
        or_(CompraTarjeta.CompraTarjetaId == raiz, CompraTarjeta.CompraTarjetaOrigenId == raiz))))


def _grupo_movimiento(db: Session, mov: Movimiento) -> list[Movimiento]:
    """El movimiento con sus copias en otras familias (o solo él si no tiene)."""
    if mov.MovimientoId is None:
        return [mov]
    raiz = mov.MovimientoOrigenId or mov.MovimientoId
    return list(db.scalars(select(Movimiento).where(
        or_(Movimiento.MovimientoId == raiz, Movimiento.MovimientoOrigenId == raiz)).order_by(Movimiento.MovimientoId)))


def compartir_cuenta(db: Session, familia_id: int, cuenta_id: int, familia_destino_id: int,
                     usuario_id: int) -> Cuenta:
    """Comparte una cuenta de débito/ahorros o una tarjeta de crédito con otra familia del usuario: crea allá una
    copia con el mismo saldo (o cupo) y todo su historial de movimientos y, si es tarjeta, de compras. Desde
    entonces, lo que se registre en cualquiera de las dos se duplica en la otra. El usuario debe poder escribir en
    la familia destino."""
    cuenta = _get_cuenta(db, familia_id, cuenta_id, solo_activa=True)
    _exigir_gestion_cuenta(cuenta)
    if cuenta.CuentaPadreId is not None:
        raise ServiceError("Un bolsillo no se comparte por separado: comparte su cuenta.")
    destino_id = int(familia_destino_id)
    if destino_id == familia_id:
        raise ServiceError("La cuenta ya es de esta familia.")
    if rol_en_familia(db, usuario_id, destino_id) not in (ROL_ADMIN, ROL_MIEMBRO):
        raise ServiceError("Para compartir la cuenta con otra familia debes ser administrador o miembro de ella.")
    if any(v.familia_id == destino_id for v in familias_compartidas(db, cuenta)):
        raise ServiceError(f"'{cuenta.CuentaNombre}' ya está compartida con esa familia.")
    nombre = cuenta.CuentaNombre
    try:
        _validar_nombre_cuenta(db, destino_id, nombre)
    except ServiceError:
        nombre = f"{cuenta.CuentaNombre} ({db.get(Familia, familia_id).FamiliaNombre})"[:100]
        _validar_nombre_cuenta(db, destino_id, nombre)
    titular_id = cuenta.CuentaTitularId
    m = _membresia(db, titular_id, destino_id) if titular_id is not None else None
    if m is None or m.FamiliaMiembroEstado != "A":
        titular_id = None
    grupo_id = cuenta.CuentaGrupoId or cuenta.CuentaId
    copia = Cuenta(
        FamiliaId=destino_id,
        MonedaId=cuenta.MonedaId,
        CuentaNombre=nombre,
        CuentaTipo=cuenta.CuentaTipo,
        CuentaEntidad=cuenta.CuentaEntidad,
        CuentaSaldoInicial=cuenta.CuentaSaldoInicial,
        CuentaSaldoActual=cuenta.CuentaSaldoActual,
        CuentaCupoTotal=cuenta.CuentaCupoTotal,
        CuentaCupoDisponible=cuenta.CuentaCupoDisponible,
        CuentaDiaCorte=cuenta.CuentaDiaCorte,
        CuentaDiaPago=cuenta.CuentaDiaPago,
        CuentaCuotaManejo=cuenta.CuentaCuotaManejo,
        CuentaUltimoCargoCorte=cuenta.CuentaUltimoCargoCorte,
        CuentaTitularId=titular_id,
        CuentaPrivada=bool(cuenta.CuentaPrivada and titular_id is not None),
        CuentaGrupoId=grupo_id,
        CuentaEsPrincipal=False,
        CuentaOrden=_siguiente_orden(db, destino_id),
        CuentaEstado="A",
        CuentaUsuCrea=usuario_id,
    )
    historial = list(db.scalars(select(Movimiento).where(Movimiento.CuentaId == cuenta.CuentaId)
                                .order_by(Movimiento.MovimientoId)))
    transferencias = list(db.scalars(select(Transferencia).where(
        or_(Transferencia.CuentaOrigenId == cuenta.CuentaId, Transferencia.CuentaDestinoId == cuenta.CuentaId))
        .order_by(Transferencia.TransferenciaId)))
    compras = list(db.scalars(select(CompraTarjeta).where(CompraTarjeta.CuentaId == cuenta.CuentaId)
                              .order_by(CompraTarjeta.CompraTarjetaId)))
    primera = obtener_cuenta_principal(db, destino_id) is None
    with _transaccion(db):
        cuenta.CuentaGrupoId = grupo_id
        db.add(copia)
        db.flush()
        for mov in historial:
            db.add(_copia_movimiento(db, mov, copia, mov.origen or mov))
        for t in transferencias:
            db.add(_espejo_transferencia(t, copia, t.CuentaOrigenId == cuenta.CuentaId, t.cuenta_origen,
                                         t.cuenta_destino))
        db.flush()
        for compra in compras:  # después de los movimientos: cada copia enlaza la copia de su gasto
            db.add(_copia_compra(db, compra, copia, compra.origen or compra, crear_etiquetas=True))
        if primera:
            _marcar_principal(db, copia)
    return copia


def _desvincular_cuenta(db: Session, cuenta: Cuenta) -> None:
    """Saca la cuenta de su grupo compartido (sin transacción propia): conserva su saldo y sus movimientos, que
    dejan de sincronizarse. Si en el grupo queda una sola cuenta, también deja de estar compartida."""
    grupo_id = cuenta.CuentaGrupoId
    if grupo_id is None:
        return
    # Los pagos de la tarjeta conservan su corte: se anota en el movimiento que deja de estar enlazado.
    marcas = dict(db.execute(select(Movimiento.MovimientoId, PagoTarjetaCorte.PagoTarjetaCorteFecha)
                             .join(PagoTarjetaCorte, _marca_del_movimiento())
                             .where(Movimiento.CuentaId == cuenta.CuentaId)).all())
    for mov in db.scalars(select(Movimiento).where(Movimiento.CuentaId == cuenta.CuentaId)):
        corte = marcas.get(mov.MovimientoId)
        if corte is not None and (mov.MovimientoOrigenId is not None or mov.TransferenciaId is not None):
            db.add(PagoTarjetaCorte(MovimientoId=mov.MovimientoId, PagoTarjetaCorteFecha=corte))
        t = mov.transferencia
        if t is not None and cuenta.CuentaId not in (t.CuentaOrigenId, t.CuentaDestinoId):
            mov.TransferenciaId = None  # espejo de una transferencia de otra cuenta: queda como movimiento normal
        if mov.MovimientoOrigenId is not None:
            mov.MovimientoOrigenId = None
            continue
        copias = list(db.scalars(select(Movimiento).where(Movimiento.MovimientoOrigenId == mov.MovimientoId)
                                 .order_by(Movimiento.MovimientoId)))
        if copias:  # una de las copias pasa a ser el original de las demás
            copias[0].MovimientoOrigenId = None
            if corte is not None:
                db.add(PagoTarjetaCorte(MovimientoId=copias[0].MovimientoId, PagoTarjetaCorteFecha=corte))
            for c in copias[1:]:
                c.MovimientoOrigenId = copias[0].MovimientoId
    for compra in db.scalars(select(CompraTarjeta).where(CompraTarjeta.CuentaId == cuenta.CuentaId)):
        if compra.CompraTarjetaOrigenId is not None:
            compra.CompraTarjetaOrigenId = None
            continue
        copias = list(db.scalars(select(CompraTarjeta).where(CompraTarjeta.CompraTarjetaOrigenId == compra.CompraTarjetaId)
                                 .order_by(CompraTarjeta.CompraTarjetaId)))
        if copias:
            copias[0].CompraTarjetaOrigenId = None
            for c in copias[1:]:
                c.CompraTarjetaOrigenId = copias[0].CompraTarjetaId
    cuenta.CuentaGrupoId = None
    restantes = _cuentas_del_grupo(db, grupo_id, excluir_id=cuenta.CuentaId, solo_activas=False)
    for c in restantes:  # el grupo lleva el id de una cuenta que sigue en él
        c.CuentaGrupoId = None if len(restantes) == 1 else restantes[0].CuentaId


def dejar_de_compartir(db: Session, familia_id: int, cuenta_id: int, familia_quitar_id: int) -> Cuenta:
    """La cuenta deja de compartirse con `familia_quitar_id` (que puede ser esta misma familia). La familia que
    sale conserva su copia como una cuenta normal, con el saldo y los movimientos que tenía."""
    cuenta = _get_cuenta(db, familia_id, cuenta_id)
    _exigir_gestion_cuenta(cuenta)
    if cuenta.CuentaGrupoId is None:
        raise ServiceError(f"'{cuenta.CuentaNombre}' no está compartida.")
    quitar_id = int(familia_quitar_id)
    sale = cuenta if quitar_id == familia_id else next(
        (c for c in _cuentas_del_grupo(db, cuenta.CuentaGrupoId) if c.FamiliaId == quitar_id), None)
    if sale is None:
        raise ServiceError(f"'{cuenta.CuentaNombre}' no está compartida con esa familia.")
    with _transaccion(db):
        _desvincular_cuenta(db, sale)
    return sale


@event.listens_for(Session, "before_flush")
def _sincronizar_compartidas(session: Session, flush_context, instances) -> None:
    """Mantiene iguales las cuentas compartidas al guardar: copia saldos y movimientos nuevos, propaga anulaciones
    y ediciones y borra las copias de un movimiento borrado."""
    with session.no_autoflush:
        _sincronizar_saldos(session)
        _sincronizar_movimientos(session)
        _sincronizar_transferencias(session)  # después: sus espejos no se vuelven a copiar
        _sincronizar_compras(session)  # después: enlaza la copia del gasto de cada compra


def _sincronizar_saldos(session: Session) -> None:
    grupos = set()
    for cuenta in list(session.dirty):
        if not isinstance(cuenta, Cuenta) or cuenta.CuentaGrupoId is None or cuenta.CuentaGrupoId in grupos:
            continue
        estado = sa_inspect(cuenta)
        cambiados = [c for c in _CAMPOS_SALDO_COMPARTIDO if estado.attrs[c].history.has_changes()]
        if not cambiados:
            continue
        grupos.add(cuenta.CuentaGrupoId)
        for otra in _cuentas_del_grupo(session, cuenta.CuentaGrupoId, excluir_id=cuenta.CuentaId, solo_activas=False):
            for campo in cambiados:
                setattr(otra, campo, getattr(cuenta, campo))


def _sincronizar_movimientos(session: Session) -> None:
    for mov in list(session.new):  # nuevos: una copia por cada otra cuenta del grupo
        if not isinstance(mov, Movimiento) or mov.MovimientoOrigenId is not None or mov.origen is not None:
            continue
        if mov.transferencia is not None or mov.TransferenciaId is not None:
            continue  # espejo de una transferencia (al compartir una cuenta que ya las tenía): cada copia lleva el suyo
        cuenta = mov.cuenta if mov.cuenta is not None else session.get(Cuenta, mov.CuentaId)
        if cuenta is None or cuenta.CuentaGrupoId is None:
            continue
        for otra in _cuentas_del_grupo(session, cuenta.CuentaGrupoId, excluir_id=cuenta.CuentaId):
            session.add(_copia_movimiento(session, mov, otra, mov))

    raices = set()
    for mov in list(session.dirty):  # editados o anulados: lo mismo en sus copias (no la clasificación)
        if not isinstance(mov, Movimiento) or mov in session.deleted:
            continue
        estado = sa_inspect(mov)
        cambiados = [c for c in _CAMPOS_MOV_COMPARTIDO if estado.attrs[c].history.has_changes()]
        raiz = mov.MovimientoOrigenId or mov.MovimientoId
        if not cambiados or raiz in raices:
            continue
        raices.add(raiz)
        for otro in _grupo_movimiento(session, mov):
            if otro is not mov:
                for campo in cambiados:
                    setattr(otro, campo, getattr(mov, campo))

    borrados = [m for m in session.deleted if isinstance(m, Movimiento)]
    if not borrados:
        return
    for mov in borrados:  # borrados: también sus copias (y el original, si se borró una copia)
        for otro in _grupo_movimiento(session, mov):
            if otro not in session.deleted:
                session.delete(otro)


def _sincronizar_compras(session: Session) -> None:
    for compra in list(session.new):  # nuevas: una copia por cada otra tarjeta del grupo
        if not isinstance(compra, CompraTarjeta) or compra.CompraTarjetaOrigenId is not None or compra.origen is not None:
            continue
        cuenta = compra.cuenta if compra.cuenta is not None else session.get(Cuenta, compra.CuentaId)
        if cuenta is None or cuenta.CuentaGrupoId is None:
            continue
        for otra in _cuentas_del_grupo(session, cuenta.CuentaGrupoId, excluir_id=cuenta.CuentaId):
            session.add(_copia_compra(session, compra, otra, compra))
    raices = set()
    for compra in list(session.dirty):  # editadas, pagadas o anuladas: lo mismo en sus copias (no el reparto)
        if not isinstance(compra, CompraTarjeta) or compra.CompraTarjetaId is None:
            continue
        estado = sa_inspect(compra)
        cambiados = [c for c in _CAMPOS_COMPRA_COMPARTIDA if estado.attrs[c].history.has_changes()]
        raiz = compra.CompraTarjetaOrigenId or compra.CompraTarjetaId
        if not cambiados or raiz in raices:
            continue
        raices.add(raiz)
        for otra in _grupo_compra(session, compra):
            if otra is not compra:
                for campo in cambiados:
                    setattr(otra, campo, getattr(compra, campo))


def _sincronizar_transferencias(session: Session) -> None:
    for t in list(session.new):  # nuevas: su espejo en las copias de la cuenta origen y de la destino
        if not isinstance(t, Transferencia):
            continue
        origen = t.cuenta_origen or session.get(Cuenta, t.CuentaOrigenId)
        destino = t.cuenta_destino or session.get(Cuenta, t.CuentaDestinoId)
        for cuenta, sale in ((origen, True), (destino, False)):
            if cuenta is not None and cuenta.CuentaGrupoId is not None:
                for otra in _cuentas_del_grupo(session, cuenta.CuentaGrupoId, excluir_id=cuenta.CuentaId):
                    session.add(_espejo_transferencia(t, otra, sale, origen, destino))
    for t in list(session.dirty):  # reversadas: también sus espejos
        if (isinstance(t, Transferencia) and t.TransferenciaId is not None
                and sa_inspect(t).attrs.TransferenciaEstado.history.has_changes()):
            estado = "A" if t.TransferenciaEstado == "A" else "I"
            for mov in session.scalars(select(Movimiento).where(Movimiento.TransferenciaId == t.TransferenciaId)):
                mov.MovimientoEstado = estado


# ---------------------------------------------------------------------------
# Finanzas: Categorías y Subcategorías
# ---------------------------------------------------------------------------
def _get_categoria(db: Session, familia_id: int, categoria_id: int) -> Categoria:
    cat = db.scalars(
        select(Categoria).where(Categoria.CategoriaId == categoria_id, Categoria.FamiliaId == familia_id)
    ).first()
    if cat is None:
        raise ServiceError("La categoría no existe en esta familia.")
    return cat


def _get_subcategoria(db: Session, familia_id: int, subcategoria_id: int) -> SubCategoria:
    sub = db.scalars(
        select(SubCategoria)
        .join(Categoria, Categoria.CategoriaId == SubCategoria.CategoriaId)
        .options(selectinload(SubCategoria.categoria))
        .where(SubCategoria.SubCategoriaId == subcategoria_id, Categoria.FamiliaId == familia_id)
    ).first()
    if sub is None:
        raise ServiceError("La subcategoría no existe en esta familia.")
    return sub


def listar_etiquetas(db: Session, familia_id: int) -> list[Etiqueta]:
    """Etiquetas activas de la familia (agrupan categorías: Vivienda, Ocio, Deudas…), por nombre."""
    return list(db.scalars(
        select(Etiqueta).where(Etiqueta.FamiliaId == familia_id, Etiqueta.EtiquetaEstado == "A")
        .order_by(func.lower(Etiqueta.EtiquetaNombre))
    ))


def _resolver_etiqueta(db: Session, familia_id: int, nombre: Optional[str]) -> Optional[Etiqueta]:
    """Busca la etiqueta por nombre (sin distinguir mayúsculas) y la crea si no existe; None si viene vacía."""
    nombre = _texto(nombre, "Etiqueta", 50)
    if not nombre:
        return None
    etiqueta = db.scalars(
        select(Etiqueta).where(Etiqueta.FamiliaId == familia_id,
                               func.lower(Etiqueta.EtiquetaNombre) == nombre.lower())
    ).first()
    if etiqueta is None:
        etiqueta = Etiqueta(FamiliaId=familia_id, EtiquetaNombre=nombre, EtiquetaEstado="A")
        db.add(etiqueta)
        db.flush()
    elif etiqueta.EtiquetaEstado != "A":
        etiqueta.EtiquetaEstado = "A"
    return etiqueta


def listar_categorias(db: Session, familia_id: int, tipo=None, incluir_inactivas: bool = False) -> list[Categoria]:
    """Categorías con sus subcategorías y etiqueta cargadas; `tipo` = "Ingreso" / "Gasto" / None (todas)."""
    q = (
        select(Categoria)
        # joinedload también para las subcategorías: son pocas y así van en la misma consulta (exige unique()).
        .options(joinedload(Categoria.subcategorias), joinedload(Categoria.etiqueta))
        .where(Categoria.FamiliaId == familia_id)
        .order_by(Categoria.TipoMovimientoId, func.lower(Categoria.CategoriaNombre), Categoria.CategoriaId)
        .execution_options(populate_existing=True)
    )
    if not incluir_inactivas:
        q = q.where(Categoria.CategoriaEstado == "A")
    if tipo is not None:
        q = q.where(Categoria.TipoMovimientoId == _tipo_movimiento(tipo))
    return list(db.scalars(q).unique())


def subcategorias_activas(categoria: Categoria) -> list[SubCategoria]:
    return sorted((s for s in categoria.subcategorias if s.SubCategoriaEstado == "A"),
                  key=lambda s: clave_alfabetica(s.SubCategoriaNombre))


def listar_subcategorias(db: Session, familia_id: int, tipo=None) -> list[SubCategoria]:
    """Subcategorías activas (con su categoría) ordenadas por categoría y nombre."""
    q = (
        select(SubCategoria)
        .join(Categoria, Categoria.CategoriaId == SubCategoria.CategoriaId)
        .options(joinedload(SubCategoria.categoria))
        .where(Categoria.FamiliaId == familia_id, Categoria.CategoriaEstado == "A",
               SubCategoria.SubCategoriaEstado == "A")
        .order_by(func.lower(Categoria.CategoriaNombre), func.lower(SubCategoria.SubCategoriaNombre))
    )
    if tipo is not None:
        q = q.where(Categoria.TipoMovimientoId == _tipo_movimiento(tipo))
    return list(db.scalars(q))


def obtener_subcategoria_despensa(db: Session, familia_id: int) -> Optional[SubCategoria]:
    """Subcategoría de gasto "Supermercado y Despensa" (se preselecciona al cerrar una compra)."""
    return subcategoria_despensa(listar_subcategorias(db, familia_id, "Gasto"))


def subcategoria_despensa(subcategorias: list[SubCategoria]) -> Optional[SubCategoria]:
    """`obtener_subcategoria_despensa` con las subcategorías de gasto ya cargadas."""
    return next((s for s in subcategorias
                 if s.SubCategoriaNombre.casefold() == SUBCATEGORIA_DESPENSA.casefold()), None)


def crear_categoria(db: Session, familia_id: int, nombre: str, tipo="Gasto", color: Optional[str] = None,
                    icono: Optional[str] = None, etiqueta: Optional[str] = None) -> Categoria:
    """Crea la categoría; `etiqueta` es el nombre del agrupador (se crea si no existe)."""
    tipo_id = _tipo_movimiento(tipo)
    nombre = _texto(nombre, "Nombre", 100, obligatorio=True)
    existe = db.scalars(
        select(Categoria.CategoriaId).where(
            Categoria.FamiliaId == familia_id, Categoria.TipoMovimientoId == tipo_id,
            Categoria.CategoriaEstado == "A", func.lower(Categoria.CategoriaNombre) == nombre.lower(),
        )
    ).first()
    if existe is not None:
        raise ServiceError(f"Ya existe la categoría de {NOMBRE_TIPO_MOVIMIENTO[tipo_id].lower()} '{nombre}'.")
    cat = Categoria(FamiliaId=familia_id, TipoMovimientoId=tipo_id, CategoriaNombre=nombre,
                    CategoriaColor=_color(color) if color else None, CategoriaIcono=_texto(icono, "Ícono", 50),
                    CategoriaEstado="A")
    with _transaccion(db):
        cat.etiqueta = _resolver_etiqueta(db, familia_id, etiqueta)
        db.add(cat)
    return cat


def actualizar_categoria(db: Session, familia_id: int, categoria_id: int, *, nombre: Optional[str] = None,
                         color=..., icono=..., etiqueta=...) -> Categoria:
    """Edita la categoría; `etiqueta` = nombre del agrupador (se crea si no existe) o vacío para quitarla."""
    cat = _get_categoria(db, familia_id, categoria_id)
    with _transaccion(db):
        if etiqueta is not ...:
            cat.etiqueta = _resolver_etiqueta(db, familia_id, etiqueta)
        if nombre is not None:
            cat.CategoriaNombre = _texto(nombre, "Nombre", 100, obligatorio=True)
        if color is not ...:
            cat.CategoriaColor = _color(color) if color else None
        if icono is not ...:
            cat.CategoriaIcono = _texto(icono, "Ícono", 50)
    return cat


def _subcategoria_en_uso(db: Session, subcategoria_id: int) -> bool:
    return any(
        db.scalar(select(func.count()).where(col == subcategoria_id))
        for col in (Movimiento.SubCategoriaId, MovimientoRecurrente.SubCategoriaId, Presupuesto.SubCategoriaId,
                    CompraTarjetaEtiqueta.SubCategoriaId)
    )


def eliminar_categoria(db: Session, familia_id: int, categoria_id: int) -> bool:
    """Elimina la categoría y sus subcategorías; si alguna tiene movimientos, presupuestos o recurrentes,
    la desactiva en su lugar (`desactivar_categoria`). Devuelve True si se eliminó y False si se desactivó."""
    cat = _get_categoria(db, familia_id, categoria_id)
    subs = list(cat.subcategorias)
    en_uso = any(
        db.scalar(select(func.count()).where(col == categoria_id))
        for col in (Movimiento.CategoriaId, MovimientoRecurrente.CategoriaId, Presupuesto.CategoriaId)
    ) or any(_subcategoria_en_uso(db, s.SubCategoriaId) for s in subs)
    if en_uso:
        desactivar_categoria(db, familia_id, categoria_id)
        return False
    with _transaccion(db):
        _quitar_pasillos(db, [s.SubCategoriaId for s in subs])
        for s in subs:
            db.delete(s)
        db.flush()
        db.delete(cat)
    return True


def desactivar_categoria(db: Session, familia_id: int, categoria_id: int) -> Categoria:
    """Saca la categoría y sus subcategorías de los selectores sin borrar nada: los movimientos y topes que ya la
    usan la conservan. Las subcategorías guardan su propio estado, para volver igual con `reactivar_categoria`.
    No se permite mientras la use un recurrente activo o pausado, que ya no se podría registrar."""
    cat = _get_categoria(db, familia_id, categoria_id)
    if cat.CategoriaEstado != "A":
        raise ServiceError(f"La categoría '{cat.CategoriaNombre}' ya está desactivada.")
    recurrentes = [r for r in listar_recurrentes(db, familia_id) if r.CategoriaId == cat.CategoriaId]
    if recurrentes:
        visibles = {r.MovimientoRecurrenteId for r in recurrentes_visibles(db, familia_id)}
        nombres = [f"'{r.MovimientoRecurrenteDescripcion}'" for r in recurrentes
                   if r.MovimientoRecurrenteId in visibles]
        if len(nombres) < len(recurrentes):
            nombres.append(f"{len(recurrentes) - len(nombres)} de una cuenta privada")
        raise ServiceError(f"No se puede desactivar '{cat.CategoriaNombre}': la usan movimientos recurrentes "
                           f"({', '.join(nombres)}). Cámbiales la categoría en Recurrentes o elimínalos primero.")
    with _transaccion(db):
        cat.CategoriaEstado = "I"
    return cat


def reactivar_categoria(db: Session, familia_id: int, categoria_id: int) -> Categoria:
    """Vuelve a ofrecer una categoría desactivada, con las subcategorías que tenía activas."""
    cat = _get_categoria(db, familia_id, categoria_id)
    if cat.CategoriaEstado == "A":
        raise ServiceError(f"La categoría '{cat.CategoriaNombre}' ya está activa.")
    nombre = cat.CategoriaNombre.strip().casefold()
    activas = db.scalars(select(Categoria).where(
        Categoria.FamiliaId == familia_id, Categoria.TipoMovimientoId == cat.TipoMovimientoId,
        Categoria.CategoriaEstado == "A"))
    if any(c.CategoriaNombre.strip().casefold() == nombre for c in activas):
        raise ServiceError(f"Ya hay otra categoría activa llamada '{cat.CategoriaNombre}'. Cámbiale el nombre "
                           "a esa antes de reactivar esta.")
    with _transaccion(db):
        cat.CategoriaEstado = "A"
        # Antes, al desactivarla también se inactivaban todas sus subcategorías: sin ninguna activa, vuelven todas.
        if not subcategorias_activas(cat):
            for s in cat.subcategorias:
                s.SubCategoriaEstado = "A"
    return cat


def crear_subcategoria(db: Session, familia_id: int, categoria_id: int, nombre: str) -> SubCategoria:
    cat = _get_categoria(db, familia_id, categoria_id)
    if cat.CategoriaEstado != "A":
        raise ServiceError("La categoría está inactiva.")
    nombre = _texto(nombre, "Nombre", 100, obligatorio=True)
    if any(s.SubCategoriaNombre.lower() == nombre.lower() for s in subcategorias_activas(cat)):
        raise ServiceError(f"'{cat.CategoriaNombre}' ya tiene la subcategoría '{nombre}'.")
    sub = SubCategoria(CategoriaId=cat.CategoriaId, SubCategoriaNombre=nombre, SubCategoriaEstado="A")
    with _transaccion(db):
        db.add(sub)
    return sub


# ---------------------------------------------------------------------------
# Pasillos de la despensa → subcategoría del presupuesto
# ---------------------------------------------------------------------------
def _quitar_pasillos(db: Session, subcategoria_ids: list[int]) -> None:
    """Borra las asociaciones de pasillos y etiquetas de subcategorías que se van a eliminar (dentro de una
    transacción)."""
    for modelo in (PasilloSubCategoria, EtiquetaSubCategoria):
        for fila in db.scalars(select(modelo).where(modelo.SubCategoriaId.in_(subcategoria_ids))):
            db.delete(fila)
    db.flush()


def clave_pasillo(pasillo: Optional[str]) -> str:
    return (pasillo or "").strip().casefold()


def mapa_pasillos(db: Session, familia_id: int) -> dict[str, SubCategoria]:
    """{pasillo normalizado (casefold): subcategoría de gasto} para repartir el gasto de las compras.
    Omite las asociaciones cuya subcategoría o categoría esté inactiva."""
    filas = db.scalars(
        select(PasilloSubCategoria)
        .join(SubCategoria, SubCategoria.SubCategoriaId == PasilloSubCategoria.SubCategoriaId)
        .join(Categoria, Categoria.CategoriaId == SubCategoria.CategoriaId)
        .options(joinedload(PasilloSubCategoria.subcategoria).joinedload(SubCategoria.categoria))
        .where(PasilloSubCategoria.FamiliaId == familia_id, Categoria.FamiliaId == familia_id,
               Categoria.CategoriaEstado == "A", SubCategoria.SubCategoriaEstado == "A",
               Categoria.TipoMovimientoId == TIPO_MOVIMIENTO_GASTO_ID)
    )
    return {clave_pasillo(f.PasilloNombre): f.subcategoria for f in filas}


def subcategorias_y_pasillos(db: Session, familia_id: int) -> tuple[list[SubCategoria], dict[str, SubCategoria]]:
    """(`listar_subcategorias` de gasto, `mapa_pasillos`) en una sola consulta."""
    filas = db.execute(
        select(SubCategoria, PasilloSubCategoria.PasilloNombre)
        .join(Categoria, Categoria.CategoriaId == SubCategoria.CategoriaId)
        .outerjoin(PasilloSubCategoria, and_(PasilloSubCategoria.SubCategoriaId == SubCategoria.SubCategoriaId,
                                             PasilloSubCategoria.FamiliaId == familia_id))
        .options(joinedload(SubCategoria.categoria))
        .where(Categoria.FamiliaId == familia_id, Categoria.CategoriaEstado == "A",
               SubCategoria.SubCategoriaEstado == "A", Categoria.TipoMovimientoId == TIPO_MOVIMIENTO_GASTO_ID)
        .order_by(func.lower(Categoria.CategoriaNombre), func.lower(SubCategoria.SubCategoriaNombre))
    ).all()
    return (list({sub.SubCategoriaId: sub for sub, _ in filas}.values()),
            {clave_pasillo(pasillo): sub for sub, pasillo in filas if pasillo is not None})


def pasillos_presupuesto(db: Session, familia_id: int,
                         mapa: Optional[dict[str, SubCategoria]] = None) -> list[tuple[str, Optional[SubCategoria]]]:
    """Cada pasillo (`listar_pasillos`) con la subcategoría del presupuesto a la que se carga (None = sin
    asociar), en orden alfabético. `mapa`: el de `subcategorias_y_pasillos`, si ya se consultó."""
    mapa = mapa_pasillos(db, familia_id) if mapa is None else mapa
    return [(p, mapa.get(clave_pasillo(p))) for p in listar_pasillos(db, familia_id)]


def pasillos_con_subcategoria(db: Session, familia_id: int) -> list[tuple[str, Optional[int]]]:
    """`pasillos_presupuesto()` en una sola consulta, con el SubCategoriaId en vez de la subcategoría. Se recuerda en
    la sesión: la página y la ventana que abre la piden una sola vez."""
    memoria, clave = _memoria(db), ("pasillos_sub", familia_id)
    if clave in memoria:
        return list(memoria[clave])
    filas = db.execute(union_all(
        select(PasilloSubCategoria.PasilloNombre.label("pasillo"), PasilloSubCategoria.SubCategoriaId.label("sub_id"))
        .join(SubCategoria, SubCategoria.SubCategoriaId == PasilloSubCategoria.SubCategoriaId)
        .join(Categoria, Categoria.CategoriaId == SubCategoria.CategoriaId)
        .where(PasilloSubCategoria.FamiliaId == familia_id, Categoria.FamiliaId == familia_id,
               Categoria.CategoriaEstado == "A", SubCategoria.SubCategoriaEstado == "A",
               Categoria.TipoMovimientoId == TIPO_MOVIMIENTO_GASTO_ID),
        select(Articulo.ArticuloPasillo, cast(null(), Integer))
        .where(Articulo.FamiliaId == familia_id, Articulo.ArticuloPasillo.is_not(None)).distinct(),
    ).order_by("pasillo")).all()
    mapa = {clave_pasillo(pasillo): sub_id for pasillo, sub_id in filas if sub_id is not None}
    pasillos = {pasillo for pasillo, sub_id in filas if sub_id is None}  # los de los artículos
    con_articulos = {clave_pasillo(p) for p in pasillos}
    pasillos |= {pasillo for pasillo, sub_id in filas if sub_id is not None and clave_pasillo(pasillo) not in con_articulos}
    memoria[clave] = [(p, mapa.get(clave_pasillo(p))) for p in sorted(pasillos, key=clave_alfabetica)]
    return list(memoria[clave])


def pasillos_por_subcategoria(pasillos: list[tuple[str, Optional[int]]]) -> dict[int, list[str]]:
    """{SubCategoriaId: [pasillos asociados]} a partir de `pasillos_con_subcategoria()`."""
    res: dict[int, list[str]] = {}
    for pasillo, sub_id in pasillos:
        if sub_id is not None:
            res.setdefault(sub_id, []).append(pasillo)
    return res


def asignar_subcategorias_pasillos(db: Session, familia_id: int, asignaciones: dict) -> int:
    """Guarda la subcategoría del presupuesto de cada pasillo: {pasillo: SubCategoriaId, o None para
    quitarla}, en una transacción. La subcategoría debe ser de gasto y estar activa; varios pasillos
    pueden ir a la misma. Devuelve cuántos pasillos cambiaron."""
    existentes = {clave_pasillo(f.PasilloNombre): f for f in db.scalars(
        select(PasilloSubCategoria).where(PasilloSubCategoria.FamiliaId == familia_id))}
    validas: dict[int, SubCategoria] = {}
    for sub_id in {i for i in asignaciones.values() if i is not None}:
        sub = _get_subcategoria(db, familia_id, int(sub_id))
        if sub.categoria.TipoMovimientoId != TIPO_MOVIMIENTO_GASTO_ID:
            raise ServiceError(f"'{sub.SubCategoriaNombre}' no es una subcategoría de gasto.")
        if sub.SubCategoriaEstado != "A" or sub.categoria.CategoriaEstado != "A":
            raise ServiceError(f"La subcategoría '{sub.SubCategoriaNombre}' está inactiva.")
        validas[sub.SubCategoriaId] = sub
    cambios = 0
    with _transaccion(db):
        for pasillo, sub_id in asignaciones.items():
            nombre = _texto(pasillo, "Pasillo", 50, obligatorio=True)
            fila = existentes.get(clave_pasillo(nombre))
            if sub_id is None:
                if fila is not None:
                    db.delete(fila)
                    cambios += 1
            elif fila is None:
                db.add(PasilloSubCategoria(FamiliaId=familia_id, PasilloNombre=nombre, SubCategoriaId=int(sub_id)))
                cambios += 1
            elif fila.SubCategoriaId != int(sub_id):
                fila.SubCategoriaId = int(sub_id)
                cambios += 1
    return cambios


def actualizar_subcategoria(db: Session, familia_id: int, subcategoria_id: int, nombre: str) -> SubCategoria:
    sub = _get_subcategoria(db, familia_id, subcategoria_id)
    with _transaccion(db):
        sub.SubCategoriaNombre = _texto(nombre, "Nombre", 100, obligatorio=True)
    return sub


def eliminar_subcategoria(db: Session, familia_id: int, subcategoria_id: int) -> bool:
    """Elimina la subcategoría, o la inactiva si ya tiene movimientos. True = eliminada."""
    sub = _get_subcategoria(db, familia_id, subcategoria_id)
    en_uso = _subcategoria_en_uso(db, subcategoria_id)
    with _transaccion(db):
        if en_uso:
            sub.SubCategoriaEstado = "I"
        else:
            _quitar_pasillos(db, [sub.SubCategoriaId])
            db.delete(sub)
    return not en_uso


# ---------------------------------------------------------------------------
# Finanzas: Movimientos
# ---------------------------------------------------------------------------
def _validar_clasificacion(db: Session, familia_id: int, tipo_id: int, categoria_id: Optional[int],
                           subcategoria_id: Optional[int]) -> Optional[int]:
    """Valida categoría/subcategoría para un movimiento de `tipo_id` y devuelve la categoría (si solo se
    indicó la subcategoría, la toma de ella). Ambas deben estar activas y ser del mismo tipo."""
    if subcategoria_id is not None:
        sub = _get_subcategoria(db, familia_id, subcategoria_id)
        _exigir_subcategoria_de(sub, categoria_id)
        categoria_id = sub.CategoriaId
    if categoria_id is not None:
        _exigir_categoria_de(_get_categoria(db, familia_id, categoria_id), tipo_id)
    return categoria_id


def _exigir_subcategoria_de(sub: SubCategoria, categoria_id: Optional[int]) -> None:
    if sub.SubCategoriaEstado != "A":
        raise ServiceError(f"La subcategoría '{sub.SubCategoriaNombre}' está inactiva.")
    if categoria_id is not None and int(categoria_id) != sub.CategoriaId:
        raise ServiceError("La subcategoría no pertenece a la categoría seleccionada.")


def _exigir_categoria_de(cat: Categoria, tipo_id: int) -> None:
    if cat.CategoriaEstado != "A":
        raise ServiceError(f"La categoría '{cat.CategoriaNombre}' está inactiva.")
    if cat.TipoMovimientoId != tipo_id:
        raise ServiceError(f"La categoría '{cat.CategoriaNombre}' es de "
                           f"{NOMBRE_TIPO_MOVIMIENTO.get(cat.TipoMovimientoId, '?').lower()}, "
                           f"no de {NOMBRE_TIPO_MOVIMIENTO[tipo_id].lower()}.")


def registrar_movimiento(
    db: Session,
    familia_id: int,
    cuenta_id: int,
    tipo,
    monto,
    fecha=None,
    *,
    categoria_id: Optional[int] = None,
    subcategoria_id: Optional[int] = None,
    descripcion: Optional[str] = None,
    usuario_id: Optional[int] = None,
    confirmar: bool = True,
    compra_tarjeta_id: Optional[int] = None,
    aplicar_a_compras: bool = True,
) -> Movimiento:
    """Registra un Ingreso o Gasto y actualiza la cuenta en la misma transacción atómica.

    - Cuenta `AHO`: el Ingreso suma y el Gasto resta de `CuentaSaldoActual`.
    - Cuenta `TCR`: el Gasto resta de `CuentaCupoDisponible` (falla si no alcanza el cupo) y el
      Ingreso (pago a la tarjeta) lo suma sin superar `CuentaCupoTotal`. Con `aplicar_a_compras`, el
      pago también reduce el saldo de las compras con tarjeta: primero `compra_tarjeta_id` (si se
      indica) y luego las más antiguas.
    - Si solo se indica la subcategoría, la categoría se toma de ella; la categoría debe ser del
      mismo tipo (Ingreso/Gasto) que el movimiento.
    - `confirmar=False` solo hace flush: lo usa otro servicio que ya maneja la transacción
      (p. ej. `finalizar_lista_compra`).
    """
    tipo_id = _tipo_movimiento(tipo)
    importe = _importe(monto, "Monto")
    cuenta = _get_cuenta(db, familia_id, cuenta_id, solo_activa=True)
    categoria_id = _validar_clasificacion(db, familia_id, tipo_id, categoria_id, subcategoria_id)
    nuevo_cupo = _cupo_tras_movimiento(cuenta, tipo_id, importe)
    mov = _nuevo_movimiento(cuenta, tipo_id, importe, _fecha(fecha) if fecha else reloj.hoy(), categoria_id,
                            subcategoria_id, descripcion, usuario_id)
    with (_transaccion(db) if confirmar else nullcontext()):
        db.add(mov)
        _mover_saldo(cuenta, tipo_id, importe, nuevo_cupo)
        db.flush()
        if cuenta.CuentaTipo == "TCR" and tipo_id == TIPO_MOVIMIENTO_INGRESO_ID and aplicar_a_compras:
            _aplicar_pago_a_compras(db, cuenta, importe, compra_id=compra_tarjeta_id,
                                    movimiento_id=mov.MovimientoId)
            db.flush()
    return mov


def _cupo_tras_movimiento(cuenta: Cuenta, tipo_id: int, importe: Decimal) -> Optional[Decimal]:
    """Cupo disponible de la tarjeta después del movimiento (None si la cuenta no es tarjeta). Falla si no alcanza."""
    if cuenta.CuentaTipo != "TCR":
        return None
    nuevo_cupo = Decimal(cuenta.CuentaCupoDisponible or 0) + _signo(tipo_id) * importe
    if nuevo_cupo < 0:
        raise ServiceError(f"Cupo insuficiente en '{cuenta.CuentaNombre}': disponible "
                           f"{_fmt_saldo(cuenta, cuenta.CuentaCupoDisponible)}.")
    if cuenta.CuentaCupoTotal is not None and nuevo_cupo > Decimal(cuenta.CuentaCupoTotal):
        raise ServiceError(f"El pago supera la deuda de '{cuenta.CuentaNombre}' "
                           f"({_fmt_saldo(cuenta, Decimal(cuenta.CuentaCupoTotal) - Decimal(cuenta.CuentaCupoDisponible or 0))}).")
    return nuevo_cupo


def _signo(tipo_id: int) -> int:
    return 1 if tipo_id == TIPO_MOVIMIENTO_INGRESO_ID else -1


def cuenta_devolucion(cuenta: Cuenta) -> Cuenta:
    """Dónde se deshace un movimiento: en su cuenta o, si era un bolsillo ya eliminado, en la cuenta que lo tenía.
    Un bolsillo eliminado no se ve ni suma en el total, así que ese dinero quedaría perdido."""
    if cuenta.CuentaPadreId is not None and cuenta.CuentaEstado != "A" and cuenta.padre.CuentaEstado == "A":
        return cuenta.padre
    return cuenta


def _devolver_saldo(cuenta: Cuenta, importe: Decimal) -> None:
    """Suma `importe` (negativo = lo resta) al saldo de `cuenta_devolucion(cuenta)`."""
    destino = cuenta_devolucion(cuenta)
    destino.CuentaSaldoActual = Decimal(destino.CuentaSaldoActual or 0) + importe


def _mover_saldo(cuenta: Cuenta, tipo_id: int, importe: Decimal, nuevo_cupo: Optional[Decimal]) -> None:
    if cuenta.CuentaTipo == "TCR":
        cuenta.CuentaCupoDisponible = nuevo_cupo
    else:
        cuenta.CuentaSaldoActual = Decimal(cuenta.CuentaSaldoActual or 0) + _signo(tipo_id) * importe


def _nuevo_movimiento(cuenta: Cuenta, tipo_id: int, importe: Decimal, fecha: date, categoria_id: Optional[int],
                      subcategoria_id: Optional[int], descripcion: Optional[str], usuario_id: Optional[int]) -> Movimiento:
    return Movimiento(
        FamiliaId=cuenta.FamiliaId,
        CuentaId=cuenta.CuentaId,
        TipoMovimientoId=tipo_id,
        CategoriaId=categoria_id,
        SubCategoriaId=subcategoria_id,
        MovimientoFecha=fecha,
        MovimientoMonto=importe,
        MovimientoDescripcion=_texto(descripcion, "Descripción", 250),
        MovimientoEstado="A",
        MovimientoUsuCrea=usuario_id,
    )


def listar_movimientos(db: Session, familia_id: int, limite: Optional[int] = 20,
                       cuenta_id: Optional[int] = None, incluir_anulados: bool = False,
                       anio: Optional[int] = None, mes: Optional[int] = None) -> list[Movimiento]:
    """Últimos movimientos (más recientes primero) con cuenta, categoría y subcategoría cargadas.

    Por defecto solo los activos; con `incluir_anulados` también los anulados (`MovimientoEstado = "I"`).
    Con `anio` y `mes` solo los de ese mes (por fecha del movimiento).
    """
    q = (
        select(Movimiento)
        .options(selectinload(Movimiento.cuenta).selectinload(Cuenta.moneda),
                 selectinload(Movimiento.cuenta).selectinload(Cuenta.padre),
                 selectinload(Movimiento.categoria), selectinload(Movimiento.subcategoria))
        .where(Movimiento.FamiliaId == familia_id, _filtro_movimientos(db, familia_id))
        .order_by(Movimiento.MovimientoFecha.desc(), Movimiento.MovimientoId.desc())
        .execution_options(populate_existing=True)
    )
    if not incluir_anulados:
        q = q.where(Movimiento.MovimientoEstado == "A")
    if cuenta_id is not None:
        q = q.where(Movimiento.CuentaId == cuenta_id)
    if anio is not None and mes is not None:
        inicio, fin = _rango_mes(db, familia_id, *_mes_valido(anio, mes))
        q = q.where(Movimiento.MovimientoFecha >= inicio, Movimiento.MovimientoFecha < fin)
    if limite:
        q = q.limit(limite)
    return list(db.scalars(q))


def obtener_movimiento(db: Session, familia_id: int, movimiento_id: int) -> Movimiento:
    mov = db.scalars(
        select(Movimiento)
        .options(selectinload(Movimiento.cuenta), selectinload(Movimiento.subcategoria))
        .where(Movimiento.MovimientoId == movimiento_id, Movimiento.FamiliaId == familia_id)
    ).first()
    if mov is None:
        raise ServiceError("El movimiento no existe.")
    return mov


@dataclass
class Anulacion:
    movimiento: Movimiento
    lista_compra_id: Optional[int]  # lista de compras que quedó sin gasto asentado, si la había


def actualizar_subcategoria_movimiento(db: Session, familia_id: int, movimiento_id: int,
                                       subcategoria_id: Optional[int], *,
                                       afecta_presupuesto: Optional[bool] = None) -> Movimiento:
    """Reclasifica un movimiento activo: cambia su subcategoría (y la categoría, tomada de ella) sin tocar
    montos ni cuentas. El gasto pasa al presupuesto de la nueva subcategoría. None quita la subcategoría
    y conserva la categoría. Los movimientos de transferencias no se clasifican.
    `afecta_presupuesto` (solo gastos; None = no cambia) decide si el gasto cuenta en el presupuesto."""
    mov = obtener_movimiento(db, familia_id, movimiento_id)
    if mov.MovimientoEstado != "A":
        raise ServiceError(f"El movimiento #{movimiento_id} está anulado.")
    if mov.TransferenciaId is not None:
        raise ServiceError("Los movimientos de una transferencia no llevan subcategoría.")
    afecta = _validar_afecta_presupuesto(mov, afecta_presupuesto)
    sub = None
    if subcategoria_id not in (None, ""):
        sub = _get_subcategoria(db, familia_id, int(subcategoria_id))
        _exigir_sub_elegible(sub, mov.SubCategoriaId)
        if sub.categoria.TipoMovimientoId != mov.TipoMovimientoId:
            raise ServiceError(f"La subcategoría '{sub.SubCategoriaNombre}' es de "
                               f"{NOMBRE_TIPO_MOVIMIENTO.get(sub.categoria.TipoMovimientoId, '?').lower()}, no de "
                               f"{NOMBRE_TIPO_MOVIMIENTO.get(mov.TipoMovimientoId, '?').lower()}.")
    with _transaccion(db):
        mov.SubCategoriaId = sub.SubCategoriaId if sub else None
        if sub is not None:
            mov.CategoriaId = sub.CategoriaId
        if afecta is not None:
            mov.MovimientoAfectaPresupuesto = afecta
    return mov


def _exigir_sub_elegible(sub: SubCategoria, actual_id: Optional[int] = None) -> None:
    """La subcategoría y su categoría deben estar activas, salvo que sea la que el registro ya tenía (`actual_id`)."""
    if sub.SubCategoriaId != actual_id and (sub.SubCategoriaEstado != "A" or sub.categoria.CategoriaEstado != "A"):
        raise ServiceError(f"La subcategoría '{sub.SubCategoriaNombre}' está inactiva.")


def _validar_afecta_presupuesto(mov: Movimiento, afecta: Optional[bool]) -> Optional[bool]:
    """`afecta` como bool, o None si no cambia. Solo los gastos cuentan en un presupuesto, y en una cuenta privada
    solo su titular lo cambia (para los demás, un gasto que deja de contar desaparece del historial)."""
    if afecta is None or bool(afecta) == bool(mov.MovimientoAfectaPresupuesto):
        return None
    if mov.TipoMovimientoId != TIPO_MOVIMIENTO_GASTO_ID or mov.TransferenciaId is not None:
        raise ServiceError("Solo los gastos cuentan en el presupuesto.")
    _exigir_gestion_cuenta(mov.cuenta)
    return bool(afecta)


def _subcategorias_del_gasto(mov: Movimiento, compra: Optional[CompraTarjeta]) -> set[Optional[int]]:
    """Subcategorías en las que cuenta el gasto: las de las etiquetas de su compra y, si queda valor, la suya."""
    propias = [d for d in compra.distribucion if d.SubCategoriaId is not None] if compra is not None else []
    subs: set[Optional[int]] = {d.SubCategoriaId for d in propias}
    if sum((Decimal(d.CompraTarjetaEtiquetaMonto) for d in propias), _CERO) < Decimal(mov.MovimientoMonto):
        subs.add(mov.SubCategoriaId)
    return subs


ESTADOS_PRESUPUESTO = {
    "S": "Cuenta",
    "P": "Cuenta en parte",
    "E": "Excluido",
    "T": "Sin tope",
    "N": "Sin subcategoría",
    "M": "Otra moneda",
}


def estado_presupuesto_movimientos(db: Session, familia_id: int, movimientos: Iterable[Movimiento],
                                   compras: Iterable[CompraTarjeta] = ()) -> dict[int, str]:
    """{MovimientoId: código de ESTADOS_PRESUPUESTO} de los gastos activos (no transferencias): `S` si suma al
    presupuesto (subcategoría con tope en el mes del gasto), `E` si se excluyó a mano, `T` si su subcategoría no
    tiene tope ese mes, `N` si no tiene subcategoría y `M` si su cuenta no es en pesos. Los demás movimientos no aparecen.
    `compras`: las compras con tarjeta de esos gastos, con su reparto cargado; si unas etiquetas suman al presupuesto
    y el resto no, el código es `P`."""
    repartos = {c.MovimientoId: c for c in compras if c.MovimientoId is not None}
    gastos = [m for m in movimientos if m is not None and m.MovimientoEstado == "A" and m.TransferenciaId is None
              and m.TipoMovimientoId == TIPO_MOVIMIENTO_GASTO_ID]
    if not gastos:
        return {}
    dia = dia_inicio_mes(db, familia_id)
    topes = _topes_presupuesto(db, familia_id)
    resultado = {}
    for m in gastos:
        if m.cuenta.MonedaId != DEFAULT_MONEDA_ID:
            resultado[m.MovimientoId] = "M"
        elif not m.MovimientoAfectaPresupuesto:
            resultado[m.MovimientoId] = "E"
        else:
            p = periodo_de_fecha(m.MovimientoFecha, dia)
            estados = {"N" if s is None else "S" if (p.anio, p.mes, s) in topes else "T"
                       for s in _subcategorias_del_gasto(m, repartos.get(m.MovimientoId))}
            resultado[m.MovimientoId] = (estados.pop() if len(estados) == 1 else "P" if "S" in estados else "T")
    return resultado


def anular_movimiento(db: Session, familia_id: int, movimiento_id: int) -> Anulacion:
    """Anula un movimiento (`MovimientoEstado = "I"`) y revierte su efecto en la cuenta, en una transacción.

    - El movimiento no se borra: queda como histórico anulado.
    - `AHO`: un Gasto anulado devuelve el monto a `CuentaSaldoActual`; un Ingreso anulado lo resta.
    - `TCR`: un Gasto anulado libera cupo; anular un pago resta cupo (falla si ya no hay cupo suficiente).
    - Si era el gasto de una lista de compras, la lista sigue comprada pero queda sin `MovimientoId`
      (luego se puede volver a asentar con `asentar_gasto_lista`).
    - No se anulan movimientos generados por transferencias, ahorros, CDT, créditos o inversiones:
      se corrigen desde su propio módulo.
    """
    mov = obtener_movimiento(db, familia_id, movimiento_id)
    with _transaccion(db):
        lista_sin_gasto = _anular_movimiento(db, mov)
    return Anulacion(mov, lista_sin_gasto)


def _anular_movimiento(db: Session, mov: Movimiento) -> Optional[int]:
    """Cuerpo de `anular_movimiento`, sin confirmar (dentro de una transacción). Devuelve la lista que quedó sin
    gasto, o None."""
    if mov.MovimientoEstado != "A":
        raise ServiceError(f"El movimiento #{mov.MovimientoId} ya está anulado.")
    _exigir_movimiento_simple(db, mov, "anúla")
    cuenta = mov.cuenta
    importe = Decimal(mov.MovimientoMonto)
    revertir = -importe if mov.TipoMovimientoId == TIPO_MOVIMIENTO_INGRESO_ID else importe
    if cuenta.CuentaTipo == "TCR":
        nuevo_cupo = Decimal(cuenta.CuentaCupoDisponible or 0) + revertir
        if nuevo_cupo < 0:
            raise ServiceError(f"No se puede anular el pago: '{cuenta.CuentaNombre}' solo tiene "
                               f"{_fmt_saldo(cuenta, cuenta.CuentaCupoDisponible)} de cupo disponible.")
    if cuenta.CuentaTipo == "TCR":
        cuenta.CuentaCupoDisponible = nuevo_cupo
    else:
        _devolver_saldo(cuenta, revertir)
    mov.MovimientoEstado = "I"
    _revertir_pagos_compras(db, movimiento_id=mov.MovimientoId)  # si era un pago a tarjeta
    lista_sin_gasto = _desvincular_de_listas(db, mov, borrar_enlace=False)  # el enlace queda como histórico
    for copia in _grupo_movimiento(db, mov):  # cuenta compartida: el saldo y el estado los sincroniza el flush
        if copia is not mov:
            _revertir_pagos_compras(db, movimiento_id=copia.MovimientoId)  # pago hecho en la otra familia
            _desvincular_de_listas(db, copia, borrar_enlace=False)
    return lista_sin_gasto


def asentar_gasto_lista(db: Session, familia_id: int, lista_id: int, cuenta_id: int,
                        subcategoria_id: Optional[int] = None, usuario_id: Optional[int] = None,
                        repartir_por_pasillo: bool = True, tarjeta: Optional[dict] = None,
                        monto_cuenta=None) -> list[Movimiento]:
    """Registra en Finanzas el gasto de una lista ya comprada que no lo tiene (p. ej. tras anularlo por
    haber elegido la cuenta equivocada), repartido por pasillo igual que al cerrar, en una transacción.
    Devuelve los movimientos creados (el mayor primero)."""
    lista = _get_lista(db, lista_id, familia_id)
    if lista.ListaEstado != "C":
        raise ServiceError("Solo se puede registrar el gasto de una lista ya comprada.")
    if lista.MovimientoId is not None or movimientos_lista(db, lista_id):
        raise ServiceError("Esta compra ya tiene su gasto registrado en Finanzas.")
    costo = Decimal(lista.ListaCompraCostoReal or 0)
    if costo <= 0:
        raise ServiceError("La compra no tiene costo real registrado.")
    fecha = lista.ListaCompraFechaCompra.date() if lista.ListaCompraFechaCompra else reloj.hoy()
    reparto = _reparto_para(db, lista, costo, subcategoria_id, repartir_por_pasillo)
    with _transaccion(db):
        movs = _asentar_reparto(db, lista, cuenta_id, reparto, fecha, usuario_id, tarjeta, monto_cuenta)
    return movs


def _desvincular_de_listas(db: Session, mov: Movimiento, *, borrar_enlace: bool) -> Optional[int]:
    """Tras anular/eliminar `mov`: re-apunta `ListaCompra.MovimientoId` a otro gasto activo de la lista
    o lo deja en None. Devuelve el id de la lista que quedó sin ningún gasto activo, o None."""
    from models import ListaCompraMovimiento

    enlaces = list(db.scalars(select(ListaCompraMovimiento).where(
        ListaCompraMovimiento.MovimientoId == mov.MovimientoId)))
    listas = {e.ListaCompraId for e in enlaces} | set(db.scalars(select(ListaCompra.ListaCompraId).where(
        ListaCompra.MovimientoId == mov.MovimientoId, ListaCompra.FamiliaId == mov.FamiliaId)))
    if borrar_enlace:
        for e in enlaces:
            db.delete(e)
    sin_gasto = None
    for lista_id in sorted(listas):
        lista = db.get(ListaCompra, lista_id)
        otros = [m for m in movimientos_lista(db, lista_id) if m.MovimientoId != mov.MovimientoId]
        lista.MovimientoId = otros[0].MovimientoId if otros else None
        if not otros:
            sin_gasto = lista_id
    return sin_gasto


def _movimiento_de_otro_modulo(db: Session, mov: Movimiento) -> bool:
    """True si el movimiento, o el original del que es copia en una cuenta compartida (o alguna de sus copias),
    lo generó una transferencia, compra con tarjeta, ahorro, CDT, crédito, inversión o préstamo."""
    return any(_generado_por_modulo(db, m) for m in _grupo_movimiento(db, mov))


def _exigir_movimiento_simple(db: Session, mov: Movimiento, accion: str) -> None:
    """Error si el movimiento lo maneja otro módulo; `accion` es "anúla" o "elimína"."""
    t = mov.transferencia
    if t is not None and t.FamiliaId != mov.FamiliaId:
        raise ServiceError("Es una transferencia hecha en otra familia con esta cuenta compartida; revérsala desde "
                           "allá.")
    if _generado_por_modulo(db, mov):
        raise ServiceError("Este movimiento pertenece a otro módulo (transferencia, compra con tarjeta, ahorro, "
                           f"CDT, crédito, inversión o préstamo); {accion}lo desde allí.")
    if _movimiento_de_otro_modulo(db, mov):
        raise ServiceError("Este movimiento es de una cuenta compartida y en la otra familia lo generó otro módulo "
                           f"(transferencia, ahorro, CDT, crédito, préstamo…); {accion}lo desde allá.")


def _generado_por_modulo(db: Session, mov: Movimiento) -> bool:
    from models import CDTPago, AhorroMovimientos, CompraTarjeta, CreditoCuota, InversionDividendo, PrestamoAbono

    return mov.TransferenciaId is not None or any(
        db.scalar(select(func.count()).where(col == mov.MovimientoId))
        for col in (AhorroMovimientos.MovimientoId, CDTPago.MovimientoId, CreditoCuota.MovimientoId,
                    InversionDividendo.MovimientoId, CompraTarjeta.MovimientoId, PrestamoAbono.MovimientoId)
    )


def eliminar_movimiento(db: Session, movimiento_id: int, familia_id: Optional[int] = None) -> Optional[int]:
    """Elimina definitivamente un movimiento revirtiendo su impacto, en una transacción atómica.

    - Si estaba activo, revierte el monto en la cuenta: `AHO` → `CuentaSaldoActual`; `TCR` →
      `CuentaCupoDisponible` (un Gasto eliminado libera cupo; eliminar un pago lo resta y falla si
      el cupo no alcanza). Un movimiento ya anulado no se revierte de nuevo (su efecto ya se deshizo).
    - Desvincula `ListaCompra.MovimientoId` si era el gasto de una compra (la lista sigue comprada).
    - No elimina movimientos de transferencias, ahorros, CDT, créditos o inversiones.
    - `familia_id` (recomendado) restringe la búsqueda a esa familia.
    Devuelve el `ListaCompraId` que quedó sin gasto asentado, o None.
    """
    q = select(Movimiento).options(selectinload(Movimiento.cuenta)).where(Movimiento.MovimientoId == movimiento_id)
    if familia_id is not None:
        q = q.where(Movimiento.FamiliaId == familia_id)
    mov = db.scalars(q).first()
    if mov is None:
        raise ServiceError("El movimiento no existe.")
    _exigir_movimiento_simple(db, mov, "elimína")
    cuenta = mov.cuenta
    importe = Decimal(mov.MovimientoMonto)
    revertir = -importe if mov.TipoMovimientoId == TIPO_MOVIMIENTO_INGRESO_ID else importe
    activo = mov.MovimientoEstado == "A"
    if activo and cuenta.CuentaTipo == "TCR":
        nuevo_cupo = Decimal(cuenta.CuentaCupoDisponible or 0) + revertir
        if nuevo_cupo < 0:
            raise ServiceError(f"No se puede eliminar el pago: '{cuenta.CuentaNombre}' solo tiene "
                               f"{_fmt_saldo(cuenta, cuenta.CuentaCupoDisponible)} de cupo disponible.")
        if cuenta.CuentaCupoTotal is not None and nuevo_cupo > Decimal(cuenta.CuentaCupoTotal):
            nuevo_cupo = Decimal(cuenta.CuentaCupoTotal)
    with _transaccion(db):
        if activo:
            if cuenta.CuentaTipo == "TCR":
                cuenta.CuentaCupoDisponible = nuevo_cupo
            else:
                _devolver_saldo(cuenta, revertir)
        if activo:
            _revertir_pagos_compras(db, movimiento_id=mov.MovimientoId)
        lista_sin_gasto = _desvincular_de_listas(db, mov, borrar_enlace=True)
        for copia in _grupo_movimiento(db, mov):  # cuenta compartida: las copias las borra el flush
            if copia is not mov:
                if activo:
                    _revertir_pagos_compras(db, movimiento_id=copia.MovimientoId)
                _desvincular_de_listas(db, copia, borrar_enlace=True)
        db.flush()
        db.delete(mov)  # cascade elimina sus MovimientoEtiqueta
    return lista_sin_gasto


@dataclass
class TotalesMes:
    ingresos: Decimal
    gastos: Decimal

    @property
    def balance(self) -> Decimal:
        return self.ingresos - self.gastos


@dataclass(frozen=True)
class PeriodoMes:
    """Mes de las finanzas: puede empezar en un día distinto del 1 (`Familia.FamiliaDiaInicioMes`)."""
    anio: int
    mes: int
    inicio: date
    fin: date  # último día incluido


def periodo_mes(anio: int, mes: int, dia_inicio: int = 1) -> PeriodoMes:
    """Fechas que cubre un mes que empieza el `dia_inicio`.

    El periodo lleva el nombre del mes que contiene la mayor parte de sus días: con inicio hasta el 15, el mes
    en que empieza (día 5: diciembre = 5 dic a 4 ene); desde el 16, el mes en que termina (día 25:
    diciembre = 25 nov a 24 dic). Si el mes no tiene ese día (29-31), empieza en su último día.
    """
    try:
        anio, mes, dia = int(anio), int(mes), int(dia_inicio)
        date(anio, mes, 1)
        a, m = _mes_desplazado(anio, mes, 0 if dia <= 15 else -1)
        inicio = _fecha_dia(a, m, dia)
        siguiente = _fecha_dia(*_mes_desplazado(a, m, 1), dia)
    except (TypeError, ValueError):
        raise ServiceError("Año o mes inválido.") from None
    return PeriodoMes(anio, mes, inicio, siguiente - timedelta(days=1))


def periodo_de_fecha(fecha: date, dia_inicio: int = 1) -> PeriodoMes:
    """Periodo (mes de las finanzas) al que pertenece una fecha."""
    for i in (0, 1, -1):
        p = periodo_mes(*_mes_desplazado(fecha.year, fecha.month, i), dia_inicio)
        if p.inicio <= fecha <= p.fin:
            return p
    raise ServiceError("Fecha inválida.")


def dia_inicio_mes(db: Session, familia_id: int) -> int:
    """Día en que empieza el mes de las finanzas de la familia (1 = mes calendario)."""
    familia = _memoria(db)["familia", familia_id] = db.get(Familia, familia_id)
    return (familia.FamiliaDiaInicioMes if familia else None) or 1


def guardar_dia_inicio_mes(db: Session, familia_id: int, dia: int) -> None:
    """Cambia el día en que empieza el mes. No modifica movimientos ni topes: solo en qué mes se cuentan."""
    dia = _dia_mes(dia, "Día de inicio del mes")
    familia = db.get(Familia, familia_id)
    if familia is None:
        raise ServiceError("La familia no existe.")
    with _transaccion(db):
        familia.FamiliaDiaInicioMes = dia


def _rango_mes(db: Session, familia_id: int, anio: int, mes: int) -> tuple[date, date]:
    """[primer día del mes de la familia, primer día del siguiente)."""
    p = periodo_mes(anio, mes, dia_inicio_mes(db, familia_id))
    return p.inicio, p.fin + timedelta(days=1)


def totales_mes(db: Session, familia_id: int, anio: int, mes: int) -> TotalesMes:
    """Ingresos y gastos activos del mes, solo de cuentas en pesos. Las transferencias entre cuentas propias no
    cuentan."""
    return totales_meses(db, familia_id, [(anio, mes)])[0]


def totales_meses(db: Session, familia_id: int, meses: list[tuple[int, int]],
                  dia_inicio: Optional[int] = None) -> list[TotalesMes]:
    """`totales_mes` de varios meses (año, mes), en el mismo orden y con una sola consulta."""
    return totales_y_categorias(db, familia_id, meses, dia_inicio)[0]


def totales_y_categorias(db: Session, familia_id: int, meses: list[tuple[int, int]],
                         dia_inicio: Optional[int] = None) -> tuple[list[TotalesMes], list["GastoCategoria"]]:
    """Totales de varios meses (año, mes) y los gastos por categoría del último (mayor primero), con una sola
    consulta. Las transferencias y los pagos a tarjeta desde una cuenta que no está en la app no cuentan."""
    if not meses:
        return [], []
    dia_inicio = dia_inicio or dia_inicio_mes(db, familia_id)
    periodos = [periodo_mes(a, m, dia_inicio) for a, m in meses]
    por = _partes_movimientos(familia_id, Movimiento.FamiliaId == familia_id, Movimiento.MovimientoEstado == "A",
                     Movimiento.TransferenciaId.is_(None), _filtro_movimientos(db, familia_id),
                     ~select(PagoTarjetaCorte.PagoTarjetaCorteId).where(_marca_del_movimiento()).exists(),
                     Movimiento.MovimientoFecha >= min(p.inicio for p in periodos),
                     Movimiento.MovimientoFecha <= max(p.fin for p in periodos))
    filas = [(f, t, cat, nombre, color, Decimal(str(v or 0))) for f, t, cat, nombre, color, v in db.execute(
        select(por.c.fecha, por.c.tipo_id, Categoria.CategoriaId, Categoria.CategoriaNombre, Categoria.CategoriaColor,
               func.sum(por.c.monto))
        .select_from(por)
        .outerjoin(Categoria, Categoria.CategoriaId == por.c.categoria_id)
        .group_by(por.c.fecha, por.c.tipo_id, Categoria.CategoriaId, Categoria.CategoriaNombre, Categoria.CategoriaColor)
    ).all()]

    def _total(p: PeriodoMes, tipo: int) -> Decimal:
        return sum((v for f, t, _, _, _, v in filas if t == tipo and p.inicio <= f <= p.fin), _CERO)

    ultimo, por_categoria = periodos[-1], {}
    for f, t, cat, nombre, color, v in filas:
        if t == TIPO_MOVIMIENTO_GASTO_ID and ultimo.inicio <= f <= ultimo.fin:
            clave = (cat or 0, nombre or SIN_CATEGORIA, color or COLOR_DEFECTO)
            por_categoria[clave] = por_categoria.get(clave, _CERO) + v
    categorias = [GastoCategoria(nombre, color, total) for (_, nombre, color), total in sorted(por_categoria.items())
                  if total]
    return ([TotalesMes(_total(p, TIPO_MOVIMIENTO_INGRESO_ID), _total(p, TIPO_MOVIMIENTO_GASTO_ID)) for p in periodos],
            sorted(categorias, key=lambda g: -g.total))


# ---------------------------------------------------------------------------
# Finanzas: Transferencias entre cuentas propias
# ---------------------------------------------------------------------------
def registrar_transferencia(
    db: Session,
    cuenta_origen_id: int,
    cuenta_destino_id: int,
    monto,
    fecha=None,
    usuario_id: Optional[int] = None,
    descripcion: str = "",
    familia_id: Optional[int] = None,
    compra_tarjeta_id: Optional[int] = None,
    aplicar_a_compras: bool = True,
    plan_compras: Optional[dict] = None,
    monto_a_compras=None,
    confirmar: bool = True,
    monto_destino=None,
) -> Transferencia:
    """Mueve dinero entre dos cuentas propias en una transacción atómica.

    - Cambio de moneda: si las cuentas tienen monedas distintas, `monto` sale del origen en su moneda y
      `monto_destino` (obligatorio) llega al destino en la suya. Se guardan en `TransferenciaMonto` y
      `TransferenciaMontoDestino`, con la tasa implícita (unidades de destino por unidad de origen) en
      `TransferenciaTRM`. Con la misma moneda, `monto_destino` se ignora.

    - Origen `AHO`: resta de `CuentaSaldoActual` (falla si el saldo no alcanza).
      Origen `TCR` (avance): resta de `CuentaCupoDisponible` (falla si el cupo no alcanza).
    - Destino `AHO`: suma a `CuentaSaldoActual`. Destino `TCR` (pago de tarjeta): suma a
      `CuentaCupoDisponible`; falla si el pago supera la deuda (el cupo nunca supera `CuentaCupoTotal`).
      Con `aplicar_a_compras`, el pago reduce también el saldo de las compras con tarjeta: primero
      `compra_tarjeta_id` (si se indica) y luego las más antiguas. `plan_compras` fija el monto exacto
      por compra y `monto_a_compras` limita cuánto del pago va a las compras (el resto, p. ej. intereses
      y cuota de manejo, solo reduce la deuda).
    - `confirmar=False` solo hace flush (lo usa `pagar_tarjeta`, que maneja la transacción).
    - Solo se registra en `Transferencia` (no crea `Movimiento`), así no infla los totales de Ingresos
      ni de Gastos ni la ejecución del presupuesto; se consulta con `listar_transferencias`.
    - La familia se toma de la cuenta de origen (o de `familia_id` si se indica); ambas cuentas deben
      pertenecer a ella y estar activas.
    """
    if int(cuenta_origen_id) == int(cuenta_destino_id):
        raise ServiceError("La cuenta de origen y la de destino deben ser distintas.")
    importe = _importe(monto, "Monto")
    if familia_id is None:
        origen_familia = db.scalar(select(Cuenta.FamiliaId).where(Cuenta.CuentaId == cuenta_origen_id))
        if origen_familia is None:
            raise ServiceError("La cuenta de origen no existe.")
        familia_id = origen_familia
    origen = _get_cuenta(db, familia_id, cuenta_origen_id, solo_activa=True)
    destino = _get_cuenta(db, familia_id, cuenta_destino_id, solo_activa=True)
    cambio = origen.MonedaId != destino.MonedaId
    if cambio:
        if monto_destino in (None, ""):
            raise ServiceError(f"'{origen.CuentaNombre}' ({codigo_moneda(origen)}) y '{destino.CuentaNombre}' "
                               f"({codigo_moneda(destino)}) tienen monedas distintas: indica el monto que llega "
                               "a la cuenta destino.")
        importe_destino = _importe(monto_destino, "Monto que llega a destino")
        tasa = (importe_destino / importe).quantize(Decimal("0.000001"))
    else:
        importe_destino, tasa = importe, None
    # Origen
    if origen.CuentaTipo == "TCR":
        disponible = Decimal(origen.CuentaCupoDisponible or 0)
        if importe > disponible:
            raise ServiceError(f"Cupo insuficiente en '{origen.CuentaNombre}': disponible "
                               f"{_fmt_saldo(origen, disponible)}.")
    else:
        saldo = Decimal(origen.CuentaSaldoActual or 0)
        if importe > saldo:
            raise ServiceError(f"Saldo insuficiente en '{origen.CuentaNombre}': disponible "
                               f"{_fmt_saldo(origen, saldo)}.")
    # Destino
    if destino.CuentaTipo == "TCR":
        deuda = Decimal(destino.CuentaCupoTotal or 0) - Decimal(destino.CuentaCupoDisponible or 0)
        if destino.CuentaCupoTotal is not None and importe_destino > deuda:
            raise ServiceError(f"El pago supera la deuda de '{destino.CuentaNombre}' "
                               f"({_fmt_saldo(destino, deuda)}).")
    transferencia = Transferencia(
        FamiliaId=familia_id,
        CuentaOrigenId=origen.CuentaId,
        CuentaDestinoId=destino.CuentaId,
        TransferenciaFecha=_fecha(fecha) if fecha else reloj.hoy(),
        TransferenciaMonto=importe,
        TransferenciaMontoDestino=importe_destino if cambio else None,
        TransferenciaTRM=tasa,
        TransferenciaDescripcion=_texto(descripcion, "Descripción", 250),
        TransferenciaEstado="A",
        TransferenciaFechaCrea=datetime.now(),
        TransferenciaUsuCrea=usuario_id,
    )
    with (_transaccion(db) if confirmar else nullcontext()):
        db.add(transferencia)
        if origen.CuentaTipo == "TCR":
            origen.CuentaCupoDisponible = Decimal(origen.CuentaCupoDisponible or 0) - importe
        else:
            origen.CuentaSaldoActual = Decimal(origen.CuentaSaldoActual or 0) - importe
        if destino.CuentaTipo == "TCR":
            nuevo = Decimal(destino.CuentaCupoDisponible or 0) + importe_destino
            if destino.CuentaCupoTotal is not None:
                nuevo = min(nuevo, Decimal(destino.CuentaCupoTotal))
            destino.CuentaCupoDisponible = nuevo
        else:
            destino.CuentaSaldoActual = Decimal(destino.CuentaSaldoActual or 0) + importe_destino
        db.flush()
        if destino.CuentaTipo == "TCR" and aplicar_a_compras:
            a_compras = (importe_destino if monto_a_compras is None
                         else min(importe_destino, Decimal(str(monto_a_compras))))
            if a_compras > 0:
                _aplicar_pago_a_compras(db, destino, a_compras, compra_id=compra_tarjeta_id,
                                        transferencia_id=transferencia.TransferenciaId, plan_compras=plan_compras)
            db.flush()
    return transferencia


def reversar_transferencia(db: Session, familia_id: int, transferencia_id: int) -> Transferencia:
    """Reversa una transferencia activa en una transacción: devuelve el monto a la cuenta origen y lo
    retira de la destino. Queda en el histórico como reversada (`TransferenciaEstado = "I"`).

    - Destino `AHO`: falla si su saldo actual ya no alcanza. Destino `TCR` (pago de tarjeta): resta del
      cupo disponible (vuelve la deuda); falla si el cupo ya no alcanza.
    - Origen `AHO`: suma al saldo. Origen `TCR` (avance): libera cupo sin superar el cupo total.
    """
    t = db.scalars(
        select(Transferencia)
        .options(selectinload(Transferencia.cuenta_origen), selectinload(Transferencia.cuenta_destino))
        .where(Transferencia.TransferenciaId == transferencia_id, Transferencia.FamiliaId == familia_id)
    ).first()
    if t is None:
        raise ServiceError("La transferencia no existe.")
    if t.TransferenciaEstado != "A":
        raise ServiceError(f"La transferencia #{transferencia_id} ya fue reversada.")
    # Los espejos en cuentas compartidas de otra familia no cuentan: se reversan con ella.
    if db.scalar(select(func.count()).where(Movimiento.TransferenciaId == transferencia_id,
                                            Movimiento.FamiliaId == t.FamiliaId)):
        raise ServiceError("Esta transferencia generó movimientos de otro módulo; corrígela desde allí.")
    origen, destino = t.cuenta_origen, t.cuenta_destino
    for c in (origen, destino):
        if c.CuentaEstado != "A":
            raise ServiceError(f"La cuenta '{nombre_cuenta(c)}' está inactiva: no se puede reversar.")
    importe = Decimal(t.TransferenciaMonto)  # en la moneda del origen
    importe_destino = monto_destino_transferencia(t)  # en la moneda del destino (la misma tasa del registro)
    if destino.CuentaTipo == "TCR":
        if importe_destino > Decimal(destino.CuentaCupoDisponible or 0):
            raise ServiceError(f"No se puede reversar: '{nombre_cuenta(destino)}' solo tiene "
                               f"{_fmt_saldo(destino, destino.CuentaCupoDisponible)} de cupo disponible.")
    elif importe_destino > Decimal(destino.CuentaSaldoActual or 0):
        raise ServiceError(f"No se puede reversar: '{nombre_cuenta(destino)}' solo tiene "
                           f"{_fmt_saldo(destino, destino.CuentaSaldoActual)} de saldo.")
    with _transaccion(db):
        if destino.CuentaTipo == "TCR":
            destino.CuentaCupoDisponible = Decimal(destino.CuentaCupoDisponible or 0) - importe_destino
        else:
            destino.CuentaSaldoActual = Decimal(destino.CuentaSaldoActual or 0) - importe_destino
        if origen.CuentaTipo == "TCR":
            nuevo = Decimal(origen.CuentaCupoDisponible or 0) + importe
            if origen.CuentaCupoTotal is not None:
                nuevo = min(nuevo, Decimal(origen.CuentaCupoTotal))
            origen.CuentaCupoDisponible = nuevo
        else:
            origen.CuentaSaldoActual = Decimal(origen.CuentaSaldoActual or 0) + importe
        _revertir_pagos_compras(db, transferencia_id=t.TransferenciaId)  # el saldo vuelve a las compras
        t.TransferenciaEstado = "I"
    return t


def listar_transferencias(db: Session, familia_id: int, limite: Optional[int] = 25,
                          incluir_reversadas: bool = False) -> list[Transferencia]:
    """Historial de transferencias de la familia (más recientes primero) con sus cuentas; por defecto
    solo las activas."""
    q = (
        select(Transferencia)
        .options(selectinload(Transferencia.cuenta_origen).selectinload(Cuenta.padre),
                 selectinload(Transferencia.cuenta_origen).selectinload(Cuenta.moneda),
                 selectinload(Transferencia.cuenta_destino).selectinload(Cuenta.padre),
                 selectinload(Transferencia.cuenta_destino).selectinload(Cuenta.moneda))
        .where(Transferencia.FamiliaId == familia_id)
        .order_by(Transferencia.TransferenciaFecha.desc(), Transferencia.TransferenciaId.desc())
    )
    if not incluir_reversadas:
        q = q.where(Transferencia.TransferenciaEstado == "A")
    if limite:
        q = q.limit(limite)
    return list(db.scalars(q))


# ---------------------------------------------------------------------------
# Finanzas: Compras con tarjeta de crédito (detalle de la deuda)
# ---------------------------------------------------------------------------
# CompraTarjetaTasa es la tasa de interés en % mes vencido (M.V.); CompraTarjetaSaldo es el capital
# pendiente de esa compra (se actualiza a mano al pagar cuotas).
MAX_CUOTAS = 72


def _cuotas(valor) -> int:
    try:
        n = int(Decimal(str(valor)))
    except (InvalidOperation, ValueError, TypeError):
        raise ServiceError("Número de cuotas inválido.") from None
    if Decimal(str(valor)) != n or not 1 <= n <= MAX_CUOTAS:
        raise ServiceError(f"El número de cuotas debe ser un entero entre 1 y {MAX_CUOTAS}.")
    return n


def _tasa(valor) -> Decimal:
    tasa = _dec(valor or 0, "Tasa de interés").quantize(_Q4)
    if tasa > 100:
        raise ServiceError("La tasa de interés (% mensual) no puede superar 100.")
    return tasa


# Tasa de usura de referencia en Colombia ≈ 2,5 % M.V.; una tasa mensual mayor casi siempre es una E.A. mal digitada.
TASA_MV_SOSPECHOSA = Decimal("5")


def tasa_ea_a_mv(ea) -> Decimal:
    """% efectivo anual → % mes vencido equivalente: (1 + EA)^(1/12) − 1."""
    ea = Decimal(str(ea or 0)) / 100
    if ea <= 0:
        return _CERO
    return (Decimal(str((1 + float(ea)) ** (1 / 12) - 1)) * 100).quantize(_Q4)


def tasa_mv_a_ea(mv) -> Decimal:
    """% mes vencido → % efectivo anual equivalente: (1 + MV)^12 − 1."""
    mv = Decimal(str(mv or 0)) / 100
    if mv <= 0:
        return _CERO
    return (((1 + mv) ** 12 - 1) * 100).quantize(Decimal("0.01"))


def _fecha_compra(valor) -> date:
    """Fecha de compra válida: no futura ni anterior al plazo máximo de cuotas (MAX_CUOTAS meses)."""
    fecha = _fecha(valor) if valor else reloj.hoy()
    hoy = reloj.hoy()
    if fecha > hoy:
        raise ServiceError(f"La fecha de compra ({fecha.strftime('%d/%m/%Y')}) no puede ser futura.")
    limite = _corte_desplazado(hoy, hoy.day, -MAX_CUOTAS)
    if fecha < limite:
        raise ServiceError(f"La fecha de compra no puede ser anterior al {limite.strftime('%d/%m/%Y')} "
                           f"({MAX_CUOTAS} meses atrás).")
    return fecha


def cuota_estimada(valor, cuotas: int, tasa_mensual) -> Decimal:
    """Cuota fija (sistema francés): P·i / (1 − (1+i)^−n), con i = tasa % mensual / 100; sin interés, P/n."""
    p, n, i = Decimal(str(valor or 0)), int(cuotas or 1), Decimal(str(tasa_mensual or 0)) / 100
    if p <= 0:
        return _CERO
    if i == 0:
        return (p / n).quantize(Decimal("1"))
    return (p * i / (1 - (1 + i) ** -n)).quantize(Decimal("1"))


def _get_compra_tarjeta(db: Session, familia_id: int, compra_id: int):
    from models import CompraTarjeta

    compra = db.scalars(
        select(CompraTarjeta)
        .options(selectinload(CompraTarjeta.cuenta),
                 selectinload(CompraTarjeta.movimiento).selectinload(Movimiento.subcategoria)
                 .selectinload(SubCategoria.categoria),
                 selectinload(CompraTarjeta.distribucion).selectinload(CompraTarjetaEtiqueta.etiqueta))
        .where(CompraTarjeta.CompraTarjetaId == compra_id, CompraTarjeta.FamiliaId == familia_id)
    ).first()
    if compra is None:
        raise ServiceError("La compra no existe.")
    return compra


def _distribucion_etiquetas(db: Session, familia_id: int, etiquetas, valor: Decimal) -> list:
    """Valida el reparto [(nombre de etiqueta, monto)] y devuelve [(Etiqueta, monto)] (crea las nuevas).

    Opcional: vacío = sin etiquetas. Montos > 0, etiquetas sin repetir y suma ≤ valor total.
    Un monto None en una sola etiqueta significa "todo el valor".
    """
    filas = [(n, m) for n, m in (etiquetas.items() if isinstance(etiquetas, dict) else (etiquetas or []))
             if _texto(n, "Etiqueta", 50)]
    if len(filas) == 1 and filas[0][1] in (None, ""):
        filas = [(filas[0][0], valor)]
    vistos, resultado, suma = set(), [], _CERO
    for nombre, monto in filas:
        clave = _texto(nombre, "Etiqueta", 50).casefold()
        if clave in vistos:
            raise ServiceError(f"La etiqueta '{nombre}' está repetida en el reparto.")
        vistos.add(clave)
        importe = _dec(monto, f"Monto de {nombre}", estricto=True).quantize(_Q4)
        suma += importe
        resultado.append((_resolver_etiqueta(db, familia_id, nombre), importe))
    if suma > valor:
        raise ServiceError("El reparto entre etiquetas supera el valor de la compra.")
    return resultado


def _subcategorias_etiquetas(db: Session, familia_id: int, subcategorias: Optional[dict],
                             compra: Optional[CompraTarjeta] = None) -> dict[str, Optional[int]]:
    """{nombre de etiqueta (casefold): SubCategoriaId, o None para la del gasto} ya validado. `compra`: la que se
    edita; sus etiquetas que no estén en `subcategorias` conservan la que tenían."""
    actuales = ({d.etiqueta.EtiquetaNombre.casefold(): d.SubCategoriaId for d in compra.distribucion}
                if compra is not None else {})
    elegidas = {(nombre or "").strip().casefold(): sub_id for nombre, sub_id in (subcategorias or {}).items()}
    for nombre, sub_id in elegidas.items():
        sub = _validar_subcategoria_gasto(db, familia_id, sub_id, actuales.get(nombre))
        elegidas[nombre] = sub.SubCategoriaId if sub else None
    return {**actuales, **elegidas}


def _asignar_distribucion(db: Session, compra, reparto: list, subcategorias: Optional[dict] = None) -> None:
    """`subcategorias`: las de `_subcategorias_etiquetas()`; sin ellas, cada parte cuenta en la del gasto."""
    subcategorias = subcategorias or {}
    if compra.distribucion:
        compra.distribucion.clear()
        db.flush()  # borra el reparto anterior antes de insertar el nuevo (restricción única por etiqueta)
    for etiqueta, monto in reparto:
        compra.distribucion.append(CompraTarjetaEtiqueta(
            EtiquetaId=etiqueta.EtiquetaId, etiqueta=etiqueta, CompraTarjetaEtiquetaMonto=monto,
            SubCategoriaId=subcategorias.get(etiqueta.EtiquetaNombre.casefold())))


def etiquetas_con_subcategoria(db: Session, familia_id: int) -> dict[str, Optional[int]]:
    """{nombre: SubCategoriaId que se le propone, o None} de las etiquetas activas, por nombre, en una consulta."""
    return {nombre: sub_id for nombre, sub_id in db.execute(
        select(Etiqueta.EtiquetaNombre, SubCategoria.SubCategoriaId)
        .outerjoin(EtiquetaSubCategoria, EtiquetaSubCategoria.EtiquetaId == Etiqueta.EtiquetaId)
        .outerjoin(SubCategoria, and_(SubCategoria.SubCategoriaId == EtiquetaSubCategoria.SubCategoriaId,
                                      SubCategoria.SubCategoriaEstado == "A"))
        .where(Etiqueta.FamiliaId == familia_id, Etiqueta.EtiquetaEstado == "A")
        .order_by(func.lower(Etiqueta.EtiquetaNombre))).all()}


def asignar_subcategoria_etiqueta(db: Session, familia_id: int, etiqueta_id: int, subcategoria_id) -> None:
    """Subcategoría del presupuesto que se propone para esa etiqueta en las compras nuevas (None = ninguna). Las
    compras ya registradas no cambian."""
    if db.scalars(select(Etiqueta.EtiquetaId).where(Etiqueta.EtiquetaId == etiqueta_id,
                                                    Etiqueta.FamiliaId == familia_id)).first() is None:
        raise ServiceError("La etiqueta no existe en esta familia.")
    fila = db.get(EtiquetaSubCategoria, etiqueta_id)
    sub = _validar_subcategoria_gasto(db, familia_id, subcategoria_id, fila.SubCategoriaId if fila else None)
    with _transaccion(db):
        if sub is None:
            if fila is not None:
                db.delete(fila)
        elif fila is None:
            db.add(EtiquetaSubCategoria(EtiquetaId=etiqueta_id, SubCategoriaId=sub.SubCategoriaId))
        else:
            fila.SubCategoriaId = sub.SubCategoriaId


def etiquetas_con_uso(db: Session, familia_id: int) -> list[tuple[Etiqueta, int, Optional[int]]]:
    """`listar_etiquetas` con el número de compras con tarjeta activas que usan cada una en su reparto y el
    SubCategoriaId que se le propone."""
    from models import CompraTarjeta

    uso = (
        select(CompraTarjetaEtiqueta.EtiquetaId, func.count().label("compras"))
        .join(CompraTarjeta, CompraTarjeta.CompraTarjetaId == CompraTarjetaEtiqueta.CompraTarjetaId)
        .where(CompraTarjeta.FamiliaId == familia_id, CompraTarjeta.CompraTarjetaEstado == "A")
        .group_by(CompraTarjetaEtiqueta.EtiquetaId)
        .subquery()
    )
    return [(e, n, sub_id) for e, n, sub_id in db.execute(
        select(Etiqueta, func.coalesce(uso.c.compras, 0), EtiquetaSubCategoria.SubCategoriaId)
        .outerjoin(uso, uso.c.EtiquetaId == Etiqueta.EtiquetaId)
        .outerjoin(EtiquetaSubCategoria, EtiquetaSubCategoria.EtiquetaId == Etiqueta.EtiquetaId)
        .where(Etiqueta.FamiliaId == familia_id, Etiqueta.EtiquetaEstado == "A")
        .order_by(func.lower(Etiqueta.EtiquetaNombre)))]


def eliminar_etiqueta(db: Session, familia_id: int, etiqueta_id: int, *, quitar_de_compras: bool = False) -> bool:
    """Elimina una etiqueta. Con `quitar_de_compras` la quita antes del reparto de las compras con tarjeta
    (ese valor queda "sin etiqueta"). Si sigue en uso (compras, categorías o movimientos) se inactiva:
    desaparece de las listas pero el histórico la conserva. Devuelve True si se borró."""
    from models import MovimientoEtiqueta

    etiqueta = db.scalars(select(Etiqueta).where(Etiqueta.EtiquetaId == etiqueta_id,
                                                 Etiqueta.FamiliaId == familia_id)).first()
    if etiqueta is None:
        raise ServiceError("La etiqueta no existe en esta familia.")
    with _transaccion(db):
        if quitar_de_compras:
            for d in db.scalars(select(CompraTarjetaEtiqueta).where(CompraTarjetaEtiqueta.EtiquetaId == etiqueta_id)):
                db.delete(d)
            db.flush()
        en_uso = any(db.scalar(select(func.count()).where(col == etiqueta_id)) for col in (
            CompraTarjetaEtiqueta.EtiquetaId, Categoria.EtiquetaId, MovimientoEtiqueta.EtiquetaId))
        if (propuesta := db.get(EtiquetaSubCategoria, etiqueta_id)) is not None:
            db.delete(propuesta)
            db.flush()
        if en_uso:
            etiqueta.EtiquetaEstado = "I"
        else:
            db.delete(etiqueta)
    return not en_uso


SIN_ETIQUETA = "Sin etiqueta"


def repartir_por_etiqueta(compra, monto, unidad: Decimal = Decimal(1)) -> dict[str, Decimal]:
    """Reparte `monto` de una compra entre sus etiquetas en proporción a su reparto; lo no asignado va a
    'Sin etiqueta'. La suma es exactamente `monto`. `unidad`: `unidad_moneda()` de la tarjeta."""
    monto = Decimal(str(monto or 0))
    resultado: dict[str, Decimal] = {}
    valor = Decimal(compra.CompraTarjetaValorTotal) if compra is not None else _CERO
    if compra is not None and valor > 0 and compra.distribucion:
        for d in compra.distribucion:
            parte = (monto * Decimal(d.CompraTarjetaEtiquetaMonto) / valor).quantize(unidad)
            resultado[d.etiqueta.EtiquetaNombre] = resultado.get(d.etiqueta.EtiquetaNombre, _CERO) + parte
        asignado = sum((Decimal(d.CompraTarjetaEtiquetaMonto) for d in compra.distribucion), _CERO)
        if asignado >= valor:  # reparto completo: el redondeo va a la última etiqueta, no a 'Sin etiqueta'
            ultima = compra.distribucion[-1].etiqueta.EtiquetaNombre
            resultado[ultima] += monto - sum(resultado.values(), _CERO)
        resultado = {k: v for k, v in resultado.items() if v}
    resto = monto - sum(resultado.values(), _CERO)
    if resto:
        resultado[SIN_ETIQUETA] = resto
    return resultado


def registrar_compra_tarjeta(
    db: Session,
    familia_id: int,
    cuenta_id: int,
    descripcion: str,
    valor_total,
    fecha=None,
    *,
    cuotas=1,
    tasa=0,
    saldo=None,
    etiquetas=None,
    subcategorias_etiquetas: Optional[dict] = None,
    descontar_cupo: bool = True,
    registrar_gasto: bool = True,
    categoria_id: Optional[int] = None,
    subcategoria_id: Optional[int] = None,
    usuario_id: Optional[int] = None,
):
    """Registra una compra en una tarjeta de crédito con su detalle (valor, saldo, cuotas, tasa % M.V. y
    fecha), en una transacción.

    - `etiquetas` (opcional): reparto del valor entre etiquetas, [(nombre, monto)] o {nombre: monto};
      p. ej. 200.000 = Diego 50.000 + Alex 50.000 + Ahorro 100.000. La suma no puede superar el valor.
    - `subcategorias_etiquetas` (opcional): {nombre: SubCategoriaId} para que la parte de esa etiqueta cuente en esa
      subcategoría del presupuesto; las demás partes cuentan en `subcategoria_id`.

    - Con `descontar_cupo` y `registrar_gasto` crea un Gasto por el valor total en la tarjeta (resta del
      cupo disponible y cuenta en el presupuesto de `subcategoria_id`); falla si el cupo no alcanza.
      `categoria_id` solo hace falta si no se indica la subcategoría (que ya trae la suya).
    - Con `descontar_cupo` sin `registrar_gasto` solo resta del cupo disponible el saldo pendiente (no
      afecta ingresos/gastos ni presupuesto); p. ej. compras antiguas que no estaban en el cupo.
    - Sin `descontar_cupo` solo guarda el detalle (para compras que ya están reflejadas en el cupo).
    - `saldo` (capital pendiente) por defecto es el valor total y no puede superarlo.
    """
    from models import CompraTarjeta

    cuenta = _get_cuenta(db, familia_id, cuenta_id, solo_activa=True)
    if cuenta.CuentaTipo != "TCR":
        raise ServiceError("Las compras con detalle solo se registran en tarjetas de crédito.")
    descripcion = _texto(descripcion, "Descripción", 250, obligatorio=True)
    valor = _importe(valor_total, "Valor total")
    pendiente = valor if saldo in (None, "") else _dec(saldo, "Saldo").quantize(_Q4)
    if pendiente > valor:
        raise ServiceError("El saldo no puede superar el valor total de la compra.")
    compra = CompraTarjeta(
        FamiliaId=familia_id, CuentaId=cuenta.CuentaId, CompraTarjetaDescripcion=descripcion,
        CompraTarjetaFecha=_fecha_compra(fecha), CompraTarjetaValorTotal=valor,
        CompraTarjetaSaldo=pendiente, CompraTarjetaCuotas=_cuotas(cuotas), CompraTarjetaTasa=_tasa(tasa),
        CompraTarjetaEstado="A", CompraTarjetaUsuCrea=usuario_id,
    )
    solo_cupo = descontar_cupo and not registrar_gasto
    if descontar_cupo and registrar_gasto:
        _validar_subcategoria_gasto(db, familia_id, subcategoria_id)
    else:
        categoria_id = subcategoria_id = subcategorias_etiquetas = None  # sin Gasto no hay nada que asociar a gastos ni presupuesto
    subs_etiquetas = _subcategorias_etiquetas(db, familia_id, subcategorias_etiquetas)
    if solo_cupo and pendiente >Decimal(cuenta.CuentaCupoDisponible or 0):
        raise ServiceError(f"Cupo insuficiente en '{cuenta.CuentaNombre}': disponible "
                           f"{_fmt_saldo(cuenta, cuenta.CuentaCupoDisponible)}.")
    with _transaccion(db):
        _asignar_distribucion(db, compra, _distribucion_etiquetas(db, familia_id, etiquetas, valor), subs_etiquetas)
        if solo_cupo:
            cuenta.CuentaCupoDisponible = Decimal(cuenta.CuentaCupoDisponible or 0) - pendiente
            compra.CompraTarjetaDescontoCupo = True
        elif descontar_cupo:
            mov = registrar_movimiento(db, familia_id, cuenta.CuentaId, "Gasto", valor,
                                       fecha=compra.CompraTarjetaFecha, categoria_id=categoria_id,
                                       subcategoria_id=subcategoria_id,
                                       descripcion=f"💳 {descripcion} ({compra.CompraTarjetaCuotas} cuota(s))",
                                       usuario_id=usuario_id, confirmar=False)
            compra.MovimientoId = mov.MovimientoId
        db.add(compra)
        db.flush()
    return compra


def _validar_subcategoria_gasto(db: Session, familia_id: int, subcategoria_id,
                                actual_id: Optional[int] = None) -> Optional[SubCategoria]:
    """Subcategoría activa (o la que ya tenía, `actual_id`) de tipo Gasto (None si no se indicó)."""
    if subcategoria_id in (None, ""):
        return None
    sub = _get_subcategoria(db, familia_id, int(subcategoria_id))
    _exigir_sub_elegible(sub, actual_id)
    if sub.categoria.TipoMovimientoId != _tipo_movimiento("Gasto"):
        raise ServiceError(f"La subcategoría '{sub.SubCategoriaNombre}' no es de gasto.")
    return sub


def subcategoria_compra_tarjeta(compra) -> Optional[SubCategoria]:
    """Subcategoría del Gasto asociado a la compra (None si no registró gasto o no tiene subcategoría)."""
    mov = compra.movimiento
    return mov.subcategoria if mov is not None and mov.MovimientoEstado == "A" else None


def actualizar_compra_tarjeta(db: Session, familia_id: int, compra_id: int, *, descripcion=None, saldo=None,
                              cuotas=None, tasa=None, fecha=None, etiquetas=..., subcategoria_id=...,
                              subcategorias_etiquetas: Optional[dict] = None,
                              afecta_presupuesto: Optional[bool] = None):
    """Edita el detalle de una compra activa (el valor total no cambia porque ya afectó el cupo).
    `etiquetas` reemplaza el reparto entre etiquetas ([] o None lo quita) y `subcategorias_etiquetas`, con él, la
    subcategoría de cada una ({nombre: SubCategoriaId, o None para la del gasto}); las que falten no cambian.
    `subcategoria_id` reclasifica el Gasto asociado (y con él su presupuesto); None lo deja sin subcategoría.
    `afecta_presupuesto` (None = no cambia) decide si ese Gasto cuenta en el presupuesto."""
    compra = _get_compra_tarjeta(db, familia_id, compra_id)
    if compra.CompraTarjetaEstado != "A":
        raise ServiceError("La compra está anulada.")
    mov = compra.movimiento if compra.movimiento is not None and compra.movimiento.MovimientoEstado == "A" else None
    if afecta_presupuesto is not None and mov is None:
        raise ServiceError("La compra no registró un gasto: no cuenta en el presupuesto.")
    afecta = _validar_afecta_presupuesto(mov, afecta_presupuesto) if mov is not None else None
    sub = None
    if subcategoria_id is not ...:
        if mov is None and subcategoria_id not in (None, ""):
            raise ServiceError("La compra no registró un gasto: no se le puede asignar subcategoría.")
        sub = _validar_subcategoria_gasto(db, familia_id, subcategoria_id, mov.SubCategoriaId if mov else None)
    if mov is None and any(s is not None for s in (subcategorias_etiquetas or {}).values()):
        raise ServiceError("La compra no registró un gasto: sus etiquetas no cuentan en el presupuesto.")
    subs_etiquetas = _subcategorias_etiquetas(db, familia_id, subcategorias_etiquetas, compra)
    nuevo_saldo = None
    if saldo is not None:
        nuevo_saldo = _dec(saldo, "Saldo").quantize(_Q4)
        if nuevo_saldo > Decimal(compra.CompraTarjetaValorTotal):
            raise ServiceError("El saldo no puede superar el valor total de la compra.")
    with _transaccion(db):
        if descripcion is not None:
            compra.CompraTarjetaDescripcion = _texto(descripcion, "Descripción", 250, obligatorio=True)
        if nuevo_saldo is not None:
            compra.CompraTarjetaSaldo = nuevo_saldo
        if cuotas is not None:
            compra.CompraTarjetaCuotas = _cuotas(cuotas)
        if tasa is not None:
            compra.CompraTarjetaTasa = _tasa(tasa)
        if fecha is not None:
            compra.CompraTarjetaFecha = _fecha_compra(fecha)
        if etiquetas is not ...:
            _asignar_distribucion(db, compra, _distribucion_etiquetas(db, familia_id, etiquetas,
                                                                  Decimal(compra.CompraTarjetaValorTotal)),
                                  subs_etiquetas)
        # Sin subcategoría antes ni ahora: conserva la categoría que tuviera el gasto (la edición solo muestra la
        # subcategoría; así quedan las copias de una tarjeta compartida si la otra familia no tiene esa subcategoría).
        if subcategoria_id is not ... and mov is not None and (sub is not None or mov.SubCategoriaId is not None):
            mov.SubCategoriaId = sub.SubCategoriaId if sub else None
            mov.CategoriaId = sub.CategoriaId if sub else None
        if afecta is not None:
            mov.MovimientoAfectaPresupuesto = afecta
        if mov is not None and fecha is not None:
            mov.MovimientoFecha = compra.CompraTarjetaFecha  # el gasto cae en el mes (presupuesto) de la compra
        if mov is not None and descripcion is not None:
            mov.MovimientoDescripcion = f"💳 {compra.CompraTarjetaDescripcion} ({compra.CompraTarjetaCuotas} cuota(s))"
    return compra


def anular_compra_tarjeta(db: Session, familia_id: int, compra_id: int):
    """Anula la compra; si descontó cupo con Gasto, anula el Gasto y devuelve su valor al cupo disponible;
    si lo descontó sin Gasto, devuelve al cupo su saldo pendiente."""
    compra = _get_compra_tarjeta(db, familia_id, compra_id)
    with _transaccion(db):
        _anular_compra_tarjeta(db, compra)
    return compra


def _anular_compra_tarjeta(db: Session, compra) -> None:
    """Cuerpo de `anular_compra_tarjeta`, sin confirmar (dentro de una transacción)."""
    if compra.CompraTarjetaEstado != "A":
        raise ServiceError("La compra ya está anulada.")
    mov = compra.movimiento
    cuenta = compra.cuenta
    devolver = _CERO
    if mov is not None and mov.MovimientoEstado == "A":
        devolver = Decimal(mov.MovimientoMonto)
        mov.MovimientoEstado = "I"
        _desvincular_de_listas(db, mov, borrar_enlace=False)  # gasto de una lista de compras pagada con tarjeta
    elif compra.CompraTarjetaDescontoCupo:
        devolver = Decimal(compra.CompraTarjetaSaldo)
    if devolver > 0:
        nuevo = Decimal(cuenta.CuentaCupoDisponible or 0) + devolver
        if cuenta.CuentaCupoTotal is not None:
            nuevo = min(nuevo, Decimal(cuenta.CuentaCupoTotal))
        cuenta.CuentaCupoDisponible = nuevo
    compra.CompraTarjetaEstado = "I"


def _compras_con_saldo(db: Session, cuenta_id: int) -> list:
    """Compras activas con saldo de la tarjeta, de la más antigua a la más reciente."""
    from models import CompraTarjeta

    return list(db.scalars(
        select(CompraTarjeta).where(CompraTarjeta.CuentaId == cuenta_id, CompraTarjeta.CompraTarjetaEstado == "A",
                                    CompraTarjeta.CompraTarjetaSaldo > 0)
        .order_by(CompraTarjeta.CompraTarjetaFecha, CompraTarjeta.CompraTarjetaId)
    ))


def _plan_pago(pendientes: list, monto, compra_id: Optional[int] = None) -> list[tuple]:
    """[(compra, parte)]: primero la compra elegida (si hay), luego las más antiguas, hasta agotar el monto."""
    orden = list(pendientes)
    if compra_id is not None:
        elegida = next((c for c in orden if c.CompraTarjetaId == int(compra_id)), None)
        if elegida is None:
            raise ServiceError("La compra elegida no es de esta tarjeta o ya no tiene saldo pendiente.")
        orden.remove(elegida)
        orden.insert(0, elegida)
    restante, plan = Decimal(str(monto or 0)), []
    for c in orden:
        if restante <= 0:
            break
        parte = min(restante, Decimal(c.CompraTarjetaSaldo))
        plan.append((c, parte))
        restante -= parte
    return plan


def previsualizar_pago_tarjeta(db: Session, familia_id: int, cuenta_id: int, monto,
                               compra_id: Optional[int] = None) -> list[tuple]:
    """Cómo se aplicaría un pago a los saldos de las compras de la tarjeta (sin guardar nada)."""
    cuenta = _get_cuenta(db, familia_id, cuenta_id)
    if cuenta.CuentaTipo != "TCR":
        return []
    return _plan_pago(_compras_con_saldo(db, cuenta.CuentaId), monto, compra_id)


def _aplicar_pago_a_compras(db: Session, cuenta: Cuenta, monto, *, compra_id: Optional[int] = None,
                            transferencia_id: Optional[int] = None, movimiento_id: Optional[int] = None,
                            plan_compras: Optional[dict] = None) -> list[tuple]:
    """Reduce el saldo de las compras de la TCR con el pago y registra cada aplicación (dentro de una
    transacción ya abierta). Lo que exceda el saldo detallado solo reduce la deuda de la tarjeta.

    `plan_compras` ({CompraTarjetaId: monto}) aplica montos exactos a cada compra en lugar del orden
    automático (p. ej. el abono a capital de cada cuota en el pago mínimo)."""
    from models import PagoTarjetaAplicacion

    pendientes = _compras_con_saldo(db, cuenta.CuentaId)
    if plan_compras is not None:
        plan = [(c, min(Decimal(str(plan_compras[c.CompraTarjetaId])), Decimal(c.CompraTarjetaSaldo)))
                for c in pendientes if Decimal(str(plan_compras.get(c.CompraTarjetaId, 0))) > 0]
    else:
        plan = _plan_pago(pendientes, monto, compra_id)
    for compra, parte in plan:
        compra.CompraTarjetaSaldo = Decimal(compra.CompraTarjetaSaldo) - parte
        db.add(PagoTarjetaAplicacion(CompraTarjetaId=compra.CompraTarjetaId, TransferenciaId=transferencia_id,
                                     MovimientoId=movimiento_id, PagoTarjetaAplicacionMonto=parte))
    return plan


def _revertir_pagos_compras(db: Session, *, transferencia_id: Optional[int] = None,
                            movimiento_id: Optional[int] = None) -> None:
    """Devuelve a cada compra lo que le aplicó el pago (sin superar su valor total) y borra las aplicaciones y el
    corte anotado del pago."""
    from models import PagoTarjetaAplicacion

    col = (PagoTarjetaAplicacion.TransferenciaId if transferencia_id is not None
           else PagoTarjetaAplicacion.MovimientoId)
    for ap in db.scalars(select(PagoTarjetaAplicacion).options(selectinload(PagoTarjetaAplicacion.compra))
                         .where(col == (transferencia_id if transferencia_id is not None else movimiento_id))):
        compra = ap.compra
        compra.CompraTarjetaSaldo = min(Decimal(compra.CompraTarjetaSaldo) + Decimal(ap.PagoTarjetaAplicacionMonto),
                                        Decimal(compra.CompraTarjetaValorTotal))
        db.delete(ap)
    marca = PagoTarjetaCorte.TransferenciaId if transferencia_id is not None else PagoTarjetaCorte.MovimientoId
    for fila in db.scalars(select(PagoTarjetaCorte).where(
            marca == (transferencia_id if transferencia_id is not None else movimiento_id))):
        db.delete(fila)


def aplicaciones_pago(db: Session, *, transferencia_id: Optional[int] = None,
                      movimiento_id: Optional[int] = None) -> list[tuple[str, Decimal]]:
    """[(descripción de la compra, monto aplicado)] de un pago a tarjeta."""
    from models import PagoTarjetaAplicacion

    col = (PagoTarjetaAplicacion.TransferenciaId if transferencia_id is not None
           else PagoTarjetaAplicacion.MovimientoId)
    return [(ap.compra.CompraTarjetaDescripcion, Decimal(ap.PagoTarjetaAplicacionMonto)) for ap in db.scalars(
        select(PagoTarjetaAplicacion).options(selectinload(PagoTarjetaAplicacion.compra))
        .where(col == (transferencia_id if transferencia_id is not None else movimiento_id))
        .order_by(PagoTarjetaAplicacion.PagoTarjetaAplicacionId))]


def listar_compras_tarjeta(db: Session, familia_id: int, cuenta_id: Optional[int] = None,
                           incluir_anuladas: bool = False, solo_con_saldo: bool = False) -> list:
    """Compras con tarjeta (más recientes primero) con su cuenta y etiqueta cargadas."""
    from models import CompraTarjeta

    q = (
        select(CompraTarjeta)
        .options(joinedload(CompraTarjeta.cuenta),
                 joinedload(CompraTarjeta.movimiento).joinedload(Movimiento.subcategoria)
                 .joinedload(SubCategoria.categoria),
                 selectinload(CompraTarjeta.distribucion).options(
                     joinedload(CompraTarjetaEtiqueta.etiqueta),
                     joinedload(CompraTarjetaEtiqueta.subcategoria).joinedload(SubCategoria.categoria)))
        .where(CompraTarjeta.FamiliaId == familia_id)
        .order_by(CompraTarjeta.CompraTarjetaFecha.desc(), CompraTarjeta.CompraTarjetaId.desc())
    )
    if cuenta_id is not None:
        q = q.where(CompraTarjeta.CuentaId == cuenta_id)
    if not incluir_anuladas:
        q = q.where(CompraTarjeta.CompraTarjetaEstado == "A")
    if solo_con_saldo:
        q = q.where(CompraTarjeta.CompraTarjetaSaldo > 0)
    return list(db.scalars(q))


def resumen_compras_tarjetas(db: Session, familia_id: int) -> dict[int, tuple[int, Decimal]]:
    """{CuentaId: (número de compras activas, saldo pendiente)} de las tarjetas de la familia."""
    from models import CompraTarjeta

    filas = db.execute(
        select(CompraTarjeta.CuentaId, func.count(), func.coalesce(func.sum(CompraTarjeta.CompraTarjetaSaldo), 0))
        .where(CompraTarjeta.FamiliaId == familia_id, CompraTarjeta.CompraTarjetaEstado == "A")
        .group_by(CompraTarjeta.CuentaId)).all()
    return {cuenta_id: (int(n), Decimal(str(saldo or 0))) for cuenta_id, n, saldo in filas}


# ---------------------------------------------------------------------------
# Finanzas: Historial unificado (movimientos + transferencias + compras con tarjeta)
# ---------------------------------------------------------------------------
TIPOS_TRANSACCION = {"M": "Movimiento", "T": "Transferencia", "C": "Compra con tarjeta"}


@dataclass
class TransaccionVista:
    """Fila del historial unificado. `objeto` es el Movimiento, Transferencia o CompraTarjeta original."""
    tipo: str  # M, T, C (ver TIPOS_TRANSACCION)
    id: int
    fecha: date
    creado: datetime
    activa: bool
    objeto: object

    @property
    def clave(self) -> str:
        return f"{self.tipo}{self.id}"


def listar_transacciones(db: Session, familia_id: int, *, limite: Optional[int] = 25,
                         anio: Optional[int] = None, mes: Optional[int] = None,
                         tipos: Iterable[str] = ("M", "T", "C"), cuenta_id: Optional[int] = None,
                         incluir_inactivas: bool = False) -> list[TransaccionVista]:
    """Movimientos, transferencias y compras con tarjeta en una sola lista (más recientes primero).

    El Gasto que genera una compra con tarjeta (`CompraTarjeta.MovimientoId`) no se lista aparte: la
    compra ya lo representa, así no aparece dos veces. Con `cuenta_id`, las transferencias se incluyen si la
    cuenta es origen o destino. `limite` se aplica al resultado combinado. Las compras llevan su reparto entre
    etiquetas (`distribucion`) con la subcategoría de cada una.
    """
    from models import CompraTarjeta

    tipos = set(tipos)
    rango = _rango_mes(db, familia_id, *_mes_valido(anio, mes)) if anio is not None and mes is not None else None
    ocultas = _ids_cuentas_ocultas(db, familia_id)
    filtro = _filtro_movimientos(db, familia_id)
    filas: list[TransaccionVista] = []
    if "M" in tipos:
        de_compras = select(CompraTarjeta.MovimientoId).where(CompraTarjeta.MovimientoId.is_not(None))
        q = (
            select(Movimiento)
            .options(joinedload(Movimiento.cuenta).joinedload(Cuenta.moneda),
                     joinedload(Movimiento.cuenta).joinedload(Cuenta.padre),
                     joinedload(Movimiento.categoria), joinedload(Movimiento.subcategoria))
            .where(Movimiento.FamiliaId == familia_id, Movimiento.MovimientoId.not_in(de_compras), filtro)
            .order_by(Movimiento.MovimientoFecha.desc(), Movimiento.MovimientoId.desc())
            .execution_options(populate_existing=True)
        )
        if not incluir_inactivas:
            q = q.where(Movimiento.MovimientoEstado == "A")
        if cuenta_id is not None:
            q = q.where(Movimiento.CuentaId == cuenta_id)
        if rango:
            q = q.where(Movimiento.MovimientoFecha >= rango[0], Movimiento.MovimientoFecha < rango[1])
        if limite:
            q = q.limit(limite)
        filas += [TransaccionVista("M", m.MovimientoId, m.MovimientoFecha, m.MovimientoFechaCrea,
                                   m.MovimientoEstado == "A", m) for m in db.scalars(q)]
    if "T" in tipos:
        q = (
            select(Transferencia)
            .options(joinedload(Transferencia.cuenta_origen).joinedload(Cuenta.padre),
                     joinedload(Transferencia.cuenta_origen).joinedload(Cuenta.moneda),
                     joinedload(Transferencia.cuenta_destino).joinedload(Cuenta.padre),
                     joinedload(Transferencia.cuenta_destino).joinedload(Cuenta.moneda))
            .where(Transferencia.FamiliaId == familia_id)
            .order_by(Transferencia.TransferenciaFecha.desc(), Transferencia.TransferenciaId.desc())
            .execution_options(populate_existing=True)
        )
        if ocultas:  # se ve si al menos un extremo es una cuenta visible: también es un movimiento de esa cuenta
            q = q.where(or_(Transferencia.CuentaOrigenId.not_in(ocultas), Transferencia.CuentaDestinoId.not_in(ocultas)))
        if not incluir_inactivas:
            q = q.where(Transferencia.TransferenciaEstado == "A")
        if cuenta_id is not None:
            q = q.where((Transferencia.CuentaOrigenId == cuenta_id) | (Transferencia.CuentaDestinoId == cuenta_id))
        if rango:
            q = q.where(Transferencia.TransferenciaFecha >= rango[0], Transferencia.TransferenciaFecha < rango[1])
        if limite:
            q = q.limit(limite)
        filas += [TransaccionVista("T", t.TransferenciaId, t.TransferenciaFecha, t.TransferenciaFechaCrea,
                                   t.TransferenciaEstado == "A", t) for t in db.scalars(q)]
    if "C" in tipos:
        q = (
            select(CompraTarjeta)
            .options(joinedload(CompraTarjeta.cuenta).joinedload(Cuenta.moneda),
                     joinedload(CompraTarjeta.movimiento).joinedload(Movimiento.subcategoria)
                     .joinedload(SubCategoria.categoria),
                     selectinload(CompraTarjeta.distribucion).options(
                         joinedload(CompraTarjetaEtiqueta.etiqueta),
                         joinedload(CompraTarjetaEtiqueta.subcategoria).joinedload(SubCategoria.categoria)))
            .where(CompraTarjeta.FamiliaId == familia_id)
            .order_by(CompraTarjeta.CompraTarjetaFecha.desc(), CompraTarjeta.CompraTarjetaId.desc())
            .execution_options(populate_existing=True)
        )
        if ocultas:
            q = q.where(or_(CompraTarjeta.CuentaId.not_in(ocultas),
                            CompraTarjeta.MovimientoId.in_(select(Movimiento.MovimientoId).where(filtro))))
        if not incluir_inactivas:
            q = q.where(CompraTarjeta.CompraTarjetaEstado == "A")
        if cuenta_id is not None:
            q = q.where(CompraTarjeta.CuentaId == cuenta_id)
        if rango:
            q = q.where(CompraTarjeta.CompraTarjetaFecha >= rango[0], CompraTarjeta.CompraTarjetaFecha < rango[1])
        if limite:
            q = q.limit(limite)
        filas += [TransaccionVista("C", c.CompraTarjetaId, c.CompraTarjetaFecha, c.CompraTarjetaFechaCrea,
                                   c.CompraTarjetaEstado == "A", c) for c in db.scalars(q)]
    filas.sort(key=lambda x: (x.fecha, x.creado, x.id), reverse=True)
    return filas[:limite] if limite else filas


# ---------------------------------------------------------------------------
# Finanzas: Estado de cuenta y pago de la tarjeta de crédito
# ---------------------------------------------------------------------------
# Modelo de cuota (como lo facturan los bancos en Colombia): abono a capital fijo = valor / cuotas, más
# intereses sobre el saldo de capital al corte (tasa % M.V. de cada compra; en el primer corte, solo por
# los días desde la compra). Las compras a 1 cuota no generan intereses. La cuota de manejo se cobra en cada corte. Una compra se factura desde el primer corte
# posterior a su fecha; el número de cuota en curso se deduce del capital ya pagado.
_PESO = Decimal("1")
_CENTAVO = Decimal("0.01")


def unidad_moneda(cuenta: Cuenta) -> Decimal:
    """A qué se redondean los cálculos (cuotas, intereses, reparto): al peso en COP y al centavo en otras monedas."""
    return _PESO if cuenta.MonedaId in (None, DEFAULT_MONEDA_ID) else _CENTAVO
MODOS_PAGO_TARJETA = {"minimo": "Pago mínimo", "total": "Pago total", "otro": "Otro valor"}


def _fecha_dia(anio: int, mes: int, dia: int) -> date:
    """Fecha con el día ajustado al último del mes (corte el 31 → 28/29/30 en meses cortos)."""
    import calendar

    return date(anio, mes, min(int(dia), calendar.monthrange(anio, mes)[1]))


def _corte_desplazado(fecha: date, dia_corte: int, meses: int) -> date:
    total = fecha.year * 12 + fecha.month - 1 + meses
    return _fecha_dia(total // 12, total % 12 + 1, dia_corte)


def _pago_de_corte(corte: date, dia_corte: int, dia_pago: int) -> date:
    """Fecha límite de pago del corte: el mismo mes si el día de pago es posterior al de corte; si no, el siguiente."""
    if dia_pago > dia_corte:
        return _fecha_dia(corte.year, corte.month, dia_pago)
    return _corte_desplazado(corte, dia_pago, 1)


def cuota_en_corte(fecha_compra: date, corte: date, dia_corte: int) -> int:
    """Número de cuota de una compra que se factura en `corte` (cortes transcurridos en (compra, corte]).
    0 = la compra es posterior al corte y se factura en el siguiente."""
    primero = _fecha_dia(fecha_compra.year, fecha_compra.month, dia_corte)
    if primero <= fecha_compra:
        primero = _corte_desplazado(primero, dia_corte, 1)
    if primero > corte:
        return 0
    return (corte.year - primero.year) * 12 + corte.month - primero.month + 1


def _fecha_para_corte(compra) -> date:
    """Fecha que decide en qué corte entra la compra: la suya o, si se pasó al siguiente, la del corte del que salió."""
    if compra.aplazada is None:
        return compra.CompraTarjetaFecha
    return max(compra.CompraTarjetaFecha, compra.aplazada.AplazadaCorte)


def interes_periodo(saldo, tasa_mv, dias: int = 30, unidad: Decimal = _PESO) -> Decimal:
    """Interés de un periodo: saldo × tasa % M.V. si es un mes completo (30 días); para el primer corte,
    proporcional a los días desde la compra con la tasa equivalente: saldo × ((1 + i)^(días/30) − 1)."""
    i = Decimal(str(tasa_mv or 0)) / 100
    saldo = Decimal(str(saldo or 0))
    if i <= 0 or saldo <= 0 or dias <= 0:
        return _CERO
    if dias >= 30:
        return (saldo * i).quantize(unidad)
    factor = Decimal(str((1 + float(i)) ** (dias / 30) - 1))
    return (saldo * factor).quantize(unidad)


def periodo_tarjeta(cuenta: Cuenta, hoy: Optional[date] = None) -> tuple[date, date, date]:
    """(corte, fecha límite de pago, inicio de la ventana de pagos) del estado de cuenta vigente: el último
    corte mientras no venza su fecha de pago; después, el próximo corte. Los pagos con fecha posterior al
    inicio de la ventana (límite de pago del corte anterior) cuentan para este estado de cuenta."""
    if not (cuenta.CuentaDiaCorte and cuenta.CuentaDiaPago):
        raise ServiceError(f"Configura el día de corte y el día de pago de '{cuenta.CuentaNombre}'.")
    hoy = hoy or reloj.hoy()
    dc, dp = int(cuenta.CuentaDiaCorte), int(cuenta.CuentaDiaPago)
    ultimo = _fecha_dia(hoy.year, hoy.month, dc)
    if ultimo > hoy:
        ultimo = _corte_desplazado(ultimo, dc, -1)
    corte = ultimo if hoy <= _pago_de_corte(ultimo, dc, dp) else _corte_desplazado(ultimo, dc, 1)
    return corte, _pago_de_corte(corte, dc, dp), _pago_de_corte(_corte_desplazado(corte, dc, -1), dc, dp)


@dataclass
class LineaEstadoTarjeta:
    """Lo que se factura de una compra en el corte."""
    compra: object
    cuota: int            # número de cuota que se factura (0 = entra en el próximo corte)
    cuotas: int
    saldo_corte: Decimal  # capital pendiente al corte (saldo actual + lo abonado en la ventana de pago)
    capital: Decimal      # abono a capital del corte (valor / cuotas; la última, todo el saldo)
    interes: Decimal
    abonado: Decimal      # ya abonado a esta compra con pagos de la ventana

    @property
    def total(self) -> Decimal:
        return self.capital + self.interes

    @property
    def capital_pendiente(self) -> Decimal:
        return max(self.capital - self.abonado, _CERO)

    @property
    def pasada(self) -> bool:
        """No se factura en este corte porque se pasó a mano al siguiente (`mover_compras_de_corte`)."""
        return (self.cuota == 0 and self.compra.aplazada is not None
                and self.compra.CompraTarjetaFecha < self.compra.aplazada.AplazadaCorte)

    @property
    def texto_cuota(self) -> str:
        if self.pasada:
            return "Pasada al próximo corte"
        return "Próximo corte" if self.cuota == 0 else f"{self.cuota}/{self.cuotas}"


@dataclass
class EstadoTarjeta:
    cuenta: Cuenta
    corte: date
    fecha_pago: date
    desde: date
    lineas: list
    cuota_manejo: Decimal
    pagado: Decimal             # pagos a la tarjeta en la ventana de este estado de cuenta
    deuda: Decimal              # cupo total − disponible (ya incluye cargos registrados)
    intereses_cargados: bool    # los intereses de este corte ya tienen su Gasto activo
    manejo_cargado: bool        # igual, la cuota de manejo
    n_compras: int              # compras activas de la tarjeta, también las ya pagadas
    saldo_compras: Decimal      # lo que falta por pagar de esas compras
    corte_pagado: Optional[date] = None  # último corte cubierto, si ya se muestra el siguiente

    @property
    def capital(self) -> Decimal:
        return sum((l.capital for l in self.lineas), _CERO)

    @property
    def intereses(self) -> Decimal:
        return sum((l.interes for l in self.lineas), _CERO)

    @property
    def cargos(self) -> Decimal:
        return self.intereses + self.cuota_manejo

    @property
    def minimo(self) -> Decimal:
        return self.capital + self.cargos

    @property
    def minimo_pendiente(self) -> Decimal:
        return max(self.minimo - self.pagado, _CERO)

    @property
    def cargos_sin_registrar(self) -> Decimal:
        return ((_CERO if self.intereses_cargados else self.intereses)
                + (_CERO if self.manejo_cargado else self.cuota_manejo))

    @property
    def cargos_registrados(self) -> bool:
        """No falta cargar nada de este corte."""
        return self.cargos_sin_registrar <= 0

    @property
    def pago_total(self) -> Decimal:
        return self.deuda + self.cargos_sin_registrar

    @property
    def total_adelantado(self) -> bool:
        """El corte anterior ya se pagó y este aún no tiene cargos: pagar el total ahora no los incluye."""
        return self.corte_pagado is not None and not (self.intereses_cargados or self.manejo_cargado)

    @property
    def cargos_por_pagar(self) -> Decimal:
        """Intereses y cuota de manejo aún no cubiertos por los pagos de la ventana (lo pagado que no se
        abonó a compras cubre primero los cargos)."""
        abonado = sum((l.abonado for l in self.lineas), _CERO)
        return max(self.cargos - max(self.pagado - abonado, _CERO), _CERO)

    @property
    def cargados_por_pagar(self) -> Decimal:
        """De los cargos por pagar, los que ya están en la deuda (cargados como Gasto)."""
        return max(self.cargos_por_pagar - self.cargos_sin_registrar, _CERO)

    def linea(self, compra_id: int):
        return next((l for l in self.lineas if l.compra.CompraTarjetaId == compra_id), None)


def estado_cuenta_tarjeta(db: Session, familia_id: int, cuenta_id: int, hoy: Optional[date] = None, *,
                          cuenta: Optional[Cuenta] = None, compras: Optional[list] = None) -> EstadoTarjeta:
    """Estado de cuenta vigente de la tarjeta: cuota que se factura de cada compra, abono a capital,
    intereses del mes, cuota de manejo, pago mínimo, pago total y lo ya pagado en el periodo. Si ese corte ya se
    pagó, el del siguiente (`corte_pagado` dice cuál se cubrió).
    Para no repetir consultas, la página pasa lo que ya cargó: `cuenta` (la tarjeta, de `listar_cuentas`) y
    `compras` (todas las suyas, de `listar_compras_tarjeta`)."""
    if cuenta is None:
        cuenta = _get_cuenta(db, familia_id, cuenta_id)
    if cuenta.CuentaTipo != "TCR":
        raise ServiceError("El estado de cuenta solo aplica a tarjetas de crédito.")
    periodo_tarjeta(cuenta, hoy)  # avisa si faltan los días de corte y de pago
    return estados_cuenta_tarjetas(db, [cuenta], hoy, compras=compras)[cuenta.CuentaId]


CARGO_INTERESES, CARGO_MANEJO = "Intereses", "Cuota de manejo"


def _texto_cargo(tipo: str, corte: date) -> str:
    """Descripción del Gasto de un cargo del corte. Con ella se reconoce si ya se cargó: no se puede editar."""
    return f"💳 {tipo} · corte {corte.strftime('%d/%m/%Y')}"


def _marca_del_movimiento():
    """Une un Movimiento con el corte anotado de su pago: el suyo, el del original o el de su transferencia."""
    return or_(PagoTarjetaCorte.MovimientoId == func.coalesce(Movimiento.MovimientoOrigenId, Movimiento.MovimientoId),
               PagoTarjetaCorte.TransferenciaId == Movimiento.TransferenciaId)


def _mes_corte(fecha: date) -> tuple[int, int]:
    """Hay un corte por mes: compararlos por mes sigue sirviendo si cambia el día de corte."""
    return fecha.year, fecha.month


def _periodo_siguiente(cuenta: Cuenta, periodo: tuple[date, date, date]) -> tuple[date, date, date]:
    dc, dp = int(cuenta.CuentaDiaCorte), int(cuenta.CuentaDiaPago)
    corte = _corte_desplazado(periodo[0], dc, 1)
    return corte, _pago_de_corte(corte, dc, dp), periodo[1]


@dataclass
class _PagoTarjeta:
    """Un pago (o su parte aplicada a una compra) y el corte al que cuenta."""
    monto: Decimal
    fecha: date
    corte: Optional[date]  # el anotado al pagar; None = cuenta por su fecha
    compra_id: Optional[int] = None

    def es_de(self, periodo: tuple[date, date, date]) -> bool:
        if self.corte is not None:
            return _mes_corte(self.corte) == _mes_corte(periodo[0])
        return self.fecha > periodo[2]

    def es_posterior(self, periodo: tuple[date, date, date]) -> bool:
        return self.corte is not None and _mes_corte(self.corte) > _mes_corte(periodo[0])


def estados_cuenta_tarjetas(db: Session, tarjetas: list[Cuenta], hoy: Optional[date] = None, *,
                            con_reparto: bool = True, compras: Optional[list] = None) -> dict[int, EstadoTarjeta]:
    """{CuentaId: `estado_cuenta_tarjeta`} de varias tarjetas ya cargadas, con el mismo número de consultas que una
    sola. Omite las que no tienen días de corte y de pago. `con_reparto=False` no carga las etiquetas de cada compra
    (una consulta menos): solo si no se van a usar. `compras`: todas las de esas tarjetas, si ya se cargaron."""
    from models import CompraTarjeta, PagoTarjetaAplicacion

    tarjetas = [t for t in tarjetas if t.CuentaTipo == "TCR" and t.CuentaDiaCorte and t.CuentaDiaPago]
    if not tarjetas:
        return {}
    ids = [t.CuentaId for t in tarjetas]
    periodos = {t.CuentaId: periodo_tarjeta(t, hoy) for t in tarjetas}
    # Cada tarjeta tiene su ventana de pagos: se consulta desde la más antigua y cada una toma lo suyo.
    primera = min(desde for _, _, desde in periodos.values())
    # Un pago de «Pagar tarjeta» lleva anotado su corte, que puede ser posterior a su fecha.
    primer_corte = min(corte for corte, _, _ in periodos.values()).replace(day=1)
    anotado = PagoTarjetaCorte.PagoTarjetaCorteFecha

    def vigente(p: _PagoTarjeta, cuenta_id: int) -> bool:
        return p.es_de(periodos[cuenta_id]) or p.es_posterior(periodos[cuenta_id])

    pagos: dict[int, list[_PagoTarjeta]] = {i: [] for i in ids}
    # Pagos de cada tarjeta cuyas aplicaciones a compras cuentan como abonos, por TransferenciaId y MovimientoId.
    pagos_t: dict[int, dict[int, _PagoTarjeta]] = {i: {} for i in ids}
    pagos_m: dict[int, dict[int, _PagoTarjeta]] = {i: {} for i in ids}
    for t, marca in db.execute(
            select(Transferencia, anotado)
            .outerjoin(PagoTarjetaCorte, PagoTarjetaCorte.TransferenciaId == Transferencia.TransferenciaId)
            .where(Transferencia.CuentaDestinoId.in_(ids), Transferencia.TransferenciaEstado == "A",
                   or_(Transferencia.TransferenciaFecha > primera, anotado >= primer_corte))):
        p = _PagoTarjeta(monto_destino_transferencia(t), t.TransferenciaFecha, marca)
        if vigente(p, t.CuentaDestinoId):
            pagos[t.CuentaDestinoId].append(p)
            pagos_t[t.CuentaDestinoId][t.TransferenciaId] = p
    # En la misma consulta, los gastos de los cargos del corte: la marca CuentaUltimoCargoCorte no basta, porque el
    # gasto pudo anularse o eliminarse después.
    # Se buscan los del corte vigente y los siguientes hasta el último con cargos (los de un corte pagado por adelantado).
    textos: dict[int, dict[str, tuple[date, str]]] = {}
    for t in tarjetas:
        periodo = periodos[t.CuentaId]
        while t.CuentaUltimoCargoCorte is not None and periodo[0] <= t.CuentaUltimoCargoCorte:
            textos.setdefault(t.CuentaId, {}).update(
                {_texto_cargo(tipo, periodo[0]): (periodo[0], tipo) for tipo in (CARGO_INTERESES, CARGO_MANEJO)})
            periodo = _periodo_siguiente(t, periodo)
    buscados = and_(Movimiento.TipoMovimientoId == TIPO_MOVIMIENTO_INGRESO_ID,
                    or_(Movimiento.MovimientoFecha > primera, anotado >= primer_corte))
    if textos:
        buscados = or_(buscados, and_(Movimiento.TipoMovimientoId == TIPO_MOVIMIENTO_GASTO_ID,
                                      Movimiento.MovimientoDescripcion.in_({x for d in textos.values() for x in d})))
    compartidas = [t.CuentaId for t in tarjetas if t.CuentaGrupoId is not None]
    raices: dict[int, dict[int, _PagoTarjeta]] = {i: {} for i in compartidas}
    cargados: dict[int, set[tuple[date, str]]] = {i: set() for i in ids}
    for m, marca in db.execute(
            select(Movimiento, anotado).outerjoin(PagoTarjetaCorte, _marca_del_movimiento())
            .where(Movimiento.CuentaId.in_(ids), Movimiento.MovimientoEstado == "A", buscados)):
        if m.TipoMovimientoId == TIPO_MOVIMIENTO_GASTO_ID:
            if cargo := textos.get(m.CuentaId, {}).get(m.MovimientoDescripcion):
                cargados[m.CuentaId].add(cargo)
            continue
        p = _PagoTarjeta(Decimal(m.MovimientoMonto), m.MovimientoFecha, marca)
        if not vigente(p, m.CuentaId):
            continue
        pagos[m.CuentaId].append(p)
        if m.CuentaId not in raices:
            pagos_m[m.CuentaId][m.MovimientoId] = p
            continue
        # Tarjeta compartida: los pagos hechos en otra familia se aplicaron a las compras de allá. Aquí se ven
        # como espejos de su transferencia o copias de su ingreso.
        if m.TransferenciaId is not None:
            pagos_t[m.CuentaId][m.TransferenciaId] = p
        raices[m.CuentaId][m.MovimientoOrigenId or m.MovimientoId] = p
    if todas := set().union(*raices.values()):
        for mov_id, origen_id in db.execute(select(Movimiento.MovimientoId, Movimiento.MovimientoOrigenId).where(
                or_(Movimiento.MovimientoId.in_(todas), Movimiento.MovimientoOrigenId.in_(todas)))).all():
            for i in compartidas:
                if p := raices[i].get(mov_id) or raices[i].get(origen_id):
                    pagos_m[i][mov_id] = p
    abonos: dict[int, list[_PagoTarjeta]] = {i: [] for i in ids}
    t_ids, m_ids = set().union(*pagos_t.values()), set().union(*pagos_m.values())
    if t_ids or m_ids:
        locales: dict[int, dict[int, int]] = {i: {} for i in ids}  # compra original (raíz del grupo) → compra propia
        if compartidas:
            for cuenta_id, compra_id, origen_id in db.execute(
                    select(CompraTarjeta.CuentaId, CompraTarjeta.CompraTarjetaId, CompraTarjeta.CompraTarjetaOrigenId)
                    .where(CompraTarjeta.CuentaId.in_(compartidas))).all():
                locales[cuenta_id][origen_id or compra_id] = compra_id
        aplicaciones = db.scalars(
            select(PagoTarjetaAplicacion).options(joinedload(PagoTarjetaAplicacion.compra))
            .where(PagoTarjetaAplicacion.TransferenciaId.in_(t_ids) | PagoTarjetaAplicacion.MovimientoId.in_(m_ids)))
        for ap in aplicaciones:
            for i in ids:
                p = pagos_t[i].get(ap.TransferenciaId) or pagos_m[i].get(ap.MovimientoId)
                if p is None:
                    continue
                compra_id = ap.CompraTarjetaId
                if ap.compra.CuentaId != i:
                    compra_id = locales[i].get(ap.compra.CompraTarjetaOrigenId or ap.compra.CompraTarjetaId)
                    if compra_id is None:
                        continue
                abonos[i].append(_PagoTarjeta(Decimal(ap.PagoTarjetaAplicacionMonto), p.fecha, p.corte, compra_id))
    if compras is None:
        compras = db.scalars(
            select(CompraTarjeta)
            .where(CompraTarjeta.CuentaId.in_(ids), CompraTarjeta.CompraTarjetaEstado == "A")
            .options(*([selectinload(CompraTarjeta.distribucion).joinedload(CompraTarjetaEtiqueta.etiqueta)]
                       if con_reparto else [])))
    por_tarjeta: dict[int, list] = {i: [] for i in ids}
    for c in sorted(compras, key=lambda c: (c.CompraTarjetaFecha, c.CompraTarjetaId)):
        if c.CompraTarjetaEstado == "A" and c.CuentaId in por_tarjeta:
            por_tarjeta[c.CuentaId].append(c)
    estados = {}
    for t in tarjetas:
        i, periodo, corte_pagado = t.CuentaId, periodos[t.CuentaId], None
        while True:
            estado = _estado_tarjeta(t, periodo, por_tarjeta[i], abonos[i],
                                     sum((p.monto for p in pagos[i] if p.es_de(periodo)), _CERO),
                                     {tipo for corte, tipo in cargados[i] if corte == periodo[0]}, corte_pagado)
            if estado.minimo <= 0 or estado.minimo_pendiente > 0:
                break
            corte_pagado, periodo = periodo[0], _periodo_siguiente(t, periodo)  # ya se pagó: el corte siguiente
        estados[i] = estado
    return estados


def _estado_tarjeta(cuenta: Cuenta, periodo: tuple[date, date, date], compras: list, abonos: list[_PagoTarjeta],
                    pagado: Decimal, cargados: set[str], corte_pagado: Optional[date] = None) -> EstadoTarjeta:
    """Calcula el estado de cuenta con lo que ya consultó `estados_cuenta_tarjetas`."""
    corte, fecha_pago, desde = periodo
    unidad = unidad_moneda(cuenta)
    lineas = []
    abonado_a: dict[int, Decimal] = {}
    despues: dict[int, Decimal] = {}  # lo que ya se abonó por adelantado a cortes siguientes
    for a in abonos:
        destino = abonado_a if a.es_de(periodo) else despues if a.es_posterior(periodo) else {}
        destino[a.compra_id] = destino.get(a.compra_id, _CERO) + a.monto
    for c in compras:
        abonado = abonado_a.get(c.CompraTarjetaId, _CERO)
        saldo_corte = Decimal(c.CompraTarjetaSaldo) + abonado + despues.get(c.CompraTarjetaId, _CERO)
        if saldo_corte <= 0:
            continue
        n, valor = int(c.CompraTarjetaCuotas), Decimal(c.CompraTarjetaValorTotal)
        cuota = capital = interes = _CERO
        fecha = _fecha_para_corte(c)
        cortes = cuota_en_corte(fecha, corte, int(cuenta.CuentaDiaCorte))
        if cortes > 0:
            # La cuota en curso sale del capital ya pagado (valor − saldo al corte) / valor de cada cuota.
            valor_cuota = valor / n
            # La holgura cubre el redondeo de las cuotas ya pagadas (10 dólares en 12 cuotas: 0,83 en vez de 0,8333).
            holgura = Decimal("0.001") + min(unidad / 2 * n / valor_cuota, Decimal("0.5"))
            pagadas = int((valor - saldo_corte) / valor_cuota + holgura)
            cuota = min(pagadas + 1, n)
            capital = saldo_corte if cuota >= n or saldo_corte <= valor_cuota else valor_cuota.quantize(unidad)
            if n > 1:
                interes = interes_periodo(saldo_corte, c.CompraTarjetaTasa,
                                          (corte - fecha).days if cortes == 1 else 30, unidad)
        lineas.append(LineaEstadoTarjeta(compra=c, cuota=int(cuota), cuotas=n, saldo_corte=saldo_corte,
                                         capital=capital, interes=interes, abonado=abonado))
    return EstadoTarjeta(
        cuenta=cuenta, corte=corte, fecha_pago=fecha_pago, desde=desde, lineas=lineas,
        cuota_manejo=Decimal(cuenta.CuentaCuotaManejo or 0), pagado=pagado,
        deuda=Decimal(cuenta.CuentaCupoTotal or 0) - Decimal(cuenta.CuentaCupoDisponible or 0),
        intereses_cargados=CARGO_INTERESES in cargados, manejo_cargado=CARGO_MANEJO in cargados,
        n_compras=len(compras), saldo_compras=sum((Decimal(c.CompraTarjetaSaldo or 0) for c in compras), _CERO),
        corte_pagado=corte_pagado,
    )


def mover_compras_de_corte(db: Session, familia_id: int, cuenta_id: int, *, pasar: Iterable[int] = (),
                           devolver: Iterable[int] = (), hoy: Optional[date] = None) -> int:
    """Pasa compras del corte vigente al siguiente (`pasar`) o devuelve a él las que se habían pasado (`devolver`), en
    una transacción. No cambia la fecha de la compra ni su gasto. Devuelve cuántas cambió."""
    cuenta = _get_cuenta(db, familia_id, cuenta_id, solo_activa=True)
    _exigir_gestion_cuenta(cuenta)
    pasar, devolver = set(pasar), set(devolver)
    estado = estado_cuenta_tarjeta(db, familia_id, cuenta_id, hoy)
    lineas = [l for l in estado.lineas if (l.compra.CompraTarjetaId in pasar and l.cuota > 0)
              or (l.compra.CompraTarjetaId in devolver and l.pasada)]
    for l in lineas:
        nombre = l.compra.CompraTarjetaDescripcion
        if l.cuota > 0 and l.abonado > 0:
            raise ServiceError(f"'{nombre}' ya tiene pagos en este corte: no se puede pasar al próximo.")
        con_interes = l.interes > 0 or (l.pasada and l.cuotas > 1 and Decimal(l.compra.CompraTarjetaTasa) > 0)
        if estado.intereses_cargados and con_interes:
            raise ServiceError(f"Los intereses de este corte ya se cargaron e incluyen lo de '{nombre}' o cambiarían "
                               "con ella. Anula ese gasto en Transacciones, cambia la compra de corte y vuelve a "
                               "cargarlos.")
    with _transaccion(db):
        for l in lineas:
            grupo = _grupo_compra(db, l.compra) if cuenta.CuentaGrupoId is not None else [l.compra]
            for compra in grupo:  # también sus copias en la tarjeta compartida
                if l.cuota == 0:
                    compra.aplazada = None
                elif compra.aplazada is not None:
                    compra.aplazada.AplazadaCorte = estado.corte
                else:
                    compra.aplazada = CompraTarjetaAplazada(AplazadaCorte=estado.corte)
    return len(lineas)


def registrar_cargos_tarjeta(db: Session, familia_id: int, cuenta_id: int, *, usuario_id: Optional[int] = None,
                             hoy: Optional[date] = None, confirmar: bool = True) -> list[Movimiento]:
    """Carga a la tarjeta, como Gasto, los intereses y la cuota de manejo del corte vigente (una sola vez
    por corte; si uno se anuló o eliminó, solo ese): aumentan la deuda y consumen cupo."""
    estado = estado_cuenta_tarjeta(db, familia_id, cuenta_id, hoy)
    if estado.cargos_registrados:
        return []
    fecha = min(estado.corte, hoy or reloj.hoy())
    movs = []
    with (_transaccion(db) if confirmar else nullcontext()):
        for monto, tipo, cargado in ((estado.intereses, CARGO_INTERESES, estado.intereses_cargados),
                                     (estado.cuota_manejo, CARGO_MANEJO, estado.manejo_cargado)):
            if monto > 0 and not cargado:
                movs.append(registrar_movimiento(
                    db, familia_id, cuenta_id, "Gasto", monto, fecha, usuario_id=usuario_id, confirmar=False,
                    descripcion=_texto_cargo(tipo, estado.corte)))
        # El último: si se anula el pago de un corte anterior, no se pierden los cargos del ya adelantado.
        estado.cuenta.CuentaUltimoCargoCorte = max(estado.corte, estado.cuenta.CuentaUltimoCargoCorte or estado.corte)
        db.flush()
    return movs


def saldo_compras_tarjeta(db: Session, cuenta_id: int) -> Decimal:
    """Saldo pendiente de las compras activas de una tarjeta."""
    from models import CompraTarjeta

    return Decimal(db.scalar(select(func.coalesce(func.sum(CompraTarjeta.CompraTarjetaSaldo), 0)).where(
        CompraTarjeta.CuentaId == cuenta_id, CompraTarjeta.CompraTarjetaEstado == "A")) or 0)


def cargos_cargados_tarjeta(db: Session, familia_id: int, cuenta_id: int) -> Decimal:
    """Intereses y cuota de manejo del corte vigente ya cargados a la tarjeta (como Gasto) y aún sin pagar.
    0 si no se han cargado o si la tarjeta no tiene días de corte y de pago."""
    try:
        estado = estado_cuenta_tarjeta(db, familia_id, cuenta_id)
    except ServiceError:
        return _CERO
    return estado.cargados_por_pagar


def recalcular_cupo_tarjeta(db: Session, familia_id: int, cuenta_id: int) -> Cuenta:
    """Deja la deuda de la tarjeta igual al saldo pendiente de sus compras registradas más los intereses y
    la cuota de manejo del corte ya cargados y sin pagar (`cargos_cargados_tarjeta`):
    cupo disponible = cupo total − (saldo de las compras + cargos). Sube o baja la deuda según haga falta.
    No registra gastos."""
    from models import CompraTarjeta

    cuenta = _get_cuenta(db, familia_id, cuenta_id, solo_activa=True)
    if cuenta.CuentaTipo != "TCR":
        raise ServiceError("Solo aplica a tarjetas de crédito.")
    _exigir_gestion_cuenta(cuenta)
    esperada = saldo_compras_tarjeta(db, cuenta.CuentaId) + cargos_cargados_tarjeta(db, familia_id, cuenta.CuentaId)
    total = Decimal(cuenta.CuentaCupoTotal or 0)
    deuda = total - Decimal(cuenta.CuentaCupoDisponible or 0)
    if abs(esperada - deuda) < 1:
        raise ServiceError("La deuda de la tarjeta ya es igual al saldo de las compras más los cargos del corte.")
    if esperada > total:
        raise ServiceError(f"El saldo de las compras y los cargos ({fmt_monto(esperada, cuenta.moneda)}) supera el cupo "
                           f"total ({fmt_monto(total, cuenta.moneda)}): corrige el cupo total primero.")
    with _transaccion(db):
        cuenta.CuentaCupoDisponible = (total - esperada).quantize(_Q4)
        # Las compras sin Gasto quedan descontadas del cupo: al anularlas se devuelve su saldo.
        for c in db.scalars(select(CompraTarjeta).where(
                CompraTarjeta.CuentaId == cuenta.CuentaId, CompraTarjeta.CompraTarjetaEstado == "A",
                CompraTarjeta.MovimientoId.is_(None), CompraTarjeta.CompraTarjetaSaldo > 0)):
            c.CompraTarjetaDescontoCupo = True
    return cuenta


def _plan_capital(db: Session, estado: EstadoTarjeta, monto: Decimal) -> dict[int, Decimal]:
    """Reparte `monto` entre las compras: primero el capital pendiente de la cuota de cada una, luego el
    saldo de las más antiguas."""
    plan: dict[int, Decimal] = {}
    restante = monto
    for l in estado.lineas:
        parte = min(restante, l.capital_pendiente)
        if parte > 0:
            plan[l.compra.CompraTarjetaId] = parte
            restante -= parte
    for c in _compras_con_saldo(db, estado.cuenta.CuentaId):
        if restante <= 0:
            break
        parte = min(restante, Decimal(c.CompraTarjetaSaldo) - plan.get(c.CompraTarjetaId, _CERO))
        if parte > 0:
            plan[c.CompraTarjetaId] = plan.get(c.CompraTarjetaId, _CERO) + parte
            restante -= parte
    return plan


def monto_pago_tarjeta(estado: EstadoTarjeta, modo: str, monto=None) -> Decimal:
    if modo == "minimo":
        return estado.minimo_pendiente
    if modo == "total":
        return estado.deuda if estado.total_adelantado else estado.pago_total
    if modo == "otro":
        return _importe(monto, "Monto")
    raise ServiceError("Modalidad de pago inválida: use mínimo, total u otro valor.")


@dataclass
class FilaPagoTarjeta:
    concepto: str
    cuota: str
    capital: Decimal
    interes: Decimal
    por_etiqueta: dict
    manejo: Decimal = _CERO  # cuota de manejo (va en su propia fila)

    @property
    def total(self) -> Decimal:
        return self.capital + self.interes + self.manejo


def _ordenar_etiquetas(repartos: Iterable[dict]) -> list[str]:
    """Etiquetas de varios repartos {etiqueta: monto} en orden de aparición, con 'Sin etiqueta' al final."""
    nombres = list(dict.fromkeys(nombre for r in repartos for nombre in r))
    return [n for n in nombres if n != SIN_ETIQUETA] + ([SIN_ETIQUETA] if SIN_ETIQUETA in nombres else [])


def etiquetas_de_compras(compras: Iterable) -> list[str]:
    """Etiquetas del reparto de esas compras, por nombre, con 'Sin etiqueta' al final si a alguna le queda valor sin
    asignar. Vacío si ninguna tiene etiquetas."""
    repartos = [repartir_por_etiqueta(c, c.CompraTarjetaValorTotal) for c in compras]
    nombres = _ordenar_etiquetas(repartos)
    if all(n == SIN_ETIQUETA for n in nombres):
        return []
    return sorted(nombres, key=lambda n: (n == SIN_ETIQUETA, clave_alfabetica(n)))


def cuotas_por_etiqueta(estado: EstadoTarjeta) -> dict[str, Decimal]:
    """Lo que le toca a cada etiqueta en el corte (capital + intereses de las cuotas). Suma el pago mínimo: la cuota
    de manejo va a 'Sin etiqueta'. No descuenta lo ya pagado y no consulta la BD."""
    repartos = [repartir_por_etiqueta(l.compra, l.total, unidad_moneda(estado.cuenta)) for l in estado.lineas]
    if estado.cuota_manejo > 0:
        repartos.append({SIN_ETIQUETA: estado.cuota_manejo})
    return {e: sum((r.get(e, _CERO) for r in repartos), _CERO) for e in _ordenar_etiquetas(repartos)}


def reparto_pago_tarjeta(db: Session, estado: EstadoTarjeta, modo: str, monto=None, *,
                         compras: Optional[list] = None) -> tuple[list, list[str]]:
    """Cómo se distribuye un pago (mínimo, total u otro valor) entre las compras —capital e intereses— y
    entre las etiquetas de cada compra. Devuelve ([FilaPagoTarjeta], etiquetas en orden de aparición).

    La cuota de manejo y los saldos de la tarjeta sin compra asociada van a 'Sin etiqueta'. `compras`: las de la
    tarjeta (`listar_compras_tarjeta`), si ya se cargaron, para no consultarlas otra vez."""
    importe = monto_pago_tarjeta(estado, modo, monto)
    unidad = unidad_moneda(estado.cuenta)
    filas: list[FilaPagoTarjeta] = []
    if importe <= 0:
        return filas, []
    con_saldo = (_compras_con_saldo(db, estado.cuenta.CuentaId) if compras is None else
                 sorted((c for c in compras if c.CompraTarjetaEstado == "A" and Decimal(c.CompraTarjetaSaldo) > 0),
                        key=lambda c: (c.CompraTarjetaFecha, c.CompraTarjetaId)))
    # Cargos (intereses por compra + cuota de manejo) aún no cubiertos por pagos del periodo.
    cargos_pend = _CERO if modo == "total" and estado.total_adelantado else estado.cargos_por_pagar
    factor = cargos_pend / estado.cargos if estado.cargos > 0 else _CERO
    interes_pend = {l.compra.CompraTarjetaId: (l.interes * factor).quantize(unidad) for l in estado.lineas}
    manejo_pend = max(cargos_pend - sum(interes_pend.values(), _CERO), _CERO)
    if modo == "minimo":
        capital = {l.compra.CompraTarjetaId: l.capital_pendiente for l in estado.lineas}
    elif modo == "total":
        capital = {c.CompraTarjetaId: Decimal(c.CompraTarjetaSaldo) for c in con_saldo}
    else:  # otro valor: primero los cargos (intereses de cada compra y cuota de manejo), luego el capital
        restante = importe
        for cid, valor in list(interes_pend.items()):
            interes_pend[cid] = min(valor, restante)
            restante -= interes_pend[cid]
        manejo_pend = min(manejo_pend, restante)
        restante -= manejo_pend
        capital = _plan_capital(db, estado, restante)
    detalle = {l.compra.CompraTarjetaId: (l.compra, l.texto_cuota) for l in estado.lineas}
    for c in con_saldo:
        detalle.setdefault(c.CompraTarjetaId, (c, "—"))
    for cid, (compra, cuota) in detalle.items():
        cap, inte = capital.get(cid, _CERO), interes_pend.get(cid, _CERO)
        if cap + inte > 0:
            filas.append(FilaPagoTarjeta(compra.CompraTarjetaDescripcion, cuota, cap, inte,
                                         repartir_por_etiqueta(compra, cap + inte, unidad)))
    if manejo_pend > 0:
        filas.append(FilaPagoTarjeta("Cuota de manejo", "—", _CERO, _CERO, {SIN_ETIQUETA: manejo_pend},
                                     manejo=manejo_pend))
    otros = importe - sum((f.total for f in filas), _CERO)
    if otros > 0:  # p. ej. intereses ya cargados o compras sin detallar en el pago total
        filas.append(FilaPagoTarjeta("Otros saldos de la tarjeta", "—", otros, _CERO, {SIN_ETIQUETA: otros}))
    return filas, _ordenar_etiquetas(f.por_etiqueta for f in filas)


def pagar_tarjeta(db: Session, familia_id: int, tarjeta_id: int, origen_id: Optional[int], modo: str = "minimo",
                  monto=None, fecha=None, *, usuario_id: Optional[int] = None, descripcion: str = "",
                  hoy: Optional[date] = None, monto_origen=None) -> Transferencia | Movimiento:
    """Paga la tarjeta desde `origen_id` en una transacción: carga los intereses y la cuota de manejo del
    corte (si aún no se cargaron) y transfiere el pago. Con `origen_id=None` se pagó desde una cuenta que no está en
    la app: queda como un Ingreso en la tarjeta que no suma en los ingresos del mes. Anota el corte que se paga
    (`PagoTarjetaCorte`): al cubrirse, el estado de cuenta pasa al siguiente.

    El importe del pago está en la moneda de la tarjeta. Si `origen_id` tiene otra moneda, `monto_origen`
    (obligatorio) es lo que sale de esa cuenta en su moneda.

    - `minimo`: lo que falta del pago mínimo; abona a cada compra exactamente el capital de su cuota.
    - `total`: toda la deuda (compras y cargos); deja las compras en cero. Si el corte anterior ya se pagó, no incluye
      los cargos del siguiente, que aún no se cobran (`total_adelantado`), y cuenta para el ya pagado.
    - `otro`: `monto` libre; cubre primero los cargos y luego el capital de las cuotas y las compras más antiguas.
    """
    estado = estado_cuenta_tarjeta(db, familia_id, tarjeta_id, hoy)
    importe = monto_pago_tarjeta(estado, modo, monto)
    if importe <= 0:
        raise ServiceError("No hay saldo pendiente por pagar en este estado de cuenta."
                           if modo != "otro" else "El monto debe ser mayor que cero.")
    adelantado = modo == "total" and estado.total_adelantado
    if importe > estado.pago_total:
        moneda = estado.cuenta.moneda
        texto = (f"El pago ({fmt_monto(importe, moneda)}) supera la deuda registrada de '{estado.cuenta.CuentaNombre}' "
                 f"({fmt_monto(estado.pago_total, moneda)})")
        if estado.saldo_compras + estado.cargados_por_pagar > estado.deuda:  # el cupo no refleja las compras
            raise ServiceError(f"{texto}: hay compras cuyo saldo no está descontado del cupo disponible. "
                               "Usa 'Recalcular cupo' en Tarjetas o ajusta el cupo disponible de la tarjeta.")
        raise ServiceError(f"{texto}. Escribe un valor menor o elige 'Pago total'.")
    if modo == "total":
        plan, a_compras = None, None
    else:
        a_compras = (sum((l.capital_pendiente for l in estado.lineas), _CERO) if modo == "minimo"
                     else max(importe - estado.cargos_por_pagar, _CERO))
        plan = _plan_capital(db, estado, a_compras)
        a_compras = sum(plan.values(), _CERO)
    texto = descripcion or f"{MODOS_PAGO_TARJETA[modo]} · corte {estado.corte.strftime('%d/%m/%Y')}"
    origen = _get_cuenta(db, familia_id, origen_id, solo_activa=True) if origen_id is not None else None
    if origen is not None and origen.MonedaId != estado.cuenta.MonedaId:
        if monto_origen in (None, ""):
            raise ServiceError(f"'{origen.CuentaNombre}' está en {codigo_moneda(origen)} y la tarjeta en "
                               f"{codigo_moneda(estado.cuenta)}: indica cuánto sale de la cuenta de origen.")
        sale, llega = monto_origen, importe
    else:
        sale, llega = importe, None
    with _transaccion(db):
        if not adelantado:
            registrar_cargos_tarjeta(db, familia_id, tarjeta_id, usuario_id=usuario_id, hoy=hoy, confirmar=False)
        marca = PagoTarjetaCorte(PagoTarjetaCorteFecha=estado.corte_pagado if adelantado else estado.corte)
        if origen is None:
            pago = registrar_movimiento(db, familia_id, tarjeta_id, "Ingreso", importe, fecha, usuario_id=usuario_id,
                                        descripcion=f"{texto} · desde otra cuenta", confirmar=False,
                                        aplicar_a_compras=False)
            _aplicar_pago_a_compras(db, estado.cuenta, importe, movimiento_id=pago.MovimientoId, plan_compras=plan)
            marca.MovimientoId = pago.MovimientoId
        else:
            pago = registrar_transferencia(
                db, origen_id, tarjeta_id, sale, fecha, usuario_id, texto, familia_id=familia_id,
                plan_compras=plan, monto_a_compras=a_compras, confirmar=False, monto_destino=llega)
            marca.TransferenciaId = pago.TransferenciaId
        db.add(marca)
    return pago


# ---------------------------------------------------------------------------
# Finanzas: Presupuestos
# ---------------------------------------------------------------------------
def _mes_valido(anio, mes) -> tuple[int, int]:
    periodo_mes(anio, mes)
    return int(anio), int(mes)


def guardar_presupuesto(
    db: Session,
    subcategoria_id: int,
    anio: int,
    mes: int,
    monto,
    moneda_id: int = DEFAULT_MONEDA_ID,
    familia_id: Optional[int] = None,
) -> Presupuesto:
    """Crea o actualiza el tope de gasto del mes para una subcategoría de Gasto.

    La familia se toma de la subcategoría (o de `familia_id` si se indica, validando que le pertenezca).
    """
    anio, mes = _mes_valido(anio, mes)
    importe = _dec(monto, "Monto presupuestado").quantize(_Q4)
    sub = db.scalars(
        select(SubCategoria).options(selectinload(SubCategoria.categoria))
        .where(SubCategoria.SubCategoriaId == subcategoria_id)
    ).first()
    if sub is None or (familia_id is not None and sub.categoria.FamiliaId != familia_id):
        raise ServiceError("La subcategoría no existe en esta familia.")
    if sub.categoria.TipoMovimientoId != TIPO_MOVIMIENTO_GASTO_ID:
        raise ServiceError("Solo se pueden presupuestar subcategorías de gasto.")
    with _transaccion(db):
        pres = _fijar_tope(db, sub, anio, mes, importe, moneda_id)
    return pres


def _fijar_tope(db: Session, sub: SubCategoria, anio: int, mes: int, importe: Decimal,
                moneda_id: int = DEFAULT_MONEDA_ID) -> Presupuesto:
    """Crea o actualiza el tope del mes de `sub` (dentro de una transacción; no confirma)."""
    fam = sub.categoria.FamiliaId
    pres = db.scalars(
        select(Presupuesto).where(Presupuesto.FamiliaId == fam, Presupuesto.SubCategoriaId == sub.SubCategoriaId,
                                  Presupuesto.PresupuestoAnio == anio, Presupuesto.PresupuestoMes == mes)
    ).first()
    if pres is None:
        pres = Presupuesto(FamiliaId=fam, CategoriaId=sub.CategoriaId, SubCategoriaId=sub.SubCategoriaId,
                           PresupuestoAnio=anio, PresupuestoMes=mes)
        db.add(pres)
    pres.CategoriaId = sub.CategoriaId
    pres.MonedaId = moneda_id
    pres.PresupuestoMonto = importe
    pres.PresupuestoEstado = "A"
    db.flush()
    return pres


def _sub_gasto_activa(sub: SubCategoria) -> SubCategoria:
    if sub.categoria.TipoMovimientoId != TIPO_MOVIMIENTO_GASTO_ID:
        raise ServiceError("Solo se pueden presupuestar subcategorías de gasto.")
    if sub.SubCategoriaEstado != "A" or sub.categoria.CategoriaEstado != "A":
        raise ServiceError(f"La subcategoría '{sub.SubCategoriaNombre}' está inactiva.")
    return sub


def _categoria_de_tipo(db: Session, familia_id: int, categoria, tipo_id: int = TIPO_MOVIMIENTO_GASTO_ID) -> Categoria:
    """La categoría activa de ese tipo (gasto o ingreso) con ese id, o con ese nombre (sin distinguir mayúsculas); si
    es un nombre que no existe, la crea (dentro de una transacción)."""
    if isinstance(categoria, int):
        cat = _get_categoria(db, familia_id, categoria)
        if cat.TipoMovimientoId != tipo_id or cat.CategoriaEstado != "A":
            raise ServiceError(f"'{cat.CategoriaNombre}' no es una categoría de "
                               f"{NOMBRE_TIPO_MOVIMIENTO[tipo_id].lower()} activa.")
        return cat
    nombre = _texto(categoria, "Categoría", 100, obligatorio=True)
    for cat in db.scalars(select(Categoria).where(
            Categoria.FamiliaId == familia_id, Categoria.TipoMovimientoId == tipo_id,
            Categoria.CategoriaEstado == "A")):
        if cat.CategoriaNombre.casefold() == nombre.casefold():  # casefold: lower() de SQLite no cambia tildes
            return cat
    cat = Categoria(FamiliaId=familia_id, TipoMovimientoId=tipo_id, CategoriaNombre=nombre,
                    CategoriaColor=COLOR_DEFECTO, CategoriaEstado="A")
    db.add(cat)
    db.flush()
    return cat


def crear_clasificacion(db: Session, familia_id: int, tipo, categoria: str,
                        subcategoria: Optional[str] = None) -> tuple[int, Optional[int]]:
    """Desde el formulario de un gasto o ingreso: la categoría con ese nombre (se crea si no existe) y su subcategoría,
    en una transacción. Si ya existían, devuelve esas mismas. En un gasto la subcategoría es obligatoria: es la que
    cuenta en el presupuesto. Devuelve (CategoriaId, SubCategoriaId o None)."""
    tipo_id = _tipo_movimiento(tipo)
    nombre_cat = _texto(categoria, "Categoría", 100, obligatorio=True)
    nombre = _texto(subcategoria, "Subcategoría", 100, obligatorio=tipo_id == TIPO_MOVIMIENTO_GASTO_ID)
    with _transaccion(db):
        cat = _categoria_de_tipo(db, familia_id, nombre_cat, tipo_id)
        sub = None
        if nombre:
            sub = next((s for s in subcategorias_activas(cat)
                        if s.SubCategoriaNombre.casefold() == nombre.casefold()), None)
            if sub is None:
                sub = SubCategoria(CategoriaId=cat.CategoriaId, SubCategoriaNombre=nombre, SubCategoriaEstado="A")
                db.add(sub)
                db.flush()
        ids = cat.CategoriaId, sub.SubCategoriaId if sub is not None else None
    return ids


@dataclass(frozen=True)
class GrupoSugerido:
    """Una categoría de las que se proponen en «Arma tus categorías»."""
    clave: str
    tipo: str  # "Gasto" / "Ingreso"
    nombre: str
    color: str
    subcategorias: tuple[str, ...]
    con_pasillos: bool = False  # cada subcategoría es también un pasillo de la despensa, cargado a ella


GRUPOS_SUGERIDOS = (
    GrupoSugerido("mercado", "Gasto", "Mercado", "#BFA181",
                  ("Carnes", "Frutas y verduras", "Despensa", "Aseo", "Snacks"), con_pasillos=True),
    GrupoSugerido("servicios", "Gasto", "Hogar y servicios", "#0369A1",
                  ("Arriendo", "Administración", "Agua", "Luz", "Gas", "Internet", "Celular")),
    GrupoSugerido("otros", "Gasto", "Otros gastos", "#B45309",
                  ("Transporte", "Salud", "Salidas", "Educación", "Mascotas", "Ropa")),
    GrupoSugerido("ingresos", "Ingreso", "Salario", "#15803D", ()),
)
POCAS_SUBCATEGORIAS = 3  # con menos de estas de gasto, la pantalla Categorías sigue ofreciendo «Armar mis categorías»


def armar_categorias(db: Session, familia_id: int, grupos: list[tuple[GrupoSugerido, str, list[str]]]) -> int:
    """Crea las categorías de «Arma tus categorías» en una transacción: (grupo, nombre elegido, subcategorías). Completa
    lo que ya exista con el mismo nombre, sin duplicarlo ni cambiarlo. Un gasto sin subcategorías o un ingreso sin
    nombre no se crea. En un grupo `con_pasillos`, cada subcategoría queda también como pasillo, salvo que ese pasillo
    ya se cargue a otra. Devuelve cuántas categorías y subcategorías creó."""
    elegidos = []
    for grupo, nombre, subs in grupos:
        largo = 50 if grupo.con_pasillos else 100  # el pasillo admite 50
        unicas: dict[str, str] = {}
        for s in (_texto(x, "Subcategoría", largo) for x in subs):
            if s:
                unicas.setdefault(s.casefold(), s)
        subs = list(unicas.values())
        if (grupo.tipo == "Gasto" and not subs) or (not subs and not (nombre or "").strip()):
            continue
        if not (nombre or "").strip():
            raise ServiceError(f"Escribe el nombre de la categoría de «{', '.join(subs[:2])}…», o quita sus subcategorías.")
        elegidos.append((grupo, _texto(nombre, "Categoría", 100, obligatorio=True), subs))
    if not elegidos:
        raise ServiceError("Deja al menos una categoría con sus subcategorías.")
    creadas = 0
    with _transaccion(db):
        actuales = {(c.TipoMovimientoId, c.CategoriaNombre.casefold()): (c, {s.SubCategoriaNombre.casefold(): s
                                                                          for s in subcategorias_activas(c)})
                    for c in listar_categorias(db, familia_id)}
        pasillos = {clave_pasillo(f.PasilloNombre): f for f in db.scalars(
            select(PasilloSubCategoria).where(PasilloSubCategoria.FamiliaId == familia_id)
            .options(joinedload(PasilloSubCategoria.subcategoria).joinedload(SubCategoria.categoria)))}
        for grupo, nombre, subs in elegidos:
            clave = (_tipo_movimiento(grupo.tipo), nombre.casefold())
            if clave not in actuales:
                cat = Categoria(FamiliaId=familia_id, TipoMovimientoId=clave[0], CategoriaNombre=nombre,
                                CategoriaColor=grupo.color, CategoriaEstado="A")
                db.add(cat)
                actuales[clave] = (cat, {})
                creadas += 1
            cat, propias = actuales[clave]
            for s in subs:
                sub = propias.get(s.casefold())
                if sub is None:
                    sub = propias[s.casefold()] = SubCategoria(categoria=cat, SubCategoriaNombre=s, SubCategoriaEstado="A")
                    db.add(sub)
                    creadas += 1
                if not grupo.con_pasillos:
                    continue
                fila = pasillos.get(clave_pasillo(s))
                if fila is None:
                    fila = pasillos[clave_pasillo(s)] = PasilloSubCategoria(FamiliaId=familia_id, PasilloNombre=s,
                                                                            subcategoria=sub)
                    db.add(fila)
                elif fila.subcategoria.SubCategoriaEstado != "A" or fila.subcategoria.categoria.CategoriaEstado != "A":
                    fila.subcategoria = sub
    return creadas


def definir_presupuesto(db: Session, familia_id: int, anio: int, mes: int, monto, *,
                        subcategoria_id: Optional[int] = None, categoria=None,
                        subcategoria_nueva: Optional[str] = None,
                        pasillos: Optional[list[str]] = None) -> Presupuesto:
    """Tope del mes de una subcategoría de gasto, en una sola transacción.

    - Subcategoría existente: `subcategoria_id`.
    - Nueva: `subcategoria_nueva` dentro de `categoria` (id de una categoría de gasto, o el nombre de una nueva).
    - `pasillos`: lista completa de los pasillos de la despensa que se cargan a esta subcategoría (None = no
      cambiarlos). Un pasillo que estaba en otra subcategoría pasa a esta; los que tenía y no vienen se sueltan.
    """
    anio, mes = _mes_valido(anio, mes)
    importe = _dec(monto, "Monto presupuestado").quantize(_Q4)
    with _transaccion(db):
        if subcategoria_id is not None:
            sub = _sub_gasto_activa(_get_subcategoria(db, familia_id, int(subcategoria_id)))
        else:
            cat = _categoria_de_tipo(db, familia_id, categoria)
            nombre = _texto(subcategoria_nueva, "Subcategoría", 100, obligatorio=True)
            if any(s.SubCategoriaNombre.casefold() == nombre.casefold() for s in subcategorias_activas(cat)):
                raise ServiceError(f"'{cat.CategoriaNombre}' ya tiene la subcategoría '{nombre}'. "
                                   "Elígela en «Existente».")
            sub = SubCategoria(CategoriaId=cat.CategoriaId, SubCategoriaNombre=nombre, SubCategoriaEstado="A")
            sub.categoria = cat
            db.add(sub)
            db.flush()
        pres = _fijar_tope(db, sub, anio, mes, importe)
        if pasillos is not None:
            _fijar_pasillos(db, familia_id, sub, pasillos)
    return pres


def _fijar_pasillos(db: Session, familia_id: int, sub: SubCategoria, pasillos: list[str]) -> None:
    """Deja exactamente `pasillos` cargándose a `sub` (dentro de una transacción). Solo pasillos de
    `listar_pasillos`; los que estaban en otra subcategoría se mueven a esta."""
    existentes = {clave_pasillo(p): p for p in listar_pasillos(db, familia_id)}
    elegidos = set()
    for p in pasillos:
        clave = clave_pasillo(p)
        if clave not in existentes:
            raise ServiceError(f"El pasillo '{p}' ya no existe.")
        elegidos.add(clave)
    filas = {clave_pasillo(f.PasilloNombre): f for f in db.scalars(
        select(PasilloSubCategoria).where(PasilloSubCategoria.FamiliaId == familia_id))}
    for clave in elegidos:
        fila = filas.get(clave)
        if fila is None:
            db.add(PasilloSubCategoria(FamiliaId=familia_id, PasilloNombre=existentes[clave],
                                       SubCategoriaId=sub.SubCategoriaId))
        elif fila.SubCategoriaId != sub.SubCategoriaId:
            fila.SubCategoriaId = sub.SubCategoriaId
    for clave, fila in filas.items():
        if fila.SubCategoriaId == sub.SubCategoriaId and clave not in elegidos:
            db.delete(fila)
    db.flush()


def eliminar_presupuesto(db: Session, familia_id: int, presupuesto_id: int) -> None:
    pres = db.scalars(
        select(Presupuesto).where(Presupuesto.PresupuestoId == presupuesto_id, Presupuesto.FamiliaId == familia_id)
    ).first()
    if pres is None:
        raise ServiceError("El presupuesto no existe.")
    with _transaccion(db):
        db.delete(pres)


@dataclass
class EjecucionPresupuesto:
    presupuesto_id: int
    subcategoria_id: int
    subcategoria_nombre: str
    categoria_nombre: str
    presupuesto: Decimal
    ejecutado: Decimal
    etiqueta_nombre: Optional[str] = None

    @property
    def restante(self) -> Decimal:
        return self.presupuesto - self.ejecutado

    @property
    def porcentaje(self) -> Decimal:
        """Porcentaje ejecutado (0-100+, 2 decimales). Sin presupuesto: 100 si hubo gasto, 0 si no."""
        if self.presupuesto <= 0:
            return Decimal("100.00") if self.ejecutado > 0 else Decimal("0.00")
        return (self.ejecutado * 100 / self.presupuesto).quantize(Decimal("0.01"))


def _consulta_ejecucion(db: Session, familia_id: int, anio: int, mes: int):
    """Una fila por tope del mes. Mismas columnas que `_consulta_sin_presupuesto`, para unirlas."""
    inicio, fin = _rango_mes(db, familia_id, anio, mes)
    por = _partes_movimientos(familia_id, Movimiento.FamiliaId == familia_id, Movimiento.MovimientoEstado == "A",
                     Movimiento.TipoMovimientoId == TIPO_MOVIMIENTO_GASTO_ID, Movimiento.TransferenciaId.is_(None),
                     Movimiento.MovimientoAfectaPresupuesto.is_(True),
                     Movimiento.MovimientoFecha >= inicio, Movimiento.MovimientoFecha < fin)
    gasto = (select(por.c.sub_id, func.sum(por.c.monto).label("total")).where(por.c.sub_id.is_not(None))
             .group_by(por.c.sub_id).subquery())
    return (
        select(Presupuesto.PresupuestoId.label("presupuesto_id"), Presupuesto.SubCategoriaId.label("subcategoria_id"),
               SubCategoria.SubCategoriaNombre.label("subcategoria"), Categoria.CategoriaNombre.label("categoria"),
               Etiqueta.EtiquetaNombre.label("etiqueta"), Presupuesto.PresupuestoMonto.label("tope"),
               gasto.c.total.label("total"), literal(0).label("cantidad"))
        .join(SubCategoria, SubCategoria.SubCategoriaId == Presupuesto.SubCategoriaId)
        .join(Categoria, Categoria.CategoriaId == SubCategoria.CategoriaId)
        .outerjoin(Etiqueta, Etiqueta.EtiquetaId == Categoria.EtiquetaId)
        .outerjoin(gasto, gasto.c.sub_id == Presupuesto.SubCategoriaId)
        .where(Presupuesto.FamiliaId == familia_id, Presupuesto.PresupuestoAnio == anio,
               Presupuesto.PresupuestoMes == mes, Presupuesto.PresupuestoEstado == "A")
    )


def _ejecucion_de_filas(filas) -> list[EjecucionPresupuesto]:
    resultado = [
        EjecucionPresupuesto(f.presupuesto_id, f.subcategoria_id, f.subcategoria, f.categoria, Decimal(f.tope),
                             Decimal(str(f.total or 0)).quantize(_Q4), f.etiqueta)
        for f in filas
    ]
    return sorted(resultado, key=lambda e: (clave_alfabetica(e.etiqueta_nombre or "~"),
                                            clave_alfabetica(e.categoria_nombre),
                                            clave_alfabetica(e.subcategoria_nombre)))


def obtener_ejecucion_presupuesto(db: Session, familia_id: int, anio: int, mes: int) -> list[EjecucionPresupuesto]:
    """Por cada subcategoría presupuestada en el mes: tope, gasto real, saldo restante y % de ejecución.

    El gasto real suma solo `Movimiento` activos de tipo Gasto de esa subcategoría con fecha en el mes
    y `MovimientoAfectaPresupuesto` (las transferencias no cuentan). Si la página ya pidió la de ese mes con
    `ejecucion_y_sin_presupuesto()` en esta sesión, no consulta.
    """
    anio, mes = _mes_valido(anio, mes)
    recordada = _memoria(db).get(("ejecucion", familia_id, anio, mes))
    if recordada is not None:
        return list(recordada)
    return _ejecucion_de_filas(db.execute(_consulta_ejecucion(db, familia_id, anio, mes)).all())


@dataclass
class GastoSinPresupuesto:
    nombre: str  # "Categoría › Subcategoría", o "Sin categoría" si el gasto no tiene subcategoría
    total: Decimal
    cantidad: int


def _consulta_sin_presupuesto(db: Session, familia_id: int, anio: int, mes: int):
    """Una fila por subcategoría con gastos del mes fuera del presupuesto. De las cuentas privadas de otra persona
    solo se ven los gastos que cuentan en un tope: aquí, ninguno."""
    inicio, fin = _rango_mes(db, familia_id, anio, mes)
    por = _partes_movimientos(familia_id, Movimiento.FamiliaId == familia_id, Movimiento.MovimientoEstado == "A",
                     Movimiento.TipoMovimientoId == TIPO_MOVIMIENTO_GASTO_ID, Movimiento.TransferenciaId.is_(None),
                     Movimiento.MovimientoFecha >= inicio, Movimiento.MovimientoFecha < fin,
                     _en_cuenta_visible(familia_id))
    presupuestadas = (
        select(Presupuesto.SubCategoriaId)
        .where(Presupuesto.FamiliaId == familia_id, Presupuesto.PresupuestoAnio == anio,
               Presupuesto.PresupuestoMes == mes, Presupuesto.PresupuestoEstado == "A")
    )
    return (
        select(cast(null(), Integer).label("presupuesto_id"), cast(null(), Integer).label("subcategoria_id"),
               SubCategoria.SubCategoriaNombre.label("subcategoria"), Categoria.CategoriaNombre.label("categoria"),
               cast(null(), Etiqueta.EtiquetaNombre.type).label("etiqueta"),
               cast(null(), Presupuesto.PresupuestoMonto.type).label("tope"),
               func.sum(por.c.monto).label("total"),
               func.count(por.c.mov_id.distinct()).label("cantidad"))
        .select_from(por)
        .outerjoin(SubCategoria, SubCategoria.SubCategoriaId == por.c.sub_id)
        .outerjoin(Categoria, Categoria.CategoriaId == SubCategoria.CategoriaId)
        .where(or_(por.c.sub_id.is_(None), por.c.sub_id.not_in(presupuestadas), por.c.afecta.is_(False)))
        .group_by(Categoria.CategoriaNombre, SubCategoria.SubCategoriaNombre)
    )


def _sin_presupuesto_de_filas(filas) -> list[GastoSinPresupuesto]:
    resultado = [
        GastoSinPresupuesto(f"{f.categoria} › {f.subcategoria}" if f.subcategoria else "Sin categoría",
                            Decimal(str(f.total or 0)).quantize(_Q4), f.cantidad)
        for f in filas
    ]
    return sorted(resultado, key=lambda g: (-g.total, clave_alfabetica(g.nombre)))


def gasto_sin_presupuesto(db: Session, familia_id: int, anio: int, mes: int) -> list[GastoSinPresupuesto]:
    """Gastos activos del mes que no suman a ningún presupuesto: sin subcategoría o de una subcategoría
    sin tope en el mes. Mismo criterio que `totales_mes` (las transferencias no cuentan). Mayor total primero."""
    return _sin_presupuesto_de_filas(
        db.execute(_consulta_sin_presupuesto(db, familia_id, *_mes_valido(anio, mes))).all())


def ejecucion_y_sin_presupuesto(db: Session, familia_id: int, anio: int,
                                mes: int) -> tuple[list[EjecucionPresupuesto], list[GastoSinPresupuesto]]:
    """(`obtener_ejecucion_presupuesto`, `gasto_sin_presupuesto`) del mes en una sola consulta."""
    anio, mes = _mes_valido(anio, mes)
    filas = db.execute(union_all(_consulta_ejecucion(db, familia_id, anio, mes),
                                 _consulta_sin_presupuesto(db, familia_id, anio, mes))).all()
    ejecucion = _ejecucion_de_filas(f for f in filas if f.presupuesto_id is not None)
    _memoria(db)[("ejecucion", familia_id, anio, mes)] = list(ejecucion)
    return ejecucion, _sin_presupuesto_de_filas(f for f in filas if f.presupuesto_id is None)


def copiar_presupuesto_mes(db: Session, familia_id: int, origen_anio: int, origen_mes: int,
                           destino_anio: int, destino_mes: int, sobrescribir: bool = False) -> int:
    """Copia los topes activos de un mes a otro (solo subcategorías activas). Sin `sobrescribir`, conserva
    los que ya existan en el destino. Devuelve cuántos presupuestos se crearon o actualizaron."""
    origen_anio, origen_mes = _mes_valido(origen_anio, origen_mes)
    destino_anio, destino_mes = _mes_valido(destino_anio, destino_mes)
    if (origen_anio, origen_mes) == (destino_anio, destino_mes):
        raise ServiceError("El mes de origen y el de destino son el mismo.")
    origen = list(db.scalars(
        select(Presupuesto)
        .join(SubCategoria, SubCategoria.SubCategoriaId == Presupuesto.SubCategoriaId)
        .join(Categoria, Categoria.CategoriaId == SubCategoria.CategoriaId)
        .where(Presupuesto.FamiliaId == familia_id, Presupuesto.PresupuestoAnio == origen_anio,
               Presupuesto.PresupuestoMes == origen_mes, Presupuesto.PresupuestoEstado == "A",
               SubCategoria.SubCategoriaEstado == "A", Categoria.CategoriaEstado == "A")
    ))
    if not origen:
        raise ServiceError("El mes de origen no tiene presupuesto.")
    destino = {p.SubCategoriaId: p for p in db.scalars(
        select(Presupuesto).where(Presupuesto.FamiliaId == familia_id, Presupuesto.PresupuestoAnio == destino_anio,
                                  Presupuesto.PresupuestoMes == destino_mes)
    )}
    copiados = 0
    with _transaccion(db):
        for p in origen:
            actual = destino.get(p.SubCategoriaId)
            if actual is None:
                db.add(Presupuesto(FamiliaId=familia_id, CategoriaId=p.CategoriaId, SubCategoriaId=p.SubCategoriaId,
                                   MonedaId=p.MonedaId, PresupuestoAnio=destino_anio, PresupuestoMes=destino_mes,
                                   PresupuestoMonto=p.PresupuestoMonto, PresupuestoEstado="A"))
            elif sobrescribir or actual.PresupuestoEstado != "A":
                actual.PresupuestoMonto, actual.PresupuestoEstado = p.PresupuestoMonto, "A"
            else:
                continue
            copiados += 1
    return copiados


# ---------------------------------------------------------------------------
# Créditos y amortización (sistema francés)
# ---------------------------------------------------------------------------
# Mapeo con el esquema: CreditoSaldo = saldo pendiente a capital; CreditoMontoPendiente = Σ (capital + interés +
# seguro) de las cuotas pendientes; CreditoCuotaValor = cuota fija base (capital + interés, sin seguro).
ESTADOS_CREDITO = {"ACT": "Activo", "PAG": "Pagado"}
ESTADOS_CUOTA = {"P": "Pendiente", "C": "Pagada"}
TIPOS_TASA_CREDITO = {"EA": "E.A. (efectiva anual)", "MV": "M.V. (mes vencido)"}
MODOS_ABONO_CREDITO = {"cuota": "Reducir el valor de la cuota (mismo plazo)", "plazo": "Reducir el número de cuotas"}
MAX_PLAZO_CREDITO = 600  # 50 años
TASA_EA_MAX_CREDITO = Decimal("1000")
_Q2 = Decimal("0.01")


def tasa_mensual_credito(tasa_interes, tipo_tasa: str) -> Decimal:
    """Tasa mensual efectiva como fracción: E.A. → (1 + EA)^(1/12) − 1; M.V. → MV / 100."""
    tasa = _dec(tasa_interes if tasa_interes is not None else 0, "Tasa de interés")
    tipo = (tipo_tasa or "").strip().upper()
    if tipo not in TIPOS_TASA_CREDITO:
        raise ServiceError("Tipo de tasa inválido: use 'EA' o 'MV'.")
    if tipo == "EA":
        if tasa > TASA_EA_MAX_CREDITO:
            raise ServiceError(f"La tasa E.A. no puede superar {TASA_EA_MAX_CREDITO} %.")
        return Decimal(str((1 + float(tasa) / 100) ** (1 / 12) - 1)) if tasa > 0 else _CERO
    tasa_mv = tasa / 100
    if ((1 + tasa_mv) ** 12 - 1) * 100 > TASA_EA_MAX_CREDITO:
        raise ServiceError(f"La tasa M.V. equivale a más de {TASA_EA_MAX_CREDITO} % E.A.")
    return tasa_mv


def cuota_fija_credito(saldo, tasa_mv: Decimal, meses: int) -> Decimal:
    """Cuota fija (capital + interés): S·i / (1 − (1+i)^−n); sin interés, S / n. `tasa_mv` es fracción."""
    saldo = Decimal(str(saldo))
    if meses <= 0:
        raise ServiceError("No quedan meses por pagar.")
    if tasa_mv > 0:
        return (saldo * (tasa_mv / (1 - (1 + tasa_mv) ** (-meses)))).quantize(_Q2)
    return (saldo / meses).quantize(_Q2)


def meses_para_saldar(saldo, tasa_mv: Decimal, cuota) -> Optional[int]:
    """Cuotas necesarias para saldar `saldo` con una cuota fija dada (None si no cubre los intereses)."""
    import math

    saldo, cuota, i = float(saldo), float(cuota), float(tasa_mv)
    if cuota <= 0 or saldo <= 0:
        return None if saldo > 0 else 0
    if i == 0:
        return math.ceil(saldo / cuota)
    if cuota <= saldo * i:
        return None
    return math.ceil(-math.log(1 - saldo * i / cuota) / math.log(1 + i) - 1e-9)


def _generar_cuotas_credito(credito, saldo: Decimal, tasa_mv: Decimal, cuota_base: Decimal, numero_inicial: int,
                            primera_fecha: date, dia_pago: int, seguro: Decimal,
                            n_cuotas: Optional[int] = None) -> list:
    """Cuotas pendientes desde `numero_inicial`. Con `n_cuotas` genera exactamente ese número (la última cierra
    el saldo); sin él, mantiene `cuota_base` y genera las necesarias hasta llevar el saldo a 0."""
    from models import CreditoCuota

    cuotas, k = [], 0
    while saldo > 0:
        if k >= MAX_PLAZO_CREDITO:
            raise ServiceError("El plan de pagos supera el plazo máximo permitido.")
        interes = (saldo * tasa_mv).quantize(_Q2)
        capital = cuota_base - interes
        if capital >= saldo or (n_cuotas is not None and k == n_cuotas - 1):
            capital = saldo  # última cuota: el saldo cierra exactamente en 0
        elif capital <= 0:
            raise ServiceError("La cuota no alcanza a cubrir los intereses del crédito.")
        saldo -= capital
        fecha = primera_fecha if k == 0 else _corte_desplazado(primera_fecha, dia_pago, k)
        cuota = CreditoCuota(CreditoCuotaNumero=numero_inicial + k, CreditoCuotaFechaVence=fecha,
                             CreditoCuotaCapital=capital, CreditoCuotaInteres=interes, CreditoCuotaSeguro=seguro,
                             CreditoCuotaValor=capital + interes + seguro, CreditoCuotaSaldo=saldo,
                             CreditoCuotaEstado="P")
        credito.cuotas.append(cuota)
        cuotas.append(cuota)
        k += 1
    return cuotas


def total_cuota_credito(cuota) -> Decimal:
    return (Decimal(cuota.CreditoCuotaCapital) + Decimal(cuota.CreditoCuotaInteres)
            + Decimal(cuota.CreditoCuotaSeguro or 0))


def cuotas_pendientes_credito(credito) -> list:
    return sorted((c for c in credito.cuotas if c.CreditoCuotaEstado == "P"), key=lambda c: c.CreditoCuotaNumero)


def proxima_cuota_credito(credito):
    pendientes = cuotas_pendientes_credito(credito)
    return pendientes[0] if pendientes else None


def _monto_pendiente_credito(credito) -> Decimal:
    return sum((total_cuota_credito(c) for c in cuotas_pendientes_credito(credito)), _CERO)


def _get_credito(db: Session, familia_id: int, credito_id: int):
    from models import Credito

    credito = db.scalars(
        select(Credito).options(selectinload(Credito.cuotas))
        .where(Credito.CreditoId == credito_id, Credito.FamiliaId == familia_id)
    ).first()
    if credito is None:
        raise ServiceError("El crédito no existe.")
    if credito.cuenta is not None:
        _exigir_gestion_cuenta(credito.cuenta)
    return credito


def pagos_registrados_credito(credito) -> list:
    """Cuotas pagadas desde la app (tienen un gasto en Transacciones); no incluye las históricas."""
    return [c for c in credito.cuotas if c.MovimientoId is not None]


def eliminar_credito(db: Session, familia_id: int, credito_id: int, anular_pagos: bool = False) -> int:
    """Borra un crédito (activo o pagado) con su tabla de cuotas, en una transacción. Devuelve los pagos anulados.

    Los gastos de las cuotas pagadas siguen en Transacciones, ya sin crédito, y desde allí se pueden anular. Con
    `anular_pagos` se anulan aquí y el dinero vuelve a sus cuentas. Los abonos a capital no quedan enlazados al
    crédito: siempre se anulan desde Transacciones."""
    credito = _get_credito(db, familia_id, credito_id)
    pagos = [c.MovimientoId for c in pagos_registrados_credito(credito)]
    with _transaccion(db):
        db.delete(credito)  # cascade elimina sus cuotas
        db.flush()  # antes de anular: mientras una cuota lo use, el movimiento pertenece al crédito
        if anular_pagos:
            for movimiento_id in pagos:
                _anular_movimiento(db, obtener_movimiento(db, familia_id, movimiento_id))
    return len(pagos) if anular_pagos else 0


def _cuenta_credito(db: Session, familia_id: int, cuenta_id) -> Optional[Cuenta]:
    """Cuenta asociada al crédito (opcional, informativa: de donde suelen salir las cuotas). Una cuenta privada
    solo la asocia su titular, y con ella el crédito queda oculto para los demás."""
    if cuenta_id in (None, "", 0):
        return None
    cuenta = _get_cuenta(db, familia_id, int(cuenta_id), solo_activa=True)
    _exigir_gestion_cuenta(cuenta)
    return cuenta


def obtener_credito(db: Session, familia_id: int, credito_id: int):
    return _get_credito(db, familia_id, credito_id)


def listar_creditos(db: Session, familia_id: int, incluir_pagados: bool = False) -> list:
    """Créditos de la familia con sus cuotas cargadas (activos primero). No incluye los asociados a cuentas
    privadas de otra persona. La lista con los pagados se recuerda en la sesión: la ventana que abre la página toma de
    ahí su crédito sin consultar."""
    from models import Credito

    memoria, clave = _memoria(db), ("creditos", familia_id, _sesion_activa and _sesion_activa())
    if clave in memoria:
        return [c for c in memoria[clave] if incluir_pagados or c.CreditoEstado == "ACT"]
    q = (select(Credito).options(selectinload(Credito.cuotas),
                                 joinedload(Credito.cuenta).joinedload(Cuenta.padre))
         .where(Credito.FamiliaId == familia_id)
         .order_by(case((Credito.CreditoEstado == "ACT", 0), else_=1), Credito.CreditoNombre)
         .execution_options(populate_existing=True))
    if not incluir_pagados:
        q = q.where(Credito.CreditoEstado == "ACT")
    creditos = [c for c in db.scalars(q) if c.cuenta is None or saldo_visible(c.cuenta)]
    if incluir_pagados:
        memoria[clave] = list(creditos)
    return creditos


def crear_credito(
    db: Session,
    familia_id: int,
    nombre: str,
    entidad: Optional[str],
    monto_original,
    saldo_actual=None,
    tasa_interes=0,
    tipo_tasa: str = "EA",
    plazo_meses: int = 12,
    cuotas_pagadas_previas: int = 0,
    seguro_mensual=0,
    dia_pago: Optional[int] = None,
    fecha_proxima_cuota=None,
    usuario_id: Optional[int] = None,
    *,
    cuenta_id: Optional[int] = None,
    fecha_desembolso=None,
    cuota_fija=None,
    numero: Optional[str] = None,
    reconstruir_historia: bool = True,
    seguro_vida=None,
    seguro_inmueble=None,
    seguro_otros=None,
):
    """Registra un crédito (nuevo o ya iniciado) y genera su tabla de amortización pendiente.

    - La tasa se convierte a mensual efectiva (E.A. → (1+EA)^(1/12) − 1; M.V. → MV/100).
    - La cuota fija (sistema francés) se calcula sobre `saldo_actual` y los meses restantes
      (`plazo_meses − cuotas_pagadas_previas`); se generan las cuotas desde `cuotas_pagadas_previas + 1`
      hasta `plazo_meses`, la última ajustada para cerrar el saldo en 0.
    - `cuota_fija` (opcional): cuota sin seguros que cobra el banco según el extracto. Se respeta tal cual;
      si con ella el saldo se cancela antes del plazo (p. ej. por abonos o subsidios a capital), la tabla
      termina antes y `CreditoPlazoMeses` queda con el plazo proyectado (`CreditoPlazoOriginal` guarda el pactado).
    - Con `reconstruir_historia`, las `cuotas_pagadas_previas` se agregan como pagadas (estimadas con el plan
      original desde `fecha_desembolso`), para ver la amortización completa.
    - `CreditoMontoPendiente` = Σ (capital + interés + seguro) de las cuotas pendientes.
    - `seguro_vida`, `seguro_inmueble` y `seguro_otros` (opcionales): desglose del seguro mensual; si se indica
      alguno, `seguro_mensual` es su suma.
    """
    from models import Credito

    nombre = _texto(nombre, "Nombre del crédito", 100, obligatorio=True)
    entidad = _texto(entidad, "Entidad", 100)
    monto = _dec(monto_original, "Monto original", estricto=True).quantize(_Q2)
    saldo = monto if saldo_actual in (None, "") else _dec(saldo_actual, "Saldo actual", estricto=True).quantize(_Q2)
    if saldo > monto:
        raise ServiceError("El saldo actual no puede superar el monto original.")
    try:
        plazo, previas = int(plazo_meses), int(cuotas_pagadas_previas or 0)
    except (TypeError, ValueError):
        raise ServiceError("El plazo y las cuotas pagadas deben ser números enteros.") from None
    if not 1 <= plazo <= MAX_PLAZO_CREDITO:
        raise ServiceError(f"El plazo debe estar entre 1 y {MAX_PLAZO_CREDITO} meses.")
    if not 0 <= previas < plazo:
        raise ServiceError("Las cuotas pagadas previamente deben ser menores que el plazo.")
    tipo = (tipo_tasa or "").strip().upper()
    tasa_mv = tasa_mensual_credito(tasa_interes, tipo)
    tasa = _dec(tasa_interes if tasa_interes is not None else 0, "Tasa de interés")
    desglose = None
    if any(v is not None for v in (seguro_vida, seguro_inmueble, seguro_otros)):
        desglose = [_dec(v or 0, campo).quantize(_Q2) for v, campo in (
            (seguro_vida, "Seguro de vida"), (seguro_inmueble, "Seguro inmueble"), (seguro_otros, "Otros cargos"))]
        seguro = sum(desglose, _CERO)
    else:
        seguro = _dec(seguro_mensual or 0, "Seguro mensual").quantize(_Q2)
    primera = _fecha(fecha_proxima_cuota) if fecha_proxima_cuota else reloj.hoy()
    dia = _dia_mes(dia_pago if dia_pago is not None else primera.day, "Día de pago")
    cuenta_id = c.CuentaId if (c := _cuenta_credito(db, familia_id, cuenta_id)) else None
    meses_restantes = plazo - previas
    cuota_base = (cuota_fija_credito(saldo, tasa_mv, meses_restantes) if cuota_fija in (None, "", 0)
                  else _dec(cuota_fija, "Cuota fija", estricto=True).quantize(_Q2))
    desembolso = (_fecha(fecha_desembolso) if fecha_desembolso
                  else _corte_desplazado(primera, dia, -(previas + 1)))
    credito = Credito(
        FamiliaId=familia_id, CuentaId=cuenta_id, MonedaId=DEFAULT_MONEDA_ID, CreditoNombre=nombre,
        CreditoEntidad=entidad, CreditoNumero=_texto(numero, "Número de crédito", 50), CreditoMonto=monto,
        CreditoTasaEA=(tasa if tipo == "EA" else tasa_mv_a_ea(tasa)).quantize(_Q4),
        CreditoTipoTasa=tipo, CreditoTasaMV=(tasa_mv * 100).quantize(Decimal("0.00000001")),
        CreditoPlazoMeses=plazo, CreditoFechaDesembolso=desembolso, CreditoCuotaValor=cuota_base,
        CreditoSeguro=seguro, CreditoDiaPago=dia, CreditoSaldo=saldo, CreditoMontoPendiente=_CERO,
        CreditoEstado="ACT", CreditoUsuCrea=usuario_id,
    )
    if desglose:
        credito.CreditoSeguroVida, credito.CreditoSeguroInmueble, credito.CreditoSeguroOtros = desglose
    with _transaccion(db):
        db.add(credito)
        cuotas = _generar_cuotas_credito(credito, saldo, tasa_mv, cuota_base, previas + 1, primera, dia, seguro,
                                         n_cuotas=meses_restantes)
        credito.CreditoPlazoMeses = cuotas[-1].CreditoCuotaNumero
        credito.CreditoPlazoOriginal = plazo
        # La cuota original: la del banco si se indicó (cuota constante desde el desembolso) o la del plan francés.
        credito.CreditoCuotaOriginal = (cuota_base if cuota_fija not in (None, "", 0)
                                        else cuota_fija_credito(monto, tasa_mv, plazo))
        if previas and reconstruir_historia:
            _agregar_cuotas_historicas(credito, previas, saldo_objetivo=saldo)
        credito.CreditoMontoPendiente = _monto_pendiente_credito(credito)
        db.flush()
    return credito


def _simular_historia(monto: Decimal, tasa_mv: Decimal, cuota_base: Decimal, n: int,
                      abono: Decimal) -> list[tuple[Decimal, Decimal, Decimal, Decimal]]:
    """Plan original de n cuotas con un abono extra fijo cada mes: [(capital, interés, abono, saldo)]."""
    saldo, filas = monto, []
    for _ in range(n):
        interes = (saldo * tasa_mv).quantize(_Q2)
        capital = min(max(cuota_base - interes, _CERO), saldo)
        extra = min(abono, saldo - capital)
        saldo -= capital + extra
        filas.append((capital, interes, extra, saldo))
    return filas


def _abono_mensual_para_saldo(monto: Decimal, tasa_mv: Decimal, cuota_base: Decimal, n: int,
                              saldo_objetivo: Decimal) -> Decimal:
    """Abono extra igual en cada una de las n cuotas para que el saldo tras la última sea `saldo_objetivo`
    (bisección: los intereses bajan a medida que se abona)."""
    bajo, alto = _CERO, max(monto - saldo_objetivo, _CERO)
    for _ in range(80):
        medio = (bajo + alto) / 2
        if _simular_historia(monto, tasa_mv, cuota_base, n, medio)[-1][3] > saldo_objetivo:
            bajo = medio
        else:
            alto = medio
    return bajo.quantize(_Q2)


def _agregar_cuotas_historicas(credito, hasta_numero: int, saldo_objetivo: Optional[Decimal] = None) -> list:
    """Reconstruye como pagadas (sin movimiento) las cuotas 1..`hasta_numero` con el plan original: desde el monto
    desembolsado, con la cuota original y la tasa del crédito, venciendo mes a mes desde el desembolso.

    Si con ese plan el saldo teórico queda por encima de `saldo_objetivo` (el saldo real con que sigue el crédito),
    la diferencia se reparte como abono extra igual en cada cuota (abonos y subsidios del periodo), recalculando los
    intereses; la última cuota ajusta los centavos para cerrar exactamente en `saldo_objetivo`.
    """
    from models import CreditoCuota

    tasa_mv = _tasa_mv_guardada(credito)
    cuota_base = Decimal(credito.CreditoCuotaOriginal or credito.CreditoCuotaValor)
    seguro = Decimal(credito.CreditoSeguro or 0)
    dia = credito.CreditoDiaPago or credito.CreditoFechaDesembolso.day
    monto = Decimal(credito.CreditoMonto)
    filas = _simular_historia(monto, tasa_mv, cuota_base, hasta_numero, _CERO)
    if saldo_objetivo is not None and filas[-1][3] > saldo_objetivo:
        abono = _abono_mensual_para_saldo(monto, tasa_mv, cuota_base, hasta_numero, saldo_objetivo)
        filas = _simular_historia(monto, tasa_mv, cuota_base, hasta_numero, abono)
        capital, interes, extra, saldo = filas[-1]
        filas[-1] = (capital, interes, extra + saldo - saldo_objetivo, saldo_objetivo)
    elif saldo_objetivo is not None and filas[-1][3] < saldo_objetivo:
        # El saldo real es mayor que el teórico: las últimas cuotas abonaron menos a capital (más a intereses).
        faltante = saldo_objetivo - filas[-1][3]
        for k in range(len(filas) - 1, -1, -1):
            if faltante <= 0:
                break
            capital, interes, extra, saldo = filas[k]
            mover = min(faltante, capital)
            filas[k] = (capital - mover, interes + mover, extra, saldo)
            faltante -= mover
        saldo = Decimal(credito.CreditoMonto)
        for k, (capital, interes, extra, _) in enumerate(filas):
            saldo -= capital + extra
            filas[k] = (capital, interes, extra, saldo)
    nuevas = []
    for n, (capital, interes, extra, saldo) in enumerate(filas, start=1):
        vence = _corte_desplazado(credito.CreditoFechaDesembolso, dia, n)
        total = capital + interes + seguro
        cuota = CreditoCuota(CreditoCuotaNumero=n, CreditoCuotaFechaVence=vence, CreditoCuotaCapital=capital,
                             CreditoCuotaInteres=interes, CreditoCuotaSeguro=seguro, CreditoCuotaValor=total,
                             CreditoCuotaAbono=extra, CreditoCuotaSaldo=saldo, CreditoCuotaFechaPago=vence,
                             CreditoCuotaPagada=total, CreditoCuotaEstado="C")
        credito.cuotas.append(cuota)
        nuevas.append(cuota)
    return nuevas


def es_cuota_historica(cuota) -> bool:
    """Cuota pagada fuera de la app (reconstruida): pagada y sin movimiento asociado."""
    return cuota.CreditoCuotaEstado == "C" and cuota.MovimientoId is None


def reconstruir_cuotas_historicas(db: Session, familia_id: int, credito_id: int, *, plazo_original=None,
                                  cuota_original=None):
    """(Re)construye como pagadas las cuotas anteriores a la primera registrada en la app, con el plan original.

    Las cuotas históricas que ya existan se reemplazan. La diferencia con el saldo real con que sigue el crédito se
    reparte como abono extra en esas cuotas. `plazo_original` y `cuota_original` (sin seguros) se guardan si se
    indican; si no, se conservan los del crédito o se calcula la cuota francesa sobre el monto desembolsado.
    """
    credito = _get_credito(db, familia_id, credito_id)
    siguientes = sorted((c for c in credito.cuotas if not es_cuota_historica(c)), key=lambda c: c.CreditoCuotaNumero)
    primera = siguientes[0] if siguientes else None
    if primera is None or primera.CreditoCuotaNumero <= 1:
        raise ServiceError("El crédito no tiene cuotas anteriores por reconstruir.")
    # Saldo real con que arranca la primera cuota registrada en la app.
    saldo_objetivo = (Decimal(primera.CreditoCuotaSaldo) + Decimal(primera.CreditoCuotaCapital)
                      + Decimal(primera.CreditoCuotaAbono or 0))
    with _transaccion(db):
        # Solo las históricas iniciales; las marcadas después por un extracto (pagadas fuera de la app) se quedan.
        for c in [c for c in credito.cuotas
                  if es_cuota_historica(c) and c.CreditoCuotaNumero < primera.CreditoCuotaNumero]:
            credito.cuotas.remove(c)
        db.flush()
        if plazo_original is not None:
            plazo = int(plazo_original)
            if not 1 <= plazo <= MAX_PLAZO_CREDITO:
                raise ServiceError(f"El plazo original debe estar entre 1 y {MAX_PLAZO_CREDITO} meses.")
            credito.CreditoPlazoOriginal = plazo
        if cuota_original not in (None, "", 0):
            credito.CreditoCuotaOriginal = _dec(cuota_original, "Cuota original", estricto=True).quantize(_Q2)
        elif credito.CreditoCuotaOriginal is None:
            credito.CreditoCuotaOriginal = cuota_fija_credito(
                credito.CreditoMonto, _tasa_mv_guardada(credito),
                int(credito.CreditoPlazoOriginal or credito.CreditoPlazoMeses))
        nuevas = _agregar_cuotas_historicas(credito, primera.CreditoCuotaNumero - 1, saldo_objetivo=saldo_objetivo)
        db.flush()
    return nuevas


@dataclass
class IndicadoresCredito:
    plazo_original: int
    plazo_proyectado: int
    cuotas_ahorradas: int
    cuotas_pendientes: int
    fecha_fin: Optional[date]
    costo_esperado: Decimal       # intereses + seguros del plan original (plazo original × cuota original)
    costo_real: Decimal           # intereses + seguros pagados + proyectados
    ahorro: Decimal               # costo_esperado − costo_real
    pagado: Decimal              # total pagado en cuotas

    @property
    def anios_meses_restantes(self) -> tuple[int, int]:
        return divmod(self.cuotas_pendientes, 12)


def indicadores_credito(credito) -> IndicadoresCredito:
    """Cuotas ahorradas, ahorro en intereses + seguros frente al plan original, tiempo restante y abonos."""
    cuotas = list(credito.cuotas)
    pendientes = cuotas_pendientes_credito(credito)
    plazo_original = int(credito.CreditoPlazoOriginal or credito.CreditoPlazoMeses)
    plazo_proyectado = max((c.CreditoCuotaNumero for c in cuotas), default=0)
    cuota_original = Decimal(credito.CreditoCuotaOriginal or credito.CreditoCuotaValor or 0)
    seguro = Decimal(credito.CreditoSeguro or 0)
    monto = Decimal(credito.CreditoMonto)
    costo_esperado = max(plazo_original * (cuota_original + seguro) - monto, _CERO)
    costo_real = sum((Decimal(c.CreditoCuotaInteres) + Decimal(c.CreditoCuotaSeguro or 0) for c in cuotas), _CERO)
    return IndicadoresCredito(
        plazo_original=plazo_original,
        plazo_proyectado=plazo_proyectado,
        cuotas_ahorradas=max(plazo_original - plazo_proyectado, 0),
        cuotas_pendientes=len(pendientes),
        fecha_fin=pendientes[-1].CreditoCuotaFechaVence if pendientes else None,
        costo_esperado=costo_esperado,
        costo_real=costo_real,
        ahorro=costo_esperado - costo_real,
        pagado=sum((Decimal(c.CreditoCuotaPagada or total_cuota_credito(c)) for c in cuotas
                    if c.CreditoCuotaEstado == "C"), _CERO),
    )


def actualizar_datos_credito(db: Session, familia_id: int, credito_id: int, nombre: str,
                             entidad: Optional[str] = None, numero: Optional[str] = None, cuenta_id=...):
    """Cambia el nombre, la entidad, el número y la cuenta asociada del crédito (no afecta la tabla de
    amortización). `cuenta_id` None quita la cuenta; sin pasarlo, no cambia."""
    credito = _get_credito(db, familia_id, credito_id)
    if cuenta_id is not ... and cuenta_id != credito.CuentaId:
        cuenta = _cuenta_credito(db, familia_id, cuenta_id)
    with _transaccion(db):
        if cuenta_id is not ... and cuenta_id != credito.CuentaId:
            credito.CuentaId = cuenta.CuentaId if cuenta else None
        credito.CreditoNombre = _texto(nombre, "Nombre del crédito", 100, obligatorio=True)
        credito.CreditoEntidad = _texto(entidad, "Entidad", 100)
        credito.CreditoNumero = _texto(numero, "Número de crédito", 50)
    return credito


@dataclass
class SegurosCredito:
    vida: Decimal
    inmueble: Decimal
    otros: Decimal
    endoso_vida: bool
    endoso_inmueble: bool
    con_desglose: bool  # False: crédito sin desglose guardado (todo el seguro se muestra en `otros`)

    @property
    def total(self) -> Decimal:
        return self.vida + self.inmueble + self.otros


def seguros_credito(credito) -> SegurosCredito:
    """Desglose del seguro mensual. Los créditos creados antes del desglose muestran todo en «otros»."""
    con_desglose = any(v is not None for v in (credito.CreditoSeguroVida, credito.CreditoSeguroInmueble,
                                               credito.CreditoSeguroOtros))
    return SegurosCredito(
        vida=Decimal(credito.CreditoSeguroVida or 0),
        inmueble=Decimal(credito.CreditoSeguroInmueble or 0),
        otros=Decimal(credito.CreditoSeguroOtros or 0) if con_desglose else Decimal(credito.CreditoSeguro or 0),
        endoso_vida=bool(credito.CreditoEndosoVida),
        endoso_inmueble=bool(credito.CreditoEndosoInmueble),
        con_desglose=con_desglose,
    )


def actualizar_seguros_credito(db: Session, familia_id: int, credito_id: int, seguro_vida=0, seguro_inmueble=0,
                               seguro_otros=0, *, endoso_vida: bool = False, endoso_inmueble: bool = False,
                               desde_cuota: Optional[int] = None):
    """Cambia los seguros del crédito (p. ej. por endoso de una póliza externa) y recalcula la cuota.

    - Con `endoso_vida` / `endoso_inmueble` el banco deja de cobrar ese seguro: su valor queda en 0.
    - Las cuotas pendientes desde `desde_cuota` (por defecto la próxima) toman el nuevo seguro y su total
      (capital + interés + seguro) se recalcula; capital, interés y saldo no cambian. Las pagadas no se tocan.
    - `CreditoSeguro` queda con el nuevo total: lo usan los recálculos posteriores (abonos, extractos).
    """
    credito = _get_credito(db, familia_id, credito_id)
    if credito.CreditoEstado != "ACT":
        raise ServiceError("El crédito ya está pagado.")
    pendientes = cuotas_pendientes_credito(credito)
    if not pendientes:
        raise ServiceError("El crédito no tiene cuotas pendientes.")
    vida = _CERO if endoso_vida else _dec(seguro_vida or 0, "Seguro de vida").quantize(_Q2)
    inmueble = _CERO if endoso_inmueble else _dec(seguro_inmueble or 0, "Seguro inmueble").quantize(_Q2)
    otros = _dec(seguro_otros or 0, "Otros cargos").quantize(_Q2)
    primera, ultima = pendientes[0].CreditoCuotaNumero, pendientes[-1].CreditoCuotaNumero
    try:
        desde = primera if desde_cuota in (None, "", 0) else int(desde_cuota)
    except (TypeError, ValueError):
        raise ServiceError("La cuota desde la que aplica debe ser un número entero.") from None
    if not primera <= desde <= ultima:
        raise ServiceError(f"La cuota desde la que aplica debe estar entre la #{primera} y la #{ultima}.")
    total = vida + inmueble + otros
    with _transaccion(db):
        credito.CreditoSeguroVida, credito.CreditoSeguroInmueble, credito.CreditoSeguroOtros = vida, inmueble, otros
        credito.CreditoEndosoVida, credito.CreditoEndosoInmueble = bool(endoso_vida), bool(endoso_inmueble)
        credito.CreditoSeguro = total
        for c in pendientes:
            if c.CreditoCuotaNumero >= desde:
                c.CreditoCuotaSeguro = total
                c.CreditoCuotaValor = Decimal(c.CreditoCuotaCapital) + Decimal(c.CreditoCuotaInteres) + total
        credito.CreditoMontoPendiente = _monto_pendiente_credito(credito)
        db.flush()
    return credito


def _tasa_mv_guardada(credito) -> Decimal:
    return Decimal(credito.CreditoTasaMV or 0) / 100


def _reprogramar_cuotas(db: Session, credito, saldo: Decimal, numero_ini: int, fecha_ini: date, *,
                        cuota_base: Optional[Decimal] = None, n_cuotas: Optional[int] = None,
                        abono_extra: Decimal = _CERO) -> None:
    """Reemplaza las cuotas pendientes por un plan nuevo desde `numero_ini` con el saldo dado.

    Sin `cuota_base` la calcula para `n_cuotas` meses; con `cuota_base` y sin `n_cuotas` genera hasta saldar.
    Con saldo 0 el crédito queda pagado. No confirma la transacción.
    Los abonos extra ya anotados en cuotas pendientes se conservan (por número de cuota) y `abono_extra` se suma
    a la primera cuota nueva: es el periodo en que ocurrió (`saldo` ya lo descuenta).
    """
    pendientes = cuotas_pendientes_credito(credito)
    abonos = {c.CreditoCuotaNumero: Decimal(c.CreditoCuotaAbono or 0) for c in pendientes
              if Decimal(c.CreditoCuotaAbono or 0) > 0}
    abonos[numero_ini] = abonos.get(numero_ini, _CERO) + abono_extra
    for c in pendientes:
        credito.cuotas.remove(c)  # delete-orphan: se borran en el flush
    db.flush()  # antes de reinsertar los mismos números de cuota (UQ_CreditoCuota)
    credito.CreditoSaldo = saldo
    if saldo == 0:
        credito.CreditoEstado = "PAG"
        credito.CreditoMontoPendiente = _CERO
        credito.CreditoPlazoMeses = numero_ini - 1
        # Sin cuotas por venir: el abono que saldó el crédito queda en la última cuota pagada.
        ultima = max((c for c in credito.cuotas if c.CreditoCuotaNumero < numero_ini),
                     key=lambda c: c.CreditoCuotaNumero, default=None)
        total = sum(abonos.values(), _CERO)
        if ultima is not None and total > 0:
            ultima.CreditoCuotaAbono = Decimal(ultima.CreditoCuotaAbono or 0) + total
            ultima.CreditoCuotaSaldo = max(Decimal(ultima.CreditoCuotaSaldo) - total, _CERO)
        return
    tasa_mv = _tasa_mv_guardada(credito)
    if cuota_base is None:
        cuota_base = cuota_fija_credito(saldo, tasa_mv, n_cuotas)
    nuevas = _generar_cuotas_credito(credito, saldo, tasa_mv, cuota_base, numero_ini, fecha_ini,
                                     credito.CreditoDiaPago or fecha_ini.day, Decimal(credito.CreditoSeguro or 0),
                                     n_cuotas=n_cuotas)
    for c in nuevas:
        c.CreditoCuotaAbono = abonos.get(c.CreditoCuotaNumero, _CERO)
    credito.CreditoEstado = "ACT"
    credito.CreditoCuotaValor = cuota_base
    credito.CreditoPlazoMeses = nuevas[-1].CreditoCuotaNumero
    credito.CreditoMontoPendiente = _monto_pendiente_credito(credito)


def sincronizar_credito_extracto(db: Session, familia_id: int, credito_id: int, saldo_capital,
                                 proxima_cuota_numero: int, fecha_proxima_cuota, *, cuota_sin_seguros=None,
                                 seguro_mensual=None, tasa_interes=None, tipo_tasa: str = "EA",
                                 plazo_meses: Optional[int] = None):
    """Ajusta el crédito a lo que dice el extracto del banco y regenera las cuotas pendientes.

    - `saldo_capital`: saldo a capital a la fecha del extracto (ya incluye abonos y subsidios aplicados).
    - `proxima_cuota_numero` / `fecha_proxima_cuota`: la cuota a cancelar. Las cuotas pendientes anteriores se
      pagaron fuera de la app: quedan como pagadas (históricas) con sus valores proyectados.
    - La tabla sigue cuadrando (saldo = saldo anterior − capital − abono): si el saldo del extracto es menor que
      el de la última cuota pagada, la diferencia queda como abono extra en la cuota a cancelar (abonos o
      subsidios del periodo); si es mayor, la diferencia pasa de capital a interés en las últimas cuotas pagadas
      (el banco cobra intereses por días).
    - `cuota_sin_seguros`: cuota que cobra el banco; se respeta y el plan llega hasta saldar. Si no se indica,
      se calcula para que termine en `plazo_meses` (por defecto el plazo actual del crédito).
    - `seguro_mensual` y `tasa_interes`/`tipo_tasa` (tasa cobrada) actualizan los datos del crédito si se indican.
    """
    credito = _get_credito(db, familia_id, credito_id)
    saldo = _dec(saldo_capital, "Saldo a capital", estricto=True).quantize(_Q2)
    try:
        numero = int(proxima_cuota_numero)
    except (TypeError, ValueError):
        raise ServiceError("El número de la próxima cuota debe ser un entero.") from None
    ultima_pagada = max((c.CreditoCuotaNumero for c in credito.cuotas if c.CreditoCuotaEstado == "C"), default=0)
    if numero <= ultima_pagada:
        raise ServiceError(f"La próxima cuota debe ser posterior a la #{ultima_pagada}, que ya está pagada.")
    fecha = _fecha(fecha_proxima_cuota)
    cuota_base = None
    n_cuotas = None
    if cuota_sin_seguros not in (None, "", 0):
        cuota_base = _dec(cuota_sin_seguros, "Cuota sin seguros", estricto=True).quantize(_Q2)
    else:
        plazo = int(plazo_meses or credito.CreditoPlazoMeses)
        n_cuotas = plazo - numero + 1
        if not 1 <= n_cuotas <= MAX_PLAZO_CREDITO:
            raise ServiceError("El plazo debe ser mayor que el número de la próxima cuota.")
    with _transaccion(db):
        if tasa_interes is not None:
            tipo = (tipo_tasa or "").strip().upper()
            tasa_mv = tasa_mensual_credito(tasa_interes, tipo)
            tasa = _dec(tasa_interes, "Tasa de interés")
            credito.CreditoTipoTasa = tipo
            credito.CreditoTasaMV = (tasa_mv * 100).quantize(Decimal("0.00000001"))
            credito.CreditoTasaEA = (tasa if tipo == "EA" else tasa_mv_a_ea(tasa)).quantize(_Q4)
        if seguro_mensual is not None:
            nuevo = _dec(seguro_mensual, "Seguro mensual").quantize(_Q2)
            diferencia = nuevo - Decimal(credito.CreditoSeguro or 0)
            if diferencia and credito.CreditoSeguroOtros is not None:
                # El desglose sigue sumando el total: la diferencia va a «otros»; si no alcanza, se pierde el desglose.
                otros = Decimal(credito.CreditoSeguroOtros) + diferencia
                if otros >= 0:
                    credito.CreditoSeguroOtros = otros
                else:
                    credito.CreditoSeguroVida = credito.CreditoSeguroInmueble = credito.CreditoSeguroOtros = None
            credito.CreditoSeguro = nuevo
        cuotas = sorted(credito.cuotas, key=lambda c: c.CreditoCuotaNumero)
        for c in cuotas:  # pagadas fuera de la app: se conservan como históricas
            if c.CreditoCuotaEstado == "P" and c.CreditoCuotaNumero < numero:
                c.CreditoCuotaEstado = "C"
                c.CreditoCuotaPagada = total_cuota_credito(c)
                c.CreditoCuotaFechaPago = c.CreditoCuotaFechaVence
        anteriores = [c for c in cuotas if c.CreditoCuotaNumero < numero]
        abono_extra = _CERO
        if anteriores or numero == 1:
            saldo_previo = Decimal(anteriores[-1].CreditoCuotaSaldo) if anteriores else Decimal(credito.CreditoMonto)
            actual = next((c for c in cuotas if c.CreditoCuotaNumero == numero and c.CreditoCuotaEstado == "P"), None)
            abono_registrado = Decimal(actual.CreditoCuotaAbono or 0) if actual else _CERO
            abono_periodo = saldo_previo - saldo
            if abono_periodo < 0:
                _pasar_capital_a_interes(anteriores, -abono_periodo)
                abono_periodo = _CERO
            # _reprogramar_cuotas suma esto al abono ya anotado en la cuota: el total queda en `abono_periodo`.
            abono_extra = abono_periodo - abono_registrado
        _reprogramar_cuotas(db, credito, saldo, numero, fecha, cuota_base=cuota_base, n_cuotas=n_cuotas,
                            abono_extra=abono_extra)
        db.flush()
    return credito


def _pasar_capital_a_interes(pagadas: list, faltante: Decimal) -> Decimal:
    """Mueve `faltante` de capital a interés en las últimas cuotas pagadas (el total de cada cuota no cambia) y
    sube sus saldos en consecuencia. Devuelve lo que no se pudo cubrir."""
    movidos = {}
    for c in reversed(pagadas):
        if faltante <= 0:
            break
        mover = min(faltante, Decimal(c.CreditoCuotaCapital))
        c.CreditoCuotaCapital = Decimal(c.CreditoCuotaCapital) - mover
        c.CreditoCuotaInteres = Decimal(c.CreditoCuotaInteres) + mover
        movidos[c.CreditoCuotaNumero] = mover
        faltante -= mover
    ajuste = _CERO
    for c in pagadas:
        ajuste += movidos.get(c.CreditoCuotaNumero, _CERO)
        if ajuste:
            c.CreditoCuotaSaldo = Decimal(c.CreditoCuotaSaldo) + ajuste
    return faltante


def _importe_en_cuenta(cuenta: Cuenta, importe: Decimal, monto_cuenta) -> Decimal:
    """Cuánto se descuenta de `cuenta` al pagar algo que está en pesos (cuota de un crédito, lista de compras): el
    mismo importe si la cuenta es en pesos; si no, `monto_cuenta`, lo que salió de ella en su moneda (obligatorio)."""
    if cuenta.MonedaId == DEFAULT_MONEDA_ID:
        return importe
    valor = _dec(monto_cuenta, "Monto que sale de la cuenta", permitir_none=True)
    valor = valor.quantize(_Q2) if valor else None
    if not valor or valor <= 0:
        raise ServiceError(f"'{cuenta.CuentaNombre}' es en {codigo_moneda(cuenta)}: indica cuánto salió de la cuenta "
                           "en esa moneda.")
    return valor


def pagar_cuota_credito(db: Session, familia_id: int, credito_id: int, cuota_numero: int, cuenta_id: int,
                        subcategoria_id: Optional[int] = None, fecha_pago=None,
                        usuario_id: Optional[int] = None, monto_cuenta=None):
    """Paga una cuota pendiente en una transacción atómica.

    Registra el gasto (capital + interés + seguro) en `Movimiento` descontándolo de la cuenta, enlaza
    `CreditoCuota.MovimientoId`, marca la cuota como pagada, resta solo el capital de `CreditoSaldo` y el total de
    `CreditoMontoPendiente`. Si no quedan cuotas pendientes, el crédito pasa a `PAG`.
    Las cuotas se pagan en orden: solo se admite la próxima pendiente.
    El crédito es en pesos: si la cuenta es en otra moneda, `monto_cuenta` es lo que salió de ella.
    """
    credito = _get_credito(db, familia_id, credito_id)
    if credito.CreditoEstado != "ACT":
        raise ServiceError(f"El crédito '{credito.CreditoNombre}' no está activo.")
    cuota = next((c for c in credito.cuotas if c.CreditoCuotaNumero == int(cuota_numero)), None)
    if cuota is None:
        raise ServiceError(f"La cuota #{cuota_numero} no existe en '{credito.CreditoNombre}'.")
    if cuota.CreditoCuotaEstado != "P":
        raise ServiceError(f"La cuota #{cuota_numero} ya está pagada.")
    proxima = proxima_cuota_credito(credito)
    if proxima is not cuota:
        raise ServiceError(f"Primero paga la cuota #{proxima.CreditoCuotaNumero}: las cuotas se pagan en orden.")
    total = total_cuota_credito(cuota)
    fecha = _fecha(fecha_pago) if fecha_pago else reloj.hoy()
    sale = _importe_en_cuenta(_get_cuenta(db, familia_id, cuenta_id, solo_activa=True), total, monto_cuenta)
    with _transaccion(db):
        mov = registrar_movimiento(
            db, familia_id, cuenta_id, "Gasto", sale, fecha, subcategoria_id=subcategoria_id,
            descripcion=f"Cuota {cuota.CreditoCuotaNumero}/{credito.CreditoPlazoMeses} · {credito.CreditoNombre}",
            usuario_id=usuario_id, confirmar=False)
        cuota.MovimientoId = mov.MovimientoId
        cuota.CreditoCuotaPagada = total
        cuota.CreditoCuotaFechaPago = fecha
        cuota.CreditoCuotaEstado = "C"
        credito.CreditoSaldo = max(Decimal(credito.CreditoSaldo) - Decimal(cuota.CreditoCuotaCapital), _CERO)
        credito.CreditoMontoPendiente = max(Decimal(credito.CreditoMontoPendiente or 0) - total, _CERO)
        if not cuotas_pendientes_credito(credito):
            credito.CreditoEstado = "PAG"
            credito.CreditoSaldo = _CERO
            credito.CreditoMontoPendiente = _CERO
        db.flush()
    return mov


def registrar_abono_capital_credito(db: Session, familia_id: int, credito_id: int, monto,
                                    cuenta_id: Optional[int], modo: str = "cuota",
                                    subcategoria_id: Optional[int] = None, fecha=None,
                                    usuario_id: Optional[int] = None, monto_cuenta=None):
    """Abono extraordinario a capital.

    - Con `cuenta_id`: sale de esa cuenta y se registra el gasto en `Movimiento` (devuelve el movimiento).
      `monto` es en pesos; si la cuenta es en otra moneda, `monto_cuenta` es lo que salió de ella.
    - Con `cuenta_id=None`: abono de un tercero o subsidio (p. ej. "Pago Subsidio Regional"); no toca tus
      cuentas ni registra gasto (devuelve None).
    Reduce `CreditoSaldo` y regenera las cuotas pendientes:
    - `modo="cuota"`: mantiene el número de cuotas restantes y baja el valor de la cuota.
    - `modo="plazo"`: mantiene la cuota y reduce el número de cuotas (actualiza `CreditoPlazoMeses`).
    Si el abono cubre todo el saldo, el crédito queda pagado.
    """
    if modo not in MODOS_ABONO_CREDITO:
        raise ServiceError("Modo de abono inválido: use 'cuota' o 'plazo'.")
    credito = _get_credito(db, familia_id, credito_id)
    if credito.CreditoEstado != "ACT":
        raise ServiceError(f"El crédito '{credito.CreditoNombre}' no está activo.")
    importe = _dec(monto, "Monto del abono", estricto=True).quantize(_Q2)
    saldo = Decimal(credito.CreditoSaldo)
    if importe > saldo:
        raise ServiceError(f"El abono supera el saldo a capital ({_fmt_moneda(saldo)}).")
    pendientes = cuotas_pendientes_credito(credito)
    if not pendientes:
        raise ServiceError("El crédito no tiene cuotas pendientes.")
    primera = pendientes[0]
    numero_ini, fecha_ini, n_rest = primera.CreditoCuotaNumero, primera.CreditoCuotaFechaVence, len(pendientes)
    nuevo_saldo = saldo - importe
    tasa_mv = _tasa_mv_guardada(credito)
    sale = (_importe_en_cuenta(_get_cuenta(db, familia_id, cuenta_id, solo_activa=True), importe, monto_cuenta)
            if cuenta_id is not None else None)
    with _transaccion(db):
        mov = None
        if cuenta_id is not None:
            mov = registrar_movimiento(
                db, familia_id, cuenta_id, "Gasto", sale, fecha, subcategoria_id=subcategoria_id,
                descripcion=f"Abono a capital · {credito.CreditoNombre}", usuario_id=usuario_id, confirmar=False)
        if modo == "cuota":
            _reprogramar_cuotas(db, credito, nuevo_saldo, numero_ini, fecha_ini, n_cuotas=n_rest,
                                abono_extra=importe)
        else:
            cuota_base = Decimal(credito.CreditoCuotaValor or cuota_fija_credito(saldo, tasa_mv, n_rest))
            _reprogramar_cuotas(db, credito, nuevo_saldo, numero_ini, fecha_ini, cuota_base=cuota_base,
                                abono_extra=importe)
        db.flush()
    return mov


@dataclass
class CuotaProyectada:
    numero: int
    fecha: date
    abono: Decimal    # abono extra aplicado antes de la cuota (como máximo, el saldo)
    capital: Decimal
    interes: Decimal
    seguro: Decimal
    saldo: Decimal

    @property
    def total(self) -> Decimal:
        return self.capital + self.interes + self.seguro


@dataclass
class ProyeccionCredito:
    cuotas: list[CuotaProyectada]  # solo hasta saldar el crédito
    cuotas_menos: int
    fecha_fin: Optional[date]
    total_abonos: Decimal          # abonos aplicados
    abonos_sin_usar: Decimal       # digitado que excede el saldo o cae después de saldar el crédito
    costo: Decimal                 # intereses + seguros desde hoy, con los abonos
    ahorro: Decimal                # frente al plan actual


def proyectar_abonos_credito(credito, abonos: dict, modo: str = "plazo") -> ProyeccionCredito:
    """Simula las cuotas pendientes con abonos extraordinarios `{número de cuota: monto}`. No guarda nada.

    Usa las reglas de `registrar_abono_capital_credito`: el abono baja el saldo antes de liquidar los intereses de
    su cuota; con `modo="plazo"` se mantiene la cuota y con `modo="cuota"` se recalcula para el mismo plazo.
    Sin abonos da el plan actual. Los seguros son los de cada cuota pendiente.
    """
    if modo not in MODOS_ABONO_CREDITO:
        raise ServiceError("Modo de abono inválido: use 'cuota' o 'plazo'.")
    pendientes = cuotas_pendientes_credito(credito)
    importes = {int(n): _dec(v, "Abono extra").quantize(_Q2) for n, v in abonos.items() if v}
    saldo = Decimal(credito.CreditoSaldo)
    tasa_mv = _tasa_mv_guardada(credito)
    cuota_base = Decimal(credito.CreditoCuotaValor or 0)
    if cuota_base <= 0 and pendientes:
        cuota_base = cuota_fija_credito(saldo, tasa_mv, len(pendientes))
    cuotas, con_abono = [], False
    for k, c in enumerate(pendientes):
        if saldo <= 0:
            break
        restantes = len(pendientes) - k
        abono = min(importes.get(c.CreditoCuotaNumero, _CERO), saldo)
        saldo -= abono
        if saldo == 0:  # el abono salda el crédito: esa cuota ya no se cobra
            cuotas.append(CuotaProyectada(c.CreditoCuotaNumero, c.CreditoCuotaFechaVence, abono,
                                          _CERO, _CERO, _CERO, _CERO))
            break
        con_abono = con_abono or abono > 0
        if abono > 0 and modo == "cuota":
            cuota_base = cuota_fija_credito(saldo, tasa_mv, restantes)
        if con_abono:
            interes = (saldo * tasa_mv).quantize(_Q2)
            capital = cuota_base - interes
        else:  # antes del primer abono, el plan guardado (la tasa guardada va redondeada: difiere en centavos)
            interes, capital = Decimal(c.CreditoCuotaInteres), Decimal(c.CreditoCuotaCapital)
        if capital >= saldo or restantes == 1:
            capital = saldo
        elif capital <= 0:
            raise ServiceError("La cuota no alcanza a cubrir los intereses del crédito.")
        saldo -= capital
        cuotas.append(CuotaProyectada(c.CreditoCuotaNumero, c.CreditoCuotaFechaVence, abono, capital, interes,
                                      Decimal(c.CreditoCuotaSeguro or 0), saldo))
    costo_actual = sum((Decimal(c.CreditoCuotaInteres) + Decimal(c.CreditoCuotaSeguro or 0) for c in pendientes),
                       _CERO)
    costo = sum((c.interes + c.seguro for c in cuotas), _CERO)
    aplicado = sum((c.abono for c in cuotas), _CERO)
    pagadas = sum(1 for c in cuotas if c.total > 0)
    return ProyeccionCredito(
        cuotas=cuotas, cuotas_menos=len(pendientes) - pagadas, fecha_fin=cuotas[-1].fecha if cuotas else None,
        total_abonos=aplicado, abonos_sin_usar=sum(importes.values(), _CERO) - aplicado,
        costo=costo, ahorro=costo_actual - costo)


@dataclass
class ResumenCreditos:
    deuda_capital: Decimal
    compromiso_mensual: Decimal
    proximo_vencimiento: Optional[date]
    proximo_credito: Optional[str]


def resumen_creditos(creditos: Iterable) -> ResumenCreditos:
    """Métricas de los créditos activos: deuda a capital, suma de la próxima cuota y próximo vencimiento."""
    activos = [c for c in creditos if c.CreditoEstado == "ACT"]
    proximas = [(c, proxima_cuota_credito(c)) for c in activos]
    proximas = [(c, q) for c, q in proximas if q is not None]
    primero = min(proximas, key=lambda x: x[1].CreditoCuotaFechaVence, default=None)
    return ResumenCreditos(
        deuda_capital=sum((Decimal(c.CreditoSaldo) for c in activos), _CERO),
        compromiso_mensual=sum((total_cuota_credito(q) for _, q in proximas), _CERO),
        proximo_vencimiento=primero[1].CreditoCuotaFechaVence if primero else None,
        proximo_credito=primero[0].CreditoNombre if primero else None,
    )


# ---------------------------------------------------------------------------
# Finanzas: CDT (Certificados de Depósito a Término)
# ---------------------------------------------------------------------------
# CDTPeriodicidadPago: cada cuántos meses paga intereses ("V" = todo al vencimiento).
PERIODICIDADES_CDT = {"M": ("Mensual", 1), "T": ("Trimestral", 3), "S": ("Semestral", 6), "A": ("Anual", 12),
                      "V": ("Al vencimiento", None)}
# CDTEstado: A = Activo, V = Vencido / liquidado, C = Cancelado anticipadamente.
ESTADOS_CDT = {"A": "Activo", "V": "Liquidado", "C": "Cancelado"}
RETENCION_CDT_DEFECTO = Decimal("4")  # % de retención en la fuente sobre rendimientos financieros (Colombia)
MAX_PLAZO_CDT = 3650  # días (10 años)


@dataclass
class PagoCDTProyectado:
    fecha: date
    dias: int
    bruto: Decimal
    retencion: Decimal
    neto: Decimal


def _q2(valor: Decimal) -> Decimal:
    return Decimal(valor).quantize(Decimal("0.01"))


def calcular_pagos_cdt(monto, tasa_ea, fecha_apertura, plazo_dias, periodicidad: str = "V",
                       retencion_pct=RETENCION_CDT_DEFECTO) -> list[PagoCDTProyectado]:
    """Calendario de pagos de intereses del CDT (sin tocar la BD).

    Interés de cada periodo = capital × ((1 + EA)^(días/365) − 1), con los días reales entre pagos.
    Los pagos periódicos caen cada 1/3/6/12 meses desde la apertura (mismo día del mes) y el último
    siempre en el vencimiento. La retención es `retencion_pct` % del interés bruto.
    """
    if periodicidad not in PERIODICIDADES_CDT:
        raise ServiceError("Periodicidad inválida: use M, T, S, A o V.")
    capital = _dec(monto, "Monto invertido", estricto=True)
    tasa = _dec(tasa_ea, "Tasa E.A.", estricto=True)
    if tasa > 100:
        raise ServiceError("La tasa E.A. debe estar entre 0 y 100 %.")
    retencion = _dec(retencion_pct if retencion_pct is not None else 0, "Retención")
    if retencion > 100:
        raise ServiceError("La retención debe estar entre 0 y 100 %.")
    try:
        plazo = int(plazo_dias)
    except (TypeError, ValueError):
        raise ServiceError("El plazo debe ser un número de días.") from None
    if not 1 <= plazo <= MAX_PLAZO_CDT:
        raise ServiceError(f"El plazo debe estar entre 1 y {MAX_PLAZO_CDT} días.")
    apertura = _fecha(fecha_apertura)
    vencimiento = apertura + timedelta(days=plazo)
    meses = PERIODICIDADES_CDT[periodicidad][1]
    fechas: list[date] = []
    if meses:
        k = 1
        while (f := _corte_desplazado(apertura, apertura.day, k * meses)) < vencimiento:
            fechas.append(f)
            k += 1
    fechas.append(vencimiento)
    pagos, anterior = [], apertura
    for f in fechas:
        dias = (f - anterior).days
        bruto = _q2(capital * (Decimal(str((1 + float(tasa) / 100) ** (dias / 365))) - 1))
        ret = _q2(bruto * retencion / 100)
        pagos.append(PagoCDTProyectado(f, dias, bruto, ret, bruto - ret))
        anterior = f
    return pagos


def _get_cdt(db: Session, familia_id: int, cdt_id: int):
    from models import CDT

    cdt = db.scalars(
        select(CDT).options(joinedload(CDT.pagos), joinedload(CDT.cuenta).joinedload(Cuenta.moneda),
                            joinedload(CDT.cuenta).joinedload(Cuenta.padre), joinedload(CDT.moneda))
        .where(CDT.CDTId == cdt_id, CDT.FamiliaId == familia_id)
    ).unique().first()
    if cdt is None:
        raise ServiceError("El CDT no existe.")
    if cdt.cuenta is not None:
        _exigir_gestion_cuenta(cdt.cuenta)
    return cdt


def obtener_cdt(db: Session, familia_id: int, cdt_id: int):
    return _get_cdt(db, familia_id, cdt_id)


def listar_cdts(db: Session, familia_id: int, incluir_cerrados: bool = False, *, con_pagos: bool = True) -> list:
    """CDT de la familia (activos primero, por fecha de vencimiento) con pagos, cuenta y moneda cargados.
    No incluye los de cuentas privadas de otra persona. `con_pagos=False` no trae los pagos: solo si no se van a
    usar."""
    from models import CDT

    q = (
        select(CDT)
        # Los pagos son pocos por CDT: van en la misma consulta (exige unique()).
        .options(*([joinedload(CDT.pagos)] if con_pagos else []),
                 joinedload(CDT.cuenta).joinedload(Cuenta.moneda),
                 joinedload(CDT.cuenta).joinedload(Cuenta.padre), joinedload(CDT.moneda))
        .where(CDT.FamiliaId == familia_id)
        .order_by((CDT.CDTEstado != "A"), CDT.CDTFechaVencimiento, CDT.CDTId)
        .execution_options(populate_existing=True)
    )
    if not incluir_cerrados:
        q = q.where(CDT.CDTEstado == "A")
    return [c for c in db.scalars(q).unique() if c.cuenta is None or saldo_visible(c.cuenta)]


def pagos_cdt_ordenados(cdt) -> list:
    return sorted(cdt.pagos, key=lambda p: (p.CDTPagoFecha, p.CDTPagoId or 0))


def proximo_pago_cdt(cdt):
    """Próximo pago de intereses pendiente (P) del CDT, o None."""
    return next((p for p in pagos_cdt_ordenados(cdt) if p.CDTPagoEstado == "P"), None)


def nombre_cdt(cdt) -> str:
    return f"{cdt.CDTEntidad}" + (f" · N.º {cdt.CDTNumero}" if cdt.CDTNumero else "")


def _cuenta_cdt(db: Session, familia_id: int, cuenta_id) -> Cuenta:
    if cuenta_id in (None, ""):
        raise ServiceError("Elige la cuenta asociada al CDT (de donde sale el capital y a donde llegan los "
                           "intereses).")
    cuenta = _get_cuenta(db, familia_id, cuenta_id, solo_activa=True)
    if cuenta.CuentaTipo != "AHO":
        raise ServiceError("El CDT debe asociarse a una cuenta de ahorro / efectivo, no a una tarjeta de crédito.")
    _exigir_gestion_cuenta(cuenta)
    return cuenta


def crear_cdt(
    db: Session,
    familia_id: int,
    entidad: str,
    monto,
    tasa_ea,
    plazo_dias: int,
    fecha_apertura=None,
    periodicidad: str = "V",
    cuenta_id: Optional[int] = None,
    *,
    retencion_pct=RETENCION_CDT_DEFECTO,
    numero: Optional[str] = None,
    descontar_de_cuenta: bool = True,
    usuario_id: Optional[int] = None,
):
    """Abre un CDT y genera su calendario de pagos de intereses (`CDTPago` pendientes).

    - La moneda es la de la cuenta asociada; los intereses y el capital al vencimiento llegan a esa cuenta.
    - Con `descontar_de_cuenta`, el capital sale de la cuenta (como una transferencia: no es gasto ni
      cuenta en el presupuesto). Sin él (CDT que ya existía antes de usar la app) no toca el saldo.
    """
    from models import CDT, CDTPago

    entidad = _texto(entidad, "Entidad", 100, obligatorio=True)
    numero = _texto(numero, "Número", 50)
    cuenta = _cuenta_cdt(db, familia_id, cuenta_id)
    apertura = _fecha(fecha_apertura) if fecha_apertura else reloj.hoy()
    pagos = calcular_pagos_cdt(monto, tasa_ea, apertura, plazo_dias, periodicidad, retencion_pct)
    capital = _importe(monto, "Monto invertido")
    if descontar_de_cuenta and capital > Decimal(cuenta.CuentaSaldoActual or 0):
        raise ServiceError(f"Saldo insuficiente en '{nombre_cuenta(cuenta)}': disponible "
                           f"{_fmt_saldo(cuenta, cuenta.CuentaSaldoActual)}.")
    cdt = CDT(
        FamiliaId=familia_id,
        CuentaId=cuenta.CuentaId,
        MonedaId=cuenta.MonedaId,
        CDTEntidad=entidad,
        CDTNumero=numero,
        CDTMontoInvertido=capital,
        CDTTasaEA=_dec(tasa_ea, "Tasa E.A.").quantize(_Q4),
        CDTPlazoDias=int(plazo_dias),
        CDTFechaApertura=apertura,
        CDTFechaVencimiento=apertura + timedelta(days=int(plazo_dias)),
        CDTPeriodicidadPago=periodicidad,
        CDTRetencionPct=_dec(retencion_pct if retencion_pct is not None else 0, "Retención").quantize(_Q4),
        CDTEstado="A",
        CDTUsuCrea=usuario_id,
    )
    cdt.pagos = [CDTPago(CDTPagoFecha=p.fecha, CDTPagoMontoBruto=p.bruto, CDTPagoRetencion=p.retencion,
                         CDTPagoMontoNeto=p.neto, CDTPagoEstado="P") for p in pagos]
    with _transaccion(db):
        db.add(cdt)
        if descontar_de_cuenta:
            cuenta.CuentaSaldoActual = Decimal(cuenta.CuentaSaldoActual or 0) - capital
        db.flush()
    return cdt


def actualizar_datos_cdt(db: Session, familia_id: int, cdt_id: int, entidad: str, numero: Optional[str]):
    cdt = _get_cdt(db, familia_id, cdt_id)
    with _transaccion(db):
        cdt.CDTEntidad = _texto(entidad, "Entidad", 100, obligatorio=True)
        cdt.CDTNumero = _texto(numero, "Número", 50)
    return cdt


def _registrar_ingreso_cdt(db: Session, cdt, pago, fecha: date, neto: Decimal, subcategoria_id, usuario_id,
                           texto: str) -> None:
    """Registra el interés neto como Ingreso en la cuenta del CDT y marca el pago como cobrado."""
    bruto = Decimal(pago.CDTPagoMontoBruto)
    if neto > bruto:  # el banco pagó más de lo proyectado: todo el valor es interés, sin retención
        bruto = neto
    pago.CDTPagoMontoBruto, pago.CDTPagoRetencion, pago.CDTPagoMontoNeto = bruto, bruto - neto, neto
    pago.CDTPagoFecha = fecha
    pago.CDTPagoEstado = "C"
    if neto > 0:
        mov = registrar_movimiento(db, cdt.FamiliaId, cdt.CuentaId, "Ingreso", neto, fecha,
                                   subcategoria_id=subcategoria_id, descripcion=f"{texto} · CDT {nombre_cdt(cdt)}",
                                   usuario_id=usuario_id, confirmar=False)
        pago.MovimientoId = mov.MovimientoId


def cobrar_pago_cdt(db: Session, familia_id: int, cdt_id: int, pago_id: int, fecha=None, monto_neto=None,
                    subcategoria_id: Optional[int] = None, usuario_id: Optional[int] = None):
    """Cobra un pago periódico de intereses: registra el neto como Ingreso en la cuenta del CDT.

    Los pagos se cobran en orden. `monto_neto` permite usar el valor real que pagó el banco (la
    retención se ajusta a bruto − neto). El último pago (vencimiento) se cobra con `liquidar_cdt`.
    """
    cdt = _get_cdt(db, familia_id, cdt_id)
    if cdt.CDTEstado != "A":
        raise ServiceError(f"El CDT {nombre_cdt(cdt)} no está activo.")
    pago = next((p for p in cdt.pagos if p.CDTPagoId == int(pago_id)), None)
    if pago is None:
        raise ServiceError("El pago no pertenece a este CDT.")
    if pago.CDTPagoEstado != "P":
        raise ServiceError("Este pago ya fue cobrado.")
    if proximo_pago_cdt(cdt) is not pago:
        raise ServiceError("Los pagos de intereses se cobran en orden: cobra primero el más antiguo.")
    pendientes = [p for p in cdt.pagos if p.CDTPagoEstado == "P"]
    if len(pendientes) == 1:
        raise ServiceError("Es el pago del vencimiento: usa 'Liquidar CDT' para cobrar los intereses y recibir "
                           "el capital.")
    neto = (Decimal(pago.CDTPagoMontoNeto) if monto_neto in (None, "")
            else _dec(monto_neto, "Interés neto recibido").quantize(_Q4))
    numero = pagos_cdt_ordenados(cdt).index(pago) + 1
    with _transaccion(db):
        _registrar_ingreso_cdt(db, cdt, pago, _fecha(fecha) if fecha else pago.CDTPagoFecha, neto,
                               subcategoria_id, usuario_id, f"Intereses {numero}/{len(cdt.pagos)}")
        db.flush()
    return pago


def liquidar_cdt(db: Session, familia_id: int, cdt_id: int, fecha=None, monto_neto=None,
                 subcategoria_id: Optional[int] = None, usuario_id: Optional[int] = None):
    """Liquida el CDT al vencimiento en una transacción: cobra los intereses pendientes como Ingreso y
    devuelve el capital a la cuenta (sin registrar ingreso: es tu propio dinero). Queda en estado `V`.

    `monto_neto` es el interés neto real del último pago (si hay varios pendientes, los anteriores se
    cobran por su valor proyectado).
    """
    cdt = _get_cdt(db, familia_id, cdt_id)
    if cdt.CDTEstado != "A":
        raise ServiceError(f"El CDT {nombre_cdt(cdt)} no está activo.")
    fecha = _fecha(fecha) if fecha else reloj.hoy()
    if fecha < cdt.CDTFechaVencimiento:
        raise ServiceError(f"El CDT vence el {cdt.CDTFechaVencimiento.strftime('%d/%m/%Y')}: para retirarlo antes "
                           "usa 'Cancelar anticipadamente'.")
    cuenta = _cuenta_cdt(db, familia_id, cdt.CuentaId)
    pendientes = [p for p in pagos_cdt_ordenados(cdt) if p.CDTPagoEstado == "P"]
    with _transaccion(db):
        for i, pago in enumerate(pendientes):
            ultimo = i == len(pendientes) - 1
            neto = (_dec(monto_neto, "Interés neto recibido").quantize(_Q4) if ultimo and monto_neto not in (None, "")
                    else Decimal(pago.CDTPagoMontoNeto))
            numero = pagos_cdt_ordenados(cdt).index(pago) + 1
            _registrar_ingreso_cdt(db, cdt, pago, fecha if ultimo else pago.CDTPagoFecha, neto, subcategoria_id,
                                   usuario_id, f"Intereses {numero}/{len(cdt.pagos)}")
        cuenta.CuentaSaldoActual = Decimal(cuenta.CuentaSaldoActual or 0) + Decimal(cdt.CDTMontoInvertido)
        cdt.CDTEstado = "V"
        db.flush()
    return cdt


def cancelar_cdt(db: Session, familia_id: int, cdt_id: int, fecha=None, intereses_netos=0,
                 subcategoria_id: Optional[int] = None, usuario_id: Optional[int] = None):
    """Cancela el CDT antes del vencimiento: devuelve el capital a la cuenta, registra como Ingreso los
    `intereses_netos` que reconozca el banco (0 si los pierde) y elimina los pagos pendientes. Estado `C`.
    """
    from models import CDTPago

    cdt = _get_cdt(db, familia_id, cdt_id)
    if cdt.CDTEstado != "A":
        raise ServiceError(f"El CDT {nombre_cdt(cdt)} no está activo.")
    fecha = _fecha(fecha) if fecha else reloj.hoy()
    if fecha < cdt.CDTFechaApertura:
        raise ServiceError("La fecha de cancelación no puede ser anterior a la apertura.")
    intereses = _dec(intereses_netos or 0, "Intereses reconocidos").quantize(_Q4)
    cuenta = _cuenta_cdt(db, familia_id, cdt.CuentaId)
    with _transaccion(db):
        for pago in [p for p in cdt.pagos if p.CDTPagoEstado == "P"]:
            cdt.pagos.remove(pago)  # delete-orphan
        if intereses > 0:
            pago = CDTPago(CDTPagoFecha=fecha, CDTPagoMontoBruto=intereses, CDTPagoRetencion=_CERO,
                           CDTPagoMontoNeto=intereses, CDTPagoEstado="P")
            cdt.pagos.append(pago)
            db.flush()
            _registrar_ingreso_cdt(db, cdt, pago, fecha, intereses, subcategoria_id, usuario_id,
                                   "Intereses por cancelación anticipada")
        cuenta.CuentaSaldoActual = Decimal(cuenta.CuentaSaldoActual or 0) + Decimal(cdt.CDTMontoInvertido)
        cdt.CDTEstado = "C"
        db.flush()
    return cdt


def eliminar_cdt(db: Session, familia_id: int, cdt_id: int, devolver_capital: bool = True) -> None:
    """Borra un CDT registrado por error (solo si no tiene intereses cobrados). Con `devolver_capital`,
    el capital vuelve a la cuenta (úsalo si al crearlo se descontó de ella)."""
    cdt = _get_cdt(db, familia_id, cdt_id)
    if any(p.CDTPagoEstado == "C" for p in cdt.pagos):
        raise ServiceError("El CDT ya tiene intereses cobrados: no se puede eliminar. Liquídalo o cancélalo.")
    if cdt.CDTEstado != "A":
        raise ServiceError("Solo se pueden eliminar CDT activos.")
    with _transaccion(db):
        if devolver_capital and cdt.cuenta is not None:
            _devolver_saldo(cdt.cuenta, Decimal(cdt.CDTMontoInvertido))
        db.delete(cdt)


@dataclass
class ResumenCDT:
    moneda: Optional[Moneda]
    invertido: Decimal
    intereses_por_cobrar: Decimal  # netos pendientes
    intereses_cobrados: Decimal  # netos cobrados (de los CDT activos)
    proximo_pago: Optional[date]
    proximo_cdt: Optional[str]


def resumen_cdts(cdts: Iterable) -> list[ResumenCDT]:
    """Métricas de los CDT activos agrupadas por moneda (no se suman montos de monedas distintas)."""
    grupos: dict[int, list] = {}
    for c in cdts:
        if c.CDTEstado == "A":
            grupos.setdefault(c.MonedaId, []).append(c)
    res = []
    for mon_id in sorted(grupos, key=lambda i: i != DEFAULT_MONEDA_ID):
        grupo = grupos[mon_id]
        proximos = [(c, proximo_pago_cdt(c)) for c in grupo]
        proximos = [(c, p) for c, p in proximos if p is not None]
        primero = min(proximos, key=lambda x: x[1].CDTPagoFecha, default=None)
        res.append(ResumenCDT(
            moneda=grupo[0].moneda,
            invertido=sum((Decimal(c.CDTMontoInvertido) for c in grupo), _CERO),
            intereses_por_cobrar=sum((Decimal(p.CDTPagoMontoNeto) for c in grupo for p in c.pagos
                                      if p.CDTPagoEstado == "P"), _CERO),
            intereses_cobrados=sum((Decimal(p.CDTPagoMontoNeto) for c in grupo for p in c.pagos
                                    if p.CDTPagoEstado == "C"), _CERO),
            proximo_pago=primero[1].CDTPagoFecha if primero else None,
            proximo_cdt=nombre_cdt(primero[0]) if primero else None,
        ))
    return res


# ---------------------------------------------------------------------------
# Finanzas: Movimientos recurrentes (gastos e ingresos fijos)
# ---------------------------------------------------------------------------
# MovimientoRecurrenteFrecuencia: código -> (nombre, veces al mes para estimar el compromiso mensual).
FRECUENCIAS_RECURRENTE = {
    "D": ("Diaria", Decimal("30")),
    "S": ("Semanal", Decimal("52") / 12),
    "Q": ("Quincenal", Decimal("2")),
    "M": ("Mensual", Decimal("1")),
    "A": ("Anual", Decimal("1") / 12),
}
# MovimientoRecurrenteEstado: A = Activo, P = Pausado, I = Inactivo (eliminado con histórico).
ESTADOS_RECURRENTE = {"A": "Activo", "P": "Pausado", "I": "Inactivo"}
MAX_PENDIENTES_RECURRENTE = 60  # tope de ocurrencias atrasadas que se listan por recurrente


def _dia_recurrente(frecuencia: str, inicio: date, dia) -> Optional[int]:
    """Día de la recurrencia: día del mes (M/A, 1-31) o primer día de la quincena (Q, 1-15; el segundo
    pago cae 15 días después). D y S no usan día (se repiten desde la fecha de inicio)."""
    if frecuencia in ("D", "S"):
        return None
    tope = 15 if frecuencia == "Q" else 31
    if dia in (None, ""):
        d = inicio.day
        return d - 15 if frecuencia == "Q" and d > 15 else d
    try:
        d = int(dia)
    except (TypeError, ValueError):
        raise ServiceError("El día debe ser un número.") from None
    if not 1 <= d <= tope:
        raise ServiceError(f"El día debe estar entre 1 y {tope}"
                           + (" (el segundo pago de la quincena cae 15 días después)." if tope == 15 else "."))
    return d


def iterar_fechas_recurrencia(frecuencia: str, inicio: date, dia: Optional[int], desde: date,
                              fin: Optional[date] = None):
    """Fechas de la recurrencia en orden, desde `desde` (incluida) y nunca antes de `inicio` ni después de `fin`.

    D: cada día · S: cada 7 días desde el inicio · Q: el `dia` y el `dia + 15` de cada mes ·
    M: el `dia` de cada mes · A: el `dia` del mes de inicio cada año. Un día 31 (o 30) se ajusta al
    último día de los meses más cortos.
    """
    desde = max(desde, inicio)

    def candidatas():
        if frecuencia == "D":
            f = desde
            while True:
                yield f
                f += timedelta(days=1)
        elif frecuencia == "S":
            saltos = -(-(desde - inicio).days // 7)  # techo
            f = inicio + timedelta(days=7 * saltos)
            while True:
                yield f
                f += timedelta(days=7)
        elif frecuencia in ("M", "Q"):
            total = desde.year * 12 + desde.month - 1
            while True:
                anio, mes = total // 12, total % 12 + 1
                for d in ((dia, dia + 15) if frecuencia == "Q" else (dia,)):
                    f = _fecha_dia(anio, mes, d)
                    if f >= desde:
                        yield f
                total += 1
        elif frecuencia == "A":
            anio = desde.year
            while True:
                f = _fecha_dia(anio, inicio.month, dia)
                if f >= desde:
                    yield f
                anio += 1
        else:
            raise ServiceError("Frecuencia inválida: use D, S, Q, M o A.")

    for f in candidatas():
        if fin is not None and f > fin:
            return
        yield f


def _siguiente_fecha_recurrente(rec, desde: date) -> Optional[date]:
    return next(iterar_fechas_recurrencia(rec.MovimientoRecurrenteFrecuencia, rec.MovimientoRecurrenteFechaInicio,
                                          rec.MovimientoRecurrenteDia, desde, rec.MovimientoRecurrenteFechaFin), None)


def _get_recurrente(db: Session, familia_id: int, recurrente_id: int) -> MovimientoRecurrente:
    rec = db.scalars(
        select(MovimientoRecurrente)
        .options(selectinload(MovimientoRecurrente.cuenta).selectinload(Cuenta.moneda),
                 selectinload(MovimientoRecurrente.cuenta).selectinload(Cuenta.padre),
                 selectinload(MovimientoRecurrente.categoria), selectinload(MovimientoRecurrente.subcategoria))
        .where(MovimientoRecurrente.MovimientoRecurrenteId == recurrente_id,
               MovimientoRecurrente.FamiliaId == familia_id)
    ).first()
    if rec is None:
        raise ServiceError("El movimiento recurrente no existe.")
    return rec


def obtener_recurrente(db: Session, familia_id: int, recurrente_id: int) -> MovimientoRecurrente:
    return _get_recurrente(db, familia_id, recurrente_id)


def listar_recurrentes(db: Session, familia_id: int, incluir_inactivos: bool = False) -> list[MovimientoRecurrente]:
    """Recurrentes de la familia (activos y pausados; con `incluir_inactivos` también los eliminados con
    histórico), por próxima fecha. Con cuenta, moneda, categoría y subcategoría cargadas."""
    q = (
        select(MovimientoRecurrente)
        .options(joinedload(MovimientoRecurrente.cuenta).joinedload(Cuenta.moneda),
                 joinedload(MovimientoRecurrente.cuenta).joinedload(Cuenta.padre),
                 joinedload(MovimientoRecurrente.categoria), joinedload(MovimientoRecurrente.subcategoria))
        .where(MovimientoRecurrente.FamiliaId == familia_id)
        .order_by(MovimientoRecurrente.MovimientoRecurrenteEstado,
                  MovimientoRecurrente.MovimientoRecurrenteProximaFecha.is_(None),
                  MovimientoRecurrente.MovimientoRecurrenteProximaFecha,
                  func.lower(MovimientoRecurrente.MovimientoRecurrenteDescripcion))
        .execution_options(populate_existing=True)
    )
    if not incluir_inactivos:
        q = q.where(MovimientoRecurrente.MovimientoRecurrenteEstado != "I")
    return list(db.scalars(q))


def _datos_recurrente(db: Session, familia_id: int, cuenta_id, tipo, monto, descripcion, frecuencia,
                      fecha_inicio, dia, fecha_fin, categoria_id, subcategoria_id, automatico=False) -> dict:
    tipo_id = _tipo_movimiento(tipo)
    cuenta = _get_cuenta(db, familia_id, cuenta_id, solo_activa=True)
    categoria_id = _validar_clasificacion(db, familia_id, tipo_id, categoria_id, subcategoria_id)
    if frecuencia not in FRECUENCIAS_RECURRENTE:
        raise ServiceError("Frecuencia inválida: use D (diaria), S (semanal), Q (quincenal), M (mensual) o A (anual).")
    inicio = _fecha(fecha_inicio) if fecha_inicio else reloj.hoy()
    fin = _fecha(fecha_fin) if fecha_fin else None
    if fin is not None and fin < inicio:
        raise ServiceError("La fecha de fin no puede ser anterior a la de inicio.")
    return dict(
        CuentaId=cuenta.CuentaId,
        TipoMovimientoId=tipo_id,
        CategoriaId=categoria_id,
        SubCategoriaId=subcategoria_id,
        MovimientoRecurrenteDescripcion=_texto(descripcion, "Descripción", 250, obligatorio=True),
        MovimientoRecurrenteMonto=_importe(monto, "Monto"),
        MovimientoRecurrenteFrecuencia=frecuencia,
        MovimientoRecurrenteDia=_dia_recurrente(frecuencia, inicio, dia),
        MovimientoRecurrenteFechaInicio=inicio,
        MovimientoRecurrenteFechaFin=fin,
        MovimientoRecurrenteAutomatico=bool(automatico),
    )


def crear_recurrente(
    db: Session,
    familia_id: int,
    cuenta_id: int,
    tipo,
    monto,
    descripcion: str,
    frecuencia: str = "M",
    fecha_inicio=None,
    *,
    dia=None,
    fecha_fin=None,
    categoria_id: Optional[int] = None,
    subcategoria_id: Optional[int] = None,
    automatico: bool = False,
    usuario_id: Optional[int] = None,
) -> MovimientoRecurrente:
    """Crea un gasto o ingreso fijo (arriendo, salario, suscripciones...). No registra nada todavía:
    cada ocurrencia se registra (o se omite) desde los pendientes, con el monto real si varía. Con
    `automatico`, las vencidas se registran solas al abrir la app (`registrar_recurrentes_automaticos`)."""
    datos = _datos_recurrente(db, familia_id, cuenta_id, tipo, monto, descripcion, frecuencia, fecha_inicio, dia,
                              fecha_fin, categoria_id, subcategoria_id, automatico)
    rec = MovimientoRecurrente(FamiliaId=familia_id, MovimientoRecurrenteEstado="A",
                               MovimientoRecurrenteUsuCrea=usuario_id, **datos)
    rec.MovimientoRecurrenteProximaFecha = _siguiente_fecha_recurrente(rec, rec.MovimientoRecurrenteFechaInicio)
    with _transaccion(db):
        db.add(rec)
        db.flush()
    return rec


def actualizar_recurrente(
    db: Session,
    familia_id: int,
    recurrente_id: int,
    cuenta_id: int,
    tipo,
    monto,
    descripcion: str,
    frecuencia: str,
    *,
    dia=None,
    fecha_fin=None,
    categoria_id: Optional[int] = None,
    subcategoria_id: Optional[int] = None,
    automatico: bool = False,
) -> MovimientoRecurrente:
    """Edita el recurrente. Los movimientos ya registrados no cambian; la próxima fecha se recalcula con la
    nueva frecuencia/día a partir de la próxima pendiente actual (no se vuelven a generar fechas pasadas)."""
    rec = _get_recurrente(db, familia_id, recurrente_id)
    if rec.MovimientoRecurrenteEstado == "I":
        raise ServiceError("El recurrente está inactivo.")
    datos = _datos_recurrente(db, familia_id, cuenta_id, tipo, monto, descripcion, frecuencia,
                              rec.MovimientoRecurrenteFechaInicio, dia, fecha_fin, categoria_id, subcategoria_id,
                              automatico)
    desde = rec.MovimientoRecurrenteProximaFecha or rec.MovimientoRecurrenteFechaInicio
    with _transaccion(db):
        for campo, valor in datos.items():
            setattr(rec, campo, valor)
        rec.MovimientoRecurrenteProximaFecha = _siguiente_fecha_recurrente(rec, desde)
    return rec


@dataclass
class OcurrenciaPendiente:
    recurrente: MovimientoRecurrente
    fecha: date


def pendientes_recurrentes(recurrentes: Iterable, hasta: Optional[date] = None) -> list[OcurrenciaPendiente]:
    """Ocurrencias vencidas (fecha <= `hasta`, por defecto hoy) de los recurrentes activos, por fecha.
    Si un recurrente lleva tiempo sin registrarse aparecen todas sus fechas atrasadas (hasta un tope)."""
    hasta = hasta or reloj.hoy()
    res = []
    for rec in recurrentes:
        if rec.MovimientoRecurrenteEstado != "A" or rec.MovimientoRecurrenteProximaFecha is None:
            continue
        for i, f in enumerate(iterar_fechas_recurrencia(
                rec.MovimientoRecurrenteFrecuencia, rec.MovimientoRecurrenteFechaInicio, rec.MovimientoRecurrenteDia,
                rec.MovimientoRecurrenteProximaFecha, rec.MovimientoRecurrenteFechaFin)):
            if f > hasta or i >= MAX_PENDIENTES_RECURRENTE:
                break
            res.append(OcurrenciaPendiente(rec, f))
    res.sort(key=lambda o: (o.fecha, clave_alfabetica(o.recurrente.MovimientoRecurrenteDescripcion)))
    return res


def proximas_recurrentes(recurrentes: Iterable, dias: int = 30, desde: Optional[date] = None) -> list[OcurrenciaPendiente]:
    """Ocurrencias futuras (después de `desde`, por defecto hoy) dentro de los próximos `dias`."""
    desde = desde or reloj.hoy()
    hasta = desde + timedelta(days=dias)
    res = []
    for rec in recurrentes:
        if rec.MovimientoRecurrenteEstado != "A" or rec.MovimientoRecurrenteProximaFecha is None:
            continue
        inicio = max(rec.MovimientoRecurrenteProximaFecha, desde + timedelta(days=1))
        for f in iterar_fechas_recurrencia(rec.MovimientoRecurrenteFrecuencia, rec.MovimientoRecurrenteFechaInicio,
                                           rec.MovimientoRecurrenteDia, inicio, rec.MovimientoRecurrenteFechaFin):
            if f > hasta:
                break
            res.append(OcurrenciaPendiente(rec, f))
    res.sort(key=lambda o: (o.fecha, clave_alfabetica(o.recurrente.MovimientoRecurrenteDescripcion)))
    return res


def _validar_proxima(rec: MovimientoRecurrente, fecha) -> date:
    if rec.MovimientoRecurrenteEstado != "A":
        raise ServiceError(f"'{rec.MovimientoRecurrenteDescripcion}' está "
                           f"{ESTADOS_RECURRENTE.get(rec.MovimientoRecurrenteEstado, '').lower()}.")
    proxima = rec.MovimientoRecurrenteProximaFecha
    if proxima is None:
        raise ServiceError(f"'{rec.MovimientoRecurrenteDescripcion}' ya no tiene ocurrencias pendientes (finalizó).")
    if fecha is not None and _fecha(fecha) != proxima:
        raise ServiceError(f"Las ocurrencias se registran en orden: la siguiente de "
                           f"'{rec.MovimientoRecurrenteDescripcion}' es la del {proxima.strftime('%d/%m/%Y')}.")
    return proxima


def _descripcion_gasto_tarjeta(descripcion: str, cuotas: int) -> str:
    # Recortada: con el ícono y las cuotas no debe pasar de los 250 caracteres del movimiento.
    return f"💳 {descripcion[:225]} ({cuotas} cuota(s))"


def registrar_ocurrencia_recurrente(db: Session, familia_id: int, recurrente_id: int, fecha_ocurrencia=None, *,
                                    monto=None, fecha_registro=None, cuenta_id: Optional[int] = None,
                                    usuario_id: Optional[int] = None, confirmar: bool = True,
                                    tarjeta: Optional[dict] = None) -> Movimiento:
    """Registra la próxima ocurrencia como Movimiento (enlazado al recurrente) y avanza la próxima fecha.

    - `fecha_ocurrencia` (opcional) debe ser la próxima pendiente: las ocurrencias van en orden.
    - `monto` permite el valor real si varía (p. ej. servicios públicos); por defecto el del recurrente.
    - `fecha_registro` es la fecha del movimiento (por defecto la de la ocurrencia) y `cuenta_id` permite
      pagarlo desde otra cuenta esta vez. Si esa cuenta es en otra moneda, `monto` es obligatorio y va en ella.
    - Un Gasto en una tarjeta de crédito queda además como compra en Tarjetas, con las opciones de `tarjeta`:
      `{"cuotas": int, "tasa": % M.V., "etiquetas": [(nombre, monto)]}` (por defecto 1 cuota sin interés).
    """
    rec = _get_recurrente(db, familia_id, recurrente_id)
    proxima = _validar_proxima(rec, fecha_ocurrencia)
    descripcion = rec.MovimientoRecurrenteDescripcion
    cuenta = _get_cuenta(db, familia_id, cuenta_id or rec.CuentaId, solo_activa=True)
    if monto in (None, "") and cuenta.MonedaId != rec.cuenta.MonedaId:
        raise ServiceError(f"'{descripcion}' es en {codigo_moneda(rec.cuenta)} y '{cuenta.CuentaNombre}' en "
                           f"{codigo_moneda(cuenta)}: indica el monto en la moneda de la cuenta.")
    importe = rec.MovimientoRecurrenteMonto if monto in (None, "") else monto
    es_compra = cuenta.CuentaTipo == "TCR" and rec.TipoMovimientoId == TIPO_MOVIMIENTO_GASTO_ID
    if es_compra:
        opciones = tarjeta or {}
        cuotas, tasa = _cuotas(opciones.get("cuotas") or 1), _tasa(opciones.get("tasa") or 0)
        if fecha_registro:
            _fecha_compra(fecha_registro)
        descripcion = _descripcion_gasto_tarjeta(descripcion, cuotas)
    with (_transaccion(db) if confirmar else nullcontext()):
        mov = registrar_movimiento(
            db, familia_id, cuenta.CuentaId, rec.TipoMovimientoId, importe,
            _fecha(fecha_registro) if fecha_registro else proxima,
            categoria_id=rec.CategoriaId, subcategoria_id=rec.SubCategoriaId,
            descripcion=descripcion, usuario_id=usuario_id, confirmar=False)
        mov.MovimientoRecurrenteId = rec.MovimientoRecurrenteId
        if es_compra:
            _compra_de_gasto(db, mov, rec.MovimientoRecurrenteDescripcion, cuotas, tasa,
                             _distribucion_etiquetas(db, familia_id, opciones.get("etiquetas"),
                                                     Decimal(mov.MovimientoMonto)))
        rec.MovimientoRecurrenteProximaFecha = _siguiente_fecha_recurrente(rec, proxima + timedelta(days=1))
        db.flush()
    return mov


def registrar_pendientes_recurrentes(db: Session, familia_id: int, recurrente_ids: Optional[Iterable[int]] = None,
                                     hasta: Optional[date] = None, usuario_id: Optional[int] = None) -> int:
    """Registra en una sola transacción todas las ocurrencias vencidas (de los `recurrente_ids` indicados o de
    todos) con su monto fijo. Si alguna falla (p. ej. cupo insuficiente) no se registra ninguna. Devuelve cuántas.

    Hace lo mismo que `registrar_ocurrencia_recurrente` una por una, pero con la cuenta y la clasificación que trae la
    lista, y envía juntos los movimientos y luego las compras con tarjeta: las consultas no crecen con las
    ocurrencias. Solo el abono a una tarjeta (Ingreso) se registra aparte, porque se aplica a sus compras."""
    recs = recurrentes_visibles(db, familia_id)
    if recurrente_ids is not None:
        ids = {int(i) for i in recurrente_ids}
        recs = [r for r in recs if r.MovimientoRecurrenteId in ids]
    pendientes = pendientes_recurrentes(recs, hasta)
    with _transaccion(db):
        compras: list[tuple[Movimiento, str]] = []  # gastos con tarjeta que aún no tienen su compra
        validados: dict[int, Optional[int]] = {}  # recurrente -> categoría

        def guardar() -> None:
            db.flush()  # da su id a los movimientos (y crea sus copias en cuentas compartidas)
            for mov, nombre in compras:
                _compra_de_gasto(db, mov, nombre, 1, _tasa(0), [], guardar=False)
            if compras:
                db.flush()
                compras.clear()

        for o in pendientes:
            rec = o.recurrente
            tipo_id, descripcion = rec.TipoMovimientoId, rec.MovimientoRecurrenteDescripcion
            proxima = _validar_proxima(rec, o.fecha)
            cuenta = _exigir_cuenta(rec.cuenta, familia_id, solo_activa=True)
            es_tarjeta = cuenta.CuentaTipo == "TCR"
            if es_tarjeta and tipo_id == TIPO_MOVIMIENTO_INGRESO_ID:
                guardar()
                registrar_ocurrencia_recurrente(db, familia_id, rec.MovimientoRecurrenteId, o.fecha,
                                                usuario_id=usuario_id, confirmar=False)
                continue
            importe = _dec(rec.MovimientoRecurrenteMonto, "Monto", estricto=True).quantize(_Q4)
            if rec.MovimientoRecurrenteId not in validados:
                validados[rec.MovimientoRecurrenteId] = _clasificacion_cargada(db, familia_id, rec)
            nuevo_cupo = _cupo_tras_movimiento(cuenta, tipo_id, importe)
            mov = _nuevo_movimiento(cuenta, tipo_id, importe, proxima, validados[rec.MovimientoRecurrenteId],
                                    rec.SubCategoriaId,
                                    _descripcion_gasto_tarjeta(descripcion, 1) if es_tarjeta else descripcion, usuario_id)
            mov.MovimientoRecurrenteId = rec.MovimientoRecurrenteId
            db.add(mov)
            _mover_saldo(cuenta, tipo_id, importe, nuevo_cupo)
            if es_tarjeta:
                compras.append((mov, descripcion))
            rec.MovimientoRecurrenteProximaFecha = _siguiente_fecha_recurrente(rec, proxima + timedelta(days=1))
        guardar()
    return len(pendientes)


def _clasificacion_cargada(db: Session, familia_id: int, rec: MovimientoRecurrente) -> Optional[int]:
    """`_validar_clasificacion()` con la categoría y la subcategoría que el recurrente ya trae cargadas."""
    cat, sub = rec.categoria, rec.subcategoria
    if cat is None or cat.FamiliaId != familia_id:
        return _validar_clasificacion(db, familia_id, rec.TipoMovimientoId, rec.CategoriaId, rec.SubCategoriaId)
    if sub is not None:
        _exigir_subcategoria_de(sub, cat.CategoriaId)
    _exigir_categoria_de(cat, rec.TipoMovimientoId)
    return cat.CategoriaId


@dataclass
class ResultadoAutomaticos:
    registrados: list  # [(descripción, fecha)]
    fallidos: list     # [(descripción, fecha, mensaje)]: quedan como pendientes manuales


def registrar_recurrentes_automaticos(db: Session, familia_id: int, usuario_id: int,
                                      hasta: Optional[date] = None) -> ResultadoAutomaticos:
    """Registra con su monto fijo las ocurrencias vencidas de los recurrentes marcados como automáticos.

    Cada ocurrencia va en su propia transacción: si una falla (p. ej. cupo insuficiente), ese recurrente se
    detiene ahí (van en orden) y queda pendiente para registrarlo a mano; los demás siguen. No hace nada si el
    usuario no puede escribir en la familia (rol de solo lectura)."""
    res = ResultadoAutomaticos([], [])
    if rol_en_familia(db, usuario_id, familia_id) not in (ROL_ADMIN, ROL_MIEMBRO):
        return res
    recs = [r for r in listar_recurrentes(db, familia_id) if r.MovimientoRecurrenteAutomatico]
    visibles = {r.MovimientoRecurrenteId for r in recurrentes_visibles(db, familia_id)}  # el aviso no nombra los demás
    detenidos = set()
    for o in pendientes_recurrentes(recs, hasta):
        rec_id, nombre = o.recurrente.MovimientoRecurrenteId, o.recurrente.MovimientoRecurrenteDescripcion
        if rec_id in detenidos:
            continue
        try:
            registrar_ocurrencia_recurrente(db, familia_id, rec_id, o.fecha, usuario_id=usuario_id)
            if rec_id in visibles:
                res.registrados.append((nombre, o.fecha))
        except ServiceError as e:
            detenidos.add(rec_id)
            if rec_id in visibles:
                res.fallidos.append((nombre, o.fecha, str(e)))
    return res


def omitir_ocurrencia_recurrente(db: Session, familia_id: int, recurrente_id: int, fecha_ocurrencia=None) -> Optional[date]:
    """Salta la próxima ocurrencia sin registrar movimiento (p. ej. un mes que no se pagó). Devuelve la nueva
    próxima fecha (None si el recurrente finalizó)."""
    rec = _get_recurrente(db, familia_id, recurrente_id)
    proxima = _validar_proxima(rec, fecha_ocurrencia)
    with _transaccion(db):
        rec.MovimientoRecurrenteProximaFecha = _siguiente_fecha_recurrente(rec, proxima + timedelta(days=1))
    return rec.MovimientoRecurrenteProximaFecha


def pausar_recurrente(db: Session, familia_id: int, recurrente_id: int) -> MovimientoRecurrente:
    rec = _get_recurrente(db, familia_id, recurrente_id)
    if rec.MovimientoRecurrenteEstado != "A":
        raise ServiceError("Solo se pueden pausar recurrentes activos.")
    with _transaccion(db):
        rec.MovimientoRecurrenteEstado = "P"
    return rec


def reanudar_recurrente(db: Session, familia_id: int, recurrente_id: int, hoy: Optional[date] = None) -> MovimientoRecurrente:
    """Reactiva un recurrente pausado. Las fechas que pasaron durante la pausa no se generan: la próxima
    fecha pasa a ser la primera desde hoy."""
    rec = _get_recurrente(db, familia_id, recurrente_id)
    if rec.MovimientoRecurrenteEstado != "P":
        raise ServiceError("El recurrente no está pausado.")
    hoy = hoy or reloj.hoy()
    with _transaccion(db):
        rec.MovimientoRecurrenteEstado = "A"
        if rec.MovimientoRecurrenteProximaFecha is not None and rec.MovimientoRecurrenteProximaFecha < hoy:
            rec.MovimientoRecurrenteProximaFecha = _siguiente_fecha_recurrente(rec, hoy)
    return rec


def eliminar_recurrente(db: Session, familia_id: int, recurrente_id: int) -> bool:
    """Elimina el recurrente si nunca generó movimientos; si generó, lo inactiva para conservar el enlace del
    histórico. Los movimientos ya registrados no se tocan. Devuelve True si se eliminó."""
    rec = _get_recurrente(db, familia_id, recurrente_id)
    en_uso = db.scalar(select(func.count()).where(Movimiento.MovimientoRecurrenteId == recurrente_id))
    with _transaccion(db):
        if en_uso:
            rec.MovimientoRecurrenteEstado = "I"
            rec.MovimientoRecurrenteProximaFecha = None
        else:
            db.delete(rec)
    return not en_uso


def ultimos_movimientos_recurrente(db: Session, familia_id: int, recurrente_id: int, limite: int = 12) -> list[Movimiento]:
    return list(db.scalars(
        select(Movimiento).options(joinedload(Movimiento.cuenta).joinedload(Cuenta.moneda))
        .where(Movimiento.FamiliaId == familia_id, Movimiento.MovimientoRecurrenteId == recurrente_id,
               _filtro_movimientos(db, familia_id))
        .order_by(Movimiento.MovimientoFecha.desc(), Movimiento.MovimientoId.desc()).limit(limite)))


@dataclass
class ResumenRecurrentes:
    moneda: Optional[Moneda]
    ingresos_mes: Decimal
    gastos_mes: Decimal


def resumen_recurrentes(recurrentes: Iterable) -> list[ResumenRecurrentes]:
    """Compromiso mensual estimado de los recurrentes activos (frecuencia llevada a un mes), por moneda."""
    grupos: dict[int, list] = {}
    for r in recurrentes:
        if r.MovimientoRecurrenteEstado == "A" and r.MovimientoRecurrenteProximaFecha is not None:
            grupos.setdefault(r.cuenta.MonedaId, []).append(r)
    res = []
    for mon_id in sorted(grupos, key=lambda i: i != DEFAULT_MONEDA_ID):
        grupo = grupos[mon_id]

        def mensual(r):
            return Decimal(r.MovimientoRecurrenteMonto) * FRECUENCIAS_RECURRENTE[r.MovimientoRecurrenteFrecuencia][1]

        res.append(ResumenRecurrentes(
            moneda=grupo[0].cuenta.moneda,
            ingresos_mes=sum((mensual(r) for r in grupo if r.TipoMovimientoId == TIPO_MOVIMIENTO_INGRESO_ID), _CERO),
            gastos_mes=sum((mensual(r) for r in grupo if r.TipoMovimientoId != TIPO_MOVIMIENTO_INGRESO_ID), _CERO),
        ))
    return res


def describir_frecuencia(rec: MovimientoRecurrente) -> str:
    """'Mensual, día 5' · 'Quincenal, días 15 y 30' · 'Semanal (desde el 03/01/2027)' · 'Anual, 10 de marzo'."""
    f, d = rec.MovimientoRecurrenteFrecuencia, rec.MovimientoRecurrenteDia
    nombre = FRECUENCIAS_RECURRENTE.get(f, (f,))[0]
    if f == "M":
        return f"{nombre}, día {d}"
    if f == "Q":
        return f"{nombre}, días {d} y {d + 15}"
    if f == "A":
        meses = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
                 "noviembre", "diciembre"]
        return f"{nombre}, {d} de {meses[rec.MovimientoRecurrenteFechaInicio.month - 1]}"
    if f == "S":
        dias = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábados", "domingos"]
        return f"{nombre}, los {dias[rec.MovimientoRecurrenteFechaInicio.weekday()]}"
    return nombre


# ---------------------------------------------------------------------------
# Finanzas: Préstamos entre personas
#   O = Otorgado: dinero que le presté a otra persona (me deben).
#   R = Recibido: dinero que otra persona me prestó (debo).
# Los créditos con bancos (tabla de amortización) van en la sección Créditos.
# ---------------------------------------------------------------------------
PRESTAMO_OTORGADO = "O"
PRESTAMO_RECIBIDO = "R"
TIPOS_PRESTAMO = {PRESTAMO_OTORGADO: "Me deben", PRESTAMO_RECIBIDO: "Debo"}
ESTADOS_PRESTAMO = {"A": "Activo", "P": "Pagado", "C": "Condonado"}


def _tipo_prestamo(tipo: str) -> str:
    if tipo not in TIPOS_PRESTAMO:
        raise ServiceError("Tipo de préstamo inválido: use 'O' (otorgado) o 'R' (recibido).")
    return tipo


def es_prestamo_recibido(prestamo) -> bool:
    return prestamo.PrestamoTipo == PRESTAMO_RECIBIDO


def describir_prestamo(prestamo) -> str:
    """'préstamo a Juan' (me deben) o 'préstamo de Juan' (debo)."""
    return f"préstamo {'de' if es_prestamo_recibido(prestamo) else 'a'} {prestamo.PrestamoContraparte}"


def _opciones_prestamo():
    from models import Prestamo, PrestamoAbono

    return (selectinload(Prestamo.abonos).joinedload(PrestamoAbono.cuenta).joinedload(Cuenta.padre),
            selectinload(Prestamo.abonos).joinedload(PrestamoAbono.movimiento),
            joinedload(Prestamo.cuenta).joinedload(Cuenta.moneda),
            joinedload(Prestamo.cuenta).joinedload(Cuenta.padre),
            joinedload(Prestamo.moneda))


def _get_prestamo(db: Session, familia_id: int, prestamo_id: int):
    from models import Prestamo

    prestamo = db.scalars(
        select(Prestamo).options(*_opciones_prestamo())
        .where(Prestamo.PrestamoId == prestamo_id, Prestamo.FamiliaId == familia_id)
    ).first()
    if prestamo is None:
        raise ServiceError("El préstamo no existe.")
    if prestamo.cuenta is not None:
        _exigir_gestion_cuenta(prestamo.cuenta)
    return prestamo


def obtener_prestamo(db: Session, familia_id: int, prestamo_id: int):
    return _get_prestamo(db, familia_id, prestamo_id)


def listar_prestamos(db: Session, familia_id: int, incluir_cerrados: bool = False,
                     tipo: Optional[str] = PRESTAMO_OTORGADO) -> list:
    """Préstamos del `tipo` indicado (O = me deben, R = debo; None = ambos), activos primero, por próximo pago y fecha, con
    abonos, cuenta y moneda cargados. No incluye los de cuentas privadas de otra persona."""
    from models import Prestamo

    def _orden(p):
        pago = proximo_pago_prestamo(p)
        return p.PrestamoEstado != "A", pago is None, pago.fecha if pago else date.max

    q = (
        select(Prestamo).options(*_opciones_prestamo())
        .where(Prestamo.FamiliaId == familia_id)
        .order_by((Prestamo.PrestamoEstado != "A"), Prestamo.PrestamoFechaVence.is_(None),
                  Prestamo.PrestamoFechaVence, Prestamo.PrestamoFecha, Prestamo.PrestamoId)
        .execution_options(populate_existing=True)
    )
    if tipo is not None:
        q = q.where(Prestamo.PrestamoTipo == _tipo_prestamo(tipo))
    if not incluir_cerrados:
        q = q.where(Prestamo.PrestamoEstado == "A")
    return sorted((p for p in db.scalars(q) if p.cuenta is None or saldo_visible(p.cuenta)), key=_orden)  # la próxima cuota se calcula con los pagos: no se ordena en la BD


def listar_contrapartes(db: Session, familia_id: int, tipo: str = PRESTAMO_OTORGADO) -> list[str]:
    """Personas con las que ya tengo préstamos del `tipo` (para sugerirlas al registrar otro)."""
    from models import Prestamo

    q = select(Prestamo.PrestamoContraparte).distinct().where(
        Prestamo.FamiliaId == familia_id, Prestamo.PrestamoTipo == _tipo_prestamo(tipo))
    if ocultas := _ids_cuentas_ocultas(db, familia_id):  # no se sugieren las personas de préstamos ocultos
        q = q.where(or_(Prestamo.CuentaId.is_(None), Prestamo.CuentaId.not_in(ocultas)))
    nombres = db.scalars(q)
    return sorted(set(nombres), key=clave_alfabetica)


def _cuenta_prestamo(db: Session, familia_id: int, cuenta_id) -> Optional[Cuenta]:
    if cuenta_id in (None, ""):
        return None
    cuenta = _get_cuenta(db, familia_id, int(cuenta_id), solo_activa=True)
    if cuenta.CuentaTipo != "AHO":
        raise ServiceError("Los préstamos se manejan con cuentas de ahorro / efectivo, no con tarjetas de crédito.")
    return cuenta


def _tasa_prestamo(tasa_mensual) -> Optional[Decimal]:
    if tasa_mensual in (None, "") or Decimal(str(tasa_mensual)) == 0:
        return None
    tasa = _dec(tasa_mensual, "Tasa mensual")
    if tasa > 100:
        raise ServiceError("La tasa mensual debe estar entre 0 y 100 %.")
    return tasa.quantize(_Q4)


def _acordar_cuota_prestamo(prestamo, cuota_fija, proxima_cuota, moneda: Optional[Moneda]) -> None:
    """Fija (o quita, con `cuota_fija` vacía) la cuota mensual del préstamo a partir de `proxima_cuota`.

    Los pagos ya registrados no cubren cuotas del acuerdo nuevo. Si el acuerdo no cambia, no se toca."""
    if cuota_fija in (None, ""):
        prestamo.PrestamoCuotaValor = prestamo.PrestamoCuotaFecha = prestamo.PrestamoCuotaDesde = None
        return
    cuota = _dec(cuota_fija, "Valor de la cuota", estricto=True).quantize(_Q4)
    if not proxima_cuota:
        raise ServiceError("Indica la fecha de la próxima cuota.")
    proxima = _fecha(proxima_cuota)
    if proxima < prestamo.PrestamoFecha:
        raise ServiceError("La próxima cuota no puede ser anterior a la fecha del préstamo.")
    interes = interes_mensual_prestamo(prestamo)
    if cuota <= interes:
        raise ServiceError(f"La cuota debe ser mayor que el interés mensual ({fmt_monto(interes, moneda)}); "
                           "si no, el préstamo nunca se termina de pagar.")
    actual = proxima_cuota_prestamo(prestamo)
    if actual is not None and actual.fecha == proxima and Decimal(prestamo.PrestamoCuotaValor) == cuota:
        return
    prestamo.PrestamoCuotaValor = cuota
    prestamo.PrestamoCuotaFecha = proxima
    prestamo.PrestamoCuotaDesde = datetime.now()


def crear_prestamo(
    db: Session,
    familia_id: int,
    contraparte: str,
    monto,
    fecha=None,
    cuenta_id: Optional[int] = None,
    *,
    descontar_de_cuenta: bool = True,
    saldo_actual=None,
    tasa_mensual=None,
    fecha_vence=None,
    descripcion: Optional[str] = None,
    usuario_id: Optional[int] = None,
    tipo: str = PRESTAMO_OTORGADO,
    cuota_fija=None,
    proxima_cuota=None,
):
    """Registra un préstamo entre personas.

    - `tipo='O'`: le presté a otra persona. Con `descontar_de_cuenta`, el monto sale de la cuenta.
    - `tipo='R'`: otra persona me prestó. Con `descontar_de_cuenta` (mover la cuenta), el monto entra a ella.
    - El movimiento de capital es como una transferencia: no es gasto ni ingreso y no cuenta en el
      presupuesto. Sin `descontar_de_cuenta` (préstamo anterior a la app o en efectivo fuera de mis cuentas)
      no toca saldos.
    - `saldo_actual` (≤ monto) permite registrar un préstamo que ya tiene parte pagada.
    - La moneda es la de la cuenta (o la moneda base si no hay cuenta).
    - `tasa_mensual` es informativa (% mensual simple acordado); los intereses se registran al pagarse.
    - `cuota_fija` (opcional): valor que se paga cada mes, con intereses incluidos, desde `proxima_cuota`.
    """
    from models import Prestamo

    tipo = _tipo_prestamo(tipo)
    recibido = tipo == PRESTAMO_RECIBIDO
    contraparte = _texto(contraparte, "Persona", 150, obligatorio=True)
    capital = _importe(monto, "Monto prestado")
    saldo = capital if saldo_actual in (None, "") else _dec(saldo_actual, "Saldo pendiente").quantize(_Q4)
    if saldo > capital:
        raise ServiceError("El saldo pendiente no puede ser mayor que el monto prestado.")
    if saldo <= 0:
        raise ServiceError("El saldo pendiente debe ser mayor que 0 (si ya se pagó todo, no hace falta registrarlo).")
    cuenta = _cuenta_prestamo(db, familia_id, cuenta_id)
    if cuenta is not None:
        _exigir_gestion_cuenta(cuenta)  # un préstamo de una cuenta privada solo lo ve su titular
    if descontar_de_cuenta and cuenta is None:
        raise ServiceError(f"Elige la cuenta {'a donde llegó' if recibido else 'de donde salió'} el dinero.")
    fecha = _fecha(fecha) if fecha else reloj.hoy()
    vence = _fecha(fecha_vence) if fecha_vence else None
    if vence is not None and vence < fecha:
        raise ServiceError("La fecha de pago acordada no puede ser anterior a la fecha del préstamo.")
    if descontar_de_cuenta and not recibido and capital > Decimal(cuenta.CuentaSaldoActual or 0):
        raise ServiceError(f"Saldo insuficiente en '{nombre_cuenta(cuenta)}': disponible "
                           f"{_fmt_saldo(cuenta, cuenta.CuentaSaldoActual)}.")
    prestamo = Prestamo(
        FamiliaId=familia_id,
        CuentaId=cuenta.CuentaId if cuenta else None,
        MonedaId=cuenta.MonedaId if cuenta else DEFAULT_MONEDA_ID,
        PrestamoTipo=tipo,
        PrestamoContraparte=contraparte,
        PrestamoMonto=capital,
        PrestamoSaldo=saldo,
        PrestamoTasa=_tasa_prestamo(tasa_mensual),
        PrestamoFecha=fecha,
        PrestamoFechaVence=vence,
        PrestamoDescripcion=_texto(descripcion, "Descripción", 250),
        PrestamoEstado="A",
        PrestamoDescontoCuenta=bool(descontar_de_cuenta),
        PrestamoUsuCrea=usuario_id,
    )
    _acordar_cuota_prestamo(prestamo, cuota_fija, proxima_cuota, cuenta.moneda if cuenta else None)
    with _transaccion(db):
        db.add(prestamo)
        if descontar_de_cuenta:
            cuenta.CuentaSaldoActual = Decimal(cuenta.CuentaSaldoActual or 0) + (capital if recibido else -capital)
        db.flush()
    return prestamo


def actualizar_datos_prestamo(db: Session, familia_id: int, prestamo_id: int, contraparte: str, *,
                              descripcion: Optional[str] = None, fecha_vence=None, tasa_mensual=None,
                              cuota_fija=None, proxima_cuota=None):
    """Corrige persona, descripción, fecha de pago acordada, tasa informativa y cuota fija (no toca montos ni
    saldos). Sin `cuota_fija`, el préstamo queda con pagos libres."""
    prestamo = _get_prestamo(db, familia_id, prestamo_id)
    vence = _fecha(fecha_vence) if fecha_vence else None
    if vence is not None and vence < prestamo.PrestamoFecha:
        raise ServiceError("La fecha de pago acordada no puede ser anterior a la fecha del préstamo.")
    with _transaccion(db):
        prestamo.PrestamoContraparte = _texto(contraparte, "Persona", 150, obligatorio=True)
        prestamo.PrestamoDescripcion = _texto(descripcion, "Descripción", 250)
        prestamo.PrestamoFechaVence = vence
        prestamo.PrestamoTasa = _tasa_prestamo(tasa_mensual)
        _acordar_cuota_prestamo(prestamo, cuota_fija, proxima_cuota, prestamo.moneda)
    return prestamo


def prestamo_sin_tasa(prestamo) -> bool:
    """Préstamo de 'solo el valor': no se acordó una tasa de interés."""
    return not prestamo.PrestamoTasa


def repartir_pago_prestamo(prestamo, valor) -> tuple[Decimal, Decimal]:
    """Para préstamos de 'solo el valor': divide un pago único en (capital, intereses).

    El pago abona primero al saldo pendiente; lo que exceda el saldo se toma como intereses (o ganancia
    acordada de palabra, sin tasa)."""
    valor = _dec(valor or 0, "Valor del pago").quantize(_Q4)
    saldo = Decimal(prestamo.PrestamoSaldo or 0)
    capital = min(valor, saldo)
    return capital, valor - capital


def registrar_abono_prestamo(db: Session, familia_id: int, prestamo_id: int, capital, interes=0,
                             cuenta_id: Optional[int] = None, fecha=None, *, subcategoria_id: Optional[int] = None,
                             descripcion: Optional[str] = None, usuario_id: Optional[int] = None):
    """Registra un pago del préstamo, en una transacción.

    - Me deben (`O`): el deudor me paga. `capital` vuelve a `cuenta_id` (no es ingreso: es mi dinero) y
      `interes` se registra como Ingreso.
    - Debo (`R`): yo le pago al prestamista. `capital` sale de `cuenta_id` (no es gasto) y `interes` se
      registra como Gasto (cuenta en el presupuesto de `subcategoria_id`). Valida que el saldo alcance.
    - Sin cuenta, el pago fue en efectivo fuera de mis cuentas: solo reduce el saldo del préstamo.
    - `capital` reduce el saldo del préstamo; si llega a 0, queda Pagado (`P`).
    """
    from models import PrestamoAbono

    prestamo = _get_prestamo(db, familia_id, prestamo_id)
    recibido = es_prestamo_recibido(prestamo)
    if prestamo.PrestamoEstado != "A":
        raise ServiceError(f"El {describir_prestamo(prestamo)} ya no está activo.")
    cap = _dec(capital or 0, "Abono a capital").quantize(_Q4)
    inte = _dec(interes or 0, "Intereses").quantize(_Q4)
    if cap + inte <= 0:
        raise ServiceError("Indica cuánto se pagó (capital y/o intereses).")
    saldo = Decimal(prestamo.PrestamoSaldo)
    if cap > saldo:
        raise ServiceError(f"El abono a capital supera el saldo pendiente "
                           f"({fmt_monto(saldo, prestamo.moneda)}). Registra el excedente como intereses.")
    cuenta = _cuenta_prestamo(db, familia_id, cuenta_id)
    if cuenta is not None and cuenta.MonedaId != prestamo.MonedaId:
        raise ServiceError("La cuenta debe estar en la misma moneda del préstamo.")
    if recibido and cuenta is not None and cap + inte > Decimal(cuenta.CuentaSaldoActual or 0):
        raise ServiceError(f"Saldo insuficiente en '{nombre_cuenta(cuenta)}': disponible "
                           f"{_fmt_saldo(cuenta, cuenta.CuentaSaldoActual)}.")
    fecha = _fecha(fecha) if fecha else reloj.hoy()
    if fecha < prestamo.PrestamoFecha:
        raise ServiceError("La fecha del pago no puede ser anterior a la fecha del préstamo.")
    abono = PrestamoAbono(
        PrestamoId=prestamo.PrestamoId,
        CuentaId=cuenta.CuentaId if cuenta else None,
        PrestamoAbonoFecha=fecha,
        PrestamoAbonoCapital=cap,
        PrestamoAbonoInteres=inte,
        PrestamoAbonoDescripcion=_texto(descripcion, "Descripción", 250),
        PrestamoAbonoUsuCrea=usuario_id,
    )
    with _transaccion(db):
        if cuenta is not None:
            if inte > 0:
                mov = registrar_movimiento(db, familia_id, cuenta.CuentaId, "Gasto" if recibido else "Ingreso",
                                           inte, fecha, subcategoria_id=subcategoria_id,
                                           descripcion=f"Intereses {describir_prestamo(prestamo)}",
                                           usuario_id=usuario_id, confirmar=False)
                abono.MovimientoId = mov.MovimientoId
            cuenta.CuentaSaldoActual = Decimal(cuenta.CuentaSaldoActual or 0) + (-cap if recibido else cap)
        prestamo.abonos.append(abono)
        prestamo.PrestamoSaldo = saldo - cap
        if prestamo.PrestamoSaldo <= 0:
            prestamo.PrestamoEstado = "P"
        db.flush()
    return abono


def eliminar_abono_prestamo(db: Session, familia_id: int, prestamo_id: int, abono_id: int) -> None:
    """Borra un pago registrado por error: el capital vuelve al saldo del préstamo, la cuenta se revierte
    (me deben: sale lo que entró; debo: vuelve lo que salió), se elimina el movimiento de intereses y, si
    estaba Pagado, el préstamo vuelve a quedar Activo."""
    prestamo = _get_prestamo(db, familia_id, prestamo_id)
    recibido = es_prestamo_recibido(prestamo)
    abono = next((a for a in prestamo.abonos if a.PrestamoAbonoId == int(abono_id)), None)
    if abono is None:
        raise ServiceError("El pago no pertenece a este préstamo.")
    if prestamo.PrestamoEstado == "C":
        raise ServiceError("El préstamo está condonado: reactívalo antes de corregir sus pagos.")
    cap = Decimal(abono.PrestamoAbonoCapital)
    mov = abono.movimiento
    with _transaccion(db):
        if abono.cuenta is not None:
            _devolver_saldo(abono.cuenta, cap if recibido else -cap)
        if mov is not None and mov.MovimientoEstado == "A":
            importe = Decimal(mov.MovimientoMonto)
            revertir = -importe if mov.TipoMovimientoId == TIPO_MOVIMIENTO_INGRESO_ID else importe
            _devolver_saldo(mov.cuenta, revertir)
        prestamo.abonos.remove(abono)  # delete-orphan
        db.flush()
        if mov is not None:
            db.delete(mov)
        prestamo.PrestamoSaldo = Decimal(prestamo.PrestamoSaldo) + cap
        if prestamo.PrestamoSaldo > 0:
            prestamo.PrestamoEstado = "A"
        db.flush()


def condonar_prestamo(db: Session, familia_id: int, prestamo_id: int):
    """Perdona el saldo pendiente: el préstamo queda Condonado (`C`) conservando el saldo que no se cobró."""
    prestamo = _get_prestamo(db, familia_id, prestamo_id)
    if prestamo.PrestamoEstado != "A":
        raise ServiceError("Solo se pueden condonar préstamos activos.")
    with _transaccion(db):
        prestamo.PrestamoEstado = "C"
    return prestamo


def reactivar_prestamo(db: Session, familia_id: int, prestamo_id: int):
    """Deshace una condonación: el préstamo vuelve a estar Activo con su saldo pendiente."""
    prestamo = _get_prestamo(db, familia_id, prestamo_id)
    if prestamo.PrestamoEstado != "C":
        raise ServiceError("Solo se pueden reactivar préstamos condonados.")
    with _transaccion(db):
        prestamo.PrestamoEstado = "A"
    return prestamo


def eliminar_prestamo(db: Session, familia_id: int, prestamo_id: int) -> None:
    """Borra un préstamo registrado por error (solo si no tiene pagos). Si al crearlo se movió el saldo de una
    cuenta, se revierte (me deben: el monto vuelve a la cuenta; debo: el monto sale de ella)."""
    prestamo = _get_prestamo(db, familia_id, prestamo_id)
    if prestamo.abonos:
        raise ServiceError("El préstamo ya tiene pagos registrados: elimínalos primero o condónalo.")
    monto = Decimal(prestamo.PrestamoMonto)
    with _transaccion(db):
        if prestamo.PrestamoDescontoCuenta and prestamo.cuenta is not None:
            _devolver_saldo(prestamo.cuenta, -monto if es_prestamo_recibido(prestamo) else monto)
        db.delete(prestamo)


def abonos_prestamo(prestamo) -> list:
    """Pagos del préstamo, del más reciente al más antiguo."""
    return sorted(prestamo.abonos, key=lambda a: (a.PrestamoAbonoFecha, a.PrestamoAbonoId or 0), reverse=True)


def recuperado_prestamo(prestamo) -> Decimal:
    """Capital que ya me devolvieron (incluye lo devuelto antes de registrarlo en la app)."""
    return Decimal(prestamo.PrestamoMonto) - Decimal(prestamo.PrestamoSaldo)


def intereses_prestamo(prestamo) -> Decimal:
    return sum((Decimal(a.PrestamoAbonoInteres) for a in prestamo.abonos), _CERO)


def interes_mensual_prestamo(prestamo) -> Decimal:
    """Interés de un mes sobre el saldo actual con la tasa acordada (0 si no hay tasa)."""
    if not prestamo.PrestamoTasa:
        return _CERO
    return _q2(Decimal(prestamo.PrestamoSaldo) * Decimal(prestamo.PrestamoTasa) / 100)


@dataclass
class PagoPrestamo:
    fecha: date
    monto: Decimal
    es_cuota: bool  # False = pago total del saldo en la fecha acordada


def proxima_cuota_prestamo(prestamo) -> Optional[PagoPrestamo]:
    """Próxima cuota fija por pagar y lo que falta de ella (None si no hay cuota fija o no está activo).

    Los pagos (capital + intereses) registrados desde que se acordó la cuota cubren las cuotas en orden: un
    pago parcial reduce la siguiente y uno mayor adelanta cuotas. La última no supera lo que se debe."""
    if prestamo.PrestamoEstado != "A" or not prestamo.PrestamoCuotaValor:
        return None
    cuota = Decimal(prestamo.PrestamoCuotaValor)
    pagado = sum((Decimal(a.PrestamoAbonoCapital) + Decimal(a.PrestamoAbonoInteres) for a in prestamo.abonos
                  if a.PrestamoAbonoFechaCrea >= prestamo.PrestamoCuotaDesde), _CERO)
    cubiertas, parcial = divmod(pagado, cuota)
    inicio = prestamo.PrestamoCuotaFecha
    return PagoPrestamo(fecha=_corte_desplazado(inicio, inicio.day, int(cubiertas)),
                        monto=min(cuota - parcial, Decimal(prestamo.PrestamoSaldo) + interes_mensual_prestamo(prestamo)),
                        es_cuota=True)


def proximo_pago_prestamo(prestamo) -> Optional[PagoPrestamo]:
    """Lo primero que vence del préstamo: la próxima cuota fija o el saldo total en la fecha acordada."""
    if prestamo.PrestamoEstado != "A":
        return None
    cuota, vence = proxima_cuota_prestamo(prestamo), prestamo.PrestamoFechaVence
    if vence is not None and (cuota is None or vence <= cuota.fecha):
        return PagoPrestamo(fecha=vence, monto=Decimal(prestamo.PrestamoSaldo), es_cuota=False)
    return cuota


def cuotas_restantes_prestamo(saldo, tasa_mensual, cuota) -> Optional[int]:
    """Cuotas mensuales que faltan para saldar (None si la cuota no cubre los intereses)."""
    return meses_para_saldar(saldo, Decimal(str(tasa_mensual or 0)) / 100, cuota)


def cuotas_atrasadas_prestamo(prestamo, hoy: Optional[date] = None) -> int:
    """Cuotas fijas cuya fecha ya pasó sin pagarse completas (máximo, las que faltan para saldar)."""
    hoy, proxima = hoy or reloj.hoy(), proxima_cuota_prestamo(prestamo)
    if proxima is None or proxima.fecha >= hoy:
        return 0
    dia = prestamo.PrestamoCuotaFecha.day
    n = 1
    while _corte_desplazado(proxima.fecha, dia, n) < hoy:
        n += 1
    restantes = cuotas_restantes_prestamo(prestamo.PrestamoSaldo, prestamo.PrestamoTasa, prestamo.PrestamoCuotaValor)
    return min(n, restantes) if restantes else n


def siguiente_mes(fecha: date, hoy: Optional[date] = None) -> date:
    """Primera fecha mensual después de `fecha` (mismo día del mes) que no haya pasado."""
    hoy, n = hoy or reloj.hoy(), 1
    while _corte_desplazado(fecha, fecha.day, n) < hoy:
        n += 1
    return _corte_desplazado(fecha, fecha.day, n)


def prestamo_vencido(prestamo, hoy: Optional[date] = None) -> bool:
    """Tiene una cuota fija atrasada o ya pasó la fecha de pago acordada."""
    pago = proximo_pago_prestamo(prestamo)
    return pago is not None and pago.fecha < (hoy or reloj.hoy())


@dataclass
class ResumenPrestamos:
    moneda: Optional[Moneda]
    por_cobrar: Decimal  # saldo de los préstamos activos
    recuperado: Decimal  # capital devuelto de los préstamos activos
    intereses: Decimal  # intereses cobrados (todos los préstamos)
    activos: int
    vencidos: int
    proximo_vence: Optional[date]
    proximo_deudor: Optional[str]


def resumen_prestamos(prestamos: Iterable) -> list[ResumenPrestamos]:
    """Métricas de los préstamos otorgados agrupadas por moneda (no se suman montos de monedas distintas)."""
    grupos: dict[int, list] = {}
    for p in prestamos:
        grupos.setdefault(p.MonedaId, []).append(p)
    res = []
    for mon_id in sorted(grupos, key=lambda i: i != DEFAULT_MONEDA_ID):
        grupo = grupos[mon_id]
        activos = [p for p in grupo if p.PrestamoEstado == "A"]
        pagos = [(pago, p) for p in activos if (pago := proximo_pago_prestamo(p)) is not None]
        pago, primero = min(pagos, key=lambda x: x[0].fecha, default=(None, None))
        res.append(ResumenPrestamos(
            moneda=grupo[0].moneda,
            por_cobrar=sum((Decimal(p.PrestamoSaldo) for p in activos), _CERO),
            recuperado=sum((recuperado_prestamo(p) for p in activos), _CERO),
            intereses=sum((intereses_prestamo(p) for p in grupo), _CERO),
            activos=len(activos),
            vencidos=sum(1 for p in activos if prestamo_vencido(p)),
            proximo_vence=pago.fecha if pago else None,
            proximo_deudor=primero.PrestamoContraparte if primero else None,
        ))
    return res


# ---------------------------------------------------------------------------
# Hogar: calendario de notas y eventos
# ---------------------------------------------------------------------------
TIPOS_CALENDARIO = {"E": "Evento", "N": "Nota"}
TITULO_CALENDARIO_MAX = 150
DETALLE_CALENDARIO_MAX = 500
DIAS_PROXIMOS_CALENDARIO = 14


def _tipo_calendario(tipo: Optional[str]) -> str:
    t = (tipo or "").strip().upper()
    if t not in TIPOS_CALENDARIO:
        raise ServiceError("Tipo inválido: elige Evento o Nota.")
    return t


def _hora(valor) -> Optional[hora_dia]:
    if valor is None or valor == "":
        return None
    if isinstance(valor, datetime):
        return valor.time().replace(second=0, microsecond=0)
    if isinstance(valor, hora_dia):
        return valor.replace(second=0, microsecond=0)
    try:
        return hora_dia.fromisoformat(str(valor)).replace(second=0, microsecond=0)
    except ValueError:
        raise ServiceError("Hora inválida (use HH:MM).") from None


def _color_calendario(valor: Optional[str]) -> Optional[str]:
    """Color propio de la nota o evento; vacío = el color de su tipo (azul evento, dorado nota)."""
    v = (valor or "").strip()
    return _color(v) if v else None


def _get_nota_calendario(db: Session, familia_id: int, nota_id: int) -> CalendarioNota:
    nota = db.scalars(select(CalendarioNota).where(CalendarioNota.CalendarioNotaId == nota_id,
                                                   CalendarioNota.FamiliaId == familia_id)).first()
    if nota is None:
        raise ServiceError("La nota o evento no existe o ya fue eliminado.")
    return nota


def _orden_calendario():
    """Por fecha; en cada día primero lo que es de todo el día, luego por hora."""
    # case() y no un booleano: SQL Server no admite comparaciones directas en ORDER BY.
    return (CalendarioNota.CalendarioNotaFecha, case((CalendarioNota.CalendarioNotaHora.is_(None), 0), else_=1),
            CalendarioNota.CalendarioNotaHora, CalendarioNota.CalendarioNotaId)


def listar_calendario(db: Session, familia_id: int, desde, hasta, *, dia=None) -> list[CalendarioNota]:
    """Notas y eventos entre `desde` y `hasta` (inclusive) y, con `dia`, también los de ese día aunque quede fuera."""
    d, h = _fecha(desde), _fecha(hasta)
    if d > h:
        raise ServiceError("La fecha inicial no puede ser posterior a la final.")
    fechas = CalendarioNota.CalendarioNotaFecha.between(d, h)
    if dia is not None and not d <= _fecha(dia) <= h:
        fechas = or_(fechas, CalendarioNota.CalendarioNotaFecha == _fecha(dia))
    return list(db.scalars(
        select(CalendarioNota)
        .where(CalendarioNota.FamiliaId == familia_id, fechas)
        .order_by(*_orden_calendario())
        .execution_options(populate_existing=True)))


def proximas_notas_calendario(notas: list[CalendarioNota], hoy: date,
                              dias: int = DIAS_PROXIMOS_CALENDARIO) -> list[CalendarioNota]:
    """De `notas` (`listar_calendario`), lo anotado desde hoy hasta dentro de `dias` días (Dashboard)."""
    return [n for n in notas if hoy <= n.CalendarioNotaFecha <= hoy + timedelta(days=dias)]


def crear_nota_calendario(db: Session, familia_id: int, fecha, tipo: str, titulo: str, *,
                          detalle: Optional[str] = None, hora=None, color: Optional[str] = None,
                          usuario_id: Optional[int] = None) -> CalendarioNota:
    nota = CalendarioNota(
        FamiliaId=familia_id,
        CalendarioNotaFecha=_fecha(fecha),
        CalendarioNotaTipo=_tipo_calendario(tipo),
        CalendarioNotaTitulo=_texto(titulo, "Título", TITULO_CALENDARIO_MAX, obligatorio=True),
        CalendarioNotaDetalle=_texto(detalle, "Detalle", DETALLE_CALENDARIO_MAX),
        CalendarioNotaHora=_hora(hora),
        CalendarioNotaColor=_color_calendario(color),
        CalendarioNotaUsuCrea=usuario_id,
    )
    with _transaccion(db):
        db.add(nota)
    return nota


def actualizar_nota_calendario(db: Session, familia_id: int, nota_id: int, *, fecha, tipo: str, titulo: str,
                               detalle: Optional[str] = None, hora=None,
                               color: Optional[str] = None) -> CalendarioNota:
    nota = _get_nota_calendario(db, familia_id, nota_id)
    valores = dict(
        CalendarioNotaFecha=_fecha(fecha),
        CalendarioNotaTipo=_tipo_calendario(tipo),
        CalendarioNotaTitulo=_texto(titulo, "Título", TITULO_CALENDARIO_MAX, obligatorio=True),
        CalendarioNotaDetalle=_texto(detalle, "Detalle", DETALLE_CALENDARIO_MAX),
        CalendarioNotaHora=_hora(hora),
        CalendarioNotaColor=_color_calendario(color),
    )
    with _transaccion(db):
        for campo, valor in valores.items():
            setattr(nota, campo, valor)
    return nota


def eliminar_nota_calendario(db: Session, familia_id: int, nota_id: int) -> None:
    nota = _get_nota_calendario(db, familia_id, nota_id)
    with _transaccion(db):
        db.delete(nota)


# ---------------------------------------------------------------------------
# Inicio: Dashboard (resumen de finanzas y cocina)
# ---------------------------------------------------------------------------
SIN_CATEGORIA = "Sin categoría"
DIAS_VENCIMIENTOS = 30


@dataclass
class GastoCategoria:
    nombre: str
    color: str
    total: Decimal


@dataclass
class MesTotales:
    anio: int
    mes: int
    ingresos: Decimal
    gastos: Decimal


@dataclass
class Vencimiento:
    fecha: date
    tipo: str        # Recurrente, Crédito, Tarjeta, CDT, Préstamo
    concepto: str
    monto: Optional[Decimal]
    entrada: bool    # True = dinero que entra (ingreso recurrente, pago de CDT, préstamo por cobrar)
    moneda: Optional[Moneda] = None  # la del monto (None = COP)

    def dias(self, hoy: date) -> int:
        return (self.fecha - hoy).days


@dataclass
class ResumenInicio:
    hoy: date
    # Finanzas (moneda por defecto)
    saldo_disponible: Decimal
    deuda_tarjetas: Decimal
    cupo_disponible: Decimal
    deuda_creditos: Decimal
    cuota_creditos: Decimal
    invertido_cdt: Decimal
    por_cobrar_prestamos: Decimal
    por_pagar_prestamos: Decimal
    periodo: PeriodoMes  # mes en curso según el día de inicio de la familia
    mes: TotalesMes
    mes_anterior: TotalesMes
    tendencia: list[MesTotales]
    gastos_categoria: list[GastoCategoria]
    presupuesto_total: Decimal
    presupuesto_ejecutado: Decimal
    presupuestos: list[EjecucionPresupuesto]
    vencimientos: list[Vencimiento]
    # Cocina
    bajo_stock: list[Articulo]
    por_comprar: list[Articulo]
    listas_pendientes: list[ListaCompra]
    cuentas_ocultas: int = 0  # cuentas privadas de otra persona: no suman en saldos, deuda ni patrimonio
    cuentas_otra_moneda: int = 0  # cuentas y tarjetas visibles que no son en pesos: no suman en ningún total
    cdts_otra_moneda: int = 0  # tampoco suman; siguen ahí aunque se haya cerrado su cuenta
    prestamos_otra_moneda: int = 0
    guia: Optional[dict[str, bool]] = None  # primeros pasos hechos y pendientes (`_guia_inicio`); None = no mostrar

    @property
    def patrimonio_neto(self) -> Decimal:
        return (self.saldo_disponible + self.invertido_cdt + self.por_cobrar_prestamos
                - self.deuda_tarjetas - self.deuda_creditos - self.por_pagar_prestamos)


def _mes_desplazado(anio: int, mes: int, meses: int) -> tuple[int, int]:
    total = anio * 12 + (mes - 1) + meses
    return total // 12, total % 12 + 1


def _vencimientos(db: Session, familia_id: int, hoy: date, dias: int, *, creditos: list, tarjetas: list[Cuenta],
                  cdts: list, prestamos: dict[str, list[Prestamo]]) -> list[Vencimiento]:
    """Compromisos vencidos o que vencen en los próximos `dias`: recurrentes, cuotas de crédito,
    pagos de tarjeta, pagos de CDT y préstamos. Recibe las listas que `resumen_inicio` ya consultó."""
    limite = hoy + timedelta(days=dias)
    res: list[Vencimiento] = []

    recurrentes = recurrentes_visibles(db, familia_id) if _en_uso(db, familia_id, "recurrentes") else []
    for o in pendientes_recurrentes(recurrentes, hoy) + proximas_recurrentes(recurrentes, dias, hoy):
        r = o.recurrente
        res.append(Vencimiento(o.fecha, "Recurrente", r.MovimientoRecurrenteDescripcion,
                               Decimal(r.MovimientoRecurrenteMonto),
                               r.TipoMovimientoId == TIPO_MOVIMIENTO_INGRESO_ID, r.cuenta.moneda))

    for c in creditos:
        q = proxima_cuota_credito(c)
        if q is not None and q.CreditoCuotaFechaVence <= limite:
            res.append(Vencimiento(q.CreditoCuotaFechaVence, "Crédito",
                                   f"{c.CreditoNombre} · cuota {q.CreditoCuotaNumero}", total_cuota_credito(q), False))

    estados = estados_cuenta_tarjetas(db, tarjetas, hoy, con_reparto=False)
    for t in tarjetas:
        estado = estados.get(t.CuentaId)
        if estado is None:  # sin días de corte / pago configurados
            continue
        if estado.minimo_pendiente > 0 and estado.fecha_pago <= limite:
            # Lo facturado en ese corte que falta por pagar; las compras posteriores van al siguiente.
            corte = f"{'próximo corte' if estado.corte > hoy else 'corte'} {estado.corte.strftime('%d/%m')}"
            res.append(Vencimiento(estado.fecha_pago, "Tarjeta", f"{t.CuentaNombre} · a pagar del {corte}",
                                   estado.minimo_pendiente if saldo_visible(t) else None, False, t.moneda))

    for cdt in cdts:
        p = proximo_pago_cdt(cdt)
        if p is not None and p.CDTPagoFecha <= limite:
            res.append(Vencimiento(p.CDTPagoFecha, "CDT", nombre_cdt(cdt), Decimal(p.CDTPagoMontoNeto), True,
                                   cdt.moneda))

    for tipo, lista in prestamos.items():
        for p in lista:
            pago = proximo_pago_prestamo(p)
            if pago is not None and pago.fecha <= limite:
                res.append(Vencimiento(pago.fecha, "Préstamo",
                                       f"{TIPOS_PRESTAMO[tipo]}: {p.PrestamoContraparte}"
                                       + (" · cuota" if pago.es_cuota else ""),
                                       pago.monto, tipo == PRESTAMO_OTORGADO, p.moneda))

    res.sort(key=lambda v: (v.fecha, v.tipo, clave_alfabetica(v.concepto)))
    return res


def resumen_inicio(db: Session, familia_id: int, hoy: Optional[date] = None,
                   meses_tendencia: int = 6) -> ResumenInicio:
    """Datos de la pantalla principal (Dashboard). Los saldos de cuentas, CDT y préstamos solo suman la
    moneda por defecto (no se mezclan monedas)."""
    hoy = hoy or reloj.hoy()
    # Con las inactivas quedan anotadas las cuentas ocultas, y con las ocultas se pueden contar.
    todas = [c for c in listar_cuentas(db, familia_id, incluir_inactivas=True, incluir_tarjetas_ocultas=True,
                                       con_bolsillos=False, con_uso=True) if c.CuentaEstado == "A"]
    cuentas = [c for c in todas if c.MonedaId == DEFAULT_MONEDA_ID and saldo_visible(c)]
    ahorro = [c for c in cuentas if c.CuentaTipo == "AHO"]  # incluye bolsillos (cada uno con su saldo)
    tarjetas = [c for c in cuentas if c.CuentaTipo == "TCR"]

    # Lo que la familia no usa no se consulta (cada consulta es un viaje por la red).
    lista_creditos = listar_creditos(db, familia_id) if _en_uso(db, familia_id, "creditos") else []
    lista_cdts = listar_cdts(db, familia_id) if _en_uso(db, familia_id, "cdts") else []
    todos_prestamos = listar_prestamos(db, familia_id, tipo=None) if _en_uso(db, familia_id, "prestamos") else []
    prestamos = {tipo: [p for p in todos_prestamos if p.PrestamoTipo == tipo]
                 for tipo in (PRESTAMO_OTORGADO, PRESTAMO_RECIBIDO)}
    creditos = resumen_creditos(lista_creditos)
    cdt = next((r for r in resumen_cdts(lista_cdts)
                if r.moneda is None or r.moneda.MonedaId == DEFAULT_MONEDA_ID), None)

    def _saldo_prestamos(tipo: str) -> Decimal:
        return sum((Decimal(p.PrestamoSaldo) for p in prestamos[tipo]
                    if p.MonedaId == DEFAULT_MONEDA_ID), _CERO)

    dia_inicio = dia_inicio_mes(db, familia_id)
    periodo = periodo_de_fecha(hoy, dia_inicio)
    anio, mes = periodo.anio, periodo.mes
    # Una sola consulta para la tendencia, el mes en curso, el anterior y los gastos por categoría.
    meses = [_mes_desplazado(anio, mes, -i) for i in range(max(meses_tendencia, 2) - 1, -1, -1)]
    totales, gastos_categoria = totales_y_categorias(db, familia_id, meses, dia_inicio)
    tendencia = [MesTotales(a, m, t.ingresos, t.gastos) for (a, m), t in zip(meses, totales)][-meses_tendencia:]

    ejecucion = obtener_ejecucion_presupuesto(db, familia_id, anio, mes)
    bajo_stock, por_comprar = articulos_por_atender(db, familia_id)

    return ResumenInicio(
        hoy=hoy,
        saldo_disponible=sum((Decimal(c.CuentaSaldoActual or 0) for c in ahorro), _CERO),
        deuda_tarjetas=sum((max(Decimal(c.CuentaCupoTotal or 0) - Decimal(c.CuentaCupoDisponible or 0), _CERO)
                            for c in tarjetas), _CERO),
        cupo_disponible=sum((Decimal(c.CuentaCupoDisponible or 0) for c in tarjetas), _CERO),
        deuda_creditos=creditos.deuda_capital,
        cuota_creditos=creditos.compromiso_mensual,
        invertido_cdt=cdt.invertido if cdt else _CERO,
        por_cobrar_prestamos=_saldo_prestamos(PRESTAMO_OTORGADO),
        por_pagar_prestamos=_saldo_prestamos(PRESTAMO_RECIBIDO),
        periodo=periodo,
        mes=totales[-1],
        mes_anterior=totales[-2],
        tendencia=tendencia,
        gastos_categoria=gastos_categoria,
        presupuesto_total=sum((e.presupuesto for e in ejecucion), _CERO),
        presupuesto_ejecutado=sum((e.ejecutado for e in ejecucion), _CERO),
        presupuestos=sorted(ejecucion, key=lambda e: -e.porcentaje),
        vencimientos=_vencimientos(
            db, familia_id, hoy, DIAS_VENCIMIENTOS, creditos=lista_creditos, cdts=lista_cdts, prestamos=prestamos,
            tarjetas=sin_tarjetas_ocultas(db, familia_id, [c for c in todas if c.CuentaTipo == "TCR"])),
        bajo_stock=bajo_stock,
        por_comprar=por_comprar,
        listas_pendientes=listar_listas_compra(db, familia_id, estado="P", resumen=True),
        cuentas_ocultas=sum(1 for c in todas if c.CuentaPadreId is None and not saldo_visible(c)),
        cuentas_otra_moneda=sum(1 for c in todas if c.CuentaPadreId is None and saldo_visible(c)
                                and c.MonedaId != DEFAULT_MONEDA_ID),
        cdts_otra_moneda=sum(1 for c in lista_cdts if c.CDTEstado == "A" and c.MonedaId != DEFAULT_MONEDA_ID),
        prestamos_otra_moneda=sum(1 for p in todos_prestamos
                                  if p.MonedaId != DEFAULT_MONEDA_ID and Decimal(p.PrestamoSaldo) > 0),
        guia=_guia_inicio(db, familia_id),
    )
