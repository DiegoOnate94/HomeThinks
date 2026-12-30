"""Vista: acceso a la app (primer uso, inicio de sesión y usuarios sin familia)."""
import time
from contextlib import contextmanager
from html import escape

import streamlit as st

import services as svc
import styles  # Sistema de Diseño Paper Card (el CSS se inyecta desde app.py)
from database import SessionLocal
from views.common import (abrir_sesion, cambiar_familia, campos_codigo, campos_nueva_clave, cerrar_sesion,
                          familias_archivadas, flash, fijar_zona, form_crear_familia, mostrar_flash)


COOKIE_SESION = "ht_sesion"
PARAM_INVITACION = "invitacion"  # ?invitacion=<token> en el enlace que crea Familia y Miembros


def _abrir_recordada(db) -> None:
    """Abre la sesión de quien marcó "Mantener sesión" en este navegador, si el token sigue vigente."""
    if st.session_state.get("_olvidar_sesion"):
        return
    token = st.context.cookies.get(COOKIE_SESION) or styles.leer_cookie(COOKIE_SESION, "acc_cookie_sesion")
    recordado = svc.usuario_de_token(db, token)
    if recordado is None:
        return
    usuario, vence = recordado
    familias = svc.listar_familias(db, usuario.UsuarioId)
    abrir_sesion(usuario.UsuarioId, familias[0].familia_id if familias else None)
    st.session_state["_recordar"] = vence


def validar(db) -> list[svc.FamiliaVista]:
    """Comprueba en cada ejecución que la sesión siga vigente (usuario activo, familia y membresía activas).

    Devuelve las familias del usuario; vacía si no ha iniciado sesión, debe renovar su contraseña o su código, o
    no pertenece a ninguna.
    """
    if st.session_state.get("UsuarioId") is None:
        _abrir_recordada(db)
    uid = st.session_state.get("UsuarioId")
    if uid is None:
        return []
    familias = svc.listar_familias(db, uid)  # primero: su consulta trae también al usuario
    usuario = svc.obtener_usuario_activo(db, uid)
    if usuario is None:
        cerrar_sesion()
        flash("Tu usuario fue desactivado.", "error")
        return []
    # Versión de sesión: se anota al entrar y, si sube («Cerrar sesión en todos los equipos» o una contraseña
    # nueva puesta por recuperación o por el administrador), esta sesión sale.
    version = st.session_state.get("_sesion_version")
    if version is None:
        st.session_state["_sesion_version"] = usuario.UsuarioSesionVersion
    elif version != usuario.UsuarioSesionVersion:
        cerrar_sesion()
        flash("Se cerró tu sesión en todos los equipos. Vuelve a iniciar sesión.", "info")
        return []
    if vence := st.session_state.get("_recordar"):
        # Se envía en cada ejecución, pero el navegador solo lo aplica si cambia (por ejemplo, con otra contraseña).
        styles.guardar_cookie(COOKIE_SESION, svc.token_sesion(usuario, vence), vence)
    if svc.estado_seguridad(usuario).pendiente:
        return []  # render() le pide renovar la contraseña o el código antes de seguir
    actual = st.session_state.get("FamiliaId")
    if not familias and actual is None:
        return []  # sigue sin familia: no vaciar el estado, que guarda lo enviado en "Crear familia"
    if actual not in [f.familia_id for f in familias]:
        # Salió de la familia, lo quitaron o se archivó: los datos en pantalla ya no le corresponden.
        aviso = st.session_state.get("_flash")
        abrir_sesion(uid, familias[0].familia_id if familias else None)
        if aviso:
            st.session_state["_flash"] = aviso
        elif actual is not None:
            flash("Ya no tienes acceso a la familia que estabas usando.", "warning")
    activa = next((f for f in familias if f.familia_id == st.session_state.get("FamiliaId")), None)
    fijar_zona(activa.zona if activa else None)
    return familias


def invitacion_abierta(db) -> svc.InvitacionVista | None:
    """Invitación del enlace con el que se abrió la app. Si ya no sirve, la quita de la dirección y deja un aviso."""
    token = st.query_params.get(PARAM_INVITACION)
    if not token:
        return None
    try:
        inv = svc.leer_invitacion(db, token)
    except svc.ServiceError as e:
        _descartar_invitacion()
        flash(str(e), "error")
        return None
    uid = st.session_state.get("UsuarioId")
    if uid is not None and svc.rol_en_familia(db, uid, inv.familia_id) is not None:
        _descartar_invitacion()
        flash(f"Ya perteneces a {inv.familia}. La invitación sigue disponible para otra persona.", "info")
        return None
    return inv


