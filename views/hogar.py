"""Vistas: Familia y Miembros (personas, roles y familias) y Mi Cuenta (perfil y contraseña)."""
import io
import ipaddress
import socket
from html import escape
from urllib.parse import urlsplit

import segno
import streamlit as st

import reloj
import services as svc
import styles  # Sistema de Diseño Paper Card (el CSS se inyecta desde app.py)
from database import SessionLocal
from views.acceso import PARAM_INVITACION
from views.common import (MESES, boton_ventana, cambiar_familia, campos_codigo, campos_nueva_clave, ejecutar, familia_id,
                          familias_archivadas, form_crear_familia,
                          guardar_seguridad, mostrar_flash, selector_pais, usuario_id)
from views.sesion import sesion_ventana

DESCRIPCION_ROL = {svc.ROL_ADMIN: "registra, edita y gestiona a los miembros.",
                   svc.ROL_MIEMBRO: "registra y edita cuentas, compras, menú y presupuestos.",
                   svc.ROL_LECTURA: "consulta, sin guardar cambios."}
AYUDA_ROLES = " ".join(f"{nombre}: {DESCRIPCION_ROL[r]}" for r, nombre in svc.ROLES_FAMILIA.items())
CHIP_ROL = {svc.ROL_ADMIN: "ht-chip-gold", svc.ROL_MIEMBRO: "ht-chip-info", svc.ROL_LECTURA: ""}


def _selector_rol(key: str, actual: str = svc.ROL_MIEMBRO, roles=tuple(svc.ROLES_FAMILIA)) -> str:
    rol = st.selectbox("Rol", roles, index=roles.index(actual), format_func=svc.ROLES_FAMILIA.get, key=key)
    # Todos a la vista: dentro de un formulario, elegir otro no vuelve a dibujar el texto.
    st.caption("  \n".join(f"**{svc.ROLES_FAMILIA[r]}:** {DESCRIPCION_ROL[r]}" for r in roles))
    return rol


def _chip(texto: str, clase: str = "") -> str:
    return f"<span class='ht-chip {clase}'>{escape(texto)}</span>"


# ---------------------------------------------------------------------------
# Familia y Miembros
# ---------------------------------------------------------------------------
def _opciones_miembro(db, m: svc.MiembroVista, soy_admin: bool, soy_dueno: bool) -> None:
    fid, uid, yo = familia_id(), m.usuario_id, usuario_id()
    if soy_admin and not m.es_propietario:
        with st.form(f"form_rol_{uid}", border=False):
            rol = _selector_rol(f"hog_rol_{uid}_{m.rol}", m.rol)
            if st.form_submit_button("Guardar rol"):
                ejecutar(svc.cambiar_rol_miembro, yo, fid, uid, rol,
                         ok=f"{m.nombre} ahora es: {svc.ROLES_FAMILIA[rol]}.")
    if svc.puede_administrar_usuario(db, yo, uid):
        with st.form(f"form_clave_{uid}", border=False, clear_on_submit=True):
            nueva = st.text_input("Nueva contraseña", type="password", autocomplete="new-password",
                                  help=f"Mínimo {svc.CLAVE_MINIMA} caracteres. La persona deberá cambiarla al entrar.")
            if st.form_submit_button("Restablecer contraseña"):
                ejecutar(svc.restablecer_clave, yo, uid, nueva, ok=f"Contraseña de {m.nombre} restablecida.")
        if m.activo:
            if st.button(":material/block: Desactivar usuario", key=f"hog_des_{uid}", width="stretch",
                         help="No podrá entrar a la app. Lo que registró se conserva y puedes reactivarlo."):
                ejecutar(svc.cambiar_estado_usuario, yo, uid, False, ok=f"{m.nombre} ya no puede entrar a la app.")
        elif st.button(":material/check_circle: Reactivar usuario", key=f"hog_act_{uid}", width="stretch"):
            ejecutar(svc.cambiar_estado_usuario, yo, uid, True, ok=f"{m.nombre} puede volver a entrar.")
    if soy_dueno and uid != yo and m.activo:
        if st.button(":material/swap_horiz: Hacer propietario", key=f"hog_prop_{uid}", width="stretch",
                     help="Tú quedas como administrador. Solo el propietario puede archivar la familia."):
            ejecutar(svc.transferir_familia, yo, fid, uid, ok=f"{m.nombre} es ahora propietario de la familia.")
    if not m.es_propietario:
        texto = "Salir de la familia" if uid == yo else "Quitar de la familia"
        if st.button(f":material/close: {texto}", key=f"hog_quitar_{uid}", width="stretch",
                     help="Lo que registró se conserva."):
            ejecutar(svc.quitar_miembro, yo, fid, uid,
                     ok="Saliste de la familia." if uid == yo else f"{m.nombre} ya no pertenece a la familia.")


