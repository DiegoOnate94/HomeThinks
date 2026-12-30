"""Vista: Uso de la App. Solo el administrador de la app (usuario 1) ve cuándo se conecta cada persona, qué opciones se
usan más y qué se registra. No muestra datos de las familias, solo conteos."""
from datetime import datetime, timedelta

import altair as alt
import pandas as pd
import streamlit as st

import services as svc
import styles
from views.common import mostrar_flash, plural, porcentaje, usuario_id
from views.inicio import DIAS, _config_grafico, _titulo

TITULO, SUBTITULO = "Uso de la App", "Conexiones, opciones más usadas y actividad"
TODOS, SIN_MI = "todos", "sin_mi"
DIAS_AUSENTE = 30  # sin conectarse por más tiempo, sale en el aviso de personas


def _duracion(t: timedelta) -> str:
    minutos = round(t.total_seconds() / 60)
    if not minutos:
        return "Menos de 1 min" if t else "0 min"
    return f"{minutos} min" if minutos < 60 else f"{minutos // 60} h {minutos % 60} min"


def _momento(d: datetime | None) -> str:
    # Como texto: en una columna de fechas, la tabla mostraría «None» a quien no tiene.
    return f"{d:%d/%m/%Y %H:%M}" if d else "Sin registro"


def _vacio(texto: str) -> None:
    st.markdown(f"<div class='ht-empty'>{texto}</div>", unsafe_allow_html=True)


def _barras(df: pd.DataFrame, nombre: str, tooltip: list[str]) -> None:
    """Barras horizontales de `Valor` en el orden de `df`, con su `Texto` al final de cada una."""
    base = alt.Chart(df).encode(
        y=alt.Y(f"{nombre}:N", sort=list(df[nombre]), title=None,
                axis=alt.Axis(labelLimit=170, ticks=False, domain=False, labelPadding=8)),
        x=alt.X("Valor:Q", title=None, axis=None, scale=alt.Scale(domain=[0, float(df["Valor"].max()) * 1.25])),
        tooltip=[alt.Tooltip(f"{c}:N") for c in (nombre, *tooltip)])
    barras = base.mark_bar(color=styles.SLATE_CHARCOAL, size=14, cornerRadiusEnd=4)
    textos = base.mark_text(align="left", dx=6, color=styles.SUBTITULO, fontSize=11).encode(text="Texto:N")
    st.altair_chart(_config_grafico((barras + textos).properties(height=alt.Step(28))), width="stretch")


def _filtros(personas: dict[int, str]) -> tuple[int, str | int]:
    c = st.columns(2)
    dias = c[0].selectbox("Periodo", list(svc.PERIODOS_USO), index=1, format_func=svc.PERIODOS_USO.get, key="uso_dias")
    nombres = {TODOS: "Todas las personas", SIN_MI: "Todas menos yo", **personas}
    quien = c[1].selectbox("Personas", list(nombres), format_func=nombres.get, key="uso_quien")
    return dias, quien


def _kpis(u: svc.UsoApp) -> None:
    activos = [p for p in u.personas if p.activo]
    conectados = sum(p.conexiones > 0 for p in activos)
    datos = [
        (":material/group: Conectados", f"{conectados} de {len(activos)}",
         "Usuarios activos que entraron al menos una vez en el periodo."),
        (":material/login: Conexiones", u.conexiones,
         "Cada vez que alguien entra o vuelve después de 30 minutos sin usar la app."),
        (":material/schedule: Tiempo medio", _duracion(u.duracion_media) if u.conexiones else "—",
         "Promedio aproximado por conexión, según la actividad en la app."),
        (":material/smartphone: Desde el teléfono",
         porcentaje(u.conexiones_movil / u.conexiones * 100, 0) if u.conexiones else "—",
         "Parte de las conexiones que empezaron en un teléfono."),
    ]
    with st.container(key="ini_kpis"):  # mismo estilo que los KPIs del Dashboard (dos por fila en el teléfono)
        for col, (titulo, valor, ayuda) in zip(st.columns(4), datos):
            with col, st.container(border=True):
                st.metric(titulo, valor, help=ayuda)


def _opciones(u: svc.UsoApp) -> None:
    with st.container(border=True):
        _titulo("Opciones más usadas")
        por_tiempo = st.radio("Medir por", ["Veces abierta", "Tiempo"], horizontal=True, key="uso_medida",
                              label_visibility="collapsed") == "Tiempo"
        usadas = [o for o in u.opciones if (o.tiempo if por_tiempo else o.veces)]
        if por_tiempo:
            usadas.sort(key=lambda o: -o.tiempo)
        if not usadas:
            _vacio("Nadie ha abierto opciones del menú en este periodo.")
            return
        filas = [{"Opción": o.nombre, "Valor": o.tiempo.total_seconds() if por_tiempo else o.veces,
                  "Texto": _duracion(o.tiempo) if por_tiempo else str(o.veces), "Veces abierta": o.veces,
                  "Personas": o.personas, "Tiempo": _duracion(o.tiempo)} for o in usadas]
        _barras(pd.DataFrame(filas), "Opción", ["Veces abierta", "Personas", "Tiempo"])
        st.caption("No cuenta Inicio cuando la app lo muestra sola al entrar." if not por_tiempo
                   else "Tiempo aproximado, según la actividad en cada opción.")
        if sin_uso := [o.nombre for o in u.opciones if not o.veces and not o.tiempo]:
            st.caption(f"**Sin abrir en el periodo:** {', '.join(sin_uso)}.")
        with st.expander("Ver en tabla"):
            st.dataframe([{"Opción": o.nombre, "Veces": o.veces, "Personas": o.personas,
                           "Minutos": round(o.tiempo.total_seconds() / 60), "Última vez": _momento(o.ultima)}
                          for o in u.opciones], hide_index=True, width="stretch")


