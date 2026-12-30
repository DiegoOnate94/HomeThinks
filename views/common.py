"""Utilidades compartidas por las vistas de HomeThinks (formato, mensajes y ejecución de servicios)."""
import secrets
import threading
import zlib
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from decimal import Decimal
from html import escape

import streamlit as st
from sqlalchemy.exc import OperationalError, TimeoutError as SinConexionLibre
from streamlit.logger import get_logger

import reloj
import services as svc
import styles  # noqa: F401  (Sistema de Diseño Paper Card; el CSS se inyecta desde app.py)
from database import SessionLocal


def familia_id() -> int:
    """Familia activa de la sesión (se lee en cada rerun, no al importar el módulo)."""
    return st.session_state["FamiliaId"]


def usuario_id() -> int:
    """Usuario activo de la sesión."""
    return st.session_state["UsuarioId"]


def restaurar_seleccion(key: str, ids: list, ir_a_nuevas: bool = False, index: int = 0) -> None:
    """Deja en `st.session_state[key]` un id válido de `ids` antes de dibujar su selector (o de leerlo).

    Streamlit guarda en el selector el texto de la opción. Si ese texto cambia entre ejecuciones (lleva un
    saldo, un cupo o un conteo), en la siguiente interacción el estado queda con el texto viejo en vez del
    id y el selector vuelve a la primera opción. Aquí se restaura el último id elegido (lo anota
    `selector_id`). Con `ir_a_nuevas`, si aparece un id que no estaba (una lista recién creada), se vuelve
    a la opción por defecto (`index`) para mostrarla.

    El valor se asigna siempre (nunca se borra la clave): así Streamlit también lo cambia en el navegador;
    si solo se borrara, el selector seguiría mostrando la opción anterior.
    """
    ultimo, vistos = f"{key}__ultimo", f"{key}__ids"
    previos = st.session_state.get(vistos)
    st.session_state[vistos] = list(ids)
    if not ids:
        return
    defecto = ids[index] if 0 <= index < len(ids) else ids[0]
    if ir_a_nuevas and previos is not None and set(ids) - set(previos):
        st.session_state[key] = defecto
        return
    if key not in st.session_state:
        return  # primera vez: el selector usa su `index`
    if st.session_state[key] in ids:
        # Se vuelve a asignar el mismo id para que el navegador muestre el texto nuevo de la opción (si no,
        # seguiría con el anterior hasta la próxima interacción).
        st.session_state[key] = st.session_state[key]
        return
    st.session_state[key] = st.session_state[ultimo] if st.session_state.get(ultimo) in ids else defecto


def firma_filas(ids) -> int:
    """Firma de las filas de una tabla con selección (`st.dataframe(on_select=...)`), para ponerla en su `key`.

    La selección se guarda por posición: si una fila nueva entra antes o cambia el orden, la posición
    elegida apuntaría a otro registro (y Editar o Anular actuarían sobre él). Con la firma en la clave, la
    tabla se recrea sin selección cuando cambian sus filas.
    """
    return zlib.crc32(",".join(str(i) for i in ids).encode())


def selector_id(etiqueta: str, ids: list, format_func, key: str, *, index: int = 0, contenedor=None,
                ir_a_nuevas: bool = False, **kwargs):
    """`st.selectbox` de ids cuyo texto puede cambiar (ver `restaurar_seleccion`): conserva la opción elegida."""
    restaurar_seleccion(key, ids, ir_a_nuevas, index)
    # Con el valor ya en session_state, `index` no aplica (y pasarlo haría que Streamlit muestre un aviso).
    valor = (contenedor or st).selectbox(etiqueta, ids, index=0 if key in st.session_state else index, key=key,
                                         format_func=format_func, **kwargs)
    st.session_state[f"{key}__ultimo"] = valor
    return valor


def sesion_activa() -> tuple[int, int] | None:
    """(UsuarioId, FamiliaId) de quien usa la app, para que services.py exija su rol al guardar."""
    uid, fid = st.session_state.get("UsuarioId"), st.session_state.get("FamiliaId")
    return None if uid is None or fid is None else (uid, fid)


def fijar_zona(zona: str | None) -> None:
    """Zona horaria de la familia activa. La anota acceso.validar() en cada ejecución; queda en la sesión porque las
    ventanas (fragmentos) se vuelven a ejecutar solas."""
    st.session_state["_zona"] = zona


