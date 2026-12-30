"""Enrutador principal de HomeThinks: sidebar y delegación a los módulos de views/.

No consulta la BD directamente: las vistas usan services.py.
"""

import gc

import streamlit as st

import reloj
import services as svc
import styles
from database import SessionLocal, init_db, revisar_archivo_db
from views import acceso, calendario, compras, despensa, finanzas, hogar, inicio, menu, presupuestos, recetario, uso, usuarios
from views.common import (anotar_uso, aviso_sin_conexion, cambiar_familia, cerrar_sesion, familia_id, fijar_lectura, navegar, plural, seccion_segura,
                          sesion_activa, usuario_id, zona_activa)
from views.finanzas import cdt, creditos, prestamos, recurrentes
from views.sesion import sesion_pagina

st.set_page_config(page_title="HomeThinks", page_icon=styles.FAVICON, layout="wide")
styles.aplicar_estilos()


@st.cache_resource
def _arranque(version: int) -> bool:
    """`version`: id del módulo services. Al publicar sin reiniciar el proceso se vuelve a importar, y hay que revisar
    otra vez el esquema: si no, faltarían las tablas y columnas nuevas."""
    init_db()
    return True


@st.cache_resource(max_entries=1)
def _apartar_memoria(version: int) -> bool:
    """Streamlit termina cada ejecución con una limpieza completa de memoria (gc.collect) que recorre todo lo
    cargado y retrasa el aviso de «terminado», que el paso de hoja espera. gc.freeze() deja fuera de ese recorrido
    lo que ya está cargado (librerías, modelos), que no cambia; lo que crea cada ejecución se sigue limpiando.
    Se hace una vez por proceso y de nuevo si Streamlit vuelve a importar los módulos al publicar: unfreeze() y
    collect() liberan antes los anteriores."""
    gc.unfreeze()
    gc.collect()
    gc.freeze()
    return True


with aviso_sin_conexion():
    _arranque(id(svc))
revisar_archivo_db()  # tras publicar una base nueva en la nube, no seguir usando conexiones al archivo anterior
reloj.definir_zona_activa(zona_activa)  # reloj.hoy() y reloj.ahora() dan la hora de la familia de esta sesión
svc.definir_sesion_activa(sesion_activa)  # services.py exige el rol de esta sesión en cada escritura


def _recurrentes_automaticos() -> None:
    """Registra los recurrentes automáticos vencidos una vez al día por sesión (y al cambiar de familia, que
    vacía st.session_state). Avisa con un toast lo que registró y lo que quedó pendiente."""
    marca = (familia_id(), reloj.hoy())
    if st.session_state.get("_rec_auto") == marca:
        return
    st.session_state["_rec_auto"] = marca
    with SessionLocal() as db:
        res = svc.registrar_recurrentes_automaticos(db, familia_id(), usuario_id())
    if res.registrados:
        nombres = ", ".join(dict.fromkeys(n for n, _ in res.registrados))
        st.toast(f"{plural(len(res.registrados), 'recurrente registrado', 'recurrentes registrados')} "
                 f"automáticamente: {nombres}.", icon=":material/event_repeat:", duration="long")
    for nombre, fecha, error in res.fallidos:
        st.toast(f"No se pudo registrar '{nombre}' del {fecha.strftime('%d/%m/%Y')}: "
                 f"{error} Quedó en Recurrentes por registrar.", icon=":material/warning:", duration="long")


