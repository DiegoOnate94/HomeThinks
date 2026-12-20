"""Vista: Inicio (Dashboard) — resumen de finanzas y cocina del hogar en una sola pantalla."""
from datetime import date, datetime, timedelta
from html import escape

import altair as alt
import pandas as pd
import streamlit as st

import services as svc
import styles
from views.calendario import fila_nota_html, mini_calendario_html
from views.common import (MESES, ajuste_inicio_mes, familia_id, icono_html, moneda, mostrar_flash, navegar, num, plural,
                          porcentaje, rango_periodo, seccion_segura, usuario_id)

DIAS = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"]
ICONO_VENCIMIENTO = {"Recurrente": "event_repeat", "Crédito": "request_quote", "Tarjeta": "credit_card",
                     "CDT": "savings", "Préstamo": "handshake"}
ICONO_MOMENTO = {"D": "coffee", "A": "lunch_dining", "S": "nutrition", "C": "dinner_dining"}
UMBRAL_ALERTA = 85
COLOR_INGRESO = styles.SLATE_CHARCOAL
COLOR_GASTO = styles.MUTED_GOLD
# Colores de la paleta para categorías sin color propio (o con el azul por defecto del sistema).
PALETA_CATEGORIAS = [styles.MUTED_GOLD, styles.SLATE_CHARCOAL, styles.STEEL_MIST, styles.SLATE_LIGHT,
                     styles.AZUL, styles.SUBTITULO]

# Destinos de los accesos directos: (módulo, opción) tal como están en el menú lateral de app.py.
IR = {
    "cuentas": ("finanzas", "Mis Cuentas"),
    "transacciones": ("finanzas", "Transacciones"),
    "recurrentes": ("finanzas", "Recurrentes"),
    "presupuestos": ("finanzas", "Presupuestos"),
    "menu": ("recetas", "Planificador de Menú"),
    "despensa": ("recetas", "Artículos y Despensa"),
    "compras": ("recetas", "Listas de Compras"),
    "calendario": ("hogar", "Calendario"),
}


# ---------------------------------------------------------------------------
# Utilidades de presentación
# ---------------------------------------------------------------------------
def _saludo(ahora: datetime) -> str:
    if ahora.hour < 12:
        return "Buenos días"
    return "Buenas tardes" if ahora.hour < 19 else "Buenas noches"


def _fecha_larga(d: date) -> str:
    return f"{DIAS[d.weekday()]}, {d.day} de {MESES[d.month - 1].lower()} de {d.year}"


def _mes_corto(mes: int) -> str:
    return MESES[mes - 1][:3]


def _titulo(texto: str) -> None:
    # ht-ini-card: identifica la tarjeta para compactarla en el teléfono (ver styles.py).
    st.markdown(f"<div class='ht-card-title ht-ini-card'>{escape(texto)}</div>", unsafe_allow_html=True)


def _seccion(texto: str) -> None:
    st.markdown(f"<div class='ht-section-title'>{escape(texto)}</div>", unsafe_allow_html=True)


def _filas(html_filas: list[str], vacio: str) -> None:
    if not html_filas:
        st.markdown(f"<div class='ht-empty'>{escape(vacio)}</div>", unsafe_allow_html=True)
        return
    st.markdown("".join(html_filas), unsafe_allow_html=True)


def _leyenda(items: list[tuple[str, str]]) -> None:
    """Leyenda de un gráfico en HTML (color, texto): pasa a otra línea en vez de recortarse como la de Vega."""
    st.markdown("<div class='ht-leyenda'>" + "".join(
        f"<span><i style='background-color:{escape(color)}'></i>{escape(texto)}</span>" for color, texto in items)
        + "</div>", unsafe_allow_html=True)


def _boton_ir(texto: str, destino: str, key: str) -> None:
    modulo, opcion = IR[destino]
    st.button(texto, key=key, on_click=navegar, args=(modulo, opcion), width="stretch")


