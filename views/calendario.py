"""Vista: Calendario del hogar (notas y eventos por día) y su resumen para el Dashboard."""
import calendar
from datetime import date, time
from html import escape

import streamlit as st

import services as svc
import styles  # Sistema de Diseño Paper Card (el CSS se inyecta desde app.py)
from database import SessionLocal
from views.common import (MESES, ejecutar, familia_id, flash, icono_html, mostrar_flash, plural, solo_lectura,
                          usuario_id)

DIAS = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"]
ICONO_TIPO = {"E": "event", "N": "sticky_note_2"}
CLASE_TIPO = {"E": "ht-cal-evento", "N": "ht-cal-nota"}
COLOR_TIPO = {"E": styles.AZUL, "N": styles.MUTED_GOLD}
MAX_EN_CELDA = 2
MAX_PUNTOS = 3  # puntos por día en el teléfono
K_DIA, K_MES = "cal_dia", "cal_mes"


# ---------------------------------------------------------------------------
# Utilidades
# ---------------------------------------------------------------------------
def fecha_larga(d: date) -> str:
    return f"{DIAS[d.weekday()]}, {d.day} de {MESES[d.month - 1].lower()} de {d.year}"


def hora_texto(h: time | None) -> str:
    return h.strftime("%H:%M") if h else "Todo el día"


def _mes_de(d: date) -> date:
    return d.replace(day=1)