def _miembros(db, familia: svc.FamiliaVista) -> None:
    soy_admin = familia.rol == svc.ROL_ADMIN
    with st.container(border=True):
        st.markdown("#### :material/groups: Miembros")
        for m in svc.listar_miembros(db, familia.familia_id):
            yo = m.usuario_id == usuario_id()
            with st.container(key=f"hog_row_{m.usuario_id}"):  # en el teléfono, Opciones junto al nombre (styles.py)
                c = st.columns([4, 1.4], vertical_alignment="center")
            chips = [_chip("Propietario", "ht-chip-gold") if m.es_propietario
                     else _chip(svc.ROLES_FAMILIA[m.rol], CHIP_ROL[m.rol])]
            if not m.activo:
                chips.append(_chip("Desactivado", "ht-chip-alert"))
            c[0].markdown(f"**{escape(m.nombre)}**{' (tú)' if yo else ''} <small>· {escape(m.user)}</small><br>"
                          + " ".join(chips), unsafe_allow_html=True)
            if not m.es_propietario and (soy_admin or yo):
                with c[1]:
                    boton_ventana(":material/tune: Opciones", ventana_miembro, m.usuario_id, m.nombre,
                                  key=f"hog_opc_{m.usuario_id}", width="stretch", en_solo_lectura=True, help=f"Opciones de {m.nombre}")
        if familia.es_personal:
            st.caption("Esta familia es personal: solo tú puedes verla.")
        elif not familia.es_propietario:
            st.caption("Solo el propietario puede invitar o agregar personas."
                       + ("" if soy_admin else " Los roles los cambia un administrador."))


def _url_invitacion(token: str) -> tuple[str, bool]:
    """(enlace, solo_red_local). "localhost" no sirve en otro equipo: se cambia por la dirección de este en la red."""
    partes = urlsplit(st.context.url or "http://localhost:8501")
    host, puerto = partes.hostname or "localhost", f":{partes.port}" if partes.port else ""
    try:
        local = ipaddress.ip_address(host)
    except ValueError:
        local = None
    if host == "localhost" or (local and local.is_loopback):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            try:
                s.connect(("10.255.255.255", 1))  # UDP: no envía nada, solo elige la interfaz de red
                host = s.getsockname()[0]
            except OSError:
                pass
        local = True
    return (f"{partes.scheme}://{host}{puerto}/?{PARAM_INVITACION}={token}",
            local is True or bool(local and local.is_private))


def _qr_png(texto: str) -> bytes:
    salida = io.BytesIO()
    segno.make(texto, error="m", micro=False).save(salida, kind="png", scale=8, border=4, dark=styles.SLATE_CHARCOAL)
    return salida.getvalue()


