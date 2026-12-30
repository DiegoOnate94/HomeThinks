"""Vista: Administrador de Usuarios. Solo el administrador de la app (usuario 1) gestiona contraseñas, códigos de
recuperación, roles en las familias y acceso de todas las personas registradas."""
from datetime import date
from html import escape

import streamlit as st

import reloj
import services as svc
import styles  # (Sistema de Diseño Paper Card; el CSS se inyecta desde app.py)
from database import SessionLocal
from views.common import boton_ventana, ejecutar, flash, hace_cuanto, mostrar_flash, navegar, plural, usuario_id
from views.hogar import AYUDA_ROLES

FILTROS = {
    "todos": "Todos",
    "solicitudes": "Pidieron ayuda",
    "activos": "Activos",
    "pendientes": "Con algo por renovar",
    "temporales": "Con contraseña temporal",
    "inactivos": "Desactivados",
}
CLAVE_GENERADA = "usr_clave_generada"  # (usuario_id, nombre, user, contraseña): se muestra una sola vez


def _chip(texto: str, clase: str = "") -> str:
    return f"<span class='ht-chip {clase}'>{escape(texto)}</span>"


def _fecha(d) -> str:
    return d.strftime("%d/%m/%Y") if d else "—"


def _rol(f: svc.RolFamiliaVista) -> str:
    return "Propietario" if f.es_propietario else svc.ROLES_FAMILIA[f.rol]


def _chips(u: svc.UsuarioAdminVista) -> list[str]:
    chips = []
    if u.es_admin_app:
        chips.append(_chip("Administrador de la app", "ht-chip-gold"))
    if not u.activo:
        chips.append(_chip("Desactivado", "ht-chip-alert"))
    if u.sin_clave:
        chips.append(_chip("Sin contraseña", "ht-chip-warn"))
    elif u.clave_temporal:
        chips.append(_chip("Contraseña temporal", "ht-chip-warn"))
    elif u.pendiente and u.clave_vence and u.clave_vence <= date.today():
        chips.append(_chip("Contraseña vencida", "ht-chip-warn"))
    if u.codigo_vence is None and not u.sin_clave:
        chips.append(_chip("Sin código", "ht-chip-info"))
    if u.login_bloqueado:
        chips.append(_chip("Inicio de sesión bloqueado", "ht-chip-alert"))
    if u.recuperacion_bloqueada:
        chips.append(_chip("Recuperación bloqueada", "ht-chip-alert"))
    if u.pidio_ayuda:
        chips.append(_chip("Pidió ayuda", "ht-chip-alert"))
    if not chips:
        chips.append(_chip("Al día", "ht-chip-ok"))
    return chips


def _clave_generada() -> None:
    """La contraseña al azar recién asignada. No se guarda en ningún lado: se ve hasta que se oculta."""
    datos = st.session_state.get(CLAVE_GENERADA)
    if not datos:
        return
    uid, nombre, user, clave = datos
    # Con key: el gancho de su animación de entrada (styles.py). Nunca poner la contraseña en la clave.
    with st.container(key=f"usr_clave_{uid}"), st.container(border=True):
        st.markdown(f"#### :material/key: Contraseña temporal de {escape(nombre)}")
        st.markdown(f"Usuario: **{escape(user)}**")
        st.code(clave, language=None)
        st.caption("Entrégasela a la persona: al entrar deberá cambiarla. Cópiala ahora, no se vuelve a mostrar.")
        if st.button("Listo, ocultar", key="usr_ocultar_clave"):
            del st.session_state[CLAVE_GENERADA]
            st.rerun()


def _generar(u: svc.UsuarioAdminVista | svc.SolicitudClaveVista) -> None:
    with SessionLocal() as db:
        try:
            clave = svc.restablecer_clave_generada(db, usuario_id(), u.usuario_id)
        except svc.ServiceError as e:
            st.error(str(e))
            return
    st.session_state[CLAVE_GENERADA] = (u.usuario_id, u.nombre, u.user, clave)
    flash(f"Contraseña de {u.nombre} restablecida. Sus sesiones abiertas en otros equipos se cerraron.")
    st.rerun()