# Menú lateral agrupado en módulos: (título del grupo, ícono del grupo, {opción: vista}).
# Las opciones son texto plano (es lo que guarda st.session_state["nav_<módulo>"]); el ícono solo se
# añade al dibujarlas (ICONOS). Si se renombra una opción, actualizar IR en views/inicio.py y
# OPCION_TARJETAS en views/finanzas.
# En cada grupo va primero lo de uso diario. Los de DIRECTOS no son grupos: su única opción se dibuja sin título
# («Inicio» abre el Dashboard).
INICIO = "Dashboard"
DIRECTOS = ("inicio", "calendario", "familia")
MODULOS = {
    "inicio": ("Inicio", "home", {
        INICIO: inicio.render,
    }),
    "calendario": ("Calendario", "event_note", {
        "Calendario": calendario.render,
    }),
    "recetas": ("Cocina y compras", "restaurant", {
        "Listas de Compras": compras.render,
        "Planificador de Menú": menu.render,
        "Recetario": recetario.render,
        "Artículos y Despensa": despensa.render,
    }),
    "finanzas": ("Finanzas", "account_balance_wallet", {
        "Transacciones": finanzas.render_transacciones,
        "Mis Cuentas": finanzas.render_cuentas,
        finanzas.OPCION_TARJETAS: finanzas.render_tarjetas,
        "Presupuestos": presupuestos.render,
        "Recurrentes": recurrentes.render,
        "Categorías y Etiquetas": finanzas.render_categorias,
    }),
    "deudas": ("Créditos y ahorro", "trending_up", {
        "Créditos": creditos.render,
        "Préstamos": prestamos.render,
        "CDT": cdt.render,
    }),
    "familia": ("Familia y Miembros", "family_restroom", {
        "Familia y Miembros": hogar.render_familia,
    }),
}
# Grupo «Administrador»: solo lo ve el administrador de la app (se agrega más abajo, con la sesión validada).
MODULO_ADMIN = ("Administrador", "admin_panel_settings", {
    "Usuarios": usuarios.render,
    "Uso de la App": lambda db: uso.render(db, _opciones_medidas()),
})
# No está en los grupos: se abre desde el perfil, al pie del menú (foto y nombre).
CUENTA = "Mi Cuenta"


def _opciones_medidas() -> dict[str, str]:
    """Las opciones que compara «Uso de la App», con el nombre que se ve en el menú: todas menos las del administrador."""
    return {o: titulo if mod in DIRECTOS else o
            for mod, (titulo, _, ops) in MODULOS.items() if mod != "admin" for o in ops} | {CUENTA: CUENTA}


# Íconos de línea (Material Symbols Rounded, incluidos en Streamlit): uno distinto por opción.
ICONOS = {
    INICIO: "home",
    "Artículos y Despensa": "kitchen",
    "Recetario": "menu_book",
    "Planificador de Menú": "calendar_month",
    "Listas de Compras": "shopping_cart",
    "Mis Cuentas": "account_balance",
    finanzas.OPCION_TARJETAS: "credit_card",
    "Transacciones": "receipt_long",
    "Recurrentes": "event_repeat",
    "Presupuestos": "donut_large",
    "Categorías y Etiquetas": "sell",
    "Créditos": "request_quote",
    "Préstamos": "handshake",
    "CDT": "savings",
    "Familia y Miembros": "family_restroom",
    "Calendario": "event_note",
    "Usuarios": "manage_accounts",
    "Uso de la App": "monitoring",
}


def _etiqueta_menu(opcion: str) -> str:
    # La negrita separa el nombre del ícono: con el menú contraído, styles.py lo muestra como tooltip.
    return f":material/{ICONOS[opcion]}: **{'Inicio' if opcion == INICIO else opcion}**"


def _elegir_vista(modulo: str) -> None:
    if st.session_state.get(f"nav_{modulo}") is None:
        return
    for otro in MODULOS:
        if otro != modulo:
            st.session_state[f"nav_{otro}"] = None
    st.session_state["nav_cuenta"] = None


def _elegir_familia() -> None:
    cambiar_familia(st.session_state["sb_familia"])