def _invitar(db, familia: svc.FamiliaVista) -> None:
    """Invitación por enlace o QR: la persona crea su propio usuario, o entra con el que ya tiene."""
    creada = st.session_state.get("hog_invitacion")  # el token solo se conoce al crearla
    if creada:
        try:
            svc.leer_invitacion(db, creada)
        except svc.ServiceError:  # ya la usaron o venció
            del st.session_state["hog_invitacion"]
            creada = None
    if creada:
        url, red_local = _url_invitacion(creada)
        qr = _qr_png(url)
        st.markdown("**Invitación lista.** Pide que escaneen el código o envía el enlace.")
        with st.container(key="hog_qr"):
            st.image(qr, width=220)
        st.code(url, language=None, wrap_lines=True)
        st.caption(f"Sirve para una persona y vence en {svc.INVITACION_DIAS} días. Guárdala ahora: si "
                   "recargas la página no se vuelve a mostrar.")
        if red_local:
            st.caption(":material/wifi: Para abrirla, la otra persona debe estar en la misma red Wi-Fi que este equipo.")
        with st.container(horizontal=True):
            st.download_button(":material/download: Descargar QR", qr, "invitacion-homethinks.png", "image/png",
                               on_click="ignore")
            if st.button("Crear otra", key="hog_inv_otra"):
                del st.session_state["hog_invitacion"]
                st.rerun(scope="fragment")
    else:
        st.caption("Lo más fácil: la persona abre un enlace o un código QR y crea su propio usuario.")
        with st.form("form_invitar", border=False):
            para = st.text_input("Para quién es (opcional)", max_chars=150, key="hog_inv_para", autocomplete="off",
                                 help="Solo para que la reconozcas en la lista de pendientes.")
            rol = _selector_rol("hog_inv_rol", roles=svc.ROLES_INVITACION)
            if st.form_submit_button("Crear invitación", type="primary"):
                with SessionLocal() as sesion:
                    try:
                        st.session_state["hog_invitacion"] = svc.crear_invitacion(
                            sesion, usuario_id(), familia.familia_id, rol, para)
                    except svc.ServiceError as e:
                        st.error(str(e))
                        return
                st.rerun(scope="fragment")  # va en su ventana corrediza: el QR se muestra sin cerrarla
    pendientes = svc.listar_invitaciones(db, usuario_id(), familia.familia_id)
    if pendientes:
        st.markdown("**Invitaciones pendientes**")
    for i in pendientes:
        vence = reloj.de_servidor(i.vence)
        with st.container(key=f"hog_row_inv_{i.invitacion_id}"):
            c = st.columns([3, 1.6], vertical_alignment="center")
        c[0].markdown(f"{escape(i.para or 'Invitación sin nombre')}<br><small>{svc.ROLES_FAMILIA[i.rol]} · vence el "
                      f"{vence.day} de {MESES[vence.month - 1].lower()}</small>", unsafe_allow_html=True)
        if c[1].button(":material/close: Anular", key=f"hog_inv_anular_{i.invitacion_id}", width="stretch"):
            st.session_state.pop("hog_invitacion", None)  # podría ser la que está en pantalla
            ejecutar(svc.anular_invitacion, usuario_id(), familia.familia_id, i.invitacion_id,
                     ok="Invitación anulada: el enlace ya no sirve.")


def _agregar_persona(db, familia: svc.FamiliaVista) -> None:
    invitar, nueva, existente = st.tabs(["Invitar", "Crear usuario", "Ya tiene usuario"])
    with invitar:
        _invitar(db, familia)
    # Sin clear_on_submit: si hay un error se conserva lo escrito. Al guardar, el nonce vacía el formulario.
    n = st.session_state.get("hog_nonce", 0)
    nueva.caption("Tú creas el usuario y una contraseña inicial, y se los entregas a la persona.")
    with nueva, st.form(f"form_usuario_{n}", border=False):
        nombre = st.text_input("Nombre", max_chars=150, key=f"hog_nombre_{n}")
        user = st.text_input("Usuario", max_chars=50, key=f"hog_user_{n}", autocomplete="off",
                             placeholder="ana.perez, sin espacios ni tildes",
                             help="Con este nombre inicia sesión.")
        email = st.text_input("Correo (opcional)", max_chars=150, key=f"hog_email_{n}", autocomplete="off")
        clave = st.text_input("Contraseña inicial", type="password", key=f"hog_clave_{n}",
                              autocomplete="new-password",
                              help=f"Mínimo {svc.CLAVE_MINIMA} caracteres. La persona deberá cambiarla al entrar.")
        rol = _selector_rol(f"hog_rol_nuevo_{n}")
        if st.form_submit_button("Crear usuario", type="primary"):
            st.session_state["hog_nonce"] = n + 1
            if not ejecutar(svc.crear_usuario, usuario_id(), familia.familia_id, nombre, user, clave, rol, email,
                            ok=f"{nombre.strip()} ya puede entrar con el usuario '{user.strip().lower()}'."):
                st.session_state["hog_nonce"] = n
    existente.caption("Para alguien que ya entra a HomeThinks con su propio usuario.")
    with existente, st.form("form_miembro", border=False):
        user = st.text_input("Usuario", max_chars=50, key="hog_user_existente", autocomplete="off")
        rol = _selector_rol("hog_rol_existente")
        if st.form_submit_button("Agregar a la familia"):
            ejecutar(svc.agregar_miembro, usuario_id(), familia.familia_id, user, rol,
                     ok=f"'{user.strip().lower()}' agregado a {familia.nombre}.")