def _moneda_signo(valor) -> str:
    return moneda(valor) if num(valor) >= 0 else f"-{moneda(abs(num(valor)))}"


def _delta(actual, anterior, mes_anterior: int) -> str | None:
    diferencia = num(actual) - num(anterior)
    if not num(actual) and not num(anterior):
        return None
    signo = "+" if diferencia >= 0 else "-"
    return f"{signo}{moneda(abs(diferencia))} vs. {_mes_corto(mes_anterior).lower()}"


def _config_grafico(chart: alt.Chart) -> alt.Chart:
    return (chart.configure(font="Inter", background="transparent")
            .configure_view(strokeWidth=0)
            .configure_axis(labelColor=styles.SUBTITULO, titleColor=styles.SUBTITULO, gridColor=styles.BORDE,
                            domainColor=styles.STEEL_MIST, labelFontSize=11, titleFontSize=11)
            .configure_legend(labelColor=styles.SLATE_CHARCOAL, titleColor=styles.SUBTITULO, labelFontSize=11,
                              orient="bottom", title=None))


# ---------------------------------------------------------------------------
# Bloques del dashboard
# ---------------------------------------------------------------------------
def _encabezado(db) -> None:
    perfil = svc.obtener_perfil_sesion(db, usuario_id(), familia_id())
    nombre = perfil.usuario_nombre.split()[0] if perfil.usuario_nombre else ""
    hoy = date.today()
    styles.render_page_header(f"{_saludo(datetime.now())}, {nombre}".rstrip(", "),
                              f"{_fecha_larga(hoy)} · {perfil.familia_nombre}")


def _periodo(db, r: svc.ResumenInicio) -> None:
    """Fechas del mes en curso y el ajuste de su día de inicio."""
    with st.container(key="ini_periodo", horizontal=True, vertical_alignment="center",
                      horizontal_alignment="distribute"):
        st.markdown(f"**{MESES[r.periodo.mes - 1]}** · {rango_periodo(r.periodo)}", width="content")
        ajuste_inicio_mes(db, "ini_mes")


def _kpis(r: svc.ResumenInicio) -> None:
    mes_ant = r.tendencia[-2].mes if len(r.tendencia) > 1 else (r.periodo.mes - 2) % 12 + 1
    fila = st.columns(4)
    with fila[0].container(border=True):
        st.metric(":material/account_balance_wallet: Saldo disponible", moneda(r.saldo_disponible),
                  help="Suma de cuentas de débito / ahorros y sus bolsillos (moneda principal).")
    with fila[1].container(border=True):
        st.metric(":material/trending_up: Ingresos del mes", moneda(r.mes.ingresos),
                  delta=_delta(r.mes.ingresos, r.mes_anterior.ingresos, mes_ant),
                  help="Ingresos del mes en curso comparados con el total del mes anterior. "
                       "Las transferencias entre cuentas propias no cuentan.")
    with fila[2].container(border=True):
        st.metric(":material/trending_down: Gastos del mes", moneda(r.mes.gastos),
                  delta=_delta(r.mes.gastos, r.mes_anterior.gastos, mes_ant), delta_color="inverse",
                  help="Gastos del mes en curso comparados con el total del mes anterior.")
    with fila[3].container(border=True):
        st.metric(":material/balance: Balance del mes", _moneda_signo(r.mes.balance),
                  help="Ingresos menos gastos del mes en curso.")

    # En móvil esta segunda fila se oculta (styles.py, .st-key-ini_kpis_extra): deja a la vista el menú de hoy y
    # los vencimientos, que son lo que se consulta a diario. Las deudas siguen en Mis Cuentas y Créditos.
    with st.container(key="ini_kpis_extra"):
        _kpis_extra(r)