# Una sola sesión de base de datos por ejecución: con una base externa, abrir cada una cuesta unos tres viajes por la
# red (comprobar la conexión, abrir la transacción y cerrarla), y lo ya consultado se reutiliza (svc._memoria).
with SessionLocal() as db, sesion_pagina(db):  # las ventanas que se abren en esta ejecución usan la misma
    # Sin sesión vigente y una familia activa no se dibuja nada más.
    with aviso_sin_conexion():
        familias = acceso.validar(db)
        invitacion = acceso.invitacion_abierta(db)
        if not familias or invitacion:
            acceso.render(db, invitacion)
            st.stop()

    _recurrentes_automaticos()
    if svc.es_admin_app(db, usuario_id()):
        MODULOS["admin"] = MODULO_ADMIN
    VISTAS = {nombre: fn for _, _, opciones in MODULOS.values() for nombre, fn in opciones.items()}
    VISTAS[CUENTA] = hogar.render_cuenta

    # Un st.radio por módulo; al elegir una opción en uno, los demás quedan sin selección.
    _primero = next(iter(MODULOS))
    for _mod, (_, _, _ops) in MODULOS.items():
        # Una sesión abierta antes del cambio de íconos puede guardar "📊 Dashboard": se descarta.
        if st.session_state.get(f"nav_{_mod}") not in (None, *_ops):
            del st.session_state[f"nav_{_mod}"]
        st.session_state.setdefault(f"nav_{_mod}", next(iter(_ops)) if _mod == _primero else None)

    perfil = svc.obtener_perfil_sesion(db, st.session_state["UsuarioId"], st.session_state["FamiliaId"])
    familia = next(f for f in familias if f.familia_id == st.session_state["FamiliaId"])

    with st.sidebar:
        # La marca (logo y nombre) lleva al Dashboard: el botón la cubre sin verse.
        with st.container(key="sb_marca"):
            styles.render_sidebar_brand(sidebar=False)
            st.button("Ir al inicio", key="sb_logo", type="tertiary", on_click=navegar, args=("inicio", INICIO))
        # Los módulos que no están en DIRECTOS son grupos plegables; empiezan cerrados.
        # sb_menu es la única parte del panel con scroll: queda entre la marca y el pie, que nunca la tapan.
        # Contraído (botón del borde), styles.py lo deja en una tira de íconos, con los mismos grupos plegables.
        with st.container(key="sb_menu"):
            for _mod, (_titulo, _icono, _ops) in MODULOS.items():
                _directo = _mod in DIRECTOS
                with st.container(key=f"sb_directo_{_mod}" if _directo else f"sb_grupo_{_mod}"):
                    if not _directo:
                        styles.render_sidebar_group(_titulo, _icono)
                    st.radio(_titulo, list(_ops), key=f"nav_{_mod}", on_change=_elegir_vista, args=(_mod,),
                             format_func=_etiqueta_menu, label_visibility="collapsed")
        iniciales = "".join(p[0] for p in perfil.usuario_nombre.split()[:2]).upper() or "?"
        with st.container(key="sb_pie"):  # fijo abajo: no se sale de la ventana al abrir grupos
            with st.container(key="sb_perfil"):  # todo el bloque abre Mi Cuenta (el botón lo cubre, invisible)
                styles.render_sidebar_profile(iniciales, perfil.usuario_nombre,
                                              perfil.familia_nombre,
                                              activo=st.session_state.get("nav_cuenta") == CUENTA)
                st.button(CUENTA, key="sb_cuenta", type="tertiary", on_click=navegar, args=("cuenta", CUENTA))
            with st.container(key="sb_sesion"):
                if len(familias) > 1:
                    nombres = {f.familia_id: f.nombre for f in familias}
                    st.session_state["sb_familia"] = familia.familia_id
                    st.selectbox("Familia activa", list(nombres), format_func=nombres.get, key="sb_familia",
                                 on_change=_elegir_familia)
                st.button(":material/logout: **Cerrar sesión**", key="sb_salir", on_click=cerrar_sesion, width="stretch")

    vista = next((st.session_state[f"nav_{m}"] for m in ("cuenta", *MODULOS) if st.session_state.get(f"nav_{m}") in VISTAS),
                 next(iter(VISTAS)))
    fijar_lectura(familia.rol == svc.ROL_LECTURA)  # las vistas ocultan con ella los botones que guardan
    if familia.rol == svc.ROL_LECTURA:
        st.info("Tienes acceso de solo lectura en esta familia: puedes consultar, pero no guardar cambios.",
                icon=":material/visibility:")
    with seccion_segura("esta página", db):
        VISTAS[vista](db)

    # Al cambiar de vista (menú lateral o accesos directos del Dashboard): se muestra desde arriba y, en móvil,
    # se cierra el sidebar. Las claves no empiezan por "nav_": views.common.navegar() pone esas en None.
    if st.session_state.get("_vista_anterior", vista) != vista:
        st.session_state["_cambios_vista"] = st.session_state.get("_cambios_vista", 0) + 1
        styles.cerrar_sidebar_movil(st.session_state["_cambios_vista"])
    st.session_state["_vista_anterior"] = vista
    anotar_uso(vista)

_apartar_memoria(id(svc))  # al final: con la primera página ya dibujada, todo está cargado