def _nuevo_usuario(familias: list[svc.FamiliaVista]) -> None:
    """Alta de un usuario por el administrador de la app, con o sin familia. Contraseña temporal escrita o al azar.
    `familias`: las de `svc.familias_para_nuevo_usuario()`."""
    nombres_familia = {f.familia_id: f.nombre for f in familias}
    # Sin clear_on_submit: si hay un error se conserva lo escrito. Al guardar, el nonce vacía el formulario.
    n = st.session_state.get("usr_nonce", 0)
    with st.form(f"form_usr_nuevo_{n}", border=False):
        c = st.columns(2)
        nombre = c[0].text_input("Nombre", max_chars=150, key=f"usr_nuevo_nombre_{n}")
        user = c[1].text_input("Usuario", max_chars=50, key=f"usr_nuevo_user_{n}", autocomplete="off",
                               placeholder="ana.perez",
                               help="Con este nombre inicia sesión: sin espacios ni tildes.")
        email = st.text_input("Correo (opcional)", max_chars=150, key=f"usr_nuevo_email_{n}", autocomplete="off")
        clave = st.text_input("Contraseña temporal (opcional)", type="password", key=f"usr_nuevo_clave_{n}",
                              autocomplete="new-password",
                              help=f"Mínimo {svc.CLAVE_MINIMA} caracteres. Déjala vacía para generar una al azar, "
                                   "que verás una sola vez. La persona deberá cambiarla al entrar.")
        c = st.columns(2)
        familia_id = c[0].selectbox(
            "Familia", [None, *nombres_familia], key=f"usr_nuevo_familia_{n}", placeholder="Sin familia",
            format_func=lambda f: "Sin familia" if f is None else nombres_familia[f],
            help="Solo salen las familias de las que eres propietario. "
                 "Sin familia, al entrar podrá crear la suya o usar una invitación.")
        rol = c[1].selectbox("Rol en la familia", list(svc.ROLES_FAMILIA), index=1, key=f"usr_nuevo_rol_{n}",
                             format_func=svc.ROLES_FAMILIA.get, help="Solo aplica si eliges una familia.")
        if st.form_submit_button(":material/person_add: Crear usuario", type="primary"):
            with SessionLocal() as db_alta:
                try:
                    u, generada = svc.crear_usuario_admin(db_alta, usuario_id(), nombre, user, email,
                                                          clave or None, familia_id, rol)
                except svc.ServiceError as e:
                    st.error(str(e))
                    return
            st.session_state["usr_nonce"] = n + 1
            if generada:
                st.session_state[CLAVE_GENERADA] = (u.UsuarioId, u.UsuarioNombre, u.UsuarioUser, generada)
            destino = f" y agregado a {nombres_familia[familia_id]}" if familia_id is not None else ""
            flash(f"Usuario '{u.UsuarioUser}' creado{destino}. Deberá cambiar la contraseña al entrar.")
            st.rerun()


def _solicitudes(solicitudes: list[svc.SolicitudClaveVista]) -> None:
    """Pedidos de ayuda desde «Recuperar acceso». Se cierran solos al cambiarle la contraseña a la persona."""
    if not solicitudes:
        return
    with st.container(border=True):
        st.markdown("#### :material/support_agent: Solicitudes de ayuda")
        st.caption("Personas sin código de recuperación que no pueden entrar. Genera una contraseña temporal y "
                   "entrégasela; la solicitud se cierra sola.")
        for s in solicitudes:
            with st.container(key=f"hog_row_sol_{s.solicitud_id}"):
                c = st.columns([4, 1.4], vertical_alignment="center")
            nota = f"<br><small>«{escape(s.nota)}»</small>" if s.nota else ""
            estado = " " + _chip("Desactivado", "ht-chip-alert") if not s.activo else ""
            # Nombre solo en su línea: en el teléfono el "·" no queda suelto al final de una línea.
            c[0].markdown(f"**{escape(s.nombre)}**<br><small>{escape(s.user)} · {reloj.de_servidor(s.fecha):%d/%m/%Y %H:%M}</small>"
                          f"{estado}{nota}", unsafe_allow_html=True)
            with c[1]:
                if st.button(":material/refresh: Generar", key=f"usr_sol_gen_{s.solicitud_id}", width="stretch",
                             help="Crea una contraseña temporal al azar y te la muestra una vez."):
                    _generar(s)
                if st.button(":material/close: Descartar", key=f"usr_sol_desc_{s.solicitud_id}", width="stretch",
                             help="Cierra la solicitud sin cambiar la contraseña."):
                    ejecutar(svc.descartar_solicitud_clave, usuario_id(), s.solicitud_id,
                             ok=f"Solicitud de {s.nombre} descartada.")