def _por_dia(u: svc.UsoApp) -> None:
    with st.container(border=True):
        _titulo("Conexiones por día")
        if not u.conexiones:
            _vacio("Sin conexiones en este periodo.")
            return
        # El día va como texto ordenado: como fecha, el navegador lo correría según su zona horaria.
        df = pd.DataFrame([{"Día": f"{d:%d/%m}", "Fecha": f"{DIAS[d.weekday()]} {d:%d/%m/%Y}", "Conexiones": n}
                           for d, n in u.por_dia.items()])
        chart = alt.Chart(df).mark_bar(color=styles.SLATE_CHARCOAL, cornerRadiusEnd=3).encode(
            x=alt.X("Día:N", sort=list(df["Día"]), title=None,
                    axis=alt.Axis(labelAngle=0, labelOverlap="greedy", ticks=False)),
            y=alt.Y("Conexiones:Q", title=None, axis=alt.Axis(format="d", tickMinStep=1, tickCount=4)),
            tooltip=["Fecha:N", "Conexiones:Q"]).properties(height=190)
        st.altair_chart(_config_grafico(chart), width="stretch")


def _por_hora(u: svc.UsoApp) -> None:
    with st.container(border=True):
        _titulo("¿Cuándo se usa?")
        if not u.por_hora:
            _vacio("Sin actividad en este periodo.")
            return
        cortos = [d[:3] for d in DIAS]
        df = pd.DataFrame([{"Día": cortos[d], "Hora": h, "Cuándo": f"{DIAS[d]}, {h:02d}:00 a {h:02d}:59",
                            "Opciones abiertas": u.por_hora.get((d, h), 0)} for d in range(7) for h in range(24)])
        chart = alt.Chart(df).mark_rect(stroke=styles.PURE_WHITE, strokeWidth=2, cornerRadius=3).encode(
            x=alt.X("Hora:O", title=None, axis=alt.Axis(values=[0, 6, 12, 18, 23], labelAngle=0, ticks=False,
                                                         domain=False, labelExpr="datum.value + ' h'")),
            y=alt.Y("Día:N", sort=cortos, title=None, axis=alt.Axis(ticks=False, domain=False)),
            color=alt.Color("Opciones abiertas:Q", legend=None,
                            scale=alt.Scale(range=[styles.BORDE, styles.SLATE_CHARCOAL], domainMin=0)),
            tooltip=["Cuándo:N", "Opciones abiertas:Q"]).properties(height=190)
        st.altair_chart(_config_grafico(chart), width="stretch")
        (d, h), _ = max(u.por_hora.items(), key=lambda x: x[1])
        st.caption(f"Más oscuro = más actividad. El momento con más uso: {DIAS[d].lower()} a las {h:02d}:00.")


def _registros(u: svc.UsoApp) -> None:
    with st.container(border=True):
        _titulo("Qué se registra")
        if not u.registros:
            _vacio("No se registró nada en este periodo.")
            return
        _barras(pd.DataFrame([{"Registro": n, "Valor": v, "Texto": str(v), "Cantidad": v} for n, v in u.registros]),
                "Registro", ["Cantidad"])
        st.caption("Lo que las personas guardaron, sin los movimientos que crean los recurrentes.")


def _personas(u: svc.UsoApp) -> None:
    with st.container(border=True):
        _titulo("Personas")
        st.dataframe(
            [{"Persona": p.nombre + ("" if p.activo else " (desactivada)"), "Última conexión": _momento(p.ultima),
              "Conexiones": p.conexiones, "Días con uso": p.dias, "Minutos": round(p.tiempo.total_seconds() / 60),
              "Lo que más abre": p.favorita or "—"} for p in u.personas],
            hide_index=True, width="stretch")
        limite = datetime.combine(u.hasta - timedelta(days=DIAS_AUSENTE), datetime.min.time())
        ausentes = [p.nombre for p in u.personas if p.activo and p.ultima and p.ultima < limite]
        if ausentes:
            st.caption(f"**Más de {DIAS_AUSENTE} días sin entrar:** {', '.join(ausentes)}.")
        if nunca := sum(p.activo and p.ultima is None for p in u.personas):
            st.caption(f"{plural(nunca, 'persona')} sin conexiones desde que se empezó a medir.")


def render(db, opciones: dict[str, str]) -> None:
    """`opciones`: las del menú que se comparan, {texto guardado en UsoVisita: nombre que se muestra} (app.py)."""
    styles.render_page_header(TITULO, SUBTITULO)
    if not svc.es_admin_app(db, usuario_id()):
        st.error("Solo el administrador de la app puede ver esta sección.", icon=":material/error:")
        return
    mostrar_flash()
    yo = usuario_id()
    dias, quien = _filtros(svc.nombres_usuarios(db, yo))
    incluir = {TODOS: None, SIN_MI: lambda uid: uid != yo}.get(quien, lambda uid: uid == quien)
    u = svc.analizar_uso(db, yo, list(opciones), dias, incluir)
    for o in u.opciones:
        o.nombre = opciones[o.nombre]
    for p in u.personas:
        p.favorita = opciones.get(p.favorita)
    if u.medido_desde is None:
        st.info("Las conexiones se empiezan a medir desde ahora: aquí irán apareciendo a medida que se use la app.",
                icon=":material/info:")
    elif u.medido_desde > u.desde:
        st.caption(f"Las conexiones se miden desde el {u.medido_desde:%d/%m/%Y}; antes de esa fecha no hay datos.")
    _kpis(u)
    _personas(u)
    c = st.columns(2)
    with c[0]:
        _opciones(u)
    with c[1]:
        _por_dia(u)
        _por_hora(u)
        _registros(u)
