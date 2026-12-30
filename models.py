"""Modelos ORM (SQLAlchemy 2.0, estilo declarativo) de las tablas de HomeThinks (33 del esquema base + ListaCompraMovimiento, CompraTarjeta, CompraTarjetaEtiqueta,
PagoTarjetaAplicacion, PrestamoAbono, MenuDiaDescuento y Supermercado).

Convenciones:
- PK simples Integer autoincrement.
- nvarchar/nchar -> String(longitud).
- Montos -> Numeric(19, 4); tasas -> Numeric(9, 4); TRM/precios unitarios -> Numeric(19, 6/8).
- Estados de 1 carácter: 'A' = Activo, 'I' = Inactivo (salvo que se indique otro código).
"""
from datetime import date, datetime, time
from decimal import Decimal
from typing import List, Optional

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Time,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from database import Base

# Al publicar, Streamlit vuelve a importar los módulos sin reiniciar el proceso, y a veces este se importa otra vez
# mientras `database` (con Base) sigue en memoria. Sin quitar las definiciones anteriores fallaría con «Table … is
# already defined» en cada recarga, hasta reiniciar la app.
if Base.metadata.tables:
    Base.registry.dispose()
    Base.metadata.clear()

MONTO = Numeric(19, 4)
TASA = Numeric(9, 4)


def _pk() -> Mapped[int]:
    return mapped_column(Integer, primary_key=True, autoincrement=True)


def _usuario_fk(nullable: bool = True) -> Mapped[Optional[int]]:
    return mapped_column(Integer, ForeignKey("Usuario.UsuarioId"), nullable=nullable)


# ---------------------------------------------------------------------------
# Seguridad / núcleo
# ---------------------------------------------------------------------------
class Usuario(Base):
    __tablename__ = "Usuario"

    UsuarioId: Mapped[int] = _pk()
    UsuarioUser: Mapped[str] = mapped_column(String(50), unique=True, nullable=False)
    UsuarioNombre: Mapped[str] = mapped_column(String(150), nullable=False)
    UsuarioEmail: Mapped[Optional[str]] = mapped_column(String(150))
    UsuarioClave: Mapped[Optional[str]] = mapped_column(String(255))
    # Cuándo eligió el usuario su contraseña. NULL = la puso un administrador: debe cambiarla al entrar.
    UsuarioClaveFecha: Mapped[Optional[datetime]] = mapped_column(DateTime)
    # Código para recuperar la contraseña (hash) y cuándo se definió. NULL = debe crearlo al entrar.
    UsuarioCodigo: Mapped[Optional[str]] = mapped_column(String(255))
    UsuarioCodigoFecha: Mapped[Optional[datetime]] = mapped_column(DateTime)
    UsuarioEstado: Mapped[str] = mapped_column(String(1), default="A", nullable=False)
    UsuarioFechaCrea: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)
    # Quién trajo a la persona a la app: el que creó la invitación con la que se registró o el administrador que
    # creó su usuario. NULL = se desconoce (el administrador de la semilla o usuarios anteriores a este campo).
    UsuarioInvitadoPorId: Mapped[Optional[int]] = _usuario_fk()
    # Sube con «Cerrar sesión en todos los equipos»: invalida los tokens de «Mantener sesión» y saca a las
    # sesiones abiertas con un número anterior.
    UsuarioSesionVersion: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    familias_propias: Mapped[List["Familia"]] = relationship(back_populates="propietario")
    membresias: Mapped[List["FamiliaMiembro"]] = relationship(back_populates="usuario")
    notificaciones: Mapped[List["Notificacion"]] = relationship(back_populates="usuario")


class UsoVisita(Base):
    """Una opción del menú abierta por una persona, para «Uso de la App» (solo el administrador de la app). Guarda qué
    opción y cuándo, nunca lo que se ve en ella. Las conexiones no se guardan: salen de juntar las visitas seguidas
    (services.analizar_uso). Fechas con la hora del servidor, sin fracciones de segundo."""
    __tablename__ = "UsoVisita"
    __table_args__ = (Index("IX_UsoVisita_Usuario", "UsuarioId", "VisitaInicio"),
                      Index("IX_UsoVisita_Inicio", "VisitaInicio"))

    UsoVisitaId: Mapped[int] = _pk()
    UsuarioId: Mapped[int] = mapped_column(ForeignKey("Usuario.UsuarioId"), nullable=False)
    VisitaOpcion: Mapped[str] = mapped_column(String(50), nullable=False)  # texto de la opción en el menú de app.py
    VisitaInicio: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    VisitaUltima: Mapped[datetime] = mapped_column(DateTime, nullable=False)  # última actividad en esa opción
    # La app la mostró sola al entrar (o al volver tras un rato): cuenta como conexión, no como opción elegida.
    VisitaEntrada: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    VisitaMovil: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class Familia(Base):
    __tablename__ = "Familia"

    FamiliaId: Mapped[int] = _pk()
    UsuarioId: Mapped[int] = mapped_column(ForeignKey("Usuario.UsuarioId"), nullable=False)
    FamiliaNombre: Mapped[str] = mapped_column(String(100), nullable=False)
    FamiliaEstado: Mapped[str] = mapped_column(String(1), default="A", nullable=False)
    FamiliaEsPersonal: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Día (1-31) en que empieza el mes de las finanzas: 1 = mes calendario. Ver services.periodo_mes.
    FamiliaDiaInicioMes: Mapped[int] = mapped_column(SmallInteger, default=1, nullable=False)
    FamiliaFechaCrea: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)

    propietario: Mapped["Usuario"] = relationship(back_populates="familias_propias")
    miembros: Mapped[List["FamiliaMiembro"]] = relationship(back_populates="familia")
    cuentas: Mapped[List["Cuenta"]] = relationship(back_populates="familia")
    categorias: Mapped[List["Categoria"]] = relationship(back_populates="familia")
    etiquetas: Mapped[List["Etiqueta"]] = relationship(back_populates="familia")
    movimientos: Mapped[List["Movimiento"]] = relationship(back_populates="familia")
    articulos: Mapped[List["Articulo"]] = relationship(back_populates="familia")
    recetas: Mapped[List["Receta"]] = relationship(back_populates="familia")
    menus: Mapped[List["MenuDia"]] = relationship(back_populates="familia")
    listas_compra: Mapped[List["ListaCompra"]] = relationship(back_populates="familia")


class FamiliaUbicacion(Base):
    """País y zona horaria de la familia (ver reloj.py). Sin fila: reloj.ZONA_DEFECTO. Va aparte de Familia porque
    PostgreSQL no deja recrear una tabla a la que apuntan otras para agregarle columnas (database.py)."""
    __tablename__ = "FamiliaUbicacion"

    FamiliaId: Mapped[int] = mapped_column(ForeignKey("Familia.FamiliaId"), primary_key=True, autoincrement=False)
    PaisCodigo: Mapped[str] = mapped_column(String(2), nullable=False)  # ISO 3166
    ZonaHoraria: Mapped[str] = mapped_column(String(50), nullable=False)  # IANA, p. ej. America/Bogota


class FamiliaGuiaOculta(Base):
    """La familia ocultó los «Primeros pasos» de Inicio. Sin fila: se muestran mientras falte alguno."""
    __tablename__ = "FamiliaGuiaOculta"

    FamiliaId: Mapped[int] = mapped_column(ForeignKey("Familia.FamiliaId"), primary_key=True, autoincrement=False)
    UsuarioId: Mapped[int] = mapped_column(ForeignKey("Usuario.UsuarioId"), nullable=False)  # quién la ocultó


class FamiliaMiembro(Base):
    __tablename__ = "FamiliaMiembro"
    __table_args__ = (UniqueConstraint("FamiliaId", "UsuarioMiembroFamiliaId", name="UQ_FamiliaMiembro"),)

    FamiliaMiembroId: Mapped[int] = _pk()
    FamiliaId: Mapped[int] = mapped_column(ForeignKey("Familia.FamiliaId"), nullable=False)
    UsuarioMiembroFamiliaId: Mapped[int] = mapped_column(ForeignKey("Usuario.UsuarioId"), nullable=False)
    RolFamilia: Mapped[str] = mapped_column(String(1), default="M", nullable=False)  # A=Admin, M=Miembro, L=Lectura
    FamiliaMiembroEstado: Mapped[str] = mapped_column(String(1), default="A", nullable=False)
    FamiliaMiembroFechaCrea: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)

    familia: Mapped["Familia"] = relationship(back_populates="miembros")
    usuario: Mapped["Usuario"] = relationship(back_populates="membresias")