def _descartar_invitacion() -> None:
    st.query_params.pop(PARAM_INVITACION, None)


def render(db, invitacion: svc.InvitacionVista | None = None) -> None:
    if st.session_state.get("_olvidar_sesion"):
        styles.borrar_cookie(COOKIE_SESION)
    uid = st.session_state.get("UsuarioId")
    usuario = svc.obtener_usuario_activo(db, uid) if uid is not None else None
    if usuario is not None:
        estado = svc.estado_seguridad(usuario)
        if estado.pendiente:
            _renovar(usuario.UsuarioId, estado)
        elif invitacion:
            _aceptar_invitacion(usuario, invitacion)
        else:
            _sin_familia(db)
    elif svc.requiere_configuracion_inicial(db):
        _primer_uso()
    elif st.session_state.get("acc_recuperar"):
        _recuperar()
    elif invitacion and not st.session_state.get("acc_tiene_cuenta"):
        _registro_invitado(invitacion)
    else:
        _inicio_sesion()


@contextmanager
def _tarjeta(titulo: str = "", detalle: str = "", pie: str = "", sub: str = "Panel del hogar"):
    """Tarjeta con el diseño del inicio de sesión para las demás pantallas de acceso. Entrega el lugar de los avisos.

    En pantallas cortas (dos campos) usar `sub` en vez de `titulo`: así miden lo mismo que el inicio de sesión."""
    with st.container(key="acc_login"):
        styles.render_login_brand(titulo, detalle, sub)
        avisos = st.container(key="acc_avisos")
        with avisos:
            mostrar_flash()
        # Un contenedor por pantalla: al cambiar de paso es otro y sus campos entran con un fundido (styles.py).
        with st.container(key="acc_campos"), st.container(key=f"acc_paso_{titulo or sub}"):
            yield avisos
        if pie:
            styles.render_login_footer(pie)


def _errores():
    """Lugar de los errores, justo encima del botón: en el móvil lo de arriba de la tarjeta no se ve."""
    return st.container(key="acc_errores")


def _boton_salir(texto: str = ":material/logout: Cerrar sesión") -> None:
    if st.button(texto, type="tertiary", key="acc_volver"):
        cerrar_sesion()
        st.rerun()


def _entrar(usuario, recordar: bool = False, clave_nueva: str | None = None) -> None:
    """`clave_nueva`: la que se acaba de crear en el primer uso; así _renovar() pide solo el código, sin repetirla."""
    with SessionLocal() as db:
        familias = svc.listar_familias(db, usuario.UsuarioId)
    abrir_sesion(usuario.UsuarioId, familias[0].familia_id if familias else None)
    if recordar:
        st.session_state["_recordar"] = int(time.time()) + svc.RECORDAR_DIAS * 86400
    if clave_nueva:
        st.session_state["acc_actual"], st.session_state["acc_clave_guardada"] = clave_nueva, True
    st.rerun()


def _inicio_sesion() -> None:
    with st.container(key="acc_login"):
        styles.render_login_brand()
        avisos = st.container(key="acc_avisos")  # fuera del formulario: "¿Olvidaste tu clave?" se ubica desde abajo
        with avisos:
            mostrar_flash()
        with st.container(key="acc_campos"), st.container(key="acc_paso_inicio"):
            with st.form("form_login", border=False):
                user = st.text_input("Usuario o correo", placeholder="usuario@homethinks.com", autocomplete="username")
                clave = st.text_input("Contraseña", type="password", placeholder="•" * 12,
                                      autocomplete="current-password")
                recordar = st.checkbox("Mantener sesión")
                enviado = st.form_submit_button("Ingresar al panel", type="primary", width="stretch")
            # Un st.form solo admite botones de envío: este va después y styles.py lo sube a la fila del checkbox.
            if st.button("¿Olvidaste tu clave?", type="tertiary", key="acc_olvide"):
                st.session_state["acc_recuperar"] = True
                st.rerun()
        styles.render_login_footer("Acceso privado · Gestión patrimonial y del hogar")
    if enviado:
        with SessionLocal() as db:
            try:
                usuario = svc.iniciar_sesion(db, user, clave)
            except svc.ServiceError as e:
                avisos.error(str(e))
                return
        _entrar(usuario, recordar)


def _recuperar() -> None:
    """Dos pasos: primero se comprueba el código y solo entonces se pide la contraseña nueva."""
    verificado = st.session_state.get("acc_verificado")  # (usuario, código): se vuelve a comprobar al guardar
    if st.session_state.get("acc_ayuda"):
        _pedir_ayuda()
    elif verificado:
        _recuperar_clave_nueva(*verificado)
    else:
        _recuperar_codigo()