def _roles(u: svc.UsuarioAdminVista) -> None:
    """Rol en cada familia de la persona. Donde es propietaria solo se muestra: siempre es administradora."""
    if not u.familias:
        return
    st.markdown("**Rol en sus familias**")
    for f in u.familias:
        if f.es_propietario:
            st.caption(f"Propietario de {f.nombre}: siempre es administrador. Para cambiarlo, primero debe "
                       "transferir la propiedad.")
    editables = [f for f in u.familias if not f.es_propietario]
    if not editables:
        return
    with st.form(f"form_usr_roles_{u.usuario_id}", border=False):
        # El rol guardado va en la clave: si cambia desde otro lado, el selector muestra el nuevo.
        elegidos = {f.familia_id: st.selectbox(f.nombre, list(svc.ROLES_FAMILIA),
                                               index=list(svc.ROLES_FAMILIA).index(f.rol),
                                               format_func=svc.ROLES_FAMILIA.get, help=AYUDA_ROLES,
                                               key=f"usr_rol_{u.usuario_id}_{f.familia_id}_{f.rol}")
                    for f in editables}
        if st.form_submit_button("Guardar rol" if len(editables) == 1 else "Guardar roles", width="stretch"):
            cambios = {f.familia_id: elegidos[f.familia_id] for f in editables if elegidos[f.familia_id] != f.rol}
            if not cambios:
                st.info("No cambiaste ningún rol.")
                return
            detalle = ", ".join(f"{svc.ROLES_FAMILIA[cambios[f.familia_id]]} en {f.nombre}"
                                for f in editables if f.familia_id in cambios)
            ejecutar(svc.cambiar_roles_usuario, usuario_id(), u.usuario_id, cambios,
                     ok=f"{u.nombre} ahora es: {detalle}.")