class FamiliaInvitacion(Base):
    """Invitación de un solo uso para entrar a una familia, por enlace o código QR."""
    __tablename__ = "FamiliaInvitacion"

    InvitacionId: Mapped[int] = _pk()
    FamiliaId: Mapped[int] = mapped_column(ForeignKey("Familia.FamiliaId"), nullable=False)
    InvitacionToken: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)  # SHA-256 del token
    InvitacionPara: Mapped[Optional[str]] = mapped_column(String(150))  # nota de quien invita
    RolFamilia: Mapped[str] = mapped_column(String(1), default="M", nullable=False)
    InvitacionEstado: Mapped[str] = mapped_column(String(1), default="P", nullable=False)  # P=Pendiente, A=Aceptada, I=Anulada
    InvitacionFechaVence: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    InvitacionFechaCrea: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)
    InvitacionUsuCrea: Mapped[int] = mapped_column(ForeignKey("Usuario.UsuarioId"), nullable=False)
    InvitacionUsuAcepta: Mapped[Optional[int]] = mapped_column(ForeignKey("Usuario.UsuarioId"))
    InvitacionFechaAcepta: Mapped[Optional[datetime]] = mapped_column(DateTime)


class Imagenes(Base):
    __tablename__ = "Imagenes"

    ImagenId: Mapped[int] = _pk()
    FamiliaId: Mapped[Optional[int]] = mapped_column(ForeignKey("Familia.FamiliaId"))
    ImagenNombre: Mapped[str] = mapped_column(String(200), nullable=False)
    ImagenRuta: Mapped[str] = mapped_column(String(500), nullable=False)
    ImagenTipo: Mapped[Optional[str]] = mapped_column(String(50))  # MIME type
    ImagenFechaCrea: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)
    ImagenUsuCrea: Mapped[Optional[int]] = _usuario_fk()


# ---------------------------------------------------------------------------
# Finanzas: catálogos
# ---------------------------------------------------------------------------
class Moneda(Base):
    __tablename__ = "Moneda"

    MonedaId: Mapped[int] = _pk()
    MonedaCodigo: Mapped[str] = mapped_column(String(3), unique=True, nullable=False)  # ISO 4217
    MonedaNombre: Mapped[str] = mapped_column(String(50), nullable=False)
    MonedaSimbolo: Mapped[Optional[str]] = mapped_column(String(5))
    MonedaDecimales: Mapped[int] = mapped_column(SmallInteger, default=2, nullable=False)
    MonedaEstado: Mapped[str] = mapped_column(String(1), default="A", nullable=False)

    cuentas: Mapped[List["Cuenta"]] = relationship(back_populates="moneda")


class TRM(Base):
    __tablename__ = "TRM"
    __table_args__ = (UniqueConstraint("MonedaOrigenId", "MonedaDestinoId", "TRMFecha", name="UQ_TRM"),)

    TRMId: Mapped[int] = _pk()
    MonedaOrigenId: Mapped[int] = mapped_column(ForeignKey("Moneda.MonedaId"), nullable=False)
    MonedaDestinoId: Mapped[int] = mapped_column(ForeignKey("Moneda.MonedaId"), nullable=False)
    TRMFecha: Mapped[date] = mapped_column(Date, nullable=False)
    TRMValor: Mapped[Decimal] = mapped_column(Numeric(19, 6), nullable=False)

    moneda_origen: Mapped["Moneda"] = relationship(foreign_keys=[MonedaOrigenId])
    moneda_destino: Mapped["Moneda"] = relationship(foreign_keys=[MonedaDestinoId])


class TipoMovimiento(Base):
    __tablename__ = "TipoMovimiento"

    TipoMovimientoId: Mapped[int] = _pk()
    TipoMovimientoNombre: Mapped[str] = mapped_column(String(50), nullable=False)
    TipoMovimientoNaturaleza: Mapped[str] = mapped_column(String(1), nullable=False)  # I=Ingreso, E=Egreso
    TipoMovimientoEstado: Mapped[str] = mapped_column(String(1), default="A", nullable=False)

    categorias: Mapped[List["Categoria"]] = relationship(back_populates="tipo_movimiento")
    movimientos: Mapped[List["Movimiento"]] = relationship(back_populates="tipo_movimiento")


class Categoria(Base):
    __tablename__ = "Categoria"

    CategoriaId: Mapped[int] = _pk()
    FamiliaId: Mapped[int] = mapped_column(ForeignKey("Familia.FamiliaId"), nullable=False)
    TipoMovimientoId: Mapped[int] = mapped_column(ForeignKey("TipoMovimiento.TipoMovimientoId"), nullable=False)
    CategoriaNombre: Mapped[str] = mapped_column(String(100), nullable=False)
    CategoriaIcono: Mapped[Optional[str]] = mapped_column(String(50))
    CategoriaColor: Mapped[Optional[str]] = mapped_column(String(7))  # #RRGGBB
    EtiquetaId: Mapped[Optional[int]] = mapped_column(ForeignKey("Etiqueta.EtiquetaId"))  # agrupador (Vivienda, Ocio…)
    # Obsoleto: ya no se usa (los pasillos se asocian a subcategorías en PasilloSubCategoria). Se conserva
    # para la migración `_migrar_pasillos` de database.py.
    CategoriaEsDespensa: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    CategoriaEstado: Mapped[str] = mapped_column(String(1), default="A", nullable=False)

    familia: Mapped["Familia"] = relationship(back_populates="categorias")
    etiqueta: Mapped[Optional["Etiqueta"]] = relationship(back_populates="categorias")
    tipo_movimiento: Mapped["TipoMovimiento"] = relationship(back_populates="categorias")
    subcategorias: Mapped[List["SubCategoria"]] = relationship(back_populates="categoria")
    presupuestos: Mapped[List["Presupuesto"]] = relationship(back_populates="categoria")


class SubCategoria(Base):
    __tablename__ = "SubCategoria"

    SubCategoriaId: Mapped[int] = _pk()
    CategoriaId: Mapped[int] = mapped_column(ForeignKey("Categoria.CategoriaId"), nullable=False)
    SubCategoriaNombre: Mapped[str] = mapped_column(String(100), nullable=False)
    SubCategoriaPasillo: Mapped[Optional[str]] = mapped_column(String(50))  # obsoleto: ver PasilloSubCategoria
    SubCategoriaEstado: Mapped[str] = mapped_column(String(1), default="A", nullable=False)

    categoria: Mapped["Categoria"] = relationship(back_populates="subcategorias")


class Etiqueta(Base):
    __tablename__ = "Etiqueta"
    __table_args__ = (UniqueConstraint("FamiliaId", "EtiquetaNombre", name="UQ_Etiqueta"),)

    EtiquetaId: Mapped[int] = _pk()
    FamiliaId: Mapped[int] = mapped_column(ForeignKey("Familia.FamiliaId"), nullable=False)
    EtiquetaNombre: Mapped[str] = mapped_column(String(50), nullable=False)
    EtiquetaColor: Mapped[Optional[str]] = mapped_column(String(7))
    EtiquetaEstado: Mapped[str] = mapped_column(String(1), default="A", nullable=False)

    familia: Mapped["Familia"] = relationship(back_populates="etiquetas")
    movimientos: Mapped[List["MovimientoEtiqueta"]] = relationship(back_populates="etiqueta")
    categorias: Mapped[List["Categoria"]] = relationship(back_populates="etiqueta")


class EtiquetaSubCategoria(Base):
    """Subcategoría del presupuesto que se propone para la parte de una etiqueta al registrar una compra con tarjeta
    (Diego → Gustos Diego). Sin fila = no propone ninguna. Va aparte de `Etiqueta` porque PostgreSQL no deja recrear
    una tabla referenciada."""
    __tablename__ = "EtiquetaSubCategoria"

    EtiquetaId: Mapped[int] = mapped_column(ForeignKey("Etiqueta.EtiquetaId"), primary_key=True, autoincrement=False)
    SubCategoriaId: Mapped[int] = mapped_column(ForeignKey("SubCategoria.SubCategoriaId"), nullable=False)