def zona_activa() -> str | None:
    return st.session_state.get("_zona")


def selector_pais(zona: str, key: str) -> str:
    """Campo «País» de una familia; devuelve la zona horaria elegida."""
    return st.selectbox("País", reloj.ZONAS, index=reloj.ZONAS.index(zona if zona in reloj.ZONAS else reloj.ZONA_DEFECTO),
                        format_func=reloj.etiqueta_zona, key=key,
                        help="Define la fecha y la hora que usa la app para esta familia.")


def solo_lectura(db) -> bool:
    return svc.rol_para_mostrar(db, usuario_id(), familia_id()) == svc.ROL_LECTURA


def fijar_lectura(valor: bool) -> None:
    """Anota si el rol en la familia activa es de solo lectura (app.py, en cada ejecución de la página)."""
    st.session_state["_solo_lectura"] = valor


def en_lectura() -> bool:
    """Como solo_lectura(), sin consultar: sirve en los fragmentos. Con ella se ocultan los botones que guardan; el
    permiso lo exige services.py al guardar."""
    return bool(st.session_state.get("_solo_lectura"))


def abrir_sesion(usuario: int, familia: int | None) -> None:
    """Fija el usuario y la familia. Borra el resto del estado (filtros, selecciones, página): guarda
    identificadores de la familia anterior. La app queda en el Dashboard."""
    recordar = st.session_state.get("_recordar")  # "Mantener sesión" sigue al cambiar de familia
    # La versión de sesión (acceso.validar) sigue si es el mismo usuario: si no, otra sesión podría adoptar una
    # versión nueva al cambiar de familia y esquivar «Cerrar sesión en todos los equipos».
    version = st.session_state.get("_sesion_version") if st.session_state.get("UsuarioId") == usuario else None
    st.session_state.clear()
    if recordar:
        st.session_state["_recordar"] = recordar
    if version is not None:
        st.session_state["_sesion_version"] = version
    st.session_state["UsuarioId"], st.session_state["FamiliaId"] = usuario, familia


def cerrar_sesion() -> None:
    st.session_state.clear()
    # st.context.cookies no cambia hasta recargar la página: sin esta marca, la cookie volvería a abrir la sesión.
    st.session_state["_olvidar_sesion"] = True


def cambiar_familia(familia: int) -> None:
    """Callback: entra a otra familia del usuario."""
    abrir_sesion(usuario_id(), familia)


def navegar(modulo: str, opcion: str) -> None:
    """Callback de botón: abre `opcion` del módulo `modulo` en el menú lateral (deja los demás sin selección).

    Debe usarse como `on_click` para que el estado cambie antes de dibujar los st.radio del sidebar.
    """
    for clave in [k for k in st.session_state if str(k).startswith("nav_")]:
        st.session_state[clave] = None
    st.session_state[f"nav_{modulo}"] = opcion


USO_CADA = timedelta(minutes=2)  # cada cuánto se guarda, como mucho, que la persona sigue en la misma opción


def anotar_uso(opcion: str | None = None) -> None:
    """Anota para «Uso de la App» la opción abierta (app.py, con la página ya dibujada) o, sin `opcion`, que la persona
    sigue en ella (fragmentos en los que se trabaja un buen rato sin recargar la página). Guarda en otro hilo: no
    demora la página, y si falla solo se pierde ese dato."""
    ahora = datetime.now().replace(microsecond=0)
    uso = st.session_state.get("_uso")
    if uso is None and opcion is None:
        return
    volvio = uso is not None and ahora - uso["ultima"] > svc.USO_INACTIVIDAD
    cambio = uso is not None and opcion is not None and opcion != uso["opcion"]
    if uso is None or volvio or cambio:
        opcion = opcion or uso["opcion"]
        st.session_state["_uso"] = {"opcion": opcion, "inicio": ahora, "ultima": ahora, "guardado": ahora}
        navegador = st.context.headers.get("User-Agent") or ""
        _guardar_uso(svc.registrar_visita, usuario_id(), opcion, ahora, not cambio, "Mobi" in navegador)
        return
    uso["ultima"] = ahora
    if ahora - uso["guardado"] >= USO_CADA:
        uso["guardado"] = ahora
        _guardar_uso(svc.prolongar_visita, usuario_id(), uso["inicio"], ahora)