def _kpis_extra(r: svc.ResumenInicio) -> None:
    fila = st.columns(4)
    with fila[0].container(border=True):
        st.metric(":material/credit_card: Deuda en tarjetas", moneda(r.deuda_tarjetas),
                  help=f"Cupo disponible en tarjetas: {moneda(r.cupo_disponible)}.")
    with fila[1].container(border=True):
        st.metric(":material/account_balance: Deuda en créditos", moneda(r.deuda_creditos),
                  help=f"Suma de las próximas cuotas: {moneda(r.cuota_creditos)}.")
    with fila[2].container(border=True):
        st.metric(":material/show_chart: Patrimonio neto", _moneda_signo(r.patrimonio_neto),
                  help="Saldo disponible + CDT + préstamos por cobrar − deudas de tarjetas, créditos y "
                       "préstamos recibidos (moneda principal).")
    with fila[3].container(border=True):
        n_vencidos = len(r.vencidos)
        st.metric(f":material/calendar_month: Vencimientos ({svc.DIAS_VENCIMIENTOS} días)", len(r.vencimientos),
                  delta=f"{plural(n_vencidos, 'atrasado')}" if n_vencidos else None, delta_color="inverse",
                  help="Recurrentes, cuotas de crédito, pagos de tarjeta, CDT y préstamos.")


def _grafico_tendencia(r: svc.ResumenInicio) -> None:
    with st.container(border=True):
        _titulo(f"Ingresos vs. gastos · últimos {len(r.tendencia)} meses")
        filas = []
        for i, t in enumerate(r.tendencia):
            etiqueta = f"{_mes_corto(t.mes)} {str(t.anio)[2:]}"
            filas.append({"Mes": etiqueta, "Orden": i, "Tipo": "Ingresos", "Monto": num(t.ingresos)})
            filas.append({"Mes": etiqueta, "Orden": i, "Tipo": "Gastos", "Monto": num(t.gastos)})
        df = pd.DataFrame(filas)
        if not df["Monto"].any():
            st.markdown("<div class='ht-empty'>Aún no hay movimientos registrados.</div>", unsafe_allow_html=True)
            return
        df["Texto"] = df["Monto"].map(moneda)
        orden_meses = list(dict.fromkeys(df.sort_values("Orden")["Mes"]))
        chart = alt.Chart(df).mark_bar(cornerRadiusTopLeft=4, cornerRadiusTopRight=4).encode(
            x=alt.X("Mes:N", sort=orden_meses, title=None, axis=alt.Axis(labelAngle=0, labelOverlap=False)),
            xOffset=alt.XOffset("Tipo:N", sort=["Ingresos", "Gastos"]),
            y=alt.Y("Monto:Q", title=None, axis=alt.Axis(format="~s")),
            color=alt.Color("Tipo:N", sort=["Ingresos", "Gastos"],
                            scale=alt.Scale(domain=["Ingresos", "Gastos"], range=[COLOR_INGRESO, COLOR_GASTO]), legend=None),
            tooltip=[alt.Tooltip("Mes:N"), alt.Tooltip("Tipo:N"), alt.Tooltip("Texto:N", title="Monto")],
        ).properties(height=220)
        st.altair_chart(_config_grafico(chart), width="stretch")
        _leyenda([(COLOR_INGRESO, "Ingresos"), (COLOR_GASTO, "Gastos")])