# ---------------------------------------------------------------------------
# Finanzas: cuentas y movimientos
# ---------------------------------------------------------------------------
class Cuenta(Base):
    __tablename__ = "Cuenta"

    CuentaId: Mapped[int] = _pk()
    FamiliaId: Mapped[int] = mapped_column(ForeignKey("Familia.FamiliaId"), nullable=False)
    MonedaId: Mapped[int] = mapped_column(ForeignKey("Moneda.MonedaId"), nullable=False)
    CuentaNombre: Mapped[str] = mapped_column(String(100), nullable=False)
    CuentaTipo: Mapped[str] = mapped_column(String(3), nullable=False)  # AHO=Débito/Ahorros, TCR=Tarjeta de crédito
    CuentaEntidad: Mapped[Optional[str]] = mapped_column(String(100))
    CuentaSaldoInicial: Mapped[Decimal] = mapped_column(MONTO, default=0, nullable=False)
    CuentaSaldoActual: Mapped[Decimal] = mapped_column(MONTO, default=0, nullable=False)  # AHO
    CuentaCupoTotal: Mapped[Optional[Decimal]] = mapped_column(MONTO)  # TCR: cupo aprobado
    CuentaCupoDisponible: Mapped[Decimal] = mapped_column(MONTO, default=0, nullable=False)  # TCR
    CuentaDiaCorte: Mapped[Optional[int]] = mapped_column(SmallInteger)  # TCR: día de corte (1-31)
    CuentaDiaPago: Mapped[Optional[int]] = mapped_column(SmallInteger)  # TCR: día límite de pago (1-31)
    CuentaCuotaManejo: Mapped[Decimal] = mapped_column(MONTO, default=0, nullable=False)  # TCR: cobro mensual
    # TCR: fecha del último corte cuyos intereses y cuota de manejo ya se cargaron como Gasto (evita duplicarlos).
    CuentaUltimoCargoCorte: Mapped[Optional[date]] = mapped_column(Date)
    # Bolsillo: subcuenta AHO con saldo propio dentro de otra cuenta AHO (un solo nivel).
    CuentaPadreId: Mapped[Optional[int]] = mapped_column(ForeignKey("Cuenta.CuentaId"))
    # Miembro titular. NULL = toda la familia (en un bolsillo siempre es NULL: vale el titular de su cuenta).
    CuentaTitularId: Mapped[Optional[int]] = _usuario_fk()
    # Privada: solo el titular ve sus saldos (exige titular). En un bolsillo es False: vale la de su cuenta.
    CuentaPrivada: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Cuenta compartida entre familias: la original y sus copias (una por familia) llevan el CuentaId de la
    # original. NULL = no compartida. Saldos y movimientos se sincronizan (services._sincronizar_compartidas).
    CuentaGrupoId: Mapped[Optional[int]] = mapped_column(ForeignKey("Cuenta.CuentaId"))
    CuentaEsPrincipal: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Orden personalizado en 'Mis Cuentas' y selectores (0 = sin orden: principal, tipo, nombre).
    CuentaOrden: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    CuentaEstado: Mapped[str] = mapped_column(String(1), default="A", nullable=False)
    CuentaFechaCrea: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)
    CuentaUsuCrea: Mapped[Optional[int]] = _usuario_fk()

    familia: Mapped["Familia"] = relationship(back_populates="cuentas")
    titular: Mapped[Optional["Usuario"]] = relationship(foreign_keys=[CuentaTitularId])
    moneda: Mapped["Moneda"] = relationship(back_populates="cuentas")
    padre: Mapped[Optional["Cuenta"]] = relationship(remote_side=[CuentaId], back_populates="bolsillos",
                                                     foreign_keys=[CuentaPadreId])
    bolsillos: Mapped[List["Cuenta"]] = relationship(back_populates="padre", foreign_keys=[CuentaPadreId])
    movimientos: Mapped[List["Movimiento"]] = relationship(back_populates="cuenta")
    recurrentes: Mapped[List["MovimientoRecurrente"]] = relationship(back_populates="cuenta")


class CompraTarjeta(Base):
    """Detalle de las compras hechas con una tarjeta de crédito (TCR): valor, saldo pendiente, cuotas,
    tasa y etiqueta. `MovimientoId` enlaza el Gasto que descontó el cupo (None si la compra ya estaba
    incluida en el cupo disponible al registrarla)."""
    __tablename__ = "CompraTarjeta"

    CompraTarjetaId: Mapped[int] = _pk()
    FamiliaId: Mapped[int] = mapped_column(ForeignKey("Familia.FamiliaId"), nullable=False)
    CuentaId: Mapped[int] = mapped_column(ForeignKey("Cuenta.CuentaId"), nullable=False)
    MovimientoId: Mapped[Optional[int]] = mapped_column(ForeignKey("Movimiento.MovimientoId"))
    CompraTarjetaDescripcion: Mapped[str] = mapped_column(String(250), nullable=False)
    CompraTarjetaFecha: Mapped[date] = mapped_column(Date, nullable=False)
    CompraTarjetaValorTotal: Mapped[Decimal] = mapped_column(MONTO, nullable=False)
    CompraTarjetaSaldo: Mapped[Decimal] = mapped_column(MONTO, nullable=False)  # capital pendiente
    CompraTarjetaCuotas: Mapped[int] = mapped_column(SmallInteger, default=1, nullable=False)
    CompraTarjetaTasa: Mapped[Decimal] = mapped_column(TASA, default=0, nullable=False)  # % mes vencido
    CompraTarjetaEstado: Mapped[str] = mapped_column(String(1), default="A", nullable=False)  # A=Activa, I=Anulada
    # True si la compra descontó cupo sin registrar Gasto (al anularla se devuelve su saldo al cupo).
    CompraTarjetaDescontoCupo: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Copia en la tarjeta compartida de otra familia: apunta a la compra original (NULL = es la original).
    CompraTarjetaOrigenId: Mapped[Optional[int]] = mapped_column(ForeignKey("CompraTarjeta.CompraTarjetaId"))
    CompraTarjetaFechaCrea: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)
    CompraTarjetaUsuCrea: Mapped[Optional[int]] = _usuario_fk()

    cuenta: Mapped["Cuenta"] = relationship()
    movimiento: Mapped[Optional["Movimiento"]] = relationship()
    origen: Mapped[Optional["CompraTarjeta"]] = relationship(remote_side=[CompraTarjetaId])
    distribucion: Mapped[List["CompraTarjetaEtiqueta"]] = relationship(
        back_populates="compra", cascade="all, delete-orphan"
    )
    # joined: viene siempre en la misma consulta de la compra.
    aplazada: Mapped[Optional["CompraTarjetaAplazada"]] = relationship(cascade="all, delete-orphan", lazy="joined")


class CompraTarjetaAplazada(Base):
    """Compra pasada a mano al corte siguiente: para los cortes cuenta como hecha en `AplazadaCorte` (el corte del que
    salió), sin cambiar su fecha. Sin fila = vale su fecha. Va aparte de `CompraTarjeta` porque PostgreSQL no deja
    recrear una tabla referenciada."""
    __tablename__ = "CompraTarjetaAplazada"

    CompraTarjetaId: Mapped[int] = mapped_column(
        ForeignKey("CompraTarjeta.CompraTarjetaId"), primary_key=True, autoincrement=False)
    AplazadaCorte: Mapped[date] = mapped_column(Date, nullable=False)


class CompraTarjetaEtiqueta(Base):
    """Reparto opcional del valor de una compra con tarjeta entre etiquetas (p. ej. Diego, Alex, Ahorro).
    La suma no supera el valor total; lo que falte queda sin etiqueta."""
    __tablename__ = "CompraTarjetaEtiqueta"
    __table_args__ = (UniqueConstraint("CompraTarjetaId", "EtiquetaId", name="UQ_CompraTarjetaEtiqueta"),)

    CompraTarjetaEtiquetaId: Mapped[int] = _pk()
    CompraTarjetaId: Mapped[int] = mapped_column(ForeignKey("CompraTarjeta.CompraTarjetaId"), nullable=False)
    EtiquetaId: Mapped[int] = mapped_column(ForeignKey("Etiqueta.EtiquetaId"), nullable=False)
    CompraTarjetaEtiquetaMonto: Mapped[Decimal] = mapped_column(MONTO, nullable=False)
    # Subcategoría en la que cuenta esta parte del gasto; NULL = la del gasto de la compra.
    SubCategoriaId: Mapped[Optional[int]] = mapped_column(ForeignKey("SubCategoria.SubCategoriaId"))

    compra: Mapped["CompraTarjeta"] = relationship(back_populates="distribucion")
    etiqueta: Mapped["Etiqueta"] = relationship()
    subcategoria: Mapped[Optional["SubCategoria"]] = relationship()


class PagoTarjetaAplicacion(Base):
    """Parte de un pago a tarjeta (transferencia o Ingreso en la TCR) aplicada al saldo de una compra.
    Permite restituir los saldos exactos si el pago se reversa, anula o elimina."""
    __tablename__ = "PagoTarjetaAplicacion"

    PagoTarjetaAplicacionId: Mapped[int] = _pk()
    CompraTarjetaId: Mapped[int] = mapped_column(ForeignKey("CompraTarjeta.CompraTarjetaId"), nullable=False)
    TransferenciaId: Mapped[Optional[int]] = mapped_column(ForeignKey("Transferencia.TransferenciaId"))
    MovimientoId: Mapped[Optional[int]] = mapped_column(ForeignKey("Movimiento.MovimientoId"))
    PagoTarjetaAplicacionMonto: Mapped[Decimal] = mapped_column(MONTO, nullable=False)

    compra: Mapped["CompraTarjeta"] = relationship()


class PagoTarjetaCorte(Base):
    """Corte al que corresponde un pago hecho con «Pagar tarjeta», que puede adelantarse a la fecha de ese corte. Lo
    identifica su transferencia o, si se pagó desde una cuenta que no está en la app, su Ingreso en la tarjeta. Los
    demás pagos no tienen fila: cuentan según su fecha."""
    __tablename__ = "PagoTarjetaCorte"

    PagoTarjetaCorteId: Mapped[int] = _pk()
    TransferenciaId: Mapped[Optional[int]] = mapped_column(ForeignKey("Transferencia.TransferenciaId"), unique=True)
    MovimientoId: Mapped[Optional[int]] = mapped_column(ForeignKey("Movimiento.MovimientoId"), unique=True)
    PagoTarjetaCorteFecha: Mapped[date] = mapped_column(Date, nullable=False)