def _guardar_uso(fn, *args) -> None:
    def guardar() -> None:
        try:
            with SessionLocal() as db:
                fn(db, *args)
        except Exception as e:
            _log.warning("No se anotó el uso de la app: %s", type(e).__name__)

    threading.Thread(target=guardar, daemon=True, name="uso-app").start()


def hace_cuanto(momento: datetime) -> str:
    """Cuándo fue una marca con la hora del servidor: «hace un momento», «hace 25 min», «hoy 14:05», «ayer 09:30»,
    «hace 4 días», «03/11/2026»."""
    minutos = int((datetime.now() - momento).total_seconds() // 60)
    if minutos < 60:
        return "hace un momento" if minutos < 5 else f"hace {minutos} min"
    local = reloj.de_servidor(momento)
    dias = (reloj.hoy() - local.date()).days
    if dias < 2:
        return f"{'ayer' if dias == 1 else 'hoy'} {local:%H:%M}"
    return cuando(local.date()) if dias <= 30 else f"{local:%d/%m/%Y}"


def moneda(valor) -> str:
    return svc.fmt_monto(valor)


def cuando(fecha: date) -> str:
    """Qué tan lejos está una fecha: «hoy», «mañana», «en 5 días», «ayer», «hace 3 días»."""
    dias = (fecha - reloj.hoy()).days
    cerca = {-1: "ayer", 0: "hoy", 1: "mañana"}
    return cerca.get(dias) or (f"hace {-dias} días" if dias < 0 else f"en {dias} días")


def moneda_unitaria(valor) -> str:
    """Precio por unidad: sin decimales si es >= 100, con 2 decimales si es pequeño (ej. $ por gramo)."""
    d = Decimal(valor or 0)
    if abs(d) >= 100:
        return moneda(d)
    return "$\u00a0" + f"{d:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def color_ui(valor: str | None) -> str:
    """Color para mostrar: el defecto de la paleta si no hay color o si es el azul antiguo por defecto."""
    v = (valor or "").strip()
    return svc.COLOR_DEFECTO if not v or v.upper() == svc.COLOR_DEFECTO_ANTERIOR else v


def porcentaje(valor, decimales: int = 1) -> str:
    """Porcentaje con coma decimal (formato es-CO): porcentaje(12.345) -> '12,3 %'. `valor` ya en 0–100."""
    return f"{float(valor or 0):.{decimales}f}".replace(".", ",") + " %"


def plural(n, singular: str, plural_: str | None = None) -> str:
    """'1 receta', '3 recetas', '2 comensales': el número con la palabra en singular o plural."""
    n = int(n) if float(n).is_integer() else n
    return f"{n} {singular if n == 1 else (plural_ or singular + 's')}"


def num(valor) -> float:
    return float(valor or 0)


def icono_html(nombre: str, color: str | None = None) -> str:
    """Ícono Material Symbols para HTML en bloque, donde Streamlit no interpreta `:material/nombre:`.
    `color` (#RRGGBB) reemplaza el gris por defecto de `.ht-icon`."""
    estilo = f" style='color:{escape(color)}'" if color else ""
    return f"<span class='ht-icon' aria-hidden='true'{estilo}>{escape(nombre)}</span>"


_log = get_logger("homethinks")


@contextmanager
def seccion_segura(nombre: str, db=None):
    """Error boundary: si el bloque falla, muestra un aviso en esa sección y deja seguir al resto de la página.

    - `ServiceError` sin atrapar: se muestra su mensaje (ya está escrito para el usuario).
    - Cualquier otro error: aviso genérico con un código de referencia; tipo, mensaje y traza van a la consola
      del servidor con ese mismo código, para encontrarlos.
    - `st.rerun()` y `st.stop()` no se atrapan: heredan de `BaseException`, no de `Exception`.
    - Con `db`, deshace lo pendiente de la sesión para que las secciones siguientes puedan seguir consultando.
    """
    try:
        yield
    except svc.ServiceError as e:
        if db is not None:
            db.rollback()
        st.error(str(e), icon=":material/error:")
    except Exception:
        if db is not None:
            db.rollback()
        ref = secrets.token_hex(3).upper()
        _log.exception("Error no previsto en %s (ref. %s)", nombre, ref)
        st.markdown(
            f"<div class='ht-error-card' role='alert'>{icono_html('error_outline')}"
            f"<div><strong>No se pudo mostrar {escape(nombre)}.</strong>"
            f"<span>Recarga la página. Si se repite, avisa al administrador con el código "
            f"<code>{ref}</code>.</span></div></div>",
            unsafe_allow_html=True)


@contextmanager
def aviso_sin_conexion():
    """Si la base de datos no responde al abrir la página, muestra un aviso con «Reintentar» y no dibuja nada más.
    La causa va a la consola del servidor con el código de referencia."""
    try:
        yield
    except (OperationalError, SinConexionLibre):
        ref = secrets.token_hex(3).upper()
        _log.exception("Sin conexión con la base de datos (ref. %s)", ref)
        with st.container(border=True):
            st.markdown(
                f"<div class='ht-error-card' role='alert'>{icono_html('cloud_off')}"
                f"<div><strong>No se pudo conectar con la base de datos.</strong>"
                f"<span>Espera un momento y reintenta. Si continúa, avisa al "
                f"administrador con el código <code>{ref}</code>.</span></div></div>",
                unsafe_allow_html=True)
            st.button("Reintentar", type="primary", icon=":material/refresh:", key="ht_reintentar")
        st.stop()


def flash(msg: str, tipo: str = "success", toast: str | None = None, logro: str | None = None) -> None:
    """Deja un aviso para la próxima ejecución. `toast` lo muestra además en una esquina fija: para acciones
    que se lanzan desde abajo de la página (barra fija), donde el aviso de arriba queda fuera de la vista.
    Con `msg` vacío solo se muestra el toast. `logro` es el título de un aviso especial, para algo que pasa muy
    de vez en cuando (terminar de pagar un crédito): no usarlo en acciones comunes."""
    st.session_state["_flash"] = (tipo, msg, toast, logro)


def mostrar_flash() -> None:
    if "_flash" in st.session_state:
        tipo, msg, toast, logro = st.session_state.pop("_flash")
        if toast:
            ok = tipo == "success"
            st.toast(toast, icon=":material/check_circle:" if ok else ":material/error:",
                     duration="short" if ok else "long")
        if logro:
            with st.container(key="ht_logro"):  # su ícono entra después del aviso (styles.py)
                st.success(msg, title=logro, icon=":material/verified:")
        elif msg:
            # El key da el gancho de la animación de entrada (.st-key-ht_flash en styles.py): solo estos
            # avisos se animan, no los st.info fijos que se vuelven a dibujar en cada cambio de vista.
            with st.container(key="ht_flash"):
                getattr(st, tipo)(msg)


MESES = ["Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio", "Julio", "Agosto", "Septiembre", "Octubre",
         "Noviembre", "Diciembre"]


def rango_periodo(p: svc.PeriodoMes) -> str:
    """Fechas de un mes de las finanzas: '25 nov – 24 dic 2026' (con ambos años si cambia)."""
    def corta(d: date) -> str:
        return f"{d.day} {MESES[d.month - 1][:3].lower()}"

    anio_ini = f" {p.inicio.year}" if p.inicio.year != p.fin.year else ""
    return f"{corta(p.inicio)}{anio_ini} – {corta(p.fin)} {p.fin.year}"


def mes_corrido(p: svc.PeriodoMes) -> bool:
    """El mes de las finanzas no empieza el día 1: su nombre solo («Enero» el 27 de diciembre) confunde, así que
    se muestran primero las fechas."""
    return p.inicio.day != 1


def ajuste_inicio_mes(db, key: str) -> None:
    """Botón para elegir el día en que empieza el mes (Dashboard y Presupuestos), con vista previa de las fechas."""
    if en_lectura():
        return
    actual = svc.dia_inicio_mes(db, familia_id())
    with st.popover(":material/edit_calendar: Inicio del mes", help="Elige qué día empieza tu mes de gastos."):
        dia = st.selectbox("El mes empieza el día", range(1, 32), index=actual - 1, key=f"{key}_dia_{actual}",
                           format_func=lambda d: "1 (mes calendario)" if d == 1 else str(d))
        p = svc.periodo_de_fecha(reloj.hoy(), dia)
        st.markdown(f"Mes en curso: **{MESES[p.mes - 1]} {p.anio}** · {rango_periodo(p)}")
        if mes_corrido(p):
            st.caption("Lleva el nombre del mes en el que cae la mayor parte de sus días.")
        if dia > 28:
            st.caption("En los meses que no tienen ese día, empieza el último día del mes.")
        st.caption("Aplica a los totales del Dashboard, los presupuestos y el filtro por mes de Transacciones, "
                   "también en los meses anteriores. Tus movimientos no cambian.")
        if st.button("Guardar", type="primary", key=f"{key}_guardar", disabled=dia == actual):
            st.session_state["_inicio_mes_cambio"] = True  # Presupuestos vuelve al mes en curso
            if not ejecutar(svc.guardar_dia_inicio_mes, familia_id(), dia,
                            ok=f"Tu mes ahora empieza el día {dia}."):
                st.session_state.pop("_inicio_mes_cambio", None)


_RECARGAR = "_recargar_pagina"


def pedir_recarga() -> None:
    """`on_dismiss` de una ventana que se abre desde un fragmento y guarda sin cerrarse: al cerrarla con la X solo se
    ejecuta ese fragmento, que con `recargar_si_pedido()` recarga la página completa."""
    st.session_state[_RECARGAR] = True


def recargar_si_pedido() -> None:
    """Al comienzo del fragmento que abre una ventana con `on_dismiss=pedir_recarga`."""
    if st.session_state.pop(_RECARGAR, False):
        st.rerun()


def boton_ventana(etiqueta: str, abrir, *args, key: str, ancho: str = "stretch", derecha: bool = False,
                  en_solo_lectura: bool = False, **opciones) -> None:
    """Botón que abre una ventana con `abrir(*args)` sin recargar la página: va en su propio fragmento, así que al
    pulsarlo solo se ejecutan el botón y la ventana. `args` son los de la última carga de la página: valores simples
    (id, nombre) o datos ya cargados. `ancho="content"` para una fila horizontal; `derecha` lo alinea a la derecha.
    Con rol de solo lectura no se dibuja, salvo `en_solo_lectura` (lo que es de la persona y no de la familia)."""
    if en_lectura() and not en_solo_lectura:
        return
    with st.container(key=f"ht_frag_{key}", width=ancho):  # ht_frag_: sin él el fragmento se vería como una tarjeta
        _boton_ventana(etiqueta, abrir, args, derecha, {"key": key, **opciones})


@st.fragment
def _boton_ventana(etiqueta: str, abrir, args: tuple, derecha: bool, opciones: dict) -> None:
    recargar_si_pedido()  # por si la ventana guarda sin cerrarse (on_dismiss=pedir_recarga)
    if derecha:
        with st.container(horizontal=True, horizontal_alignment="right", gap="small", key=f"{opciones['key']}_der"):
            pulsado = st.button(etiqueta, **opciones)
    else:
        pulsado = st.button(etiqueta, **opciones)
    if pulsado:
        abrir(*args)


def ejecutar(fn, *args, ok: str | None = None, logro: str | None = None, **kwargs) -> bool:
    """Ejecuta un servicio en una sesión nueva; muestra errores de negocio y recarga si hubo éxito.
    `logro`: ver flash()."""
    with SessionLocal() as db:
        try:
            fn(db, *args, **kwargs)
        except svc.ServiceError as e:
            st.error(str(e))
            return False
    if ok:
        flash(ok, logro=logro)
    st.rerun()
    return True


def campos_nueva_clave() -> tuple[str, str]:
    """Campos de contraseña nueva y su repetición, para usar dentro de un st.form."""
    nueva = st.text_input("Nueva contraseña", type="password", autocomplete="new-password",
                          help=f"Mínimo {svc.CLAVE_MINIMA} caracteres.")
    return nueva, st.text_input("Repite la nueva contraseña", type="password", autocomplete="new-password")


def campos_codigo() -> tuple[str, str]:
    """Campos del código de recuperación y su repetición, para usar dentro de un st.form."""
    codigo = st.text_input("Nuevo código de recuperación", type="password", autocomplete="off",
                           help=f"Mínimo {svc.CODIGO_MINIMO} letras o números, distinto de tu contraseña. No importan "
                                "los espacios ni las mayúsculas.")
    return codigo, st.text_input("Repite el código", type="password", autocomplete="off")


def guardar_seguridad(usuario: int, actual: str, *, nueva: tuple[str, str] | None = None,
                      codigo: tuple[str, str] | None = None, ok: str) -> None:
    """Guarda lo escrito en `campos_nueva_clave()` y/o `campos_codigo()`."""
    if nueva and nueva[0] != nueva[1]:
        st.error("Las contraseñas nuevas no coinciden.")
    elif codigo and codigo[0] != codigo[1]:
        st.error("Los códigos no coinciden.")
    else:
        ejecutar(svc.actualizar_seguridad, usuario, actual, nueva=nueva[0] if nueva else None,
                 codigo=codigo[0] if codigo else None, ok=ok)


def form_crear_familia(clave: str, principal: bool = False) -> None:
    """Crea una familia del usuario activo y entra en ella."""
    with st.form(f"form_{clave}", border=False):
        nombre = st.text_input("Nombre de la familia", max_chars=100, placeholder="Ej: Casa de la playa")
        personal = st.checkbox("Personal (solo yo)", help="No admite más miembros. No se puede cambiar después.")
        zona = selector_pais(zona_activa() or reloj.ZONA_DEFECTO, f"{clave}_pais")
        if not st.form_submit_button("Crear familia", type="primary" if principal else "secondary",
                                     width="stretch" if principal else "content"):
            return
    with SessionLocal() as db:
        try:
            familia = svc.crear_familia(db, usuario_id(), nombre, personal, zona)
        except svc.ServiceError as e:
            st.error(str(e))
            return
    cambiar_familia(familia.FamiliaId)
    flash(f"Familia '{familia.FamiliaNombre}' creada. Ya estás en ella.")
    st.rerun()


def familias_archivadas(db) -> None:
    """Familias que el usuario archivó, para reactivarlas. No dibuja nada si no hay."""
    archivadas = svc.listar_familias(db, usuario_id(), archivadas=True)
    if not archivadas:
        return
    with st.container(border=True):
        st.markdown("#### :material/archive: Familias archivadas")
        for f in archivadas:
            with st.container(key=f"hog_row_arch_{f.familia_id}"):
                c = st.columns([4, 1.4], vertical_alignment="center")
            c[0].markdown(f"**{escape(f.nombre)}**", unsafe_allow_html=True)
            if c[1].button("Reactivar", key=f"hog_react_{f.familia_id}", width="stretch"):
                ejecutar(svc.reactivar_familia, usuario_id(), f.familia_id, ok=f"'{f.nombre}' está activa de nuevo.")


def panel_carga_masiva(db, *, clave: str, entidad: str, plantilla, analizar, importar, filas_vista_previa,
                       ayuda: str, en_ventana: bool = False, **kwargs_importar) -> None:
    """Expander para descargar una plantilla de Excel y cargarla diligenciada: vista previa, errores e importación.

    `plantilla()`, `analizar(db, familia_id, bytes)` e `importar(db, familia_id, bytes, **kwargs)` son
    servicios; `filas_vista_previa(validos)` arma las filas de la tabla de vista previa.
    `en_ventana=True`: sin expander, para dibujarlo dentro de un st.dialog que ya tiene su título.
    """
    marco = st.container() if en_ventana else st.expander(
        f":material/upload_file: Carga masiva de {entidad} desde plantilla", expanded=False)
    with marco:
        st.caption(ayuda)
        contenido, nombre_archivo = plantilla()
        # En una ventana, descargar no debe volver a ejecutarla.
        st.download_button(":material/download: Descargar plantilla (Excel)", contenido, file_name=nombre_archivo,
                           mime=svc.PLANTILLA_MIME, key=f"{clave}_plantilla",
                           on_click="ignore" if en_ventana else "rerun")
        version = st.session_state.get(f"{clave}_carga_v", 0)  # cambiarla vacía el cargador tras importar
        archivo = st.file_uploader("Plantilla diligenciada (Excel)", type=["xlsx", "csv"],
                                   key=f"{clave}_archivo_{version}",
                                   help="Se lee la hoja 'Datos'. También se aceptan plantillas CSV descargadas antes.")
        if archivo is None:
            return
        datos = archivo.getvalue()
        try:
            analisis = analizar(db, familia_id(), datos)
        except svc.ServiceError as e:
            st.error(str(e))
            return

        m = st.columns(3)
        m[0].metric("Listos para importar", len(analisis.validos))
        m[1].metric("Duplicados (se omiten)", len(analisis.duplicados))
        m[2].metric("Con errores (se omiten)", len(analisis.errores))
        if analisis.validos:
            st.markdown("**Vista previa de lo que se creará**")
            st.dataframe(filas_vista_previa(analisis.validos), hide_index=True, width="stretch")
        omitidas = sorted(
            [{"Fila": f, "Tipo": "Error", "Motivo": m} for f, m in analisis.errores]
            + [{"Fila": f, "Tipo": "Duplicado", "Motivo": m} for f, m in analisis.duplicados],
            key=lambda x: x["Fila"])
        if omitidas:
            st.markdown("**Filas que no se importarán** (número de fila en la hoja)")
            st.dataframe(omitidas, hide_index=True, width="stretch")
        if st.button(f":material/upload: Importar ({len(analisis.validos)})", type="primary", key=f"{clave}_importar",
                     disabled=not analisis.validos):
            with SessionLocal() as sesion:
                try:
                    res = importar(sesion, familia_id(), datos, **kwargs_importar)
                except svc.ServiceError as e:
                    st.error(str(e))
                    return
            st.session_state[f"{clave}_carga_v"] = version + 1
            omitidas_n = len(res.duplicados) + len(res.errores)
            flash(f"Importación completada · {entidad}: {plural(len(res.creados), 'nuevo')}."
                  + (f" {plural(omitidas_n, 'fila omitida', 'filas omitidas')} por duplicado o error." if omitidas_n else ""))
            st.rerun()


def nombre_frecuencia(codigo) -> str:
    return svc.FRECUENCIAS[codigo][0] if codigo in svc.FRECUENCIAS else "Sin frecuencia"


def etiqueta_articulo(a) -> str:
    return a.ArticuloNombre + ("" if a.ArticuloManejaInventario else " (sin inventario)")


def form_agregar_compra(key: str, articulos: list, pendientes: list) -> None:
    """Agrega manualmente un artículo a una lista pendiente (o a una nueva).

    Con un solo artículo en `articulos` no muestra el selector; con varios, permite filtrar los de compra manual.
    """
    nueva = 0  # opción "lista nueva"
    opciones_lista = [nueva] + [l.ListaCompraId for l in pendientes]
    nombres_lista = {l.ListaCompraId: l.ListaCompraNombre for l in pendientes}
    selector = len(articulos) > 1
    if selector:
        # Fuera del form para que el selector se filtre al cambiarlo.
        manuales = [a for a in articulos if not a.ArticuloManejaInventario]
        if st.toggle(f":material/shopping_cart: Solo artículos sin inventario ({len(manuales)})", value=bool(manuales),
                     key=f"solo_manual_{key}", disabled=not manuales,
                     help="Los que no llevan inventario: la app no sabe cuándo se acaban, así que se agregan a mano a la lista."):
            articulos = manuales
    with st.form(f"form_compra_{key}", clear_on_submit=True, border=False):
        if not selector:
            art = articulos[0]
            st.markdown(f"**Agregar {escape(art.ArticuloNombre)} a compras**")
        else:
            por_id = {a.ArticuloId: a for a in articulos}
            art = por_id[st.selectbox("Artículo", list(por_id), format_func=lambda i: etiqueta_articulo(por_id[i]))]
        c1, c2 = st.columns(2)
        cantidad = c1.number_input("Cantidad", min_value=0.0, value=1.0, step=1.0, format="%.2f")
        if not selector:
            unidad = c2.text_input(
                "Unidad", value=svc.unidad_compra_articulo(art), disabled=bool(art.ArticuloManejaInventario),
                help="Los artículos con inventario se compran en su unidad de stock." if art.ArticuloManejaInventario
                else None)
        else:
            unidad = c2.text_input("Unidad", placeholder="Por defecto: unidad de compra",
                                   help="Solo aplica a artículos sin inventario; los que manejan inventario "
                                        "usan su unidad de stock.")
        precio = st.number_input("Precio por unidad (opcional)", min_value=0.0, step=100.0,
                                 help="Si lo dejas en 0 y el artículo maneja inventario, usa su precio de referencia.")
        lista_id = st.selectbox(
            "Lista", opciones_lista, index=1 if pendientes else 0,
            format_func=lambda i: "Nueva lista" if i == nueva else f"{nombres_lista[i]} (#{i})")
        if st.form_submit_button("Agregar a la lista", type="primary"):
            ejecutar(svc.agregar_item_lista, familia_id(), art.ArticuloId, cantidad,
                     lista_id=None if lista_id == nueva else lista_id, unidad=unidad,
                     precio=precio or None, usuario_id=usuario_id(),
                     ok=f"'{art.ArticuloNombre}' agregado a la lista de compras.")