def _grafico_categorias(r: svc.ResumenInicio) -> None:
    with st.container(border=True):
        _titulo(f"Gastos de {MESES[r.periodo.mes - 1].lower()} por categoría")
        if not r.gastos_categoria:
            st.markdown("<div class='ht-empty'>Sin gastos registrados este mes.</div>", unsafe_allow_html=True)
            return
        total = sum(num(g.total) for g in r.gastos_categoria)
        respaldo = iter(PALETA_CATEGORIAS * (len(r.gastos_categoria) // len(PALETA_CATEGORIAS) + 1))

        def color(g) -> str:
            propio = (g.color or "").upper()
            return (next(respaldo) if not propio or propio in (svc.COLOR_DEFECTO.upper(), svc.COLOR_DEFECTO_ANTERIOR)
                    else g.color)

        df = pd.DataFrame([{"Categoría": g.nombre, "Monto": num(g.total), "Color": color(g),
                            "Texto": moneda(g.total), "Pct": porcentaje(num(g.total) / total * 100, 0)}
                           for g in r.gastos_categoria])
        base = alt.Chart(df).encode(
            theta=alt.Theta("Monto:Q", stack=True),
            color=alt.Color("Categoría:N", sort=list(df["Categoría"]),
                            scale=alt.Scale(domain=list(df["Categoría"]), range=list(df["Color"])),
                            legend=None),
            tooltip=[alt.Tooltip("Categoría:N"), alt.Tooltip("Texto:N", title="Monto"),
                     alt.Tooltip("Pct:N", title="Participación")],
        )
        dona = base.mark_arc(innerRadius=56, outerRadius=90, stroke="#FFFFFF", strokeWidth=2)
        centro = alt.Chart(pd.DataFrame({"t": [moneda(total)]})).mark_text(
            font="Playfair Display", fontSize=17, fontWeight="bold", color=styles.SLATE_CHARCOAL
        ).encode(text="t:N")
        st.altair_chart(_config_grafico((dona + centro).properties(height=200)), width="stretch")
        _leyenda([(f["Color"], f"{f['Categoría']} {f['Pct']}") for f in df.to_dict("records")])


def _vencimientos(r: svc.ResumenInicio) -> None:
    with st.container(border=True):
        _titulo(f"Próximos vencimientos · {svc.DIAS_VENCIMIENTOS} días")
        filas = []
        for v in r.vencimientos[:8]:
            dias = v.dias(r.hoy)
            if dias < 0:
                chip = f"<span class='ht-chip ht-chip-alert'>Atrasado {abs(dias)} d</span>"
            elif dias == 0:
                chip = "<span class='ht-chip ht-chip-alert'>Hoy</span>"
            elif dias <= 3:
                chip = f"<span class='ht-chip ht-chip-gold'>En {dias} d</span>"
            else:
                chip = f"<span class='ht-chip'>En {dias} d</span>"
            monto = ""
            if v.monto is not None:
                clase = "ht-list-amount ht-amount-in" if v.entrada else "ht-list-amount"
                monto = f"<span class='{clase}'>{'+' if v.entrada else ''}{moneda(v.monto)}</span>"
            filas.append(
                "<div class='ht-list-row'>"
                f"<div class='ht-date-badge'><div class='ht-date-day'>{v.fecha.day}</div>"
                f"<div class='ht-date-month'>{_mes_corto(v.fecha.month)}</div></div>"
                f"<div class='ht-list-main ht-list-wrap'>{icono_html(ICONO_VENCIMIENTO.get(v.tipo, 'event'))} "
                f"{escape(v.concepto)}<div class='ht-list-sub'>{escape(v.tipo)}</div></div>"
                f"<div class='ht-list-end'>{chip}{monto}</div></div>")
        _filas(filas, "No hay pagos ni cobros en los próximos días.")
        if len(r.vencimientos) > 8:
            st.caption(f"… y {len(r.vencimientos) - 8} más.")
        _boton_ir(":material/event_repeat: Ver recurrentes", "recurrentes", "ini_ir_recurrentes")


def _presupuesto(r: svc.ResumenInicio) -> None:
    with st.container(border=True):
        _titulo(f"Presupuesto de {MESES[r.periodo.mes - 1].lower()}")
        if not r.presupuestos:
            st.markdown("<div class='ht-empty'>No hay presupuesto definido para este mes.</div>",
                        unsafe_allow_html=True)
        else:
            total, gastado = num(r.presupuesto_total), num(r.presupuesto_ejecutado)
            pct = gastado / total * 100 if total > 0 else 0
            with st.container(key="ini_pre_met"):  # se apilan si la tarjeta es angosta (styles.py)
                c = st.columns(2)
            c[0].metric("Ejecutado", moneda(gastado))
            c[1].metric("Disponible", _moneda_signo(total - gastado))
            st.progress(min(pct / 100, 1.0), text=f"{porcentaje(pct)} de {moneda(total)}")
            con_gasto = [e for e in r.presupuestos if e.ejecutado > 0]
            st.markdown("<div class='ht-list-sub' style='margin-top:0.75rem'>Mayor ejecución</div>",
                        unsafe_allow_html=True)
            if not con_gasto:
                st.caption("Aún no hay gastos asociados a las subcategorías presupuestadas.")
            for e in con_gasto[:5]:
                p = float(e.porcentaje)
                alerta = " :material/warning:" if p >= UMBRAL_ALERTA else ""
                st.progress(min(p / 100, 1.0),
                            text=f"{e.subcategoria_nombre}{alerta} · {moneda(e.ejecutado)} de {moneda(e.presupuesto)}"
                                 f" ({porcentaje(p, 0)})")
        _boton_ir(":material/donut_large: Ver presupuestos", "presupuestos", "ini_ir_presupuestos")


def _menu(r: svc.ResumenInicio) -> None:
    with st.container(border=True):
        _titulo("Menú de hoy")

        def fila(m) -> str:
            hecho = "<span class='ht-chip ht-chip-gold'>✓ Preparado</span>" if m.MenuDiaPreparado else ""
            return ("<div class='ht-list-row'>"
                    f"<div class='ht-list-main'>{icono_html(ICONO_MOMENTO.get(m.MenuMomento, 'restaurant'))} "
                    f"{escape(m.receta.RecetaNombre)}"
                    f"<div class='ht-list-sub'>{svc.MOMENTOS.get(m.MenuMomento, m.MenuMomento)} · "
                    f"{plural(m.MenuComensales, 'comensal', 'comensales')}</div></div>{hecho}</div>")

        _filas([fila(m) for m in r.menu_hoy], "No hay comidas planificadas para hoy.")
        if r.menu_manana:
            nombres = ", ".join(m.receta.RecetaNombre for m in r.menu_manana)
            st.caption(f"Mañana: {nombres}")
        _boton_ir(":material/calendar_month: Planificar menú", "menu", "ini_ir_menu")


def _despensa(r: svc.ResumenInicio) -> None:
    with st.container(border=True):
        _titulo("Despensa")
        with st.container(key="ini_desp_met"):  # se apilan si la tarjeta es angosta (styles.py)
            c = st.columns(2)
        c[0].metric("Bajo stock", len(r.bajo_stock))
        c[1].metric("Por comprar", len(r.por_comprar))
        filas = [
            "<div class='ht-list-row'>"
            f"<div class='ht-list-main'>{escape(a.ArticuloNombre)}"
            f"<div class='ht-list-sub'>{escape(a.ArticuloPasillo or 'Sin pasillo')}</div></div>"
            f"<span class='ht-chip ht-chip-alert'>{num(a.ArticuloStock):g} / {num(a.ArticuloStockMinimo):g} "
            f"{escape(a.ArticuloUnidad or '')}</span></div>"
            for a in r.bajo_stock[:5]
        ]
        _filas(filas, "Todo el inventario está sobre el mínimo.")
        _boton_ir(":material/kitchen: Ver despensa", "despensa", "ini_ir_despensa")


def _listas(r: svc.ResumenInicio) -> None:
    with st.container(border=True):
        _titulo("Listas de compras pendientes")
        filas = []
        for l in r.listas_pendientes[:4]:
            items = len(l.detalles)
            total = f"<span class='ht-list-amount'>{moneda(l.ListaCompraTotal)}</span>" if l.ListaCompraTotal else ""
            filas.append(
                "<div class='ht-list-row'>"
                f"<div class='ht-list-main'>{icono_html('shopping_cart')} {escape(l.ListaCompraNombre)}"
                f"<div class='ht-list-sub'>{plural(items, 'artículo')} · {l.ListaCompraFecha.strftime('%d/%m/%Y')}</div>"
                f"</div>{total}</div>")
        _filas(filas, "No hay listas pendientes.")
        _boton_ir(":material/shopping_cart: Ir a compras", "compras", "ini_ir_compras")


def _calendario(db, hoy: date) -> None:
    """Mes en curso con los días anotados y lo próximo del calendario del hogar."""
    mes = hoy.replace(day=1)
    ultimo = (mes.replace(year=mes.year + mes.month // 12, month=mes.month % 12 + 1) - timedelta(days=1))
    del_mes = svc.listar_calendario(db, familia_id(), mes, ultimo)
    dias_con: dict[date, list] = {}
    for n in del_mes:
        dias_con.setdefault(n.CalendarioNotaFecha, []).append(n)
    proximas = svc.proximas_notas_calendario(db, familia_id(), hoy)
    # ini_cal: en el teléfono el mes y la lista se apilan (styles.py).
    with st.container(key="ini_cal"):
        c = st.columns([2, 3])
    with c[0].container(border=True):
        _titulo("Este mes")
        st.markdown(mini_calendario_html(mes, hoy, dias_con), unsafe_allow_html=True)
    with c[1].container(border=True):
        _titulo(f"Próximas notas y eventos · {svc.DIAS_PROXIMOS_CALENDARIO} días")
        _filas([fila_nota_html(n, con_fecha=True, hoy=hoy) for n in proximas[:6]],
               "No hay notas ni eventos en los próximos días.")
        if len(proximas) > 6:
            st.caption(f"… y {len(proximas) - 6} más.")
        _boton_ir(":material/event_note: Abrir calendario", "calendario", "ini_ir_calendario")


# ---------------------------------------------------------------------------
# Vista
# ---------------------------------------------------------------------------
def render(db) -> None:
    _encabezado(db)
    mostrar_flash()
    r = svc.resumen_inicio(db, familia_id())

    _periodo(db, r)
    with st.container(key="ini_kpis"), seccion_segura("los indicadores", db):
        _kpis(r)
    if r.cuentas_ocultas:
        st.caption(f":material/lock: Saldos, CDT, créditos, préstamos, deuda en tarjetas y patrimonio no incluyen "
                   f"{plural(r.cuentas_ocultas, 'cuenta privada', 'cuentas privadas')} de otra persona. De sus "
                   "movimientos solo suman los gastos del presupuesto.")

    _seccion("Calendario")
    with seccion_segura("el calendario", db):
        _calendario(db, r.hoy)

    _seccion("Finanzas")
    # En móvil los gráficos pasan al final (styles.py, .st-key-ini_graficos): primero lo diario, vencimientos y
    # menú de hoy. El título "Tendencias" solo se ve en móvil, donde quedan separados de Finanzas.
    with st.container(key="ini_graficos"):
        st.markdown("<div class='ht-section-title ht-solo-movil'>Tendencias</div>", unsafe_allow_html=True)
        c = st.columns([3, 2])
        with c[0], seccion_segura("la tendencia", db):
            _grafico_tendencia(r)
        with c[1], seccion_segura("los gastos por categoría", db):
            _grafico_categorias(r)
    c = st.columns(2)
    with c[0], seccion_segura("los vencimientos", db):
        _vencimientos(r)
    with c[1], seccion_segura("el presupuesto", db):
        _presupuesto(r)

    _seccion("Cocina")
    c = st.columns(3)
    with c[0], seccion_segura("el menú de hoy", db):
        _menu(r)
    with c[1], seccion_segura("la despensa", db):
        _despensa(r)
    with c[2], seccion_segura("las listas de compras", db):
        _listas(r)