class MovimientoRecurrente(Base):
    __tablename__ = "MovimientoRecurrente"

    MovimientoRecurrenteId: Mapped[int] = _pk()
    FamiliaId: Mapped[int] = mapped_column(ForeignKey("Familia.FamiliaId"), nullable=False)
    CuentaId: Mapped[int] = mapped_column(ForeignKey("Cuenta.CuentaId"), nullable=False)
    TipoMovimientoId: Mapped[int] = mapped_column(ForeignKey("TipoMovimiento.TipoMovimientoId"), nullable=False)
    CategoriaId: Mapped[Optional[int]] = mapped_column(ForeignKey("Categoria.CategoriaId"))
    SubCategoriaId: Mapped[Optional[int]] = mapped_column(ForeignKey("SubCategoria.SubCategoriaId"))
    MovimientoRecurrenteDescripcion: Mapped[str] = mapped_column(String(250), nullable=False)
    MovimientoRecurrenteMonto: Mapped[Decimal] = mapped_column(MONTO, nullable=False)
    MovimientoRecurrenteFrecuencia: Mapped[str] = mapped_column(String(1), nullable=False)  # D,S,Q,M,A
    MovimientoRecurrenteDia: Mapped[Optional[int]] = mapped_column(SmallInteger)
    MovimientoRecurrenteFechaInicio: Mapped[date] = mapped_column(Date, nullable=False)
    MovimientoRecurrenteFechaFin: Mapped[Optional[date]] = mapped_column(Date)
    MovimientoRecurrenteProximaFecha: Mapped[Optional[date]] = mapped_column(Date)
    MovimientoRecurrenteEstado: Mapped[str] = mapped_column(String(1), default="A", nullable=False)
    # True: las ocurrencias vencidas se registran solas al abrir la app (con el monto fijo).
    MovimientoRecurrenteAutomatico: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    MovimientoRecurrenteFechaCrea: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)
    MovimientoRecurrenteUsuCrea: Mapped[Optional[int]] = _usuario_fk()

    cuenta: Mapped["Cuenta"] = relationship(back_populates="recurrentes")
    tipo_movimiento: Mapped["TipoMovimiento"] = relationship()
    categoria: Mapped[Optional["Categoria"]] = relationship()
    subcategoria: Mapped[Optional["SubCategoria"]] = relationship()
    movimientos: Mapped[List["Movimiento"]] = relationship(back_populates="recurrente")


class Transferencia(Base):
    __tablename__ = "Transferencia"

    TransferenciaId: Mapped[int] = _pk()
    FamiliaId: Mapped[int] = mapped_column(ForeignKey("Familia.FamiliaId"), nullable=False)
    CuentaOrigenId: Mapped[int] = mapped_column(ForeignKey("Cuenta.CuentaId"), nullable=False)
    CuentaDestinoId: Mapped[int] = mapped_column(ForeignKey("Cuenta.CuentaId"), nullable=False)
    TransferenciaFecha: Mapped[date] = mapped_column(Date, nullable=False)
    TransferenciaMonto: Mapped[Decimal] = mapped_column(Numeric(19, 4), nullable=False)
    TransferenciaMontoDestino: Mapped[Optional[Decimal]] = mapped_column(MONTO)  # si hay cambio de moneda
    TransferenciaTRM: Mapped[Optional[Decimal]] = mapped_column(Numeric(19, 6))
    TransferenciaDescripcion: Mapped[Optional[str]] = mapped_column(String(250))
    TransferenciaEstado: Mapped[str] = mapped_column(String(1), default="A", nullable=False)
    TransferenciaFechaCrea: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)
    TransferenciaUsuCrea: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("Usuario.UsuarioId"))

    cuenta_origen: Mapped["Cuenta"] = relationship(foreign_keys=[CuentaOrigenId])
    cuenta_destino: Mapped["Cuenta"] = relationship(foreign_keys=[CuentaDestinoId])
    movimientos: Mapped[List["Movimiento"]] = relationship(back_populates="transferencia")


class Movimiento(Base):
    __tablename__ = "Movimiento"

    MovimientoId: Mapped[int] = _pk()
    FamiliaId: Mapped[int] = mapped_column(ForeignKey("Familia.FamiliaId"), nullable=False)
    CuentaId: Mapped[int] = mapped_column(ForeignKey("Cuenta.CuentaId"), nullable=False)
    TipoMovimientoId: Mapped[int] = mapped_column(ForeignKey("TipoMovimiento.TipoMovimientoId"), nullable=False)
    CategoriaId: Mapped[Optional[int]] = mapped_column(ForeignKey("Categoria.CategoriaId"))
    SubCategoriaId: Mapped[Optional[int]] = mapped_column(ForeignKey("SubCategoria.SubCategoriaId"))
    MovimientoRecurrenteId: Mapped[Optional[int]] = mapped_column(
        ForeignKey("MovimientoRecurrente.MovimientoRecurrenteId")
    )
    TransferenciaId: Mapped[Optional[int]] = mapped_column(ForeignKey("Transferencia.TransferenciaId"))
    ImagenId: Mapped[Optional[int]] = mapped_column(ForeignKey("Imagenes.ImagenId"))  # soporte / factura
    # Copia en la cuenta compartida de otra familia: apunta al movimiento original (NULL = es el original).
    MovimientoOrigenId: Mapped[Optional[int]] = mapped_column(ForeignKey("Movimiento.MovimientoId"))
    MovimientoFecha: Mapped[date] = mapped_column(Date, nullable=False)
    MovimientoMonto: Mapped[Decimal] = mapped_column(MONTO, nullable=False)
    MovimientoDescripcion: Mapped[Optional[str]] = mapped_column(String(250))
    MovimientoEstado: Mapped[str] = mapped_column(String(1), default="A", nullable=False)
    # False = el gasto no cuenta en el presupuesto aunque su subcategoría tenga tope (p. ej. un gasto reembolsado).
    MovimientoAfectaPresupuesto: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    MovimientoFechaCrea: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)
    MovimientoUsuCrea: Mapped[Optional[int]] = _usuario_fk()

    familia: Mapped["Familia"] = relationship(back_populates="movimientos")
    cuenta: Mapped["Cuenta"] = relationship(back_populates="movimientos")
    tipo_movimiento: Mapped["TipoMovimiento"] = relationship(back_populates="movimientos")
    categoria: Mapped[Optional["Categoria"]] = relationship()
    subcategoria: Mapped[Optional["SubCategoria"]] = relationship()
    recurrente: Mapped[Optional["MovimientoRecurrente"]] = relationship(back_populates="movimientos")
    transferencia: Mapped[Optional["Transferencia"]] = relationship(back_populates="movimientos")
    imagen: Mapped[Optional["Imagenes"]] = relationship()
    origen: Mapped[Optional["Movimiento"]] = relationship(remote_side=[MovimientoId])
    etiquetas: Mapped[List["MovimientoEtiqueta"]] = relationship(
        back_populates="movimiento", cascade="all, delete-orphan"
    )


class MovimientoEtiqueta(Base):
    __tablename__ = "MovimientoEtiqueta"
    __table_args__ = (UniqueConstraint("MovimientoId", "EtiquetaId", name="UQ_MovimientoEtiqueta"),)

    MovimientoEtiquetaId: Mapped[int] = _pk()
    MovimientoId: Mapped[int] = mapped_column(ForeignKey("Movimiento.MovimientoId"), nullable=False)
    EtiquetaId: Mapped[int] = mapped_column(ForeignKey("Etiqueta.EtiquetaId"), nullable=False)

    movimiento: Mapped["Movimiento"] = relationship(back_populates="etiquetas")
    etiqueta: Mapped["Etiqueta"] = relationship(back_populates="movimientos")


# ---------------------------------------------------------------------------
# Finanzas: ahorro, CDT, créditos, inversiones, préstamos, presupuesto
# ---------------------------------------------------------------------------
class Ahorro(Base):
    __tablename__ = "Ahorro"

    AhorroId: Mapped[int] = _pk()
    FamiliaId: Mapped[int] = mapped_column(ForeignKey("Familia.FamiliaId"), nullable=False)
    CuentaId: Mapped[Optional[int]] = mapped_column(ForeignKey("Cuenta.CuentaId"))
    MonedaId: Mapped[int] = mapped_column(ForeignKey("Moneda.MonedaId"), nullable=False)
    AhorroNombre: Mapped[str] = mapped_column(String(100), nullable=False)
    AhorroMeta: Mapped[Optional[Decimal]] = mapped_column(MONTO)
    AhorroSaldo: Mapped[Decimal] = mapped_column(MONTO, default=0, nullable=False)
    AhorroFechaInicio: Mapped[date] = mapped_column(Date, nullable=False)
    AhorroFechaMeta: Mapped[Optional[date]] = mapped_column(Date)
    AhorroEstado: Mapped[str] = mapped_column(String(1), default="A", nullable=False)
    AhorroFechaCrea: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)
    AhorroUsuCrea: Mapped[Optional[int]] = _usuario_fk()

    cuenta: Mapped[Optional["Cuenta"]] = relationship()
    moneda: Mapped["Moneda"] = relationship()
    movimientos: Mapped[List["AhorroMovimientos"]] = relationship(
        back_populates="ahorro", cascade="all, delete-orphan"
    )