def _mover_mes(delta: int) -> None:
    m = st.session_state[K_MES]
    total = m.year * 12 + m.month - 1 + delta
    st.session_state[K_MES] = date(total // 12, total % 12 + 1, 1)


def _ir_a(d: date) -> None:
    st.session_state[K_DIA] = d
    st.session_state[K_MES] = _mes_de(d)


def _guardar(fn, *args, ok: str, ir_a: date | None = None, **kwargs) -> None:
    """Como `ejecutar`, pero si se guarda abre el día `ir_a` (la fecha pudo cambiar al editar)."""
    with SessionLocal() as db:
        try:
            fn(db, *args, **kwargs)
        except svc.ServiceError as e:
            st.error(str(e))
            return
    if ir_a:
        _ir_a(ir_a)
    flash(ok)
    st.rerun()


def color_nota(n) -> str:
    """Color con que se muestra la nota o evento: el elegido o, si no tiene, el de su tipo."""
    return n.CalendarioNotaColor or COLOR_TIPO[n.CalendarioNotaTipo]


def _estilo_item(n) -> str:
    """Estilo en línea para una nota con color propio (sin color propio manda la clase del tipo)."""
    c = n.CalendarioNotaColor
    return (f" style='border-left-color:{c};background-color:{c}1F;color:{styles.SLATE_CHARCOAL}'"
            if c else "")


def _estilo_punto(n) -> str:
    return f" style='background-color:{n.CalendarioNotaColor}'" if n.CalendarioNotaColor else ""


def _icono_nota(n) -> str:
    """Ícono del tipo en su color, sobre un fondo suave del mismo color: así un color apagado (Gris) no se
    confunde con los íconos sin color del resto de la app."""
    c = color_nota(n)
    return (f"<span class='ht-cal-icono' style='background-color:{c}24'>"
            f"{icono_html(ICONO_TIPO[n.CalendarioNotaTipo], c)}</span>")


def _por_dia(notas: list) -> dict[date, list]:
    res: dict[date, list] = {}
    for n in notas:
        res.setdefault(n.CalendarioNotaFecha, []).append(n)
    return res


def _celda_html(notas: list) -> str:
    """Títulos de lo anotado en un día (máx. MAX_EN_CELDA líneas) y, en el teléfono, solo puntos (ver styles.py).

    Todas las semanas miden lo mismo: cada día ocupa a lo sumo MAX_EN_CELDA líneas (si no caben todos, los
    primeros y «+N más» en la última línea) y siempre lleva la fila de puntos, aunque esté vacía.
    """
    if not notas:
        return "<div class='ht-cal-items'></div><div class='ht-cal-puntos'></div>"
    titulos = notas if len(notas) <= MAX_EN_CELDA else notas[:MAX_EN_CELDA - 1]
    items = "".join(
        f"<div class='ht-cal-item {CLASE_TIPO[n.CalendarioNotaTipo]}'{_estilo_item(n)} "
        f"title='{escape(n.CalendarioNotaTitulo)}'>"
        + (f"{n.CalendarioNotaHora.strftime('%H:%M')} " if n.CalendarioNotaHora else "")
        + f"{escape(n.CalendarioNotaTitulo)}</div>"
        for n in titulos)
    if len(notas) > len(titulos):
        items += f"<div class='ht-cal-mas'>+{len(notas) - len(titulos)} más</div>"
    # Hasta MAX_PUNTOS puntos; si hay más, dos puntos y «+N» (tres puntos y el «+N» no caben en el día).
    visibles = notas if len(notas) <= MAX_PUNTOS else notas[:MAX_PUNTOS - 1]
    puntos = "".join(f"<i class='{CLASE_TIPO[n.CalendarioNotaTipo]}'{_estilo_punto(n)}></i>" for n in visibles)
    if len(notas) > len(visibles):
        resto = len(notas) - len(visibles)
        puntos += f"<span class='ht-cal-puntos-mas' title='{resto} más'>+{resto}</span>"
    return f"<div class='ht-cal-items'>{items}</div><div class='ht-cal-puntos'>{puntos}</div>"


def fila_nota_html(n, con_fecha: bool = False, hoy: date | None = None) -> str:
    """Fila de lista (ht-list-row) de una nota o evento: ícono, título, hora y detalle."""
    tipo = svc.TIPOS_CALENDARIO[n.CalendarioNotaTipo]
    chip_clase = "ht-chip-info" if n.CalendarioNotaTipo == "E" else "ht-chip-gold"
    sub = [hora_texto(n.CalendarioNotaHora)]
    if n.CalendarioNotaDetalle:
        sub.append(n.CalendarioNotaDetalle)
    fecha = ""
    if con_fecha:
        d = n.CalendarioNotaFecha
        fecha = (f"<div class='ht-date-badge'><div class='ht-date-day'>{d.day}</div>"
                 f"<div class='ht-date-month'>{MESES[d.month - 1][:3]}</div></div>")
        if hoy and d == hoy:
            chip_clase, tipo = "ht-chip-alert", f"{tipo} · Hoy"
    return ("<div class='ht-list-row'>" + fecha
            + f"<div class='ht-list-main ht-list-wrap'>{_icono_nota(n)} "
              f"{escape(n.CalendarioNotaTitulo)}<div class='ht-list-sub'>{escape(' · '.join(sub))}</div></div>"
              f"<div class='ht-list-end'><span class='ht-chip {chip_clase}'>{escape(tipo)}</span></div></div>")


# ---------------------------------------------------------------------------
# Calendario mensual
# ---------------------------------------------------------------------------
def _calendario_mes(mes: date, seleccionado: date, hoy: date, por_dia: dict) -> None:
    with st.container(key="cal_nav"):
        nav = st.columns([1, 4, 1, 1], vertical_alignment="center")
    nav[0].button(":material/chevron_left:", key="cal_prev", on_click=_mover_mes, args=(-1,), width="stretch",
                  help="Mes anterior")
    nav[1].markdown(f"<div class='ht-cal-mes'>{MESES[mes.month - 1]} {mes.year}</div>", unsafe_allow_html=True)
    nav[2].button(":material/chevron_right:", key="cal_next", on_click=_mover_mes, args=(1,), width="stretch",
                  help="Mes siguiente")
    nav[3].button("Hoy", key="cal_hoy", on_click=_ir_a, args=(hoy,), width="stretch", help="Ir al día de hoy")

    with st.container(key="cal_grid"):
        cab = st.columns(7)
        for col, nombre in zip(cab, DIAS):
            col.markdown(f"<div class='ht-cal-cab'>{nombre[:3]}</div>", unsafe_allow_html=True)
        for semana in calendar.Calendar(firstweekday=0).monthdatescalendar(mes.year, mes.month):
            cols = st.columns(7)
            for col, d in zip(cols, semana):
                if d.month != mes.month:
                    continue
                with col.container(key=f"cal_d_{d.isoformat()}" + ("_hoy" if d == hoy else "")):
                    st.button(f"{d.day}" + (" •" if d == hoy else ""), key=f"cal_b_{d.isoformat()}",
                              type="primary" if d == seleccionado else "secondary", width="stretch",
                              on_click=_ir_a, args=(d,), help="Hoy" if d == hoy else None)
                    st.markdown(_celda_html(por_dia.get(d, [])), unsafe_allow_html=True)
    # Azul y dorado son los colores por tipo; «Color propio» cubre los elegidos en el campo Color.
    propios = ", ".join(c for c, _ in styles.COLORES_CALENDARIO if c)
    st.markdown(f"<div class='ht-leyenda'><span><i style='background-color:{COLOR_TIPO['E']}'></i>Evento</span>"
                f"<span><i style='background-color:{COLOR_TIPO['N']}'></i>Nota</span>"
                f"<span><i style='background:conic-gradient({propios})'></i>Color propio</span></div>",
                unsafe_allow_html=True)


# ---------------------------------------------------------------------------
# Día seleccionado
# ---------------------------------------------------------------------------
def _campos(prefijo: str, n=None, fecha: date | None = None) -> dict:
    """Campos del formulario de nota/evento (dentro de un st.form). Con `n`, precargados para editar."""
    tipos = list(svc.TIPOS_CALENDARIO)
    tipo = st.segmented_control("Tipo", tipos, default=n.CalendarioNotaTipo if n else "E",
                                format_func=svc.TIPOS_CALENDARIO.get, key=f"{prefijo}_tipo")
    titulo = st.text_input("Título", value=n.CalendarioNotaTitulo if n else "", max_chars=svc.TITULO_CALENDARIO_MAX,
                           placeholder="Ej: Cita médica, cumpleaños de Ana", key=f"{prefijo}_titulo")
    with st.container(key=f"{prefijo}_par2"):
        c = st.columns(2)
    nueva_fecha = c[0].date_input("Fecha", value=n.CalendarioNotaFecha if n else fecha, format="DD/MM/YYYY",
                                  key=f"{prefijo}_fecha")
    hora = c[1].time_input("Hora (opcional)", value=n.CalendarioNotaHora if n else None, step=900,
                           key=f"{prefijo}_hora", help="Déjala vacía si es para todo el día.")
    # Colores de la paleta, cada opción con su muestra (CSS en styles.py, sobre st-key-cal_colores_*).
    colores = dict(styles.COLORES_CALENDARIO)
    actual = (n.CalendarioNotaColor or "") if n else ""
    if actual not in colores:  # color de antes de la lista de la paleta: se conserva mientras no se cambie
        colores[actual] = "Color actual"
    with st.container(key=f"cal_colores_{prefijo}"):
        color = st.pills("Color", list(colores), default=actual, format_func=colores.get, key=f"{prefijo}_color",
                         help="«Según el tipo»: azul para los eventos y dorado para las notas.")
    detalle = st.text_area("Detalle (opcional)", value=(n.CalendarioNotaDetalle or "") if n else "",
                           max_chars=svc.DETALLE_CALENDARIO_MAX, height=80, key=f"{prefijo}_detalle")
    return dict(fecha=nueva_fecha, tipo=tipo or "E", titulo=titulo, detalle=detalle, hora=hora, color=color or None)


# ---------------------------------------------------------------------------
# Ventanas corredizas (como en Recurrentes): agregar y editar. Abren su propia sesión de BD porque se vuelven a
# ejecutar solas; al guardar, la página se recarga y la ventana se cierra. styles.py les pone fondo blanco
# (st-key-cal_drawer_*).
# ---------------------------------------------------------------------------
@st.dialog("Nueva nota o evento", width="medium", position="right", icon=":material/add:")
def ventana_nueva(dia: date) -> None:
    with st.container(key="cal_drawer_nueva"):
        st.caption("Queda en el día que elijas en Fecha (de entrada, el día marcado en el calendario).")
        with st.form("cal_form_nuevo", border=False):
            # La fecha va en la clave: al elegir otro día, el campo Fecha toma ese día.
            datos = _campos(f"cal_nuevo_{dia.isoformat()}", fecha=dia)
            if st.form_submit_button("Agregar al calendario", type="primary", width="stretch"):
                fecha = datos.pop("fecha") or dia
                hecho = "Evento agregado" if datos["tipo"] == "E" else "Nota agregada"
                _guardar(svc.crear_nota_calendario, familia_id(), fecha, datos.pop("tipo"), datos.pop("titulo"),
                         **datos, usuario_id=usuario_id(), ir_a=fecha, ok=f"{hecho} al calendario.")


def ventana_editar(nid: int, fecha: date, titulo: str) -> None:
    st.dialog(f"Editar: {titulo}", width="medium", position="right",
              icon=":material/edit:")(_contenido_editar)(nid, fecha)


def _contenido_editar(nid: int, fecha: date) -> None:
    with st.container(key="cal_drawer_editar"), SessionLocal() as db:
        n = next((x for x in svc.listar_calendario(db, familia_id(), fecha, fecha) if x.CalendarioNotaId == nid), None)
        if n is None:
            st.info("Esta nota ya no está en ese día. Cierra la ventana para actualizar la página.")
            return
        with st.form(f"cal_form_edit_{nid}", border=False):
            datos = _campos(f"cal_edit_{nid}", n)
            if st.form_submit_button("Guardar cambios", type="primary", width="stretch"):
                _guardar(svc.actualizar_nota_calendario, familia_id(), nid, **datos, ir_a=datos["fecha"],
                         ok=f"'{datos['titulo'].strip()}' actualizado.")


def _acciones_nota(n) -> bool:
    """Botones de la nota; devuelve True si se pulsó Editar (su ventana se abre después de la lista)."""
    nid = n.CalendarioNotaId
    with st.container(key=f"cal_acc_{nid}", horizontal=True, horizontal_alignment="right"):
        editar = st.button(":material/edit: Editar", key=f"cal_btn_editar_{nid}")
        with st.popover(":material/delete: Eliminar", width="content"):
            st.markdown(f"¿Eliminar **{escape(n.CalendarioNotaTitulo)}**? No se puede deshacer.")
            if st.button(":material/delete: Sí, eliminar", type="primary", key=f"cal_del_{nid}", width="stretch"):
                ejecutar(svc.eliminar_nota_calendario, familia_id(), nid,
                         ok=f"'{n.CalendarioNotaTitulo}' eliminado del calendario.")
    return editar


def _panel_dia(dia: date, hoy: date, notas: list, lectura: bool) -> None:
    editar = None
    with st.container(border=True):
        st.markdown(f"#### {':material/today: ' if dia == hoy else ''}{fecha_larga(dia)}")
        if not notas:
            st.markdown("<div class='ht-empty'>No hay notas ni eventos este día.</div>", unsafe_allow_html=True)
        for n in notas:
            st.markdown(fila_nota_html(n), unsafe_allow_html=True)
            if not lectura and _acciones_nota(n):
                editar = n
        if not notas and not lectura:
            st.caption("Para anotar algo en este día, usa «Nueva nota o evento», arriba.")

    if lectura:
        st.caption("Tu rol en esta familia es de solo lectura: puedes consultar el calendario, sin agregar notas.")
    if editar is not None:
        ventana_editar(editar.CalendarioNotaId, editar.CalendarioNotaFecha, editar.CalendarioNotaTitulo)


def encabezado(dia: date, lectura: bool) -> None:
    """Título a la izquierda y "Nueva nota o evento" a la derecha, que abre su ventana corrediza."""
    with st.container(key="cal_encabezado"):
        c = st.columns([3, 2], vertical_alignment="center")
    with c[0]:
        styles.render_page_header("Calendario", "Notas y eventos del hogar, día a día")
    if lectura:
        return
    with c[1], st.container(horizontal=True, horizontal_alignment="right", gap="small"):
        nueva = st.button(":material/add: Nueva nota o evento", type="primary", key="cal_btn_nuevo",
                          help="De entrada, en el día marcado en el calendario")
    if nueva:
        ventana_nueva(dia)


# ---------------------------------------------------------------------------
# Vista
# ---------------------------------------------------------------------------
def render(db) -> None:
    hoy = date.today()
    dia: date = st.session_state.setdefault(K_DIA, hoy)
    mes: date = st.session_state.setdefault(K_MES, _mes_de(dia))
    lectura = solo_lectura(db)
    encabezado(dia, lectura)
    mostrar_flash()

    ultimo = calendar.monthrange(mes.year, mes.month)[1]
    notas = svc.listar_calendario(db, familia_id(), mes, mes.replace(day=ultimo))
    por_dia = _por_dia(notas)
    # El día elegido puede estar en otro mes (al navegar con las flechas): sus notas se leen aparte.
    notas_dia = por_dia.get(dia, []) if _mes_de(dia) == mes else svc.listar_calendario(db, familia_id(), dia, dia)

    # cal_layout: calendario y día se apilan cuando no caben lado a lado (ver styles.py).
    with st.container(key="cal_layout"):
        izq, der = st.columns([3, 2], gap="medium")
    with izq, st.container(border=True):
        _calendario_mes(mes, dia, hoy, por_dia)
        eventos = sum(1 for n in notas if n.CalendarioNotaTipo == "E")
        st.caption(f"{MESES[mes.month - 1]}: {plural(eventos, 'evento')} · {plural(len(notas) - eventos, 'nota')}.")
    with der:
        _panel_dia(dia, hoy, notas_dia, lectura)


# ---------------------------------------------------------------------------
# Tarjeta del Dashboard
# ---------------------------------------------------------------------------
def mini_calendario_html(mes: date, hoy: date, dias_con: dict[date, list]) -> str:
    """Mes en HTML (solo lectura): hoy resaltado y un punto por cada día con notas o eventos."""
    cab = "".join(f"<th>{d[:2]}</th>" for d in DIAS)
    filas = []
    for semana in calendar.Calendar(firstweekday=0).monthdatescalendar(mes.year, mes.month):
        celdas = []
        for d in semana:
            if d.month != mes.month:
                celdas.append("<td></td>")
                continue
            clases = []
            if d == hoy:
                clases.append("ht-mini-hoy")
            notas = dias_con.get(d, [])
            punto = ""
            if notas:
                clases.append("ht-mini-con")
                # El primero en importancia: un evento si lo hay; con su color propio, si tiene.
                n0 = next((n for n in notas if n.CalendarioNotaTipo == "E"), notas[0])
                punto = f"<i class='{CLASE_TIPO[n0.CalendarioNotaTipo]}'{_estilo_punto(n0)}></i>"
            titulo = escape(", ".join(n.CalendarioNotaTitulo for n in notas))
            celdas.append(f"<td class='{' '.join(clases)}' title='{titulo}'><span>{d.day}</span>{punto}</td>")
        filas.append(f"<tr>{''.join(celdas)}</tr>")
    return (f"<div class='ht-mini-cal'><div class='ht-cal-mes'>{MESES[mes.month - 1]} {mes.year}</div>"
            f"<table><thead><tr>{cab}</tr></thead><tbody>{''.join(filas)}</tbody></table></div>")