def _opciones(u: svc.UsuarioAdminVista) -> None:
    yo, uid = usuario_id(), u.usuario_id
    st.markdown(f"**{escape(u.nombre)}** <small>· {escape(u.user)}</small>", unsafe_allow_html=True)
    st.caption(f"Contraseña: {'temporal' if u.clave_temporal else 'vence el ' + _fecha(u.clave_vence)} · "
               f"Código: {'no tiene' if u.codigo_vence is None else 'vence el ' + _fecha(u.codigo_vence)}")

    _roles(u)

    st.markdown("**Contraseña temporal**")
    with st.form(f"form_usr_clave_{uid}", border=False, clear_on_submit=True):
        nueva = st.text_input("Nueva contraseña", type="password", autocomplete="new-password",
                              help=f"Mínimo {svc.CLAVE_MINIMA} caracteres. La persona deberá cambiarla al entrar.")
        repetir = st.text_input("Repítela", type="password", autocomplete="new-password")
        if st.form_submit_button("Asignar contraseña", type="primary", width="stretch"):
            if nueva != repetir:
                st.error("Las contraseñas no coinciden.")
            else:
                ejecutar(svc.restablecer_clave, yo, uid, nueva,
                         ok=f"Contraseña de {u.nombre} restablecida: deberá cambiarla al entrar.")
    if st.button(":material/refresh: Generar una al azar", key=f"usr_gen_{uid}", width="stretch",
                 help="Crea una contraseña temporal de 12 caracteres y te la muestra una vez."):
        _generar(u)

    bloqueado = u.login_bloqueado or u.recuperacion_bloqueada
    if (not u.clave_temporal and not u.sin_clave) or u.codigo_vence is not None or bloqueado:
        st.markdown("**Seguridad**")
    if not u.clave_temporal and not u.sin_clave:
        if st.button(":material/lock_clock: Pedir cambio de contraseña", key=f"usr_forzar_{uid}", width="stretch",
                     help="Sigue entrando con su contraseña, pero la app le pedirá elegir otra."):
            ejecutar(svc.forzar_cambio_clave, yo, uid, ok=f"{u.nombre} deberá cambiar su contraseña al entrar.")
    if u.codigo_vence is not None:
        if st.button(":material/block: Anular código de recuperación", key=f"usr_codigo_{uid}", width="stretch",
                     help="El código deja de servir y la app le pedirá crear otro. Úsalo si alguien más lo conoce."):
            ejecutar(svc.anular_codigo_recuperacion, yo, uid,
                     ok=f"El código de recuperación de {u.nombre} ya no sirve.")
    if bloqueado:
        fallo = " y ".join(([f"la contraseña {svc.LOGIN_INTENTOS} veces"] if u.login_bloqueado else [])
                           + ([f"el código {svc.RECUPERAR_INTENTOS} veces"] if u.recuperacion_bloqueada else []))
        if st.button(":material/lock_open: Desbloquear intentos", key=f"usr_desbloq_{uid}", width="stretch",
                     help=f"Falló {fallo}. Permite volver a intentarlo ya."):
            ejecutar(svc.desbloquear_intentos, yo, uid, ok=f"{u.nombre} puede volver a intentarlo.")

    st.markdown("**Acceso**")
    if u.activo:
        if st.button(":material/logout: Cerrar sus sesiones", key=f"usr_sesiones_{uid}", width="stretch",
                     help="Sale de la app en todos sus equipos y «Mantener sesión» deja de servir. Puede volver "
                          "a entrar con su contraseña."):
            ejecutar(svc.cerrar_sesiones, yo, uid, ok=f"Se cerró la sesión de {u.nombre} en todos sus equipos.")
        if st.button(":material/block: Desactivar usuario", key=f"usr_des_{uid}", width="stretch",
                     help="No podrá entrar a la app. Lo que registró se conserva y puedes reactivarlo."):
            ejecutar(svc.cambiar_estado_usuario, yo, uid, False, ok=f"{u.nombre} ya no puede entrar a la app.")
    elif st.button(":material/check_circle: Reactivar usuario", key=f"usr_act_{uid}", width="stretch"):
        ejecutar(svc.cambiar_estado_usuario, yo, uid, True, ok=f"{u.nombre} puede volver a entrar.")


# ---------------------------------------------------------------------------
# Ventanas corredizas (como en Familia y Miembros): nuevo usuario y las opciones de cada uno. No consultan: reciben lo
# que ya cargó la página y guardar abre su propia sesión de BD; después la página se recarga y la ventana se cierra (una
# contraseña generada se muestra arriba de la página). styles.py les pone fondo blanco (st-key-usr_drawer_*).
# ---------------------------------------------------------------------------
@st.dialog("Nuevo usuario", width="medium", position="right", icon=":material/person_add:")
def ventana_nuevo(familias: list[svc.FamiliaVista]) -> None:
    with st.container(key="usr_drawer_nuevo"):
        _nuevo_usuario(familias)


def ventana_opciones(u: svc.UsuarioAdminVista) -> None:
    st.dialog(f"Opciones: {u.nombre}", width="medium", position="right",
              icon=":material/manage_accounts:")(_contenido_opciones)(u)


def _contenido_opciones(u: svc.UsuarioAdminVista) -> None:
    with st.container(key="usr_drawer_opciones"):
        _opciones(u)


@st.fragment
def encabezado(familias: list[svc.FamiliaVista]) -> None:
    """Título a la izquierda y "Nuevo usuario" a la derecha, que abre su ventana corrediza."""
    with st.container(key="usr_encabezado"):
        c = st.columns([3, 2], vertical_alignment="center")
    with c[0]:
        styles.render_page_header("Administrador de Usuarios", "Contraseñas, roles y acceso de todos")
    with c[1], st.container(horizontal=True, horizontal_alignment="right", gap="small"):
        nuevo = st.button(":material/person_add: Nuevo usuario", type="primary", key="usr_btn_nuevo",
                          help="Con contraseña temporal y, si quieres, en una familia tuya")
    if nuevo:
        ventana_nuevo(familias)