class AhorroMovimientos(Base):
    __tablename__ = "AhorroMovimientos"

    AhorroMovimientoId: Mapped[int] = _pk()
    AhorroId: Mapped[int] = mapped_column(ForeignKey("Ahorro.AhorroId"), nullable=False)
    MovimientoId: Mapped[Optional[int]] = mapped_column(ForeignKey("Movimiento.MovimientoId"))
    AhorroMovimientoFecha: Mapped[date] = mapped_column(Date, nullable=False)
    AhorroMovimientoTipo: Mapped[str] = mapped_column(String(1), nullable=False)  # D=Depósito, R=Retiro
    AhorroMovimientoMonto: Mapped[Decimal] = mapped_column(MONTO, nullable=False)
    AhorroMovimientoDescripcion: Mapped[Optional[str]] = mapped_column(String(250))
    AhorroMovimientoFechaCrea: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)
    AhorroMovimientoUsuCrea: Mapped[Optional[int]] = _usuario_fk()

    ahorro: Mapped["Ahorro"] = relationship(back_populates="movimientos")
    movimiento: Mapped[Optional["Movimiento"]] = relationship()


class CDT(Base):
    __tablename__ = "CDT"

    CDTId: Mapped[int] = _pk()
    FamiliaId: Mapped[int] = mapped_column(ForeignKey("Familia.FamiliaId"), nullable=False)
    CuentaId: Mapped[Optional[int]] = mapped_column(ForeignKey("Cuenta.CuentaId"))
    MonedaId: Mapped[int] = mapped_column(ForeignKey("Moneda.MonedaId"), nullable=False)
    CDTEntidad: Mapped[str] = mapped_column(String(100), nullable=False)
    CDTNumero: Mapped[Optional[str]] = mapped_column(String(50))
    CDTMontoInvertido: Mapped[Decimal] = mapped_column(Numeric(19, 4), nullable=False)
    CDTTasaEA: Mapped[Decimal] = mapped_column(TASA, nullable=False)
    CDTPlazoDias: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    CDTFechaApertura: Mapped[date] = mapped_column(Date, nullable=False)
    CDTFechaVencimiento: Mapped[date] = mapped_column(Date, nullable=False)
    CDTPeriodicidadPago: Mapped[str] = mapped_column(String(1), default="V", nullable=False)  # M,T,S,A,V=al vencimiento
    CDTRetencionPct: Mapped[Optional[Decimal]] = mapped_column(TASA)
    CDTEstado: Mapped[str] = mapped_column(String(1), default="A", nullable=False)  # A=Activo, V=Vencido, C=Cancelado
    CDTFechaCrea: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)
    CDTUsuCrea: Mapped[Optional[int]] = _usuario_fk()

    cuenta: Mapped[Optional["Cuenta"]] = relationship()
    moneda: Mapped["Moneda"] = relationship()
    pagos: Mapped[List["CDTPago"]] = relationship(back_populates="cdt", cascade="all, delete-orphan",
                                                  order_by="CDTPago.CDTPagoId")


class CDTPago(Base):
    __tablename__ = "CDTPago"

    CDTPagoId: Mapped[int] = _pk()
    CDTId: Mapped[int] = mapped_column(ForeignKey("CDT.CDTId"), nullable=False)
    MovimientoId: Mapped[Optional[int]] = mapped_column(ForeignKey("Movimiento.MovimientoId"))
    CDTPagoFecha: Mapped[date] = mapped_column(Date, nullable=False)
    CDTPagoMontoBruto: Mapped[Decimal] = mapped_column(MONTO, nullable=False)
    CDTPagoRetencion: Mapped[Decimal] = mapped_column(MONTO, default=0, nullable=False)
    CDTPagoMontoNeto: Mapped[Decimal] = mapped_column(MONTO, nullable=False)
    CDTPagoEstado: Mapped[str] = mapped_column(String(1), default="P", nullable=False)  # P=Pendiente, C=Cobrado

    cdt: Mapped["CDT"] = relationship(back_populates="pagos")
    movimiento: Mapped[Optional["Movimiento"]] = relationship()


class Credito(Base):
    __tablename__ = "Credito"

    CreditoId: Mapped[int] = _pk()
    FamiliaId: Mapped[int] = mapped_column(ForeignKey("Familia.FamiliaId"), nullable=False)
    CuentaId: Mapped[Optional[int]] = mapped_column(ForeignKey("Cuenta.CuentaId"))
    MonedaId: Mapped[int] = mapped_column(ForeignKey("Moneda.MonedaId"), nullable=False)
    CreditoNombre: Mapped[str] = mapped_column(String(100), nullable=False)
    CreditoEntidad: Mapped[Optional[str]] = mapped_column(String(100))
    CreditoNumero: Mapped[Optional[str]] = mapped_column(String(50))  # número de obligación en el banco
    CreditoMonto: Mapped[Decimal] = mapped_column(MONTO, nullable=False)  # monto original
    CreditoTasaEA: Mapped[Decimal] = mapped_column(TASA, nullable=False)  # % E.A. (equivalente si se digitó M.V.)
    CreditoTipoTasa: Mapped[str] = mapped_column(String(2), default="EA", nullable=False)  # EA / MV (como se digitó)
    CreditoTasaMV: Mapped[Decimal] = mapped_column(Numeric(12, 8), default=0, nullable=False)  # % mensual efectiva
    CreditoPlazoMeses: Mapped[int] = mapped_column(SmallInteger, nullable=False)  # plazo proyectado (última cuota)
    CreditoPlazoOriginal: Mapped[Optional[int]] = mapped_column(SmallInteger)  # plazo pactado en el contrato
    CreditoFechaDesembolso: Mapped[date] = mapped_column(Date, nullable=False)
    CreditoCuotaValor: Mapped[Optional[Decimal]] = mapped_column(MONTO)  # cuota fija base (capital + interés)
    CreditoCuotaOriginal: Mapped[Optional[Decimal]] = mapped_column(MONTO)  # cuota del plan original (sin seguros)
    CreditoSeguro: Mapped[Decimal] = mapped_column(MONTO, default=0, nullable=False)  # seguro mensual
    # Desglose de CreditoSeguro (NULL = sin desglose: créditos anteriores). Con endoso (póliza externa endosada
    # al banco) ese seguro no se cobra en la cuota y su valor queda en 0.
    CreditoSeguroVida: Mapped[Optional[Decimal]] = mapped_column(MONTO)
    CreditoSeguroInmueble: Mapped[Optional[Decimal]] = mapped_column(MONTO)  # incendio y terremoto
    CreditoSeguroOtros: Mapped[Optional[Decimal]] = mapped_column(MONTO)  # comisiones y otros cargos
    CreditoEndosoVida: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    CreditoEndosoInmueble: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    CreditoDiaPago: Mapped[Optional[int]] = mapped_column(SmallInteger)
    CreditoSaldo: Mapped[Decimal] = mapped_column(MONTO, nullable=False)  # saldo pendiente a capital
    CreditoMontoPendiente: Mapped[Decimal] = mapped_column(MONTO, default=0, nullable=False)  # Σ cuotas pendientes
    CreditoEstado: Mapped[str] = mapped_column(String(3), default="ACT", nullable=False)  # ACT=Activo, PAG=Pagado
    CreditoFechaCrea: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)
    CreditoUsuCrea: Mapped[Optional[int]] = _usuario_fk()

    cuenta: Mapped[Optional["Cuenta"]] = relationship()
    moneda: Mapped["Moneda"] = relationship()
    cuotas: Mapped[List["CreditoCuota"]] = relationship(
        back_populates="credito", cascade="all, delete-orphan", order_by="CreditoCuota.CreditoCuotaNumero"
    )


class CreditoCuota(Base):
    __tablename__ = "CreditoCuota"
    __table_args__ = (UniqueConstraint("CreditoId", "CreditoCuotaNumero", name="UQ_CreditoCuota"),)

    CreditoCuotaId: Mapped[int] = _pk()
    CreditoId: Mapped[int] = mapped_column(ForeignKey("Credito.CreditoId"), nullable=False)
    MovimientoId: Mapped[Optional[int]] = mapped_column(ForeignKey("Movimiento.MovimientoId"))
    CreditoCuotaNumero: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    CreditoCuotaFechaVence: Mapped[date] = mapped_column(Date, nullable=False)
    CreditoCuotaCapital: Mapped[Decimal] = mapped_column(MONTO, nullable=False)
    CreditoCuotaInteres: Mapped[Decimal] = mapped_column(MONTO, nullable=False)
    CreditoCuotaSeguro: Mapped[Decimal] = mapped_column(MONTO, default=0, nullable=False)
    CreditoCuotaValor: Mapped[Decimal] = mapped_column(MONTO, nullable=False)
    # Abonos extra a capital del periodo (antes de esta cuota): Saldo = saldo anterior − capital − abono.
    CreditoCuotaAbono: Mapped[Decimal] = mapped_column(MONTO, default=0, nullable=False)
    CreditoCuotaSaldo: Mapped[Decimal] = mapped_column(MONTO, nullable=False)
    CreditoCuotaFechaPago: Mapped[Optional[date]] = mapped_column(Date)
    CreditoCuotaPagada: Mapped[Optional[Decimal]] = mapped_column(MONTO)  # valor efectivamente pagado
    CreditoCuotaEstado: Mapped[str] = mapped_column(String(1), default="P", nullable=False)  # P=Pendiente, C=Pagada

    credito: Mapped["Credito"] = relationship(back_populates="cuotas")
    movimiento: Mapped[Optional["Movimiento"]] = relationship()