def _datos_familia(familia: svc.FamiliaVista) -> None:
    with st.form(f"form_familia_{familia.familia_id}", border=False):
        nombre = st.text_input("Nombre", value=familia.nombre, max_chars=100)
        zona = selector_pais(familia.zona, f"hog_pais_{familia.familia_id}_{familia.zona}")
        st.caption(f"Ahora son las {reloj.ahora(familia.zona):%H:%M} del {reloj.ahora(familia.zona):%d/%m/%Y} en "
                   f"{reloj.etiqueta_zona(familia.zona)}. Al cambiar de país, las fechas ya guardadas no cambian.")
        if st.form_submit_button("Guardar", type="primary"):
            ejecutar(svc.actualizar_familia, usuario_id(), familia.familia_id, nombre, zona,
                     ok="Datos de la familia actualizados.")
    if familia.es_propietario:
        st.divider()
        st.markdown("**Archivar familia**")
        st.caption(f"Nadie podrá entrar a {familia.nombre} hasta que la reactives. No se borra ningún dato.")
        confirmar = st.checkbox("Confirmo que quiero archivarla", key="hog_archivar_conf")
        if st.button(":material/block: Archivar familia", disabled=not confirmar, key="hog_archivar"):
            ejecutar(svc.archivar_familia, usuario_id(), familia.familia_id,
                     ok=f"'{familia.nombre}' quedó archivada.")


def _mis_familias(familias: list[svc.FamiliaVista]) -> None:
    with st.container(border=True):
        st.markdown("#### :material/cottage: Mis familias")
        st.caption("Cada familia tiene sus propias cuentas, presupuestos, despensa, recetas y listas.")
        for f in familias:
            with st.container(key=f"hog_row_fam_{f.familia_id}"):
                c = st.columns([4, 1.4], vertical_alignment="center")
            detalle = "Propietario" if f.es_propietario else svc.ROLES_FAMILIA[f.rol]
            c[0].markdown(f"**{escape(f.nombre)}** <small>· {detalle}{' · Personal' if f.es_personal else ''}</small>",
                          unsafe_allow_html=True)
            if f.familia_id == familia_id():
                c[1].markdown(_chip("Activa", "ht-chip-ok"), unsafe_allow_html=True)
            else:
                c[1].button("Entrar", key=f"hog_entrar_{f.familia_id}", width="stretch", on_click=cambiar_familia,
                            args=(f.familia_id,), help=f"Cambiar a {f.nombre}")
        st.caption("Para crear otra, usa «Nueva familia», arriba.")


# Ventanas corredizas (como en Mis Cuentas): agregar persona, editar la familia, crear otra y las opciones de cada
# miembro. Leen con `sesion_ventana()` porque se vuelven a ejecutar solas; al guardar, la página se recarga y la
# ventana se cierra (salvo al crear una invitación: el QR se muestra en la misma ventana).
# styles.py les pone fondo blanco (st-key-hog_drawer_*).

def _familia_activa(db) -> svc.FamiliaVista | None:
    return next((f for f in svc.listar_familias(db, usuario_id()) if f.familia_id == familia_id()), None)


@st.dialog("Agregar persona", width="medium", position="right", icon=":material/group_add:")
def ventana_agregar() -> None:
    with st.container(key="hog_drawer_agregar"), sesion_ventana() as db:
        familia = _familia_activa(db)
        if familia is None or not familia.es_propietario or familia.es_personal:
            st.info("Solo el propietario puede invitar o agregar personas a esta familia.")
            return
        _agregar_persona(db, familia)


@st.dialog("Editar familia", width="medium", position="right", icon=":material/edit:")
def ventana_editar_familia() -> None:
    with st.container(key="hog_drawer_familia"), sesion_ventana() as db:
        familia = _familia_activa(db)
        if familia is None or familia.rol != svc.ROL_ADMIN:
            st.info("Solo un administrador puede editar la familia.")
            return
        _datos_familia(familia)


@st.dialog("Nueva familia", width="medium", position="right", icon=":material/add:")
def ventana_nueva_familia() -> None:
    with st.container(key="hog_drawer_nueva"):
        st.caption("Cada familia tiene sus propias cuentas, presupuestos, despensa, recetas y listas. Al crearla "
                   "entras en ella.")
        form_crear_familia("hog_fam", principal=True)