def _recuperar_codigo() -> None:
    with _tarjeta(sub="Recuperar acceso", pie="Tu código lo defines en Mi Cuenta") as avisos:
        with st.form("form_recuperar", border=False):
            user = st.text_input("Usuario", placeholder="Tu nombre de usuario", autocomplete="username")
            codigo = st.text_input("Código de recuperación", type="password", placeholder="•" * 12, autocomplete="off",
                                   help="El que definiste en Mi Cuenta. No importan los espacios ni las mayúsculas.")
            enviado = st.form_submit_button("Verificar código", type="primary", width="stretch")
        if st.button("¿Sin código? Pide ayuda al administrador", type="tertiary", key="acc_ayuda_ir"):
            st.session_state["acc_ayuda"] = True
            st.rerun()
        _boton_salir("Volver a iniciar sesión")
    if enviado:
        with SessionLocal() as db:
            try:
                svc.verificar_codigo(db, user, codigo)
            except svc.ServiceError as e:
                avisos.error(str(e))
                return
        st.session_state["acc_verificado"] = (user, codigo)
        st.rerun()


def _pedir_ayuda() -> None:
    """Solicitud al administrador de la app, que la ve en Usuarios y entrega una contraseña temporal."""
    with _tarjeta(sub="Pedir ayuda", pie="El administrador te dará una contraseña temporal") as avisos:
        with st.form("form_ayuda", border=False):
            user = st.text_input("Usuario", placeholder="Tu nombre de usuario", autocomplete="username")
            nota = st.text_input("Mensaje (opcional)", max_chars=300, placeholder="Ej: Escríbeme al 300 123 4567",
                                 autocomplete="off", help="Cómo avisarte, o lo que quieras decirle al administrador.")
            enviado = st.form_submit_button("Enviar solicitud", type="primary", width="stretch")
        if st.button("Volver", type="tertiary", key="acc_volver"):
            del st.session_state["acc_ayuda"]
            st.rerun()
    if not enviado:
        return
    with SessionLocal() as db:
        try:
            svc.solicitar_ayuda_clave(db, user, nota)
        except svc.ServiceError as e:
            avisos.error(str(e))
            return
    cerrar_sesion()
    flash("Solicitud enviada. Si el usuario existe, el administrador la verá y te dará una contraseña temporal.")
    st.rerun()


def _recuperar_clave_nueva(user: str, codigo: str) -> None:
    with _tarjeta(sub="Nueva contraseña", pie="Código verificado · Elige tu nueva contraseña") as avisos:
        with st.form("form_clave_nueva", border=False):
            nueva, repetir = campos_nueva_clave()
            enviado = st.form_submit_button("Cambiar contraseña", type="primary", width="stretch")
        _boton_salir("Volver a iniciar sesión")
    if not enviado:
        return
    if nueva != repetir:
        avisos.error("Las contraseñas no coinciden.")
        return
    with SessionLocal() as db:
        try:
            svc.recuperar_clave(db, user, codigo, nueva)
        except svc.ServiceError as e:
            avisos.error(str(e))
            return
    cerrar_sesion()
    flash("Tu contraseña se cambió. Inicia sesión con la nueva y crea otro código de recuperación.")
    st.rerun()


def _renovar(usuario_id: int, estado: svc.EstadoSeguridad) -> None:
    """Bloquea la app hasta renovar lo que venció o lo que falta, un paso a la vez: contraseña actual, contraseña
    nueva y código nuevo. Cada paso se guarda al enviarlo; `estado` dice cuál sigue."""
    actual = st.session_state.get("acc_actual")  # se vuelve a comprobar al guardar cada paso
    if actual is None:
        _renovar_actual(usuario_id, estado)
    elif estado.cambiar_clave:
        _renovar_clave(usuario_id, actual)
    else:
        _renovar_codigo(usuario_id, actual)