class Inversion(Base):
    __tablename__ = "Inversion"

    InversionId: Mapped[int] = _pk()
    FamiliaId: Mapped[int] = mapped_column(ForeignKey("Familia.FamiliaId"), nullable=False)
    CuentaId: Mapped[Optional[int]] = mapped_column(ForeignKey("Cuenta.CuentaId"))
    MonedaId: Mapped[int] = mapped_column(ForeignKey("Moneda.MonedaId"), nullable=False)
    InversionNombre: Mapped[str] = mapped_column(String(100), nullable=False)
    InversionTipo: Mapped[str] = mapped_column(String(1), nullable=False)  # A=Acción, F=Fondo, B=Bono, C=Cripto, O=Otro
    InversionTicker: Mapped[Optional[str]] = mapped_column(String(20))
    InversionPlataforma: Mapped[Optional[str]] = mapped_column(String(100))
    InversionCantidad: Mapped[Decimal] = mapped_column(Numeric(19, 8), default=0, nullable=False)
    InversionMontoInvertido: Mapped[Decimal] = mapped_column(MONTO, nullable=False)
    InversionFechaCompra: Mapped[date] = mapped_column(Date, nullable=False)
    InversionEstado: Mapped[str] = mapped_column(String(1), default="A", nullable=False)  # A=Activa, V=Vendida
    InversionFechaCrea: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)
    InversionUsuCrea: Mapped[Optional[int]] = _usuario_fk()

    cuenta: Mapped[Optional["Cuenta"]] = relationship()
    moneda: Mapped["Moneda"] = relationship()
    dividendos: Mapped[List["InversionDividendo"]] = relationship(
        back_populates="inversion", cascade="all, delete-orphan"
    )
    valores: Mapped[List["InversionValorActual"]] = relationship(
        back_populates="inversion", cascade="all, delete-orphan"
    )


class InversionDividendo(Base):
    __tablename__ = "InversionDividendo"

    InversionDividendoId: Mapped[int] = _pk()
    InversionId: Mapped[int] = mapped_column(ForeignKey("Inversion.InversionId"), nullable=False)
    MovimientoId: Mapped[Optional[int]] = mapped_column(ForeignKey("Movimiento.MovimientoId"))
    InversionDividendoFecha: Mapped[date] = mapped_column(Date, nullable=False)
    InversionDividendoMonto: Mapped[Decimal] = mapped_column(MONTO, nullable=False)
    InversionDividendoRetencion: Mapped[Decimal] = mapped_column(MONTO, default=0, nullable=False)

    inversion: Mapped["Inversion"] = relationship(back_populates="dividendos")
    movimiento: Mapped[Optional["Movimiento"]] = relationship()


class InversionValorActual(Base):
    __tablename__ = "InversionValorActual"
    __table_args__ = (UniqueConstraint("InversionId", "InversionValorActualFecha", name="UQ_InversionValorActual"),)

    InversionValorActualId: Mapped[int] = _pk()
    InversionId: Mapped[int] = mapped_column(ForeignKey("Inversion.InversionId"), nullable=False)
    InversionValorActualFecha: Mapped[date] = mapped_column(Date, nullable=False)
    InversionValorActualPrecio: Mapped[Optional[Decimal]] = mapped_column(Numeric(19, 8))  # precio unitario
    InversionValorActualValor: Mapped[Decimal] = mapped_column(MONTO, nullable=False)  # valor total

    inversion: Mapped["Inversion"] = relationship(back_populates="valores")


class Prestamo(Base):
    __tablename__ = "Prestamo"

    PrestamoId: Mapped[int] = _pk()
    FamiliaId: Mapped[int] = mapped_column(ForeignKey("Familia.FamiliaId"), nullable=False)
    CuentaId: Mapped[Optional[int]] = mapped_column(ForeignKey("Cuenta.CuentaId"))
    MonedaId: Mapped[int] = mapped_column(ForeignKey("Moneda.MonedaId"), nullable=False)
    PrestamoTipo: Mapped[str] = mapped_column(String(1), nullable=False)  # O=Otorgado (me deben), R=Recibido (debo)
    PrestamoContraparte: Mapped[str] = mapped_column(String(150), nullable=False)
    PrestamoMonto: Mapped[Decimal] = mapped_column(MONTO, nullable=False)
    PrestamoSaldo: Mapped[Decimal] = mapped_column(MONTO, nullable=False)
    PrestamoTasa: Mapped[Optional[Decimal]] = mapped_column(TASA)
    PrestamoFecha: Mapped[date] = mapped_column(Date, nullable=False)
    PrestamoFechaVence: Mapped[Optional[date]] = mapped_column(Date)
    PrestamoDescripcion: Mapped[Optional[str]] = mapped_column(String(250))
    # A=Activo, P=Pagado, C=Condonado (se perdonó el saldo pendiente)
    PrestamoEstado: Mapped[str] = mapped_column(String(1), default="A", nullable=False)
    # True si el capital salió de `CuentaId` al registrarlo (al eliminarlo se devuelve a la cuenta).
    PrestamoDescontoCuenta: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Cuota fija mensual acordada (NULL = pagos libres), fecha de la primera cuota por pagar al acordarla y
    # momento en que se acordó: solo los pagos registrados después cubren cuotas.
    PrestamoCuotaValor: Mapped[Optional[Decimal]] = mapped_column(MONTO)
    PrestamoCuotaFecha: Mapped[Optional[date]] = mapped_column(Date)
    PrestamoCuotaDesde: Mapped[Optional[datetime]] = mapped_column(DateTime)
    PrestamoFechaCrea: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)
    PrestamoUsuCrea: Mapped[Optional[int]] = _usuario_fk()

    cuenta: Mapped[Optional["Cuenta"]] = relationship()
    moneda: Mapped["Moneda"] = relationship()
    abonos: Mapped[List["PrestamoAbono"]] = relationship(
        back_populates="prestamo", cascade="all, delete-orphan", order_by="PrestamoAbono.PrestamoAbonoFecha"
    )


class PrestamoAbono(Base):
    """Pago recibido de un préstamo otorgado: el capital vuelve a la cuenta (no es ingreso) y el interés,
    si lo hay, se registra como Ingreso (`MovimientoId`). Sin `CuentaId` el dinero se recibió fuera de las
    cuentas (solo reduce el saldo del préstamo)."""
    __tablename__ = "PrestamoAbono"

    PrestamoAbonoId: Mapped[int] = _pk()
    PrestamoId: Mapped[int] = mapped_column(ForeignKey("Prestamo.PrestamoId"), nullable=False)
    CuentaId: Mapped[Optional[int]] = mapped_column(ForeignKey("Cuenta.CuentaId"))
    MovimientoId: Mapped[Optional[int]] = mapped_column(ForeignKey("Movimiento.MovimientoId"))  # Ingreso por interés
    PrestamoAbonoFecha: Mapped[date] = mapped_column(Date, nullable=False)
    PrestamoAbonoCapital: Mapped[Decimal] = mapped_column(MONTO, default=0, nullable=False)
    PrestamoAbonoInteres: Mapped[Decimal] = mapped_column(MONTO, default=0, nullable=False)
    PrestamoAbonoDescripcion: Mapped[Optional[str]] = mapped_column(String(250))
    PrestamoAbonoFechaCrea: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)
    PrestamoAbonoUsuCrea: Mapped[Optional[int]] = _usuario_fk()

    prestamo: Mapped["Prestamo"] = relationship(back_populates="abonos")
    cuenta: Mapped[Optional["Cuenta"]] = relationship()
    movimiento: Mapped[Optional["Movimiento"]] = relationship()


class Presupuesto(Base):
    __tablename__ = "Presupuesto"
    __table_args__ = (
        UniqueConstraint(
            "FamiliaId", "CategoriaId", "SubCategoriaId", "PresupuestoAnio", "PresupuestoMes",
            name="UQ_Presupuesto",
        ),
    )

    PresupuestoId: Mapped[int] = _pk()
    FamiliaId: Mapped[int] = mapped_column(ForeignKey("Familia.FamiliaId"), nullable=False)
    CategoriaId: Mapped[int] = mapped_column(ForeignKey("Categoria.CategoriaId"), nullable=False)
    SubCategoriaId: Mapped[Optional[int]] = mapped_column(ForeignKey("SubCategoria.SubCategoriaId"))
    MonedaId: Mapped[int] = mapped_column(ForeignKey("Moneda.MonedaId"), nullable=False)
    PresupuestoAnio: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    PresupuestoMes: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    PresupuestoMonto: Mapped[Decimal] = mapped_column(MONTO, nullable=False)
    PresupuestoEstado: Mapped[str] = mapped_column(String(1), default="A", nullable=False)

    categoria: Mapped["Categoria"] = relationship(back_populates="presupuestos")
    subcategoria: Mapped[Optional["SubCategoria"]] = relationship()
    moneda: Mapped["Moneda"] = relationship()


