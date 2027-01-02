"""Vista: Planificador de Menú."""
import calendar
from datetime import date, timedelta
from html import escape

import streamlit as st

import reloj
import services as svc
import styles  # Sistema de Diseño Paper Card (el CSS se inyecta desde app.py)
from database import SessionLocal
from views.common import (boton_ventana, color_ui, ejecutar, en_lectura, familia_id, flash, icono_html, mostrar_flash, num, plural,
                          usuario_id)
from views.sesion import sesion_ventana

DIAS = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"]
ICONO_MOMENTO = {"D": "coffee", "A": "lunch_dining", "C": "dinner_dining", "S": "nutrition"}


def fecha_larga(d: date) -> str:
    return f"{DIAS[d.weekday()]} {d.strftime('%d/%m/%Y')}"


def preparar_comida(menu_dia_id: int, nombre: str) -> None:
    """Llama a preparar_menu_dia y deja un resumen del descuento como mensaje flash."""
    with SessionLocal() as db:
        try:
            descuentos = svc.preparar_menu_dia(db, menu_dia_id, familia_id=familia_id())
        except svc.ServiceError as e:
            st.error(str(e))
            return
    lineas = []
    for d in descuentos:
        if d.maneja_inventario:
            txt = f"- **{d.articulo_nombre}**: −{svc.fmt_cantidad(d.stock_anterior - d.stock_nuevo)} (stock {svc.fmt_cantidad(d.stock_anterior)} → {svc.fmt_cantidad(d.stock_nuevo)})"
            if d.faltante > 0:
                txt += f" :material/warning: faltaron {svc.fmt_cantidad(d.faltante)}"
        else:
            txt = f"- {d.articulo_nombre}: {svc.fmt_cantidad(d.cantidad_necesaria)} (:material/shopping_cart: sin inventario, no se descuenta)"
        lineas.append(txt)
    flash(f"'{nombre}' marcada como preparada.\n\n" + ("\n".join(lineas) or "_La receta no tiene ingredientes._"))
    st.rerun()


def desmarcar_comida(menu_dia_id: int, nombre: str) -> None:
    """Llama a desmarcar_preparado_menu_dia y deja un resumen de la reposición como mensaje flash."""
    with SessionLocal() as db:
        try:
            reposiciones = svc.desmarcar_preparado_menu_dia(db, menu_dia_id, familia_id=familia_id())
        except svc.ServiceError as e:
            st.error(str(e))
            return
    lineas = [
        f"- **{d.articulo_nombre}**: +{svc.fmt_cantidad(d.cantidad_necesaria)} (stock {svc.fmt_cantidad(d.stock_anterior)} → {svc.fmt_cantidad(d.stock_nuevo)})"
        for d in reposiciones if d.maneja_inventario and d.cantidad_necesaria > 0
    ]
    flash(f"'{nombre}' vuelve a estar pendiente.\n\n"
          + ("\n".join(lineas) or "_No había stock que reponer._"))
    st.rerun()


MESES = ["Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio", "Julio", "Agosto", "Septiembre",
         "Octubre", "Noviembre", "Diciembre"]


def fecha_corta(d: date) -> str:
    return f"{DIAS[d.weekday()][:3]} {d.strftime('%d/%m/%Y')}"