def _renovar_actual(usuario_id: int, estado: svc.EstadoSeguridad) -> None:
    if estado.cambiar_clave and estado.cambiar_codigo:
        sub = "Protege tu cuenta"
    else:
        sub = "Cambia tu contraseña" if estado.cambiar_clave else "Crea tu código"
    motivos = []
    if estado.cambiar_clave:
        motivos.append("Tu contraseña venció." if estado.clave_vence else "Tu contraseña es temporal.")
    if estado.cambiar_codigo:
        motivos.append("Tu código de recuperación venció." if estado.codigo_vence else
                       "Te falta un código de recuperación, por si olvidas tu contraseña.")
    with _tarjeta(sub=sub, pie=f"La contraseña y el código se renuevan cada {svc.VIGENCIA_MESES} meses") as avisos:
        with st.form("form_renovar", border=False):
            st.markdown(" ".join(motivos))
            actual = st.text_input("Contraseña actual", type="password", placeholder="•" * 12,
                                   autocomplete="current-password")
            enviado = st.form_submit_button("Continuar", type="primary", width="stretch")
        _boton_salir()
    if enviado and _guardar_paso(avisos, svc.verificar_clave_actual, usuario_id, actual):
        st.session_state["acc_actual"] = actual
        st.rerun()


def _renovar_clave(usuario_id: int, actual: str) -> None:
    with _tarjeta(sub="Nueva contraseña", pie="Elige una que solo tú conozcas") as avisos:
        with st.form("form_renovar_clave", border=False):
            nueva, repetir = campos_nueva_clave()
            enviado = st.form_submit_button("Guardar contraseña", type="primary", width="stretch")
        _boton_salir()
    if not enviado:
        return
    if nueva != repetir:
        avisos.error("Las contraseñas no coinciden.")
    elif _guardar_paso(avisos, svc.actualizar_seguridad, usuario_id, actual, nueva=nueva):
        st.session_state["acc_actual"], st.session_state["acc_clave_guardada"] = nueva, True
        _terminar_renovacion(usuario_id)


def _renovar_codigo(usuario_id: int, actual: str) -> None:
    pie = ("Paso 3 de 3 · Por si olvidas tu contraseña" if st.session_state.get("acc_registrado") else
           "Contraseña guardada · Ahora crea tu código" if st.session_state.get("acc_clave_guardada") else
           "Guárdalo en un lugar seguro, por si olvidas tu clave")
    with _tarjeta(sub="Nuevo código", pie=pie) as avisos:
        with st.form("form_renovar_codigo", border=False):
            codigo, repetir = campos_codigo()
            enviado = st.form_submit_button("Guardar código", type="primary", width="stretch")
        _boton_salir()
    if not enviado:
        return
    if codigo != repetir:
        avisos.error("Los códigos no coinciden.")
    elif _guardar_paso(avisos, svc.actualizar_seguridad, usuario_id, actual, codigo=codigo):
        _terminar_renovacion(usuario_id)


def _guardar_paso(avisos, fn, *args, **kwargs) -> bool:
    """Ejecuta un servicio y muestra su error en el lugar de los avisos de la tarjeta."""
    with SessionLocal() as db:
        try:
            fn(db, *args, **kwargs)
        except svc.ServiceError as e:
            avisos.error(str(e))
            return False
    return True


def _terminar_renovacion(usuario_id: int) -> None:
    """Sigue con el próximo paso o, si ya no falta nada, entra a la app."""
    with SessionLocal() as db:
        pendiente = svc.estado_seguridad(svc.obtener_usuario_activo(db, usuario_id)).pendiente
    if not pendiente:
        for clave in ("acc_actual", "acc_clave_guardada", "acc_registrado"):
            st.session_state.pop(clave, None)
        flash("Tu cuenta está protegida.")
    st.rerun()


def _primer_uso() -> None:
    with _tarjeta("Bienvenido", "Crea el acceso del administrador para empezar",
                  "Con este usuario administras el hogar y a quienes invites"):
        with st.form("form_primer_uso", border=False):
            nombre = st.text_input("Tu nombre", max_chars=150, autocomplete="name")
            user = st.text_input("Usuario", value="admin", max_chars=50, autocomplete="username",
                                 help="Con este nombre inicias sesión: sin espacios ni tildes.")
            clave = st.text_input("Contraseña", type="password", autocomplete="new-password",
                                  help=f"Mínimo {svc.CLAVE_MINIMA} caracteres.")
            repetir = st.text_input("Repite la contraseña", type="password", autocomplete="new-password")
            errores = _errores()
            enviado = st.form_submit_button("Crear acceso y entrar", type="primary", width="stretch")
    if not enviado:
        return
    if clave != repetir:
        errores.error("Las contraseñas no coinciden.")
        return
    with SessionLocal() as db:
        try:
            usuario = svc.configurar_administrador(db, nombre, user, clave)
        except svc.ServiceError as e:
            errores.error(str(e))
            return
    _entrar(usuario, clave_nueva=clave)