class Notificacion(Base):
    __tablename__ = "Notificacion"

    NotificacionId: Mapped[int] = _pk()
    UsuarioId: Mapped[int] = mapped_column(ForeignKey("Usuario.UsuarioId"), nullable=False)
    FamiliaId: Mapped[Optional[int]] = mapped_column(ForeignKey("Familia.FamiliaId"))
    NotificacionTipo: Mapped[str] = mapped_column(String(20), nullable=False)  # p.ej. CUOTA, CDT, PRESUPUESTO
    NotificacionTitulo: Mapped[str] = mapped_column(String(150), nullable=False)
    NotificacionMensaje: Mapped[Optional[str]] = mapped_column(String(500))
    NotificacionFecha: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)
    NotificacionLeida: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    NotificacionRefTabla: Mapped[Optional[str]] = mapped_column(String(50))
    NotificacionRefId: Mapped[Optional[int]] = mapped_column(Integer)

    usuario: Mapped["Usuario"] = relationship(back_populates="notificaciones")


# ---------------------------------------------------------------------------
# Cocina: artículos, recetas, menú y lista de compras
# ---------------------------------------------------------------------------
class Articulo(Base):
    __tablename__ = "Articulo"
    __table_args__ = (UniqueConstraint("FamiliaId", "ArticuloNombre", name="UQ_Articulo"),)

    ArticuloId: Mapped[int] = _pk()
    FamiliaId: Mapped[int] = mapped_column(ForeignKey("Familia.FamiliaId"), nullable=False)
    ImagenId: Mapped[Optional[int]] = mapped_column(ForeignKey("Imagenes.ImagenId"))
    ArticuloNombre: Mapped[str] = mapped_column(String(100), nullable=False)
    ArticuloUnidad: Mapped[str] = mapped_column(String(20), default="und", nullable=False)  # und, g, kg, ml, l...
    ArticuloPasillo: Mapped[Optional[str]] = mapped_column(String(50))  # ubicación en tienda/despensa
    ArticuloPrecioReferencia: Mapped[Optional[Decimal]] = mapped_column(MONTO)  # precio por ArticuloUnidad
    ArticuloStock: Mapped[Decimal] = mapped_column(MONTO, default=0, nullable=False)
    ArticuloStockMinimo: Mapped[Decimal] = mapped_column(MONTO, default=0, nullable=False)
    ArticuloManejaInventario: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    # Unidad en que se compra cuando no maneja inventario (bolsa, paquete...); se usa al agregarlo
    # manualmente a la lista de compras.
    ArticuloUnidadCompra: Mapped[Optional[str]] = mapped_column(String(20))
    # Cada cuánto se compra: S=Semanal, Q=Quincenal, M=Mensual (None = solo en listas "Todas").
    ArticuloFrecuenciaCompra: Mapped[Optional[str]] = mapped_column(String(1))
    # Marcado para comprar: entra en la próxima lista que se genere (o se agrega a una pendiente).
    ArticuloPorComprar: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    ArticuloCantidadPorComprar: Mapped[Optional[Decimal]] = mapped_column(MONTO)
    # Comestible: solo estos artículos se pueden usar como ingredientes de recetas (no aseo, empaques...).
    ArticuloComestible: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    ArticuloEstado: Mapped[str] = mapped_column(String(1), default="A", nullable=False)

    familia: Mapped["Familia"] = relationship(back_populates="articulos")
    imagen: Mapped[Optional["Imagenes"]] = relationship()
    recetas: Mapped[List["RecetaArticulo"]] = relationship(back_populates="articulo")


class Receta(Base):
    __tablename__ = "Receta"

    RecetaId: Mapped[int] = _pk()
    FamiliaId: Mapped[int] = mapped_column(ForeignKey("Familia.FamiliaId"), nullable=False)
    ImagenId: Mapped[Optional[int]] = mapped_column(ForeignKey("Imagenes.ImagenId"))
    RecetaNombre: Mapped[str] = mapped_column(String(150), nullable=False)
    RecetaDescripcion: Mapped[Optional[str]] = mapped_column(String(500))
    RecetaInstrucciones: Mapped[Optional[str]] = mapped_column(String(4000))
    RecetaPorcionesBase: Mapped[int] = mapped_column(SmallInteger, default=1, nullable=False)
    RecetaTiempoMin: Mapped[Optional[int]] = mapped_column(SmallInteger)
    RecetaColorUI: Mapped[str] = mapped_column(String(7), default="#BFA181", nullable=False)  # #RRGGBB
    RecetaCostoEstimado: Mapped[Decimal] = mapped_column(MONTO, default=0, nullable=False)
    RecetaEstado: Mapped[str] = mapped_column(String(1), default="A", nullable=False)
    RecetaFechaCrea: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)
    RecetaUsuCrea: Mapped[Optional[int]] = _usuario_fk()

    familia: Mapped["Familia"] = relationship(back_populates="recetas")
    imagen: Mapped[Optional["Imagenes"]] = relationship()
    ingredientes: Mapped[List["RecetaArticulo"]] = relationship(
        back_populates="receta", cascade="all, delete-orphan"
    )
    menus: Mapped[List["MenuDia"]] = relationship(back_populates="receta")


class RecetaArticulo(Base):
    __tablename__ = "RecetaArticulo"
    __table_args__ = (UniqueConstraint("RecetaId", "ArticuloId", name="UQ_RecetaArticulo"),)

    RecetaArticuloId: Mapped[int] = _pk()
    RecetaId: Mapped[int] = mapped_column(ForeignKey("Receta.RecetaId"), nullable=False)
    ArticuloId: Mapped[int] = mapped_column(ForeignKey("Articulo.ArticuloId"), nullable=False)
    RecetaArticuloCantidad: Mapped[Decimal] = mapped_column(MONTO, nullable=False)  # para RecetaPorcionesBase
    RecetaArticuloUnidad: Mapped[Optional[str]] = mapped_column(String(20))
    RecetaArticuloNota: Mapped[Optional[str]] = mapped_column(String(150))

    receta: Mapped["Receta"] = relationship(back_populates="ingredientes")
    articulo: Mapped["Articulo"] = relationship(back_populates="recetas")


class MenuDia(Base):
    __tablename__ = "MenuDia"

    MenuDiaId: Mapped[int] = _pk()
    FamiliaId: Mapped[int] = mapped_column(ForeignKey("Familia.FamiliaId"), nullable=False)
    RecetaId: Mapped[int] = mapped_column(ForeignKey("Receta.RecetaId"), nullable=False)
    MenuDiaFecha: Mapped[date] = mapped_column(Date, nullable=False)
    MenuMomento: Mapped[str] = mapped_column(String(1), nullable=False)  # D=Desayuno, A=Almuerzo, C=Cena, S=Snack
    MenuComensales: Mapped[int] = mapped_column(SmallInteger, default=1, nullable=False)
    MenuDiaNota: Mapped[Optional[str]] = mapped_column(String(250))
    MenuDiaPreparado: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    MenuDiaFechaPreparado: Mapped[Optional[datetime]] = mapped_column(DateTime)
    MenuDiaFechaCrea: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)
    MenuDiaUsuCrea: Mapped[Optional[int]] = _usuario_fk()

    familia: Mapped["Familia"] = relationship(back_populates="menus")
    receta: Mapped["Receta"] = relationship(back_populates="menus")
    descuentos: Mapped[List["MenuDiaDescuento"]] = relationship(back_populates="menu", cascade="all, delete-orphan")


class MenuDiaDescuento(Base):
    """Lo que se descontó de verdad del stock al preparar una comida (una fila por ingrediente).

    Si no había stock suficiente es menos que lo que pide la receta (0 si no había nada o si el artículo
    no maneja inventario). Al desmarcar la comida se repone esta cantidad y las filas se eliminan.
    """
    __tablename__ = "MenuDiaDescuento"
    __table_args__ = (UniqueConstraint("MenuDiaId", "ArticuloId", name="UQ_MenuDiaDescuento"),)

    MenuDiaDescuentoId: Mapped[int] = _pk()
    MenuDiaId: Mapped[int] = mapped_column(ForeignKey("MenuDia.MenuDiaId"), nullable=False)
    ArticuloId: Mapped[int] = mapped_column(ForeignKey("Articulo.ArticuloId"), nullable=False)
    MenuDiaDescuentoCantidad: Mapped[Decimal] = mapped_column(MONTO, default=0, nullable=False)

    menu: Mapped["MenuDia"] = relationship(back_populates="descuentos")
    articulo: Mapped["Articulo"] = relationship()