def ventana_miembro(miembro_id: int, nombre: str) -> None:
    st.dialog(f"Opciones: {nombre}", width="medium", position="right",
              icon=":material/tune:")(_contenido_miembro)(miembro_id)


def _contenido_miembro(miembro_id: int) -> None:
    with st.container(key="hog_drawer_miembro"), sesion_ventana() as db:
        familia = _familia_activa(db)
        m = next((x for x in svc.listar_miembros(db, familia_id()) if x.usuario_id == miembro_id), None)
        if familia is None or m is None:
            st.info("Esta persona ya no está en la familia. Cierra la ventana para actualizar la página.")
            return
        st.markdown(f"**{escape(m.nombre)}** <small>· {escape(m.user)} · "
                    f"{'Propietario' if m.es_propietario else svc.ROLES_FAMILIA[m.rol]}</small>",
                    unsafe_allow_html=True)
        _opciones_miembro(db, m, familia.rol == svc.ROL_ADMIN, familia.es_propietario)


@st.fragment
def encabezado(admin: bool, invita: bool) -> None:
    """Título a la izquierda y, a la derecha, los botones que abren las ventanas corredizas."""
    with st.container(key="hog_encabezado"):
        c = st.columns([3, 2], vertical_alignment="center")
    with c[0]:
        styles.render_page_header("Familia y Miembros", "Quién participa en tu hogar y qué puede hacer cada persona")
    agregar = editar = False
    with c[1], st.container(horizontal=True, horizontal_alignment="right", gap="small"):
        if invita:
            agregar = st.button(":material/group_add: Agregar persona", type="primary", key="hog_btn_agregar",
                                help="Invítala con un enlace o QR, o crea su usuario")
        if admin:
            editar = st.button(":material/edit: Editar familia", key="hog_btn_editar",
                               help="Cambiar el nombre o el país, o archivar la familia")
        nueva = st.button(":material/add: Nueva familia", key="hog_btn_nueva",
                          type="secondary" if invita else "primary",
                          help="Crea otra familia con sus propias cuentas, despensa y listas")
    if agregar:
        ventana_agregar()
    elif editar:
        ventana_editar_familia()
    elif nueva:
        ventana_nueva_familia()


def render_familia(db) -> None:
    familias = svc.listar_familias(db, usuario_id())
    familia = next(f for f in familias if f.familia_id == familia_id())
    with st.container(key="ht_frag_encabezado_hog"):
        encabezado(familia.rol == svc.ROL_ADMIN, familia.es_propietario and not familia.es_personal)
    mostrar_flash()
    with st.container(key="hog_cols"):
        izq, der = st.columns([3, 2])
    with izq:
        _miembros(db, familia)
    with der:
        _mis_familias(familias)
        familias_archivadas(db)


# ---------------------------------------------------------------------------
# Mi Cuenta
# ---------------------------------------------------------------------------
# Ventanas corredizas (como en Familia y Miembros): editar mis datos, cambiar la contraseña o el código y cerrar las
# sesiones. Leen con `sesion_ventana()` porque se vuelven a ejecutar solas; al guardar, la página se recarga y la
# ventana se cierra. styles.py les pone fondo blanco (st-key-mic_drawer_*).
@st.dialog("Editar mis datos", width="medium", position="right", icon=":material/person:")
def ventana_datos() -> None:
    with st.container(key="mic_drawer_datos"), sesion_ventana() as db:
        u = svc.obtener_usuario_activo(db, usuario_id())
        with st.form("form_perfil", border=False):
            nombre = st.text_input("Nombre", value=u.UsuarioNombre, max_chars=150)
            user = st.text_input("Usuario", value=u.UsuarioUser, max_chars=50,
                                 help="Con este nombre inicias sesión: sin espacios ni tildes.")
            email = st.text_input("Correo (opcional)", value=u.UsuarioEmail or "", max_chars=150)
            if st.form_submit_button("Guardar", type="primary"):
                ejecutar(svc.actualizar_perfil, u.UsuarioId, nombre, user, email, ok="Tus datos se actualizaron.")


