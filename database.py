"""Configuración del motor SQLAlchemy, sesión y semilla inicial de HomeThinks."""
import os
import sys
from pathlib import Path
from types import ModuleType

from sqlalchemy import create_engine, select
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

DB_PATH = Path(__file__).resolve().parent / "homethinks.db"
# Base externa (por ejemplo PostgreSQL en Supabase o Neon): su dirección en la variable HOMETHINKS_DB_URL (en
# Streamlit Community Cloud, desde Settings › Secrets; ahí el disco es temporal y homethinks.db vuelve a la copia de
# GitHub en cada reinicio). Sin la variable, la app usa homethinks.db.
VARIABLE_DB_URL = "HOMETHINKS_DB_URL"
# Conexiones con una base externa: pocas, porque su servidor admite un número limitado entre todos los que la usan.
# Hasta 5 a la vez (3 quedan abiertas), y 10 s para conseguir una libre o conectarse antes de avisar.
OPCIONES_EXTERNA = dict(pool_size=3, max_overflow=2, pool_timeout=10, pool_recycle=300, pool_pre_ping=True,
                        connect_args={"connect_timeout": 10})


def url_base_datos(url: str | None = None) -> str:
    """Dirección de la base para SQLAlchemy. `postgres://` y `postgresql://` (como las dan Supabase y Neon) usan
    el driver psycopg 3 (`psycopg[binary]` de requirements.txt)."""
    url = (url if url is not None else os.environ.get(VARIABLE_DB_URL, "")).strip()
    if not url:
        return f"sqlite:///{DB_PATH.as_posix()}"
    for prefijo in ("postgres://", "postgresql://"):
        if url.startswith(prefijo):
            return "postgresql+psycopg://" + url[len(prefijo):]
    return url


def crear_motor(url: str):
    if url.startswith("sqlite"):
        return create_engine(url, connect_args={"check_same_thread": False}, echo=False)
    # pool_pre_ping / pool_recycle: los servidores en la nube cierran las conexiones inactivas.
    # hide_parameters: un error de la BD no escribe los datos del hogar en los registros de la nube.
    return create_engine(url, **OPCIONES_EXTERNA, hide_parameters=True, echo=False)


def _motor_del_proceso(url: str):
    """El motor de la app. Al publicar una versión nueva, Streamlit vuelve a importar este módulo sin reiniciar el
    proceso, y el motor anterior seguiría vivo con sus conexiones abiertas (lo retienen los `event.listens_for` de
    services.py) hasta agotar las del servidor. Por eso se anota en un módulo propio, que Streamlit no descarta:
    con una base externa se reutiliza el mismo motor; si cambió la dirección o las opciones, y siempre con SQLite
    (el archivo pudo ser reemplazado), se cierran las conexiones del anterior."""
    registro = sys.modules.setdefault("_homethinks_motor", ModuleType("_homethinks_motor"))
    clave = (url, repr(OPCIONES_EXTERNA))
    anterior = getattr(registro, "motor", None)
    if anterior is not None:
        if registro.clave == clave and not url.startswith("sqlite"):
            return anterior
        anterior.dispose()
    registro.motor, registro.clave = crear_motor(url), clave
    return registro.motor


DATABASE_URL = url_base_datos()
ES_SQLITE = DATABASE_URL.startswith("sqlite")
engine = _motor_del_proceso(DATABASE_URL)

SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

_archivo_db: tuple[int, int] | None = None


def revisar_archivo_db() -> None:
    """Descarta las conexiones abiertas si el archivo de la base fue reemplazado mientras la app corría (por ejemplo,
    un `git pull` de Streamlit Community Cloud al publicar). Esas conexiones siguen apuntando al archivo anterior:
    leen datos viejos y SQLite rechaza escribir («attempt to write a readonly database»). Llamar en cada ejecución."""
    global _archivo_db
    if not ES_SQLITE:
        return
    try:
        info = DB_PATH.stat()
    except FileNotFoundError:
        return
    actual = (info.st_dev, info.st_ino)
    if _archivo_db is not None and actual != _archivo_db:
        engine.dispose()
    _archivo_db = actual