def calendario_multiple(key: str, mes_inicial: date) -> set[date]:
    """Calendario mensual donde cada clic marca/desmarca un día. Devuelve el conjunto seleccionado.

    La selección vive en `st.session_state[f"{key}_sel"]` y se conserva al cambiar de mes.
    """
    k_sel, k_mes = f"{key}_sel", f"{key}_mes"
    sel: set[date] = st.session_state.setdefault(k_sel, set())
    mes: date = st.session_state.setdefault(k_mes, mes_inicial.replace(day=1))

    def mover(delta: int) -> None:
        m = st.session_state[k_mes]
        total = m.year * 12 + m.month - 1 + delta
        st.session_state[k_mes] = date(total // 12, total % 12 + 1, 1)

    def alternar(d: date) -> None:
        s = st.session_state[k_sel]
        s.discard(d) if d in s else s.add(d)

    # _nav: en el teléfono las flechas son angostas y el mes cabe en una línea (ver styles.py).
    with st.container(key=f"{key}_nav"):
        nav = st.columns([1, 5, 1], vertical_alignment="center")
    nav[0].button(":material/chevron_left:", key=f"{key}_prev", on_click=mover, args=(-1,), width="stretch",
                  help="Mes anterior")
    nav[1].markdown(f"<div style='text-align:center;font-weight:600'>{MESES[mes.month - 1]} {mes.year}</div>",
                    unsafe_allow_html=True)
    nav[2].button(":material/chevron_right:", key=f"{key}_next", on_click=mover, args=(1,), width="stretch",
                  help="Mes siguiente")

    cab = st.columns(7)
    for col, nombre in zip(cab, DIAS):
        col.markdown(f"<div style='text-align:center;font-size:.75rem;font-weight:700;"
                     f"color:{styles.SUBTITULO}'>{nombre[:2]}</div>", unsafe_allow_html=True)
    hoy = reloj.hoy()
    for semana in calendar.Calendar(firstweekday=0).monthdatescalendar(mes.year, mes.month):
        cols = st.columns(7)
        for col, d in zip(cols, semana):
            if d.month != mes.month:
                continue
            col.button(f"{d.day}" + (" •" if d == hoy else ""), key=f"{key}_d_{d.isoformat()}",
                       type="primary" if d in sel else "secondary", width="stretch",
                       on_click=alternar, args=(d,), help="Hoy" if d == hoy else None)

    if sel:
        with st.container(key=f"{key}_pie"):
            pie = st.columns([3, 1], vertical_alignment="center")
        pie[0].caption(f"**{plural(len(sel), 'día seleccionado', 'días seleccionados')}:** " + ", ".join(fecha_corta(d) for d in sorted(sel)))
        pie[1].button("Limpiar", key=f"{key}_limpiar", on_click=sel.clear, width="stretch")
    else:
        st.caption("Pulsa uno o varios días. Puedes cambiar de mes y seguir eligiendo.")
    return sel


PENDIENTE_MENU = "menu_pendiente"


def confirmar_asignacion(sol: dict, desde: date, hasta: date) -> None:
    """Pide confirmación cuando hay fechas pasadas o el momento ya está ocupado en algún día."""
    momento = svc.MOMENTOS.get(sol["momento"], sol["momento"])
    conflictivos = set(sol["pasados"]) | {f for f, _ in sol["repetidos"]}
    libres = [d for d in sol["dias"] if d not in conflictivos]
    with st.container(border=True):
        st.markdown(f"#### :material/warning: Confirma antes de agregar **{escape(sol['receta_nombre'])}** ({momento})",
                    unsafe_allow_html=True)
        if sol["pasados"]:
            st.warning(":material/calendar_month: **Fechas anteriores a hoy:** " + ", ".join(fecha_corta(d) for d in sol["pasados"])
                       + ". ¿Seguro que quieres planificar comidas en el pasado?")
        if sol["repetidos"]:
            st.warning(f":material/restaurant: **Ya hay {momento.lower()} planificado ese día:** "
                       + ", ".join(f"{fecha_corta(f)} ({r})" for f, r in sol["repetidos"])
                       + f". Quedarían dos o más comidas de {momento.lower()} el mismo día.")
        datos = {k: sol[k] for k in ("receta_id", "receta_nombre", "momento", "comensales", "nota")}
        with st.container(key="menu_conf_par2_botones"):
            b = st.columns(3)
        if b[0].button(f"Sí, agregar a {plural(len(sol['dias']), 'día')}", type="primary",
                       width="stretch", key="menu_conf_si"):
            st.session_state.pop(PENDIENTE_MENU, None)
            asignar_receta(**datos, dias=sol["dias"], desde=desde, hasta=hasta)
        if libres and b[1].button(f"Solo {plural(len(libres), 'día libre', 'días libres')}", width="stretch",
                                  key="menu_conf_libres", help="Agrega solo a los días sin aviso"):
            st.session_state.pop(PENDIENTE_MENU, None)
            asignar_receta(**datos, dias=libres, desde=desde, hasta=hasta)
        if b[2].button("Cancelar", width="stretch", key="menu_conf_no"):
            st.session_state.pop(PENDIENTE_MENU, None)
            st.rerun(scope="fragment")


def asignar_receta(receta_id: int, receta_nombre: str, dias, momento: str, comensales: int,
                   nota: str, desde: date, hasta: date) -> None:
    """Crea la receta en todos los días elegidos; si sale bien limpia la selección del calendario."""
    elegidas = sorted(dias)
    with SessionLocal() as db:
        try:
            svc.crear_menu_dias(db, familia_id(), receta_id, elegidas, momento,
                                comensales=comensales, nota=nota, usuario_id=usuario_id())
        except svc.ServiceError as e:
            st.error(str(e))
            return
    st.session_state.get("menu_cal_sel", set()).clear()
    fuera = [d for d in elegidas if not desde <= d <= hasta]
    msg = f"'{receta_nombre}' agregada a {plural(len(elegidas), 'día')}: " + ", ".join(fecha_corta(d) for d in elegidas) + "."
    if fuera:
        msg += (f"\n\n{len(fuera)} de ellos están fuera del rango que estás viendo; "
                "cambia el rango de fechas para verlos.")
    flash(msg)
    st.rerun()


TODOS_MOMENTOS = "*"


def nombre_momento(codigo: str) -> str:
    return "Todos los momentos" if codigo == TODOS_MOMENTOS else svc.MOMENTOS.get(codigo, codigo)


def texto_rango(d: date, h: date) -> str:
    dias = (h - d).days + 1
    return f"{fecha_corta(d)} – {fecha_corta(h)} ({dias} día{'s' if dias != 1 else ''})"


def leer_rango(valor) -> tuple[date, date] | None:
    """Un st.date_input de rango devuelve 1 fecha mientras el usuario aún no elige la segunda."""
    if isinstance(valor, (tuple, list)) and len(valor) == 2:
        return valor[0], valor[1]
    return None


def detalle_comidas(pares) -> str:
    return ", ".join(f"{fecha_corta(f)[:9]} {svc.MOMENTOS.get(m.MenuMomento, m.MenuMomento).lower()}: "
                     f"{m.receta.RecetaNombre}" for m, f in pares)


def copiar_rango(db, hoy: date, desde: date, hasta: date) -> None:
    """Copia un momento (o todos) de un rango de fechas a otro rango con la misma cantidad de días."""
    st.caption("Cada comida se copia al día equivalente del destino (1.er día del origen → 1.er día del destino, "
               "y así), con su momento, receta, comensales y nota, y queda pendiente de preparar. "
               "Para copiar una semana, elige de lunes a domingo en ambos rangos.")
    largo = (hasta - desde).days + 1
    with st.container(key="menu_copia"):
        c = st.columns([2, 2, 1])
    origen = leer_rango(c[0].date_input("Rango de origen", value=(desde, hasta), format="DD/MM/YYYY",
                                        key="copia_origen"))
    destino = leer_rango(c[1].date_input("Rango de destino",
                                         value=(desde + timedelta(days=largo), hasta + timedelta(days=largo)),
                                         format="DD/MM/YYYY", key="copia_destino"))
    momento = c[2].selectbox("Momento", [TODOS_MOMENTOS, *svc.MOMENTOS], format_func=nombre_momento,
                             key="copia_momento")
    omitir = st.checkbox("No copiar a los días cuyo momento ya tiene una comida en el destino",
                         value=True, key="copia_omitir",
                         help="Desmárcalo si quieres que se agreguen aunque queden dos comidas en el mismo momento.")
    if not origen or not destino:
        st.info("Elige la fecha inicial y la final de ambos rangos.")
        return
    try:
        plan = svc.planificar_copia_rango(db, familia_id(), *origen, *destino,
                                          momento=None if momento == TODOS_MOMENTOS else momento,
                                          omitir_ocupados=omitir)
    except svc.ServiceError as e:
        st.error(str(e))
        return

    st.markdown(f"**Origen:** {texto_rango(plan.origen_desde, plan.origen_hasta)}  \n"
                f"**Destino:** {texto_rango(plan.destino_desde, plan.destino_hasta)}")
    if not plan.mismo_dia_semana:
        st.caption(f"ℹ️ El origen empieza en {DIAS[plan.origen_desde.weekday()].lower()} y el destino en "
                   f"{DIAS[plan.destino_desde.weekday()].lower()}: las comidas cambiarán de día de la semana.")
    if not plan.nuevas and not plan.omitidas:
        st.info(f"El rango de origen no tiene comidas de {nombre_momento(momento).lower()}.")
        return
    if plan.nuevas:
        st.caption(f"**Se {'copiará' if len(plan.nuevas) == 1 else 'copiarán'} {plural(len(plan.nuevas), 'comida')}:** {detalle_comidas(plan.nuevas)}")
    if plan.omitidas:
        st.caption(f"**Se omitirán {len(plan.omitidas)} (momento ya ocupado):** {detalle_comidas(plan.omitidas)}")
    if not plan.nuevas:
        st.info("Todas las comidas de origen caen en momentos ya ocupados en el destino.")
        return

    pasadas = sorted({f for _, f in plan.nuevas if f < hoy})
    confirmado = True
    if pasadas:
        st.warning(":material/calendar_month: El rango de destino tiene fechas anteriores a hoy: "
                   + ", ".join(fecha_corta(d) for d in pasadas) + ".")
        confirmado = st.checkbox("Sí, copiar también a esas fechas pasadas", key="copia_pasadas")
    if st.button(f":material/content_copy: Copiar {plural(len(plan.nuevas), 'comida')}", type="primary", disabled=not confirmado,
                 key="copia_btn"):
        ejecutar(svc.copiar_menu_rango, familia_id(), *origen, *destino,
                 momento=None if momento == TODOS_MOMENTOS else momento, omitir_ocupados=omitir,
                 usuario_id=usuario_id(),
                 ok=f"Se {'copió' if len(plan.nuevas) == 1 else 'copiaron'} {plural(len(plan.nuevas), 'comida')} a {texto_rango(*destino)}. "
                    "Si no las ves, ajusta el rango de fechas del planificador.")


def eliminar_rango(db, desde: date, hasta: date) -> None:
    """Elimina un momento (o todas las comidas) en un rango de fechas, con confirmación."""
    c = st.columns([3, 2])
    rango = leer_rango(c[0].date_input("Rango a limpiar", value=(desde, hasta), format="DD/MM/YYYY",
                                       key="elim_rango"))
    momento = c[1].selectbox("Momento", [*svc.MOMENTOS, TODOS_MOMENTOS], format_func=nombre_momento,
                             key="elim_momento")
    if not rango:
        st.info("Elige la fecha inicial y la final del rango.")
        return
    try:
        comidas = svc.comidas_en_rango(db, familia_id(), *rango, None if momento == TODOS_MOMENTOS else momento)
    except svc.ServiceError as e:
        st.error(str(e))
        return
    if not comidas:
        st.info(f"No hay comidas de {nombre_momento(momento).lower()} entre {texto_rango(*rango)}.")
        return
    st.caption(f"**Se {'eliminará' if len(comidas) == 1 else 'eliminarán'} {plural(len(comidas), 'comida')}:** "
               + detalle_comidas([(m, m.MenuDiaFecha) for m in comidas]))
    preparadas = sum(1 for m in comidas if m.MenuDiaPreparado)
    if preparadas:
        st.warning(f"{preparadas} de ellas ya están preparadas: el stock que se descontó no se repone.")
    confirmado = st.checkbox(f"Sí, eliminar {'esta comida' if len(comidas) == 1 else f'estas {len(comidas)} comidas'}", key="elim_confirmar")
    if st.button(f":material/delete: Eliminar {plural(len(comidas), 'comida')}", type="primary", disabled=not confirmado,
                 key="elim_btn"):
        ejecutar(svc.eliminar_comidas_rango, familia_id(), *rango, None if momento == TODOS_MOMENTOS else momento,
                 ok=f"Se {'eliminó' if len(comidas) == 1 else 'eliminaron'} {plural(len(comidas), 'comida')} de {nombre_momento(momento).lower()} "
                    f"entre {texto_rango(*rango)}.")


def tarjeta_comida(m) -> str:
    r = m.receta
    color = escape(color_ui(r.RecetaColorUI))
    estado = "Preparada" if m.MenuDiaPreparado else "Pendiente"
    nota = f" · <i>{escape(m.MenuDiaNota)}</i>" if m.MenuDiaNota else ""
    opacidad = "opacity:.65;" if m.MenuDiaPreparado else ""
    return f"""
    <div style="border-left:8px solid {color};border-radius:10px;padding:8px 12px;
                background:{color}14;{opacidad}">
      <b>{icono_html(ICONO_MOMENTO.get(m.MenuMomento, 'restaurant'))} {svc.MOMENTOS.get(m.MenuMomento, m.MenuMomento)}</b>
      — {escape(r.RecetaNombre)}<br>
      <small>{icono_html('group')} {plural(m.MenuComensales, 'comensal', 'comensales')} · base {r.RecetaPorcionesBase} porc. · {estado}{nota}</small>
    </div>"""


MOMENTOS_GRILLA = ["D", "A", "C"]  # el snack solo aparece si hay alguno en el rango


@st.fragment
def grilla_semana(dias: list[date], hoy: date, comidas: list[tuple]) -> None:
    """Días × momentos. Cada comida es un botón que abre su ventana (preparar, editar o quitar): por eso no se repiten
    en una lista debajo. Es un fragmento: al pulsar una no se recarga la página.
    `comidas`: (id, fecha, momento, receta, color, comensales, preparada, nota).

    Se dibuja por columnas, una por día, y styles.py las alinea en filas; en el teléfono cada día queda como un bloque
    con sus comidas. Para que cuadre, cada columna lleva siempre el encabezado y un solo elemento por momento."""
    momentos = MOMENTOS_GRILLA + (["S"] if any(m[2] == "S" for m in comidas) else [])
    elegida = None
    with st.container(key=f"menu_grilla_{len(momentos)}"):
        cols = st.columns([1] * (len(dias) + 1), gap="small")
        cols[0].markdown("<div class='ht-ini-th'>&nbsp;</div>", unsafe_allow_html=True)
        for mo in momentos:
            cols[0].markdown(f"<div class='ht-ini-momento'>{icono_html(ICONO_MOMENTO.get(mo, 'restaurant'))} "
                             f"{escape(svc.MOMENTOS.get(mo, mo))}</div>", unsafe_allow_html=True)
        for col, d in zip(cols[1:], dias):
            del_dia = [m for m in comidas if m[1] == d]
            libre = "" if del_dia else "<span class='ht-dia-libre'>Sin comidas</span>"
            col.markdown(f"<div class='ht-ini-th{' ht-hoy' if d == hoy else ''}'>{DIAS[d.weekday()][:3]} {d.day}"
                         f"{libre}</div>", unsafe_allow_html=True)
            for mo in momentos:
                del_momento = [m for m in del_dia if m[2] == mo]
                if not del_momento:
                    col.markdown("<div class='ht-ini-vacio'>—</div>", unsafe_allow_html=True)
                    continue
                with col.container(key=f"menu_cel_{mo}_{d.isoformat()}"):
                    for k, _, _, receta, _, comensales, preparada, nota in del_momento:
                        ayuda = (f"{receta} · {plural(comensales, 'comensal', 'comensales')}"
                                 + (" · preparada" if preparada else "") + (f" · {nota}" if nota else ""))
                        with st.container(key=f"menu_{'hecha' if preparada else 'comida'}_{k}"):
                            if st.button(receta + (" :material/sticky_note_2:" if nota else ""), key=f"menu_com_b_{k}",
                                         type="tertiary", width="stretch", help=ayuda):
                                elegida = k
    st.html("<style>" + "".join(
        f".st-key-menu_{'hecha' if m[6] else 'comida'}_{m[0]} button{{border-left-color:{escape(m[4])} !important}}"
        for m in comidas) + "</style>")
    if elegida is not None:
        ventana_comida(elegida)


# Ventanas corredizas (como en Artículos y Despensa y el Recetario): st.dialog con position="right", panel a
# todo el alto que entra desde la derecha. Leen con `sesion_ventana()` porque se vuelven a ejecutar solas
# al cambiar sus campos; al guardar, ejecutar() / asignar_receta() recargan la página y la ventana se cierra.
# styles.py les pone fondo blanco por el contenedor st-key-menu_drawer_*.

@st.dialog("Asignar receta", width="medium", position="right", icon=":material/add:")
def ventana_asignar(desde: date, hasta: date) -> None:
    hoy = reloj.hoy()
    with st.container(key="menu_drawer_asignar"), sesion_ventana() as db:
        por_nombre = {r.RecetaNombre: r for r in svc.listar_recetas(db, familia_id(), con_ingredientes=False)}
        # El contenedor con key mantiene las 7 columnas del calendario en el móvil (ver styles.py).
        with st.container(key="menu_cal_grid"):
            st.markdown("**Días en los que se agrega**")
            dias = calendario_multiple("menu_cal", desde)
        with st.form("form_menu", clear_on_submit=True, border=False):
            receta_nombre = st.selectbox("Receta", list(por_nombre))
            with st.container(key="menu_asig_par2_momento"):
                c = st.columns(2)
            momento = c[0].selectbox("Momento", list(svc.MOMENTOS), format_func=svc.MOMENTOS.get, index=1)
            comensales = c[1].number_input("Comensales", min_value=1, value=2, step=1)
            nota = st.text_input("Nota", placeholder="Opcional")
            etiqueta = f"Agregar a {plural(len(dias), 'día')}" if dias else "Agregar al menú"
            if st.form_submit_button(etiqueta, type="primary", width="stretch"):
                solicitud = dict(receta_id=por_nombre[receta_nombre].RecetaId, receta_nombre=receta_nombre,
                                 dias=sorted(dias), momento=momento, comensales=comensales, nota=nota)
                pasados = [d for d in solicitud["dias"] if d < hoy]
                repetidos = svc.comidas_en_momento(db, familia_id(), solicitud["dias"], momento) if dias else []
                if pasados or repetidos:
                    solicitud["pasados"] = pasados
                    solicitud["repetidos"] = [(m.MenuDiaFecha, m.receta.RecetaNombre) for m in repetidos]
                    st.session_state[PENDIENTE_MENU] = solicitud
                    st.rerun(scope="fragment")
                asignar_receta(**solicitud, desde=desde, hasta=hasta)
    if PENDIENTE_MENU in st.session_state:
        confirmar_asignacion(st.session_state[PENDIENTE_MENU], desde, hasta)


@st.dialog("Copiar comidas a otro rango", width="medium", position="right", icon=":material/content_copy:")
def ventana_copiar(desde: date, hasta: date) -> None:
    with st.container(key="menu_drawer_copiar"), sesion_ventana() as db:
        copiar_rango(db, reloj.hoy(), desde, hasta)


@st.dialog("Eliminar comidas de un rango", width="medium", position="right", icon=":material/delete:")
def ventana_eliminar(desde: date, hasta: date) -> None:
    with st.container(key="menu_drawer_eliminar"), sesion_ventana() as db:
        eliminar_rango(db, desde, hasta)


@st.dialog("Comida del menú", width="medium", position="right", icon=":material/restaurant:")
def ventana_comida(menu_dia_id: int) -> None:
    """Todo lo de una comida: marcarla como preparada (o desmarcarla), editarla y quitarla. Con rol de solo lectura,
    solo su detalle."""
    with st.container(key="menu_drawer_editar"), sesion_ventana() as db:
        try:
            m = svc.obtener_menu_dia(db, familia_id(), menu_dia_id)
        except svc.ServiceError as e:
            st.error(str(e))
            return
        st.markdown(f"**{fecha_larga(m.MenuDiaFecha)}**")
        st.markdown(tarjeta_comida(m), unsafe_allow_html=True)
        if en_lectura():
            return
        k, nombre = m.MenuDiaId, m.receta.RecetaNombre
        if m.MenuDiaPreparado:
            st.caption("Para editarla, primero desmárcala: vuelve a pendiente y se repone al stock lo que se descontó.")
            if st.button(":material/undo: Desmarcar y reponer stock", key=f"unprep_v_{k}", width="stretch"):
                desmarcar_comida(k, nombre)
        else:
            if st.button(":material/check_circle: Marcar como preparada", key=f"prep_v_{k}", width="stretch",
                         help="Descuenta del stock los ingredientes de la receta para esos comensales"):
                preparar_comida(k, nombre)
            st.markdown("#### Editar")
            form_editar_comida(m, {r.RecetaNombre: r for r in
                                   svc.listar_recetas(db, familia_id(), con_ingredientes=False)})
        quitar_comida(m, "v")


def form_editar_comida(m, por_nombre: dict) -> None:
    k = m.MenuDiaId
    with st.form(f"form_edit_menu_{k}", border=False):
        nueva_receta = st.selectbox("Receta", list(por_nombre),
                                    index=list(por_nombre).index(m.receta.RecetaNombre)
                                    if m.receta.RecetaNombre in por_nombre else 0)
        c = st.columns(3)
        nueva_fecha = c[0].date_input("Fecha", value=m.MenuDiaFecha, format="DD/MM/YYYY")
        nuevo_momento = c[1].selectbox("Momento", list(svc.MOMENTOS), format_func=svc.MOMENTOS.get,
                                       index=list(svc.MOMENTOS).index(m.MenuMomento))
        nuevos_com = c[2].number_input("Comensales", min_value=1, value=int(m.MenuComensales), step=1)
        nueva_nota = st.text_input("Nota", value=m.MenuDiaNota or "", placeholder="Opcional")
        if st.form_submit_button("Guardar cambios", type="primary"):
            ejecutar(svc.actualizar_menu_dia, familia_id(), k,
                     receta_id=por_nombre[nueva_receta].RecetaId, fecha=nueva_fecha,
                     momento=nuevo_momento, comensales=nuevos_com, nota=nueva_nota,
                     ok="Comida actualizada.")


RANGO_VENTANAS = "menu_rango_ventanas"  # (desde, hasta) que se está viendo; falta si no se puede abrir una ventana


@st.fragment
def encabezado_menu() -> None:
    """Título a la izquierda y, a la derecha, "Asignar receta", "Copiar" y "Eliminar", que abren su ventana para el
    rango que se está viendo (RANGO_VENTANAS: se dibuja antes que el selector de fechas, así que lo lee al pulsar)."""
    with st.container(key="menu_encabezado"):
        c = st.columns([3, 2], vertical_alignment="center")
    with c[0]:
        styles.render_page_header("Planificador de Menú", "Asigna recetas a los días y marca lo que ya preparaste")
    if en_lectura():
        return
    with c[1], st.container(horizontal=True, horizontal_alignment="right", gap="small"):
        asignar = st.button(":material/add: Asignar receta", type="primary", key="menu_btn_asignar",
                            help="Agregar una receta a uno o varios días")
        copiar = st.button(":material/content_copy: Copiar", key="menu_btn_copiar",
                           help="Copiar las comidas de un rango de fechas a otro")
        eliminar = st.button(":material/delete: Eliminar", key="menu_btn_eliminar",
                             help="Eliminar las comidas de un rango de fechas")
    rango = st.session_state.get(RANGO_VENTANAS)
    if rango is None:  # rango incompleto o sin recetas: la página ya dice qué falta
        return
    if asignar:
        st.session_state.pop(PENDIENTE_MENU, None)  # una confirmación que quedó sin responder
        ventana_asignar(*rango)
    elif copiar:
        ventana_copiar(*rango)
    elif eliminar:
        ventana_eliminar(*rango)


CLAVE_RANGO = "menu_rango_vista"


def mover_rango(dias: int | None) -> None:
    """Callback de las flechas de la vista de la semana: corre el rango `dias` días conservando su largo;
    con None lo lleva a empezar hoy. Corre antes de dibujar, así que puede cambiar el valor del date_input."""
    rango = st.session_state.get(CLAVE_RANGO) or ()
    if not isinstance(rango, (tuple, list)):
        rango = (rango,)
    desde = rango[0] if rango else reloj.hoy()
    largo = (rango[1] - desde) if len(rango) == 2 else timedelta(days=6)
    desde = reloj.hoy() if dias is None else desde + timedelta(days=dias)
    st.session_state[CLAVE_RANGO] = (desde, desde + largo)


def render(db) -> None:
    st.session_state.pop(RANGO_VENTANAS, None)
    with st.container(key="ht_frag_encabezado_menu"):
        encabezado_menu()
    mostrar_flash()

    hoy = reloj.hoy()
    # Sin value=: el rango vive en session_state para que las flechas de la vista de la semana lo muevan.
    if CLAVE_RANGO not in st.session_state:
        st.session_state[CLAVE_RANGO] = (hoy, hoy + timedelta(days=6))
    with st.container(border=True), st.container(key="menu_rango"):
        rango = st.date_input("Días que se muestran", format="DD/MM/YYYY", key=CLAVE_RANGO,
                              help="Solo cambia lo que ves abajo."
                                   + ("" if en_lectura() else " Para agregar comidas usa :material/add: Asignar receta, "
                                                              "arriba."))
    if not isinstance(rango, (tuple, list)) or len(rango) != 2:
        st.info("Selecciona la fecha inicial y la final del rango.")
        return
    desde, hasta = rango

    try:
        menu = svc.listar_menu(db, familia_id(), desde, hasta)
    except svc.ServiceError as e:
        st.error(str(e))
        return
    if not menu and not svc.hay_recetas(db, familia_id()):  # con comidas en el rango ya se sabe que hay recetas
        st.info("Aún no hay recetas ni comidas planificadas." if en_lectura() else
                "Primero crea recetas en el :material/menu_book: Recetario.")
        return

    st.session_state[RANGO_VENTANAS] = (desde, hasta)

    pendientes = sum(1 for m in menu if not m.MenuDiaPreparado)
    st.caption(f"{plural(len(menu), 'comida planificada', 'comidas planificadas')} · {plural(pendientes, 'pendiente')} de preparar.")

    if (hasta - desde).days < 14:
        with st.container(border=True):
            with st.container(key="menu_semana"):
                c = st.columns([3, 2], vertical_alignment="center")
                c[0].markdown("#### :material/calendar_month: Vista de la semana")
                with c[1], st.container(horizontal=True, horizontal_alignment="right", gap="small"):
                    st.button(":material/chevron_left:", key="menu_sem_ant", help="Semana anterior",
                              on_click=mover_rango, args=(-7,))
                    st.button(":material/today: Hoy", key="menu_sem_hoy", help="Volver a la semana que empieza hoy",
                              on_click=mover_rango, args=(None,), disabled=desde == hoy)
                    st.button(":material/chevron_right:", key="menu_sem_sig", help="Semana siguiente",
                              on_click=mover_rango, args=(7,))
            if menu:
                st.caption("Toca una comida para ver su detalle." if en_lectura() else
                           "Toca una comida para marcarla como preparada, editarla o quitarla.")
            with st.container(key="ht_frag_menu_grilla"):
                grilla_semana([desde + timedelta(days=i) for i in range((hasta - desde).days + 1)], hoy,
                              [(m.MenuDiaId, m.MenuDiaFecha, m.MenuMomento, m.receta.RecetaNombre,
                                color_ui(m.receta.RecetaColorUI), m.MenuComensales, bool(m.MenuDiaPreparado),
                                m.MenuDiaNota) for m in menu])
        return

    # Un rango largo no cabe en la grilla: una tarjeta por día.
    por_dia: dict[date, list] = {}
    for m in menu:
        por_dia.setdefault(m.MenuDiaFecha, []).append(m)
    dia = desde
    while dia <= hasta:
        with st.container(border=True):
            dia_menu(dia, hoy, por_dia.get(dia, []))
        dia += timedelta(days=1)


def dia_menu(dia: date, hoy: date, comidas: list) -> None:
    """Tarjeta de un día del planificador con sus comidas y acciones."""
    with st.container(key=f"menu_dia_{dia.isoformat()}"):
        st.subheader((":material/today: " if dia == hoy else "") + fecha_larga(dia))
    if not comidas:
        st.caption("Sin comidas planificadas.")
    for m in comidas:
        k = m.MenuDiaId
        # El contenedor con key reacomoda la fila en móvil: acciones en una sola línea (ver styles.py).
        with st.container(key=f"menu_row_{k}"):
            fila_comida(m, k)


def fila_comida(m, k: int) -> None:
    """Una comida del día: tarjeta, Preparada/Desmarcar, Editar (abre su ventana) y Quitar."""
    if en_lectura():
        st.markdown(tarjeta_comida(m), unsafe_allow_html=True)
        return
    c = st.columns([5, 2, 1.5, 1.5], vertical_alignment="center")
    c[0].markdown(tarjeta_comida(m), unsafe_allow_html=True)
    if not m.MenuDiaPreparado:
        if c[1].button(":material/check_circle: Preparada", key=f"prep_{k}",
                       width="stretch",
                       help="Marca la comida como preparada y descuenta del stock los ingredientes "
                            "proporcionales a los comensales"):
            preparar_comida(k, m.receta.RecetaNombre)
    else:
        with c[1].popover(":material/undo: Desmarcar", width="stretch",
                          help="Por si la marcaste por error: vuelve a pendiente y repone el stock"):
            st.write(f"¿Volver **{m.receta.RecetaNombre}** a pendiente?")
            st.caption("Se repone al stock lo que se descontó al prepararla.")
            if st.button("Desmarcar y reponer stock", key=f"unprep_{k}", type="primary"):
                desmarcar_comida(k, m.receta.RecetaNombre)
    with c[2]:
        boton_ventana(":material/edit: Editar", ventana_comida, k, key=f"edit_menu_{k}", width="stretch",
                      help="Ya preparada: desmárcala para editarla" if m.MenuDiaPreparado
                      else f"Editar {m.receta.RecetaNombre}", disabled=bool(m.MenuDiaPreparado))
    with c[3]:
        quitar_comida(m)


def quitar_comida(m, sufijo: str = "") -> None:
    """Botón «Quitar» con su confirmación. `sufijo` distingue el de la ventana del de la fila."""
    k = m.MenuDiaId
    with st.popover(":material/delete: Quitar", width="stretch", help=f"Quitar {m.receta.RecetaNombre} del menú",
                    key=f"quitar_menu{sufijo}_{k}"):
        st.write(f"¿Quitar **{m.receta.RecetaNombre}** del menú?")
        if m.MenuDiaPreparado:
            st.caption("Ya fue preparada: el stock descontado no se repone.")
        if st.button(":material/delete: Quitar", key=f"del_menu{sufijo}_{k}", type="primary"):
            ejecutar(svc.eliminar_menu_dia, familia_id(), k, ok="Comida quitada del menú.")