@st.dialog("Cambiar contraseña", width="medium", position="right", icon=":material/key:")
def ventana_clave() -> None:
    with st.container(key="mic_drawer_clave"):
        st.caption("Escribe tu contraseña actual y la nueva. En los demás equipos donde la sesión quedó "
                   "guardada tendrás que volver a entrar.")
        with st.form("form_clave", border=False):
            actual = st.text_input("Contraseña actual", type="password", autocomplete="current-password")
            nueva = campos_nueva_clave()
            if st.form_submit_button("Cambiar contraseña", type="primary"):
                guardar_seguridad(usuario_id(), actual, nueva=nueva, ok="Tu contraseña se cambió.")


@st.dialog("Cambiar código de recuperación", width="medium", position="right", icon=":material/lock_reset:")
def ventana_codigo() -> None:
    with st.container(key="mic_drawer_codigo"):
        st.caption("Con él creas una contraseña nueva si olvidas la tuya. Sirve una sola vez: guárdalo en un lugar "
                   "seguro.")
        with st.form("form_codigo", border=False):
            actual = st.text_input("Contraseña actual", type="password", autocomplete="current-password")
            codigo = campos_codigo()
            if st.form_submit_button("Cambiar código", type="primary"):
                guardar_seguridad(usuario_id(), actual, codigo=codigo, ok="Tu código de recuperación se cambió.")


@st.dialog("Cerrar sesión en todos los equipos", width="medium", position="right", icon=":material/logout:")
def ventana_sesiones() -> None:
    with st.container(key="mic_drawer_sesiones"):
        st.markdown("Se cerrará tu sesión en **todos** los equipos y navegadores, también en este, "
                    "y «Mantener sesión» dejará de servir en ellos.")
        st.caption("Después vuelves a entrar con tu usuario y tu contraseña.")
        if st.button(":material/logout: Sí, cerrar todas", key="cta_cerrar_todas", type="primary"):
            ejecutar(svc.cerrar_sesiones, usuario_id(), usuario_id())


def _dato(etiqueta: str, valor: str | None) -> None:
    st.markdown(f"<small>{escape(etiqueta)}</small><br>{escape(valor) if valor else '<small>Sin dato</small>'}",
                unsafe_allow_html=True)


@st.fragment
def encabezado_cuenta() -> None:
    """Título a la izquierda y "Editar mis datos" a la derecha, que abre su ventana corrediza."""
    with st.container(key="mic_encabezado"):
        c = st.columns([3, 2], vertical_alignment="center")
    with c[0]:
        styles.render_page_header("Mi Cuenta", "Tus datos, tu contraseña y tu código de recuperación")
    with c[1], st.container(horizontal=True, horizontal_alignment="right", gap="small"):
        editar = st.button(":material/edit: Editar mis datos", type="primary", key="mic_btn_datos")
    if editar:
        ventana_datos()


def render_cuenta(db) -> None:
    with st.container(key="ht_frag_encabezado_mic"):
        encabezado_cuenta()
    mostrar_flash()
    u = svc.obtener_usuario_activo(db, usuario_id())
    estado = svc.estado_seguridad(u)
    with st.container(key="hog_cols"):
        izq, der = st.columns(2)
    with izq, st.container(border=True):
        st.markdown("#### :material/person: Mis datos")
        _dato("Nombre", u.UsuarioNombre)
        _dato("Usuario", u.UsuarioUser)
        _dato("Correo", u.UsuarioEmail)
    with izq, st.container(border=True):
        st.markdown("#### :material/devices: Sesiones")
        st.caption("Si dejaste la sesión abierta en otro equipo o perdiste un teléfono, ciérrala en todos. "
                   "También se cierra aquí: vuelves a iniciar sesión con tu contraseña.")
        boton_ventana(":material/logout: Cerrar sesión en todos los equipos", ventana_sesiones, key="mic_btn_sesiones",
                      en_solo_lectura=True)
    with der:
        with st.container(border=True):
            st.markdown("#### :material/key: Contraseña")
            st.caption(f"Debes cambiarla antes del {estado.clave_vence:%d/%m/%Y}.")
            boton_ventana(":material/key: Cambiar contraseña", ventana_clave, key="mic_btn_clave", en_solo_lectura=True)
        with st.container(border=True):
            st.markdown("#### :material/lock_reset: Código de recuperación")
            st.caption("Con él creas una contraseña nueva si olvidas la tuya. Sirve una sola vez. "
                       f"Debes cambiarlo antes del {estado.codigo_vence:%d/%m/%Y}.")
            boton_ventana(":material/lock_reset: Cambiar código", ventana_codigo, key="mic_btn_codigo",
                          en_solo_lectura=True)