class Base(DeclarativeBase):
    pass


# Usuario y familia que crea la semilla (el usuario 1 es el administrador de la app)
DEFAULT_USUARIO_ID = 1
DEFAULT_FAMILIA_ID = 1


def get_db():
    """Generador de sesión para usar desde services/app."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _seed(db: Session) -> None:
    """Inserta de forma idempotente el usuario, familia y membresía por defecto."""
    from models import Familia, FamiliaMiembro, Usuario

    if db.get(Usuario, DEFAULT_USUARIO_ID) is None:
        db.add(
            Usuario(
                UsuarioId=DEFAULT_USUARIO_ID,
                UsuarioUser="admin",
                UsuarioNombre="Administrador",
                UsuarioEstado="A",
            )
        )
        db.flush()
        ajustar_secuencias(db.connection(), [Usuario.__table__])

    if db.get(Familia, DEFAULT_FAMILIA_ID) is None:
        db.add(
            Familia(
                FamiliaId=DEFAULT_FAMILIA_ID,
                UsuarioId=DEFAULT_USUARIO_ID,
                FamiliaNombre="Hogar Principal",
                FamiliaEstado="A",
                FamiliaEsPersonal=False,
            )
        )
        db.flush()
        ajustar_secuencias(db.connection(), [Familia.__table__])

    miembro = db.scalars(
        select(FamiliaMiembro).where(
            FamiliaMiembro.FamiliaId == DEFAULT_FAMILIA_ID,
            FamiliaMiembro.UsuarioMiembroFamiliaId == DEFAULT_USUARIO_ID,
        )
    ).first()
    if miembro is None:
        db.add(
            FamiliaMiembro(
                FamiliaId=DEFAULT_FAMILIA_ID,
                UsuarioMiembroFamiliaId=DEFAULT_USUARIO_ID,
                RolFamilia="A",
                FamiliaMiembroEstado="A",
            )
        )


TIPO_MOVIMIENTO_INGRESO_ID = 1
TIPO_MOVIMIENTO_GASTO_ID = 2
DEFAULT_MONEDA_ID = 1
# Monedas adicionales disponibles para las cuentas (código ISO 4217, nombre, símbolo).
MONEDAS_BASE = (
    ("USD", "Dólar Estadounidense", "US$"),
    ("EUR", "Euro", "€"),
)


def _seed_finanzas(db: Session) -> None:
    """Catálogos financieros base (idempotente): moneda COP, tipos de movimiento,
    categoría/subcategoría de alimentación y la cuenta por defecto de la familia."""
    from models import Moneda, TipoMovimiento

    if db.get(Moneda, DEFAULT_MONEDA_ID) is None and db.scalars(
        select(Moneda).where(Moneda.MonedaCodigo == "COP")
    ).first() is None:
        db.add(Moneda(MonedaId=DEFAULT_MONEDA_ID, MonedaNombre="Peso Colombiano", MonedaCodigo="COP",
                      MonedaSimbolo="$", MonedaEstado="A"))
        db.flush()
        ajustar_secuencias(db.connection(), [Moneda.__table__])  # antes de las demás monedas, que no llevan id
    for codigo, nombre, simbolo in MONEDAS_BASE:
        if db.scalars(select(Moneda).where(Moneda.MonedaCodigo == codigo)).first() is None:
            db.add(Moneda(MonedaNombre=nombre, MonedaCodigo=codigo, MonedaSimbolo=simbolo, MonedaEstado="A"))

    tipos_nuevos = False
    for tipo_id, nombre, naturaleza in ((TIPO_MOVIMIENTO_INGRESO_ID, "Ingreso", "I"),
                                        (TIPO_MOVIMIENTO_GASTO_ID, "Gasto", "E")):
        if db.get(TipoMovimiento, tipo_id) is None:
            db.add(TipoMovimiento(TipoMovimientoId=tipo_id, TipoMovimientoNombre=nombre,
                                  TipoMovimientoNaturaleza=naturaleza, TipoMovimientoEstado="A"))
            tipos_nuevos = True
    db.flush()
    if tipos_nuevos:
        ajustar_secuencias(db.connection(), [TipoMovimiento.__table__])

    sembrar_familia(db, DEFAULT_FAMILIA_ID, DEFAULT_USUARIO_ID)
    _migrar_tipos_cuenta(db)
    _migrar_estados_credito(db)
    _enlazar_gastos_listas(db)
    _marcar_manuales_listas(db)


# Además de «Alimentación › Supermercado y Despensa»: (tipo, categoría, color, subcategorías).
CATEGORIAS_BASICAS = (
    (TIPO_MOVIMIENTO_GASTO_ID, "Vivienda", "#1E293B", ("Arriendo o cuota", "Servicios públicos")),
    (TIPO_MOVIMIENTO_GASTO_ID, "Transporte", "#0369A1", ("Bus y taxi", "Gasolina")),
    (TIPO_MOVIMIENTO_GASTO_ID, "Salud", "#15803D", ("Citas y medicinas",)),
    (TIPO_MOVIMIENTO_GASTO_ID, "Ocio", "#B45309", ("Salidas y restaurantes",)),
    (TIPO_MOVIMIENTO_INGRESO_ID, "Salario", "#15803D", ()),
)


def sembrar_familia(db: Session, familia_id: int, usuario_id: int) -> None:
    """Datos con los que arranca una familia (idempotente): categorías básicas y cuenta principal.
    No confirma la transacción."""
    from models import Categoria, Cuenta, SubCategoria

    # Las básicas, solo si la familia aún no tiene ninguna: si las cambió o las borró, no se recrean.
    if db.scalars(select(Categoria.CategoriaId).where(Categoria.FamiliaId == familia_id)).first() is None:
        for tipo_id, nombre, color, subs in CATEGORIAS_BASICAS:
            cat = Categoria(FamiliaId=familia_id, TipoMovimientoId=tipo_id, CategoriaNombre=nombre,
                            CategoriaColor=color, CategoriaEstado="A")
            db.add(cat)
            db.flush()
            db.add_all(SubCategoria(CategoriaId=cat.CategoriaId, SubCategoriaNombre=s, SubCategoriaEstado="A")
                       for s in subs)

    categoria = db.scalars(
        select(Categoria).where(Categoria.FamiliaId == familia_id,
                                Categoria.CategoriaNombre == "Alimentación")
    ).first()
    if categoria is None:
        # "GAS" (gasto) se representa con el tipo de movimiento Gasto.
        categoria = Categoria(FamiliaId=familia_id, TipoMovimientoId=TIPO_MOVIMIENTO_GASTO_ID,
                              CategoriaNombre="Alimentación", CategoriaColor="#BFA181", CategoriaEstado="A")
        db.add(categoria)
        db.flush()

    if db.scalars(
        select(SubCategoria).where(SubCategoria.CategoriaId == categoria.CategoriaId,
                                   SubCategoria.SubCategoriaNombre == "Supermercado y Despensa")
    ).first() is None:
        db.add(SubCategoria(CategoriaId=categoria.CategoriaId, SubCategoriaNombre="Supermercado y Despensa",
                            SubCategoriaEstado="A"))

    # Solo para una familia sin ninguna cuenta: si el usuario borró la cuenta por defecto, no se recrea.
    if db.scalars(select(Cuenta.CuentaId).where(Cuenta.FamiliaId == familia_id)).first() is None:
        db.add(Cuenta(FamiliaId=familia_id, MonedaId=DEFAULT_MONEDA_ID,
                      CuentaNombre="Efectivo / Débito Principal", CuentaTipo="AHO",
                      CuentaSaldoInicial=0, CuentaSaldoActual=0, CuentaCupoDisponible=0,
                      CuentaEsPrincipal=True, CuentaEstado="A", CuentaUsuCrea=usuario_id))
    db.flush()


def _marcar_manuales_listas(db: Session) -> None:
    """Migración idempotente: en listas pendientes creadas a mano (sin rango de menú), todo lo que tienen
    es manual; así 'Recalcular' no las trata como calculadas."""
    from models import ListaCompra, ListaCompraDetalle

    for det in db.scalars(
        select(ListaCompraDetalle).join(ListaCompra, ListaCompra.ListaCompraId == ListaCompraDetalle.ListaCompraId)
        .where(ListaCompra.ListaEstado == "P", ListaCompra.ListaCompraFechaDesde.is_(None),
               ListaCompraDetalle.ListaCompraDetalleCantidadManual == 0)
    ):
        det.ListaCompraDetalleCantidadManual = det.ListaCompraDetalleCantidad
    db.flush()


def _enlazar_gastos_listas(db: Session) -> None:
    """Migración idempotente: crea el enlace ListaCompraMovimiento de las listas que solo tenían
    `ListaCompra.MovimientoId` (antes de repartir el gasto por pasillo)."""
    from models import ListaCompra, ListaCompraMovimiento

    enlazadas = set(db.execute(select(ListaCompraMovimiento.ListaCompraId, ListaCompraMovimiento.MovimientoId)).all())
    for lista_id, mov_id in db.execute(
        select(ListaCompra.ListaCompraId, ListaCompra.MovimientoId).where(ListaCompra.MovimientoId.is_not(None))
    ).all():
        if (lista_id, mov_id) not in enlazadas:
            db.add(ListaCompraMovimiento(ListaCompraId=lista_id, MovimientoId=mov_id))
    db.flush()


def _migrar_estados_credito(db: Session) -> None:
    """Migración idempotente de CreditoEstado de 1 carácter (A/P) a ACT/PAG."""
    from sqlalchemy import update
    from models import Credito

    db.execute(update(Credito).where(Credito.CreditoEstado == "A").values(CreditoEstado="ACT"))
    db.execute(update(Credito).where(Credito.CreditoEstado == "P").values(CreditoEstado="PAG"))
    db.flush()


def _migrar_tipos_cuenta(db: Session) -> None:
    """Migración idempotente de CuentaTipo de 1 carácter (E/B/T/D) a AHO/TCR y cuenta principal por familia."""
    from sqlalchemy import update
    from models import Cuenta

    db.execute(update(Cuenta).where(Cuenta.CuentaTipo == "T").values(CuentaTipo="TCR"))
    db.execute(update(Cuenta).where(Cuenta.CuentaTipo.in_(["E", "B", "D"])).values(CuentaTipo="AHO"))
    db.flush()
    familias_con_principal = set(db.scalars(
        select(Cuenta.FamiliaId).where(Cuenta.CuentaEsPrincipal.is_(True), Cuenta.CuentaEstado == "A")
    ))
    for cuenta in db.scalars(
        select(Cuenta).where(Cuenta.CuentaEstado == "A", Cuenta.CuentaTipo == "AHO").order_by(Cuenta.CuentaId)
    ):
        if cuenta.FamiliaId not in familias_con_principal:
            cuenta.CuentaEsPrincipal = True
            familias_con_principal.add(cuenta.FamiliaId)


def _valor_por_defecto(col):
    """Valor para rellenar una columna nueva en filas existentes (o error si no se puede)."""
    if col.default is not None and col.default.is_scalar:
        return col.default.arg
    if col.nullable:
        return None
    raise RuntimeError(
        f"La columna nueva '{col.table.name}.{col.name}' es obligatoria y no tiene valor por "
        "defecto escalar; se requiere una migración manual."
    )


# Columnas que se quitaron de los modelos y deben desaparecer de la BD (con sus datos). Solo las de esta lista:
# una columna que sobre en la BD por otro motivo no se toca.
COLUMNAS_ELIMINADAS = {
    "Articulo": {"ArticuloCategoria"},  # texto libre sin uso (diciembre 2026)
    "Cuenta": {"CuentaNumero"},  # últimos 4 dígitos, ya no se piden (diciembre 2026)
}


def _columnas_bd() -> dict[str, set[str]]:
    """Columnas de cada tabla que existe en la BD. En PostgreSQL es una sola consulta para todas las tablas: allí
    cada consulta es un viaje por la red, y revisarlas una por una hacía que la app tardara medio minuto en arrancar."""
    from sqlalchemy import inspect

    with engine.connect() as conn:
        return {nombre: {c["name"] for c in cols}
                for (_, nombre), cols in inspect(conn).get_multi_columns().items()}


def _sync_tablas_vacias(columnas: dict[str, set[str]]) -> None:
    """Recrea (vía DDL del ORM/Core) las tablas cuyo esquema quedó desactualizado.

    Si la tabla tiene datos, los conserva: lee las filas con las columnas que siguen
    existiendo, recrea la tabla y las reinserta rellenando las columnas nuevas con su
    valor por defecto. También recrea las que aún tienen una columna de COLUMNAS_ELIMINADAS,
    que así se pierde. Todo en una sola transacción y sin SQL crudo. `columnas`: las de `_columnas_bd()`.
    """
    from sqlalchemy import MetaData, Table

    desactualizadas = []
    for tabla in Base.metadata.sorted_tables:
        cols_bd = columnas.get(tabla.name)
        if cols_bd is None:
            continue
        if set(tabla.columns.keys()) - cols_bd or COLUMNAS_ELIMINADAS.get(tabla.name, set()) & cols_bd:
            desactualizadas.append((tabla, cols_bd))

    if not desactualizadas:
        return

    with engine.begin() as conn:
        for tabla, cols_bd in desactualizadas:
            # Tabla reflejada con el esquema actual de la BD, para leer las filas existentes.
            vieja = Table(tabla.name, MetaData(), autoload_with=conn)
            comunes = [c for c in tabla.columns.keys() if c in cols_bd]
            nuevas = [tabla.c[c] for c in tabla.columns.keys() if c not in cols_bd]
            filas = [dict(r._mapping) for r in conn.execute(select(*(vieja.c[c] for c in comunes)))]
            rellenos = {c.name: _valor_por_defecto(c) for c in nuevas} if filas else {}
            vieja.drop(conn)
            tabla.create(conn)
            if filas:
                conn.execute(tabla.insert(), [{**f, **rellenos} for f in filas])
        ajustar_secuencias(conn, [tabla for tabla, _ in desactualizadas])


def _backfill_clave_fecha(db: Session) -> None:
    """Migración única: las contraseñas que ya existían empiezan a contar su vigencia hoy."""
    from datetime import datetime
    from sqlalchemy import update
    from models import Usuario

    db.execute(update(Usuario).where(Usuario.UsuarioClave.is_not(None)).values(UsuarioClaveFecha=datetime.now()))


def _backfill_invitado_por(db: Session) -> None:
    """Migración única: quien se registró con una invitación queda invitado por quien la creó. Se toma la
    invitación aceptada en el momento del registro (las que aceptó después ya tenía usuario)."""
    from datetime import timedelta
    from models import FamiliaInvitacion, Usuario

    for u in db.scalars(select(Usuario).where(Usuario.UsuarioInvitadoPorId.is_(None))):
        inv = db.scalars(
            select(FamiliaInvitacion)
            .where(FamiliaInvitacion.InvitacionUsuAcepta == u.UsuarioId, FamiliaInvitacion.InvitacionEstado == "A",
                   FamiliaInvitacion.InvitacionFechaAcepta.is_not(None),
                   FamiliaInvitacion.InvitacionFechaAcepta <= u.UsuarioFechaCrea + timedelta(minutes=5))
            .order_by(FamiliaInvitacion.InvitacionFechaAcepta)
        ).first()
        if inv is not None and inv.InvitacionUsuCrea != u.UsuarioId:
            u.UsuarioInvitadoPorId = inv.InvitacionUsuCrea


PASILLOS_NO_COMESTIBLES = ("aseo",)


def _backfill_comestible(db: Session) -> None:
    """Migración única: los artículos de pasillos de aseo no son comestibles (no van en recetas)."""
    from sqlalchemy import func, update
    from models import Articulo

    db.execute(
        update(Articulo)
        .where(func.lower(func.trim(Articulo.ArticuloPasillo)).in_(PASILLOS_NO_COMESTIBLES))
        .values(ArticuloComestible=False)
    )


def _migrar_pasillos(db: Session) -> None:
    """Migración única: pasa los pasillos asociados a subcategorías de categorías "de despensa"
    (`SubCategoriaPasillo`) a la tabla PasilloSubCategoria."""
    from models import Categoria, PasilloSubCategoria, SubCategoria

    vistos: set[tuple[int, str]] = set()
    filas = db.execute(
        select(Categoria.FamiliaId, SubCategoria.SubCategoriaPasillo, SubCategoria.SubCategoriaId)
        .join(Categoria, Categoria.CategoriaId == SubCategoria.CategoriaId)
        .where(Categoria.CategoriaEsDespensa.is_(True), SubCategoria.SubCategoriaPasillo.is_not(None))
    ).all()
    for familia, pasillo, sub_id in filas:
        pasillo = pasillo.strip()
        if pasillo and (familia, pasillo.casefold()) not in vistos:
            vistos.add((familia, pasillo.casefold()))
            db.add(PasilloSubCategoria(FamiliaId=familia, PasilloNombre=pasillo, SubCategoriaId=sub_id))


def ajustar_secuencias(conn, tablas=None) -> None:
    """Solo PostgreSQL: deja la secuencia de cada id autoincremental en el id más alto de su tabla. Hace falta tras
    insertar filas con el id escrito (la semilla, copiar_base.py): si no, la próxima fila nueva chocaría con ellas.
    Son tres consultas por tabla: pasar en `tablas` solo las que recibieron esas filas (None = todas)."""
    from sqlalchemy import func

    if conn.dialect.name != "postgresql":
        return
    for tabla in Base.metadata.sorted_tables if tablas is None else tablas:
        pk = list(tabla.primary_key.columns)
        if len(pk) != 1 or pk[0].autoincrement not in (True, "auto"):
            continue
        col = pk[0]
        secuencia = conn.execute(select(func.pg_get_serial_sequence(f'"{tabla.name}"', col.name))).scalar()
        if secuencia is None:
            continue
        maximo = conn.execute(select(func.max(col))).scalar()
        # Con la tabla vacía: setval(1, false), así la primera fila nueva recibe el id 1.
        conn.execute(select(func.setval(secuencia, maximo or 1, maximo is not None)))


def init_db() -> None:
    """Crea todas las tablas (si no existen) e inserta los datos semilla."""
    import models  # noqa: F401  (registra los modelos en Base.metadata)

    columnas = _columnas_bd()

    def falta_columna(tabla: str, columna: str) -> bool:
        return tabla in columnas and columna not in columnas[tabla]

    nuevo_comestible = falta_columna("Articulo", "ArticuloComestible")
    nueva_clave_fecha = falta_columna("Usuario", "UsuarioClaveFecha")
    nuevo_invitado_por = falta_columna("Usuario", "UsuarioInvitadoPorId")
    nuevos_pasillos = "PasilloSubCategoria" not in columnas
    _sync_tablas_vacias(columnas)
    faltantes = [t for t in Base.metadata.sorted_tables if t.name not in columnas]
    if faltantes:
        Base.metadata.create_all(bind=engine, tables=faltantes)
    with SessionLocal() as db:
        try:
            _seed(db)
            _seed_finanzas(db)
            if nuevo_comestible:
                _backfill_comestible(db)
            if nueva_clave_fecha:
                _backfill_clave_fecha(db)
            if nuevo_invitado_por:
                _backfill_invitado_por(db)
            if nuevos_pasillos:
                _migrar_pasillos(db)
            db.commit()
        except Exception:
            db.rollback()
            raise


if __name__ == "__main__":
    init_db()
    print(f"Base de datos inicializada en {DB_PATH if ES_SQLITE else engine.url.render_as_string(hide_password=True)}")