def _filtrar(usuarios: list[svc.UsuarioAdminVista], texto: str, filtro: str) -> list[svc.UsuarioAdminVista]:
    t = texto.strip().casefold()
    if t:
        usuarios = [u for u in usuarios if t in u.nombre.casefold() or t in u.user.casefold()
                    or t in (u.email or "").casefold() or t in (u.invitado_por or "").casefold()]
    return [u for u in usuarios if filtro == "todos"
            or (filtro == "activos" and u.activo)
            or (filtro == "solicitudes" and u.pidio_ayuda)
            or (filtro == "pendientes" and u.activo and u.pendiente)
            or (filtro == "temporales" and u.clave_temporal)
            or (filtro == "inactivos" and not u.activo)]


def _kpis(usuarios: list[svc.UsuarioAdminVista], solicitudes: int) -> None:
    activos = [u for u in usuarios if u.activo]
    datos = [(":material/group: Usuarios", len(usuarios)), (":material/how_to_reg: Activos", len(activos)),
             (":material/support_agent: Solicitudes", solicitudes),
             (":material/key: Contraseña temporal", sum(u.clave_temporal for u in activos))]
    with st.container(key="ini_kpis"):  # mismo estilo que los KPIs del Dashboard (dos por fila en el teléfono)
        for col, (titulo, valor) in zip(st.columns(4), datos):
            with col, st.container(border=True):
                st.metric(titulo, valor)


def render(db) -> None:
    if not svc.es_admin_app(db, usuario_id()):
        styles.render_page_header("Administrador de Usuarios", "Contraseñas, roles y acceso de todos")
        st.error("Solo el administrador de la app puede ver esta sección.", icon=":material/error:")
        return
    with st.container(key="ht_frag_encabezado_usr"):
        encabezado(svc.familias_para_nuevo_usuario(db, usuario_id()))  # ya las trajo el acceso: no consulta
    mostrar_flash()
    usuarios = svc.listar_usuarios_admin(db, usuario_id())
    solicitudes = svc.listar_solicitudes_clave(db, usuario_id())
    _kpis(usuarios, len(solicitudes))
    _clave_generada()
    _solicitudes(solicitudes)

    with st.container(border=True):
        st.markdown("#### :material/manage_accounts: Usuarios")
        c = st.columns([3, 2])
        texto = c[0].text_input("Buscar", placeholder="Nombre, usuario, correo o quién invitó", key="usr_buscar")
        filtro = c[1].selectbox("Mostrar", list(FILTROS), format_func=FILTROS.get, key="usr_filtro")
        lista = _filtrar(usuarios, texto, filtro)
        if not lista:
            st.caption("Ningún usuario coincide con la búsqueda.")
        for u in lista:
            with st.container(key=f"hog_row_usr_{u.usuario_id}"):  # en el teléfono, Opciones junto al nombre
                c = st.columns([4, 1.4], vertical_alignment="center")
            familias = "<br>".join(f"{escape(f.nombre)} · <b>{_rol(f)}</b>" for f in u.familias) or "Sin familia"
            detalle = f"{escape(u.user)}" + (f" · {escape(u.email)}" if u.email else "")
            invito = (f"<br><small>Invitado por {escape(u.invitado_por)} · {_fecha(u.creado)}</small>"
                      if u.invitado_por else "")
            conexion = (f"<br><small>Última conexión: {hace_cuanto(u.ultima_conexion)}</small>"
                        if u.ultima_conexion else "<br><small>Sin conexiones registradas</small>")
            c[0].markdown(f"**{escape(u.nombre)}**{' (tú)' if u.usuario_id == usuario_id() else ''}"
                          f"<br><small>{detalle}</small><br><small>{familias}</small>{invito}{conexion}<br>"
                          + " ".join(_chips(u)), unsafe_allow_html=True)
            if u.usuario_id == usuario_id():
                c[1].button("Mi Cuenta", key="usr_mi_cuenta", width="stretch", on_click=navegar,
                            args=("cuenta", "Mi Cuenta"), help="Tu contraseña y tu código se cambian en Mi Cuenta.")
            else:
                with c[1]:
                    boton_ventana(":material/tune: Opciones", ventana_opciones, u, key=f"usr_opc_{u.usuario_id}", en_solo_lectura=True,
                                  width="stretch", help=f"Opciones de {u.nombre}")
        st.caption(f"{plural(len(lista), 'usuario')} · Las contraseñas temporales se cambian al entrar. "
                   "Nadie, ni el administrador, puede ver las contraseñas guardadas.")