def _texto_invitacion(inv: svc.InvitacionVista) -> None:
    st.markdown(f"**{escape(inv.invita)}** te invita a la familia **{escape(inv.familia)}** con el rol "
                f"{svc.ROLES_FAMILIA[inv.rol]}.", unsafe_allow_html=True)


def _registro_invitado(inv: svc.InvitacionVista) -> None:
    """Persona sin sesión que abre una invitación: crea su cuenta en dos pasos o entra con la que ya tiene."""
    datos = st.session_state.get("acc_registro")  # (nombre, usuario) ya comprobados
    if datos:
        _registro_clave(inv, *datos)
    elif st.session_state.get("acc_crear_cuenta"):
        _registro_datos()
    else:
        with _tarjeta(sub="Tienes una invitación", pie="Acceso privado · Gestión patrimonial y del hogar"):
            with st.form("form_invitacion", border=False):
                _texto_invitacion(inv)
                crear = st.form_submit_button("Crear mi cuenta", type="primary", width="stretch")
                tengo = st.form_submit_button("Ya tengo cuenta", width="stretch")
        if crear:
            st.session_state["acc_crear_cuenta"] = True
            st.rerun()
        if tengo:
            st.session_state["acc_tiene_cuenta"] = True
            flash(f"Inicia sesión para unirte a {inv.familia}.", "info")
            st.rerun()


def _registro_datos() -> None:
    with _tarjeta(sub="Crea tu cuenta", pie="Paso 1 de 3 · Tus datos") as avisos:
        with st.form("form_registro", border=False):
            nombre = st.text_input("Tu nombre", max_chars=150, autocomplete="name")
            user = st.text_input("Usuario", max_chars=50, autocomplete="username",
                                 placeholder="ana.perez, sin espacios ni tildes",
                                 help="Con este nombre inicias sesión: sin espacios ni tildes.")
            enviado = st.form_submit_button("Continuar", type="primary", width="stretch")
        _boton_salir("Volver")
    if enviado and _guardar_paso(avisos, svc.validar_usuario_invitado, st.query_params.get(PARAM_INVITACION),
                                 nombre, user):
        st.session_state["acc_registro"] = (nombre, user)
        st.rerun()


def _registro_clave(inv: svc.InvitacionVista, nombre: str, user: str) -> None:
    with _tarjeta(sub="Crea tu contraseña", pie="Paso 2 de 3 · Tu contraseña") as avisos:
        with st.form("form_registro_clave", border=False):
            clave, repetir = campos_nueva_clave()
            enviado = st.form_submit_button("Crear cuenta", type="primary", width="stretch")
        _boton_salir("Volver")
    if not enviado:
        return
    if clave != repetir:
        avisos.error("Las contraseñas no coinciden.")
        return
    with SessionLocal() as db:
        try:
            usuario = svc.registrar_invitado(db, st.query_params.get(PARAM_INVITACION), nombre, user, clave)
        except svc.ServiceError as e:
            avisos.error(str(e))
            return
    _descartar_invitacion()
    abrir_sesion(usuario.UsuarioId, inv.familia_id)
    # Le falta el código de recuperación: _renovar() sigue directo en ese paso, sin volver a pedir la contraseña.
    st.session_state["acc_actual"], st.session_state["acc_clave_guardada"] = clave, True
    st.session_state["acc_registrado"] = True  # el código es el último de los tres pasos del registro
    flash(f"Ya eres parte de {inv.familia}.")
    st.rerun()


def _aceptar_invitacion(usuario, inv: svc.InvitacionVista) -> None:
    with _tarjeta(sub="Tienes una invitación", pie=f"Entraste como {usuario.UsuarioNombre}") as avisos:
        with st.form("form_aceptar", border=False):
            _texto_invitacion(inv)
            unirme = st.form_submit_button("Unirme a la familia", type="primary", width="stretch")
            luego = st.form_submit_button("Ahora no", width="stretch")
        _boton_salir("No soy yo: cerrar sesión")
    if luego:
        _descartar_invitacion()
        st.rerun()
    if unirme and _guardar_paso(avisos, svc.aceptar_invitacion, usuario.UsuarioId,
                                st.query_params.get(PARAM_INVITACION)):
        _descartar_invitacion()
        cambiar_familia(inv.familia_id)
        flash(f"Ya eres parte de {inv.familia}.")
        st.rerun()


def _sin_familia(db) -> None:
    with _tarjeta("Sin familia", "Crea una familia o pide que te agreguen a una"):
        form_crear_familia("sin_fam", principal=True)
        familias_archivadas(db)
        _boton_salir()