class Supermercado(Base):
    """Supermercado o tienda donde la familia compra (para saber dónde se compró cada artículo y comparar
    precios). Estado 'A' = Activo, 'I' = Inactivo (no se ofrece al comprar, pero conserva su historial)."""
    __tablename__ = "Supermercado"
    __table_args__ = (UniqueConstraint("FamiliaId", "SupermercadoNombre", name="UQ_Supermercado"),)

    SupermercadoId: Mapped[int] = _pk()
    FamiliaId: Mapped[int] = mapped_column(ForeignKey("Familia.FamiliaId"), nullable=False)
    SupermercadoNombre: Mapped[str] = mapped_column(String(60), nullable=False)
    SupermercadoEstado: Mapped[str] = mapped_column(String(1), default="A", nullable=False)
    SupermercadoFechaCrea: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)


class PasilloSubCategoria(Base):
    """Subcategoría de gasto (del presupuesto) a la que se carga lo comprado en cada pasillo
    (`Articulo.ArticuloPasillo`). Al cerrar una lista, el costo se reparte entre las subcategorías de los
    pasillos de sus artículos. Un pasillo tiene una sola subcategoría; varios pasillos pueden compartirla."""
    __tablename__ = "PasilloSubCategoria"
    __table_args__ = (UniqueConstraint("FamiliaId", "PasilloNombre", name="UQ_PasilloSubCategoria"),)

    PasilloSubCategoriaId: Mapped[int] = _pk()
    FamiliaId: Mapped[int] = mapped_column(ForeignKey("Familia.FamiliaId"), nullable=False)
    PasilloNombre: Mapped[str] = mapped_column(String(50), nullable=False)
    SubCategoriaId: Mapped[int] = mapped_column(ForeignKey("SubCategoria.SubCategoriaId"), nullable=False)

    subcategoria: Mapped["SubCategoria"] = relationship()


class ListaCompra(Base):
    __tablename__ = "ListaCompra"

    ListaCompraId: Mapped[int] = _pk()
    FamiliaId: Mapped[int] = mapped_column(ForeignKey("Familia.FamiliaId"), nullable=False)
    MovimientoId: Mapped[Optional[int]] = mapped_column(ForeignKey("Movimiento.MovimientoId"), nullable=True)
    ListaCompraNombre: Mapped[str] = mapped_column(String(100), nullable=False)
    ListaCompraFecha: Mapped[date] = mapped_column(Date, nullable=False)
    ListaCompraFechaDesde: Mapped[Optional[date]] = mapped_column(Date)  # rango de menú que la originó
    ListaCompraFechaHasta: Mapped[Optional[date]] = mapped_column(Date)
    # Parámetros de generación (para recalcular con los mismos criterios).
    ListaCompraFrecuencia: Mapped[Optional[str]] = mapped_column(String(1))  # S/Q/M; None = todas
    ListaCompraMomentoDesde: Mapped[Optional[str]] = mapped_column(String(1))  # D/A/S/C
    ListaCompraMomentoHasta: Mapped[Optional[str]] = mapped_column(String(1))
    ListaEstado: Mapped[str] = mapped_column(String(1), default="P", nullable=False)  # P=Pendiente, C=Comprada
    ListaCompraTotal: Mapped[Optional[Decimal]] = mapped_column(MONTO)  # costo estimado al generar
    ListaCompraCostoReal: Mapped[Optional[Decimal]] = mapped_column(MONTO)  # ListaCostoReal al cerrar
    ListaCompraFechaCompra: Mapped[Optional[datetime]] = mapped_column(DateTime)
    ListaCompraFechaCrea: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)
    ListaCompraUsuCrea: Mapped[Optional[int]] = _usuario_fk()
    # Compra parcial: lista pendiente de la que salieron estos artículos (al anularla vuelven a ella).
    ListaCompraOrigenId: Mapped[Optional[int]] = mapped_column(ForeignKey("ListaCompra.ListaCompraId"))

    familia: Mapped["Familia"] = relationship(back_populates="listas_compra")
    movimiento: Mapped[Optional["Movimiento"]] = relationship()
    detalles: Mapped[List["ListaCompraDetalle"]] = relationship(
        back_populates="lista", cascade="all, delete-orphan"
    )
    movimientos: Mapped[List["ListaCompraMovimiento"]] = relationship(
        back_populates="lista", cascade="all, delete-orphan"
    )


class ListaCompraDetalle(Base):
    __tablename__ = "ListaCompraDetalle"
    __table_args__ = (UniqueConstraint("ListaCompraId", "ArticuloId", name="UQ_ListaCompraDetalle"),)

    ListaCompraDetalleId: Mapped[int] = _pk()
    ListaCompraId: Mapped[int] = mapped_column(ForeignKey("ListaCompra.ListaCompraId"), nullable=False)
    ArticuloId: Mapped[int] = mapped_column(ForeignKey("Articulo.ArticuloId"), nullable=False)
    ListaCompraDetalleCantidad: Mapped[Decimal] = mapped_column(MONTO, nullable=False)  # cantidad sugerida
    # Parte agregada a mano (o marcada para comprar); el resto (Cantidad − Manual) es lo calculado
    # por menú y stock mínimo, que se recalcula.
    ListaCompraDetalleCantidadManual: Mapped[Decimal] = mapped_column(MONTO, default=0, nullable=False)
    ListaCompraDetalleCantidadComprada: Mapped[Optional[Decimal]] = mapped_column(MONTO)  # cantidad real
    ListaCompraDetalleUnidad: Mapped[Optional[str]] = mapped_column(String(20))
    ListaCompraDetallePrecio: Mapped[Optional[Decimal]] = mapped_column(MONTO)
    ListaCompraDetalleComprado: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Dónde se compró el artículo (NULL = sin indicar).
    SupermercadoId: Mapped[Optional[int]] = mapped_column(ForeignKey("Supermercado.SupermercadoId"))

    lista: Mapped["ListaCompra"] = relationship(back_populates="detalles")
    articulo: Mapped["Articulo"] = relationship()
    supermercado: Mapped[Optional["Supermercado"]] = relationship()
    marca: Mapped[Optional["ListaCompraMarca"]] = relationship(cascade="all, delete-orphan")


class ListaCompraMarca(Base):
    """Lo marcado y escrito en un artículo de una lista pendiente mientras se hace la compra. Se borra al comprarlo
    (`finalizar_lista_compra`) o al quitarlo de la lista. Sin fila = sin marcar."""
    __tablename__ = "ListaCompraMarca"

    ListaCompraDetalleId: Mapped[int] = mapped_column(
        ForeignKey("ListaCompraDetalle.ListaCompraDetalleId"), primary_key=True, autoincrement=False)
    MarcaComprado: Mapped[bool] = mapped_column(Boolean, nullable=False)
    MarcaTotal: Mapped[Optional[Decimal]] = mapped_column(MONTO)  # total pagado escrito
    MarcaCantidad: Mapped[Decimal] = mapped_column(MONTO, nullable=False)
    # Cantidad de la lista cuando se escribió MarcaCantidad: si la lista cambia (Recalcular), lo escrito ya no vale.
    MarcaCantidadLista: Mapped[Decimal] = mapped_column(MONTO, nullable=False)


class ListaCompraMovimiento(Base):
    """Gastos en Finanzas de una lista comprada (uno por subcategoría cuando se reparte por pasillo)."""
    __tablename__ = "ListaCompraMovimiento"
    __table_args__ = (UniqueConstraint("ListaCompraId", "MovimientoId", name="UQ_ListaCompraMovimiento"),)

    ListaCompraMovimientoId: Mapped[int] = _pk()
    ListaCompraId: Mapped[int] = mapped_column(ForeignKey("ListaCompra.ListaCompraId"), nullable=False)
    MovimientoId: Mapped[int] = mapped_column(ForeignKey("Movimiento.MovimientoId"), nullable=False)

    lista: Mapped["ListaCompra"] = relationship(back_populates="movimientos")
    movimiento: Mapped["Movimiento"] = relationship()


# ---------------------------------------------------------------------------
# Hogar: calendario de notas y eventos
# ---------------------------------------------------------------------------
class CalendarioNota(Base):
    """Nota o evento anotado en un día del calendario de la familia (Hogar > Calendario)."""
    __tablename__ = "CalendarioNota"

    CalendarioNotaId: Mapped[int] = _pk()
    FamiliaId: Mapped[int] = mapped_column(ForeignKey("Familia.FamiliaId"), nullable=False)
    CalendarioNotaFecha: Mapped[date] = mapped_column(Date, nullable=False)
    CalendarioNotaTipo: Mapped[str] = mapped_column(String(1), nullable=False)  # N=Nota, E=Evento
    CalendarioNotaTitulo: Mapped[str] = mapped_column(String(150), nullable=False)
    CalendarioNotaDetalle: Mapped[Optional[str]] = mapped_column(String(500))
    CalendarioNotaHora: Mapped[Optional[time]] = mapped_column(Time)  # NULL = todo el día
    CalendarioNotaColor: Mapped[Optional[str]] = mapped_column(String(7))  # #RRGGBB; NULL = color del tipo
    CalendarioNotaFechaCrea: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)
    CalendarioNotaUsuCrea: Mapped[Optional[int]] = _usuario_fk()
