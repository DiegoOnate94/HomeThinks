"""Vista: Inicio (Dashboard) — resumen de finanzas y cocina del hogar en una sola pantalla."""
import calendar
from datetime import date, datetime, timedelta
from html import escape

import altair as alt
import pandas as pd
import streamlit as st

import reloj
import services as svc
import styles
from views.calendario import ABRIR_NUEVA, CLASE_TIPO, K_DIA, K_MES, fecha_larga, fila_nota_html
from views.common import (MESES, ajuste_inicio_mes, boton_ventana, color_ui, ejecutar, familia_id, icono_html, mes_corrido, moneda, mostrar_flash, navegar, num,
                          plural,
                          porcentaje, rango_periodo, seccion_segura, solo_lectura, usuario_id)
from views.finanzas import OPCION_TARJETAS, ventana_movimiento
from views.menu import CLAVE_RANGO, MOMENTOS_GRILLA, desmarcar_comida, preparar_comida
from views.sesion import sesion_ventana

DIAS = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"]
ICONO_VENCIMIENTO = {"Recurrente": "event_repeat", "Crédito": "request_quote", "Tarjeta": "credit_card",
                     "CDT": "savings", "Préstamo": "handshake"}
ICONO_MOMENTO = {"D": "coffee", "A": "lunch_dining", "S": "nutrition", "C": "dinner_dining"}
# Vencimientos que se marcan en el calendario (los CDT quedan solo en «Próximos vencimientos»): tipo -> (texto del
# botón de la ventana del día, destino en IR).
EN_CALENDARIO = {"Recurrente": ("Ver recurrentes", "recurrentes"), "Crédito": ("Ver créditos", "creditos"),
                 "Tarjeta": ("Ver tarjetas", "tarjetas"), "Préstamo": ("Ver préstamos", "prestamos")}
UMBRAL_ALERTA = 85
DIAS_MENU = 5  # días del menú en la primera fila del Dashboard
K_MENU = "ini_menu_corrido"  # días que se corrió ese menú desde hoy (0 = empieza hoy)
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
    "tarjetas": ("finanzas", OPCION_TARJETAS),
    "creditos": ("deudas", "Créditos"),
    "prestamos": ("deudas", "Préstamos"),
    "presupuestos": ("finanzas", "Presupuestos"),
    "menu": ("recetas", "Planificador de Menú"),
    "recetario": ("recetas", "Recetario"),
    "despensa": ("recetas", "Artículos y Despensa"),
    "compras": ("recetas", "Listas de Compras"),
    "calendario": ("calendario", "Calendario"),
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


def _delta(actual, anterior, mes_anterior: str) -> str | None:
    diferencia = num(actual) - num(anterior)
    if not num(actual) and not num(anterior):
        return None
    signo = "+" if diferencia >= 0 else "-"
    return f"{signo}{moneda(abs(diferencia))} vs. {mes_anterior}"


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
def _encabezado(db, lectura: bool) -> None:
    """Saludo y, a la derecha, «Registrar gasto», que abre la misma ventana de Transacciones."""
    perfil = svc.obtener_perfil_sesion(db, usuario_id(), familia_id())
    nombre = perfil.usuario_nombre.split()[0] if perfil.usuario_nombre else ""
    hoy = reloj.hoy()
    with st.container(key="ini_encabezado"):
        c = st.columns([3, 2], vertical_alignment="center")
    with c[0]:
        styles.render_page_header(f"{_saludo(reloj.ahora())}, {nombre}".rstrip(", "),
                                  f"{_fecha_larga(hoy)} · {perfil.familia_nombre}")
    if not lectura:
        with c[1]:
            boton_ventana(":material/add: Registrar gasto", ventana_movimiento, key="ini_btn_gasto", derecha=True,
                          type="primary", help="Registra un gasto o un ingreso en una cuenta")


# (paso de svc.PASOS_GUIA, título, explicación, destino en IR; None = abre la ventana de registrar)
GUIA = (
    ("cuentas", "Crea tus cuentas", "Banco, efectivo y tarjetas, con lo que hay hoy en cada una.", "cuentas"),
    ("movimientos", "Registra un gasto", "O un ingreso. Así empiezan a moverse los saldos y los totales del mes.", None),
    ("presupuestos", "Define un presupuesto", "Un tope al mes, por ejemplo para mercado: verás cuánto te queda.",
     "presupuestos"),
    ("articulos", "Anota tu despensa", "Artículo por artículo o todos juntos desde un archivo de Excel.", "despensa"),
    ("menu", "Planifica una comida", "Crea una receta y asígnala a un día.", "menu"),
    ("compras", "Haz la lista de compras", "Sale del menú y de lo que se está acabando.", "compras"),
)


def _guia(pasos: dict[str, bool]) -> None:
    """Primeros pasos: se marcan solos con lo que la familia va registrando. Desaparece al terminar o al ocultarla."""
    with st.container(border=True):
        with st.container(key="ini_guia_titulo", horizontal=True, vertical_alignment="center"):
            hechos = sum(pasos[p] for p in svc.PASOS_GUIA)
            st.markdown(f"**Primeros pasos** · {hechos} de {len(svc.PASOS_GUIA)}  \n<small>Empieza por lo que más te "
                        "sirva.</small>", unsafe_allow_html=True, width="stretch")
            if st.button("Ocultar", key="ini_guia_ocultar", type="tertiary",
                         help="Quita esta guía para toda la familia"):
                ejecutar(svc.ocultar_guia, familia_id(), usuario_id(), ok="Guía oculta. Todo sigue en el menú.")
        for paso, titulo, detalle, destino in GUIA:
            if paso == "menu" and not pasos["recetas"]:  # sin recetas, el planificador no tiene qué asignar
                destino = "recetario"
            with st.container(key=f"ini_guia_paso_{paso}", horizontal=True, vertical_alignment="center"):
                if pasos[paso]:
                    st.markdown(f":green[:material/check_circle:] {titulo}", width="stretch")
                    continue
                st.markdown(f":material/radio_button_unchecked: **{titulo}**  \n<small>{detalle}</small>",
                            unsafe_allow_html=True, width="stretch")
                if destino is None:
                    boton_ventana("Abrir", ventana_movimiento, key="ini_guia_registrar", ancho="content", help=titulo)
                else:
                    st.button("Abrir", key=f"ini_guia_ir_{paso}", on_click=navegar, args=IR[destino], help=titulo)


def _periodo(db, r: svc.ResumenInicio) -> None:
    """Fechas del mes en curso y el ajuste de su día de inicio."""
    with st.container(key="ini_periodo", horizontal=True, vertical_alignment="center",
                      horizontal_alignment="distribute"):
        nombre, fechas = MESES[r.periodo.mes - 1], rango_periodo(r.periodo)
        st.markdown(f"Mes en curso: **{fechas}** (presupuesto de {nombre.lower()})" if mes_corrido(r.periodo)
                    else f"**{nombre}** · {fechas}", width="content")
        ajuste_inicio_mes(db, "ini_mes")


def _kpis(r: svc.ResumenInicio) -> None:
    mes_ant = r.tendencia[-2].mes if len(r.tendencia) > 1 else (r.periodo.mes - 2) % 12 + 1
    # Si el mes no empieza el día 1, «vs. dic» el 27 de diciembre confundiría.
    mes_ant = "mes anterior" if mes_corrido(r.periodo) else _mes_corto(mes_ant).lower()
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
        if mes_corrido(r.periodo):
            st.caption(f"{_mes_corto(r.periodo.mes)} {str(r.periodo.anio)[2:]} es el mes en curso: {rango_periodo(r.periodo)}.")


def _grafico_categorias(r: svc.ResumenInicio) -> None:
    with st.container(border=True):
        _titulo("Gastos del mes por categoría" if mes_corrido(r.periodo)
                else f"Gastos de {MESES[r.periodo.mes - 1].lower()} por categoría")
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
                monto = f"<span class='{clase}'>{'+' if v.entrada else ''}{svc.fmt_monto(v.monto, v.moneda)}</span>"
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
        _titulo("Presupuesto del mes" if mes_corrido(r.periodo)
                else f"Presupuesto de {MESES[r.periodo.mes - 1].lower()}")
        if not r.presupuestos:
            st.markdown("<div class='ht-empty'>No hay presupuesto definido para este mes.</div>",
                        unsafe_allow_html=True)
        else:
            total, gastado = num(r.presupuesto_total), num(r.presupuesto_ejecutado)
            pct = gastado / total * 100 if total > 0 else 0
            with st.container(key="ini_pre_met"):  # se apilan si la tarjeta es angosta (styles.py)
                c = st.columns(2)
            c[0].metric("Gastado", moneda(gastado))
            c[1].metric("Disponible", _moneda_signo(total - gastado))
            st.progress(min(pct / 100, 1.0), text=f"{porcentaje(pct)} de {moneda(total)}")
            con_gasto = [e for e in r.presupuestos if e.ejecutado > 0]
            st.markdown("<div class='ht-list-sub' style='margin-top:0.75rem'>Donde más se ha gastado</div>",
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
            f"<span class='ht-chip ht-chip-alert'>{svc.fmt_cantidad(a.ArticuloStock)} / {svc.fmt_cantidad(a.ArticuloStockMinimo)} "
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


# ---------------------------------------------------------------------------
# Primera fila: menú de varios días y calendario del mes, con clic en cada comida y en cada día
# ---------------------------------------------------------------------------
def _ir_menu(d: date) -> None:
    """Callback: abre el Planificador de Menú en la semana que empieza en `d`."""
    st.session_state[CLAVE_RANGO] = (d, d + timedelta(days=6))
    navegar(*IR["menu"])


def _ir_calendario(d: date, nueva: bool = False) -> None:
    """Callback: abre el Calendario en el día `d` y, con `nueva`, su ventana «Nueva nota o evento»."""
    st.session_state[K_DIA] = d
    st.session_state[K_MES] = d.replace(day=1)
    if nueva:
        st.session_state[ABRIR_NUEVA] = True
    navegar(*IR["calendario"])


@st.dialog("Comida del menú", width="small", icon=":material/restaurant:")
def _ventana_comida(menu_id: int, fecha: date, momento: str, receta: str, comensales: int, preparado: bool,
                    lectura: bool) -> None:
    with st.container(key="ini_drawer_comida"):
        st.markdown(f"#### {escape(receta)}")
        st.caption(f"{fecha_larga(fecha)} · {svc.MOMENTOS.get(momento, momento)} · "
                   f"{plural(comensales, 'comensal', 'comensales')}")
        if preparado:
            st.markdown(":green[:material/check_circle:] Ya está preparada: sus ingredientes se descontaron del "
                        "inventario.")
        if not lectura:
            if not preparado:
                st.caption("Al marcarla se descuentan del inventario los ingredientes de la receta para esos "
                           "comensales.")
                if st.button(":material/check_circle: Marcar como preparada", type="primary", width="stretch",
                             key="ini_com_preparar"):
                    preparar_comida(menu_id, receta)
            elif st.button(":material/undo: Desmarcar (vuelve a pendiente)", width="stretch", key="ini_com_desmarcar",
                           help="Repone en el inventario lo que se descontó."):
                desmarcar_comida(menu_id, receta)
        if st.button(":material/calendar_month: Abrir el planificador", width="stretch", key="ini_com_planificador",
                     on_click=_ir_menu, args=(fecha,)):
            st.rerun()


def _fila_vencimiento(d: date, hoy: date, tipo: str, concepto: str, monto: str | None, entrada: bool) -> str:
    """Fila de un recurrente por registrar o de un pago de crédito, tarjeta o préstamo que vence ese día.
    `monto` None = no se puede mostrar (tarjeta privada de otra persona)."""
    chip = ("<span class='ht-chip ht-chip-alert'>Atrasado</span>" if d < hoy
            else "<span class='ht-chip ht-chip-alert'>Hoy</span>" if d == hoy else "")
    clase = "ht-list-amount ht-amount-in" if entrada else "ht-list-amount"
    sub = f"{'Ingreso' if entrada else 'Gasto'} recurrente" if tipo == "Recurrente" else tipo
    valor = "" if monto is None else f"<span class='{clase}'>{'+' if entrada else ''}{escape(monto)}</span>"
    return (f"<div class='ht-list-row'><div class='ht-list-main ht-list-wrap'>{icono_html(ICONO_VENCIMIENTO[tipo])} "
            f"{escape(concepto)}<div class='ht-list-sub'>{escape(sub)}</div></div>"
            f"<div class='ht-list-end'>{chip}{valor}</div></div>")


@st.dialog("Calendario", width="small", icon=":material/event_note:")
def _ventana_dia(d: date, hoy: date, vencen: list[tuple[str, str, str | None, bool]], lectura: bool) -> None:
    with st.container(key="ini_drawer_dia"), sesion_ventana() as db:
        notas = svc.listar_calendario(db, familia_id(), d, d)
        st.markdown(f"#### {fecha_larga(d)}")
        _filas([fila_nota_html(n) for n in notas] + [_fila_vencimiento(d, hoy, *v) for v in vencen],
               "No hay notas, eventos ni vencimientos este día.")
        if not lectura and st.button(":material/add: Agregar nota o evento", type="primary", width="stretch",
                                     key="ini_dia_nueva", on_click=_ir_calendario, args=(d, True)):
            st.rerun()
        if st.button(":material/event_note: Ver en el calendario", width="stretch", key="ini_dia_ver",
                     on_click=_ir_calendario, args=(d,)):
            st.rerun()
        for tipo in dict.fromkeys(v[0] for v in vencen):  # un botón por cada tipo que vence ese día
            texto, destino = EN_CALENDARIO[tipo]
            if st.button(f":material/{ICONO_VENCIMIENTO[tipo]}: {texto}", width="stretch", key=f"ini_dia_{destino}",
                         on_click=navegar, args=IR[destino]):
                st.rerun()


def _mover_menu(dias: int | None) -> None:
    """Callback: corre el menú esa cantidad de días; None vuelve a hoy."""
    st.session_state[K_MENU] = 0 if dias is None else st.session_state.get(K_MENU, 0) + dias


@st.fragment
def _menu_dias(hoy: date, lectura: bool) -> None:
    """Tarjeta del menú. Es un fragmento: al cambiar de día solo se vuelve a consultar el menú, no todo el Dashboard."""
    with sesion_ventana() as db, seccion_segura("el menú", db):
        _grilla_menu(db, hoy, lectura)


def _grilla_menu(db, hoy: date, lectura: bool) -> None:
    """DIAS_MENU días desde hoy (o corridos con las flechas) en grilla días × momentos, como la «Vista de la
    semana» del Planificador (views/menu.py, grilla_semana). Cada comida es un botón que abre su ventana (preparar o ir al planificador)."""
    corrido = st.session_state.get(K_MENU, 0)
    dias = [hoy + timedelta(days=corrido + i) for i in range(DIAS_MENU)]
    otro_mes = any((d.year, d.month) != (hoy.year, hoy.month) for d in dias)
    por_dia: dict[date, list] = {}
    comidas = svc.listar_menu(db, familia_id(), dias[0], dias[-1])
    for m in comidas:
        por_dia.setdefault(m.MenuDiaFecha, []).append(m)
    momentos = MOMENTOS_GRILLA + (["S"] if any(m.MenuMomento == "S" for m in comidas) else [])
    elegida = None
    anchos = [1.35] + [1] * DIAS_MENU
    # Sin st.container(border=True): el contenedor del fragmento ya toma el estilo de tarjeta de styles.py.
    with st.container(key="ini_menu_cab", horizontal=True, vertical_alignment="center",
                      horizontal_alignment="distribute"):
        st.markdown("<div class='ht-card-title'>Menú</div>", unsafe_allow_html=True, width="content")
        with st.container(key="ini_menu_nav", horizontal=True, gap="small", width="content"):
            st.button(":material/chevron_left:", key="ini_menu_ant", help="Día anterior",
                      on_click=_mover_menu, args=(-1,))
            st.button("Hoy", key="ini_menu_hoy", help="Volver a hoy", on_click=_mover_menu, args=(None,),
                      disabled=not corrido)
            st.button(":material/chevron_right:", key="ini_menu_sig", help="Día siguiente",
                      on_click=_mover_menu, args=(1,))
    # ini_semana: en el teléfono la grilla se desplaza de lado, con el momento fijo (styles.py).
    with st.container(key="ini_semana"):
        cab = st.columns(anchos, gap="small")
        for col, d in zip(cab[1:], dias):
            clase = "ht-ini-th" + (" ht-hoy" if d == hoy else "") + (" ht-con-mes" if otro_mes else "")
            # Si se ven días de otro mes, el mes va en el primer día y en cada día 1.
            mes = f" {_mes_corto(d.month)}" if otro_mes and (d == dias[0] or d.day == 1) else ""
            col.markdown(f"<div class='{clase}'>{DIAS[d.weekday()][:3]} {d.day}{mes}</div>",
                         unsafe_allow_html=True)
        for mo in momentos:
            cols = st.columns(anchos, gap="small")
            cols[0].markdown(f"<div class='ht-ini-momento'>{icono_html(ICONO_MOMENTO.get(mo, 'restaurant'))} "
                             f"{escape(svc.MOMENTOS.get(mo, mo))}</div>", unsafe_allow_html=True)
            for col, d in zip(cols[1:], dias):
                del_momento = [m for m in por_dia.get(d, []) if m.MenuMomento == mo]
                if not del_momento:
                    col.markdown("<div class='ht-ini-vacio'>—</div>", unsafe_allow_html=True)
                for m in del_momento:
                    clave = f"ini_hecha_{m.MenuDiaId}" if m.MenuDiaPreparado else f"ini_comida_{m.MenuDiaId}"
                    ayuda = (f"{m.receta.RecetaNombre} · {plural(m.MenuComensales, 'comensal', 'comensales')}"
                             + (" · preparada" if m.MenuDiaPreparado else ""))
                    with col.container(key=clave):
                        if st.button(m.receta.RecetaNombre, key=f"{clave}_b", type="tertiary", width="stretch",
                                     help=ayuda):
                            elegida = m
    if not comidas:
        st.caption("No hay comidas planificadas en estos días.")
    if st.button(":material/calendar_month: " + ("Ver el planificador" if lectura else "Planificar menú"), key="ini_ir_menu", width="stretch",
                 on_click=_ir_menu, args=(dias[0],)):
        st.rerun()  # sale del fragmento: sin esto solo se volvería a dibujar la tarjeta
    # Borde izquierdo del color de cada receta, como en la grilla del Planificador.
    st.html("<style>" + "".join(
        f".st-key-ini_{'hecha' if m.MenuDiaPreparado else 'comida'}_{m.MenuDiaId} button"
        f"{{border-left-color:{escape(color_ui(m.receta.RecetaColorUI))} !important}}" for m in comidas) + "</style>")
    if elegida is not None:
        _ventana_comida(elegida.MenuDiaId, elegida.MenuDiaFecha, elegida.MenuMomento, elegida.receta.RecetaNombre,
                        elegida.MenuComensales, bool(elegida.MenuDiaPreparado), lectura)


@st.fragment
def _dias_mes(hoy: date, marcas: dict[date, tuple[str, str]], vencen: dict[date, list[tuple[str, str, str | None, bool]]],
              lectura: bool) -> None:
    """Mes en curso, un botón por día. Es un fragmento: al pulsar un día se abre su ventana sin recargar el Dashboard.
    `marcas`: {día con algo: (sufijos de su clave, títulos)}; `vencen`: {día: [(tipo, concepto, monto, entra dinero)]}."""
    elegido = None
    # ini_cal_grid: 7 columnas también en el teléfono; hoy resaltado, un punto en los días con notas
    # y una raya con vencimientos (sufijos _hoy, _ev = con evento, _no = solo notas, _ve; ver styles.py).
    with st.container(key="ini_cal_grid"):
        cab = st.columns(7)
        for col, nombre in zip(cab, DIAS):
            col.markdown(f"<div class='ht-cal-cab'>{nombre[:2]}</div>", unsafe_allow_html=True)
        for semana in calendar.Calendar(firstweekday=0).monthdatescalendar(hoy.year, hoy.month):
            cols = st.columns(7)
            for col, d in zip(cols, semana):
                if d.month != hoy.month:
                    continue
                marca, ayuda = marcas.get(d, ("", None))
                with col.container(key=f"ini_cd_{d.isoformat()}{marca}{'_hoy' if d == hoy else ''}"):
                    if st.button(str(d.day), key=f"ini_cb_{d.isoformat()}", type="tertiary", width="stretch",
                                 help=ayuda):
                        elegido = d
    if elegido is not None:
        _ventana_dia(elegido, hoy, vencen.get(elegido, []), lectura)


def _calendario(db, r: svc.ResumenInicio, lectura: bool) -> None:
    """Mes en curso: cada día es un botón que abre sus notas, eventos y vencimientos (`EN_CALENDARIO`); debajo, las
    próximas notas (los próximos vencimientos ya salen en su tarjeta)."""
    hoy = r.hoy
    mes = hoy.replace(day=1)
    ultimo = (mes.replace(year=mes.year + mes.month // 12, month=mes.month % 12 + 1) - timedelta(days=1))
    dias_con: dict[date, list] = {}
    # Una sola consulta para el mes y para lo próximo, que puede pasar al mes siguiente.
    notas_todas = svc.listar_calendario(db, familia_id(), mes,
                                        max(ultimo, hoy + timedelta(days=svc.DIAS_PROXIMOS_CALENDARIO)))
    for n in notas_todas:
        dias_con.setdefault(n.CalendarioNotaFecha, []).append(n)
    # Ya vienen en el resumen: no se consultan. DIAS_VENCIMIENTOS (30) alcanza siempre hasta el fin del mes.
    vencen: dict[date, list[tuple[str, str, str | None, bool]]] = {}
    for v in r.vencimientos:
        if v.tipo in EN_CALENDARIO:
            monto = None if v.monto is None else svc.fmt_monto(v.monto, v.moneda)
            vencen.setdefault(v.fecha, []).append((v.tipo, v.concepto, monto, v.entrada))
    marcas = {}
    for d in dias_con.keys() | vencen.keys():
        notas, del_dia = dias_con.get(d, []), vencen.get(d, [])
        sufijo = ("_ev" if any(n.CalendarioNotaTipo == "E" for n in notas) else "_no") if notas else ""
        marcas[d] = (sufijo + ("_ve" if del_dia else ""),
                     ", ".join([n.CalendarioNotaTitulo for n in notas] + [v[1] for v in del_dia]))
    with st.container(border=True):
        _titulo(f"{MESES[mes.month - 1]} {mes.year}")
        with st.container(key="ht_frag_ini_calendario"):
            _dias_mes(hoy, marcas, vencen, lectura)
        st.markdown(f"<div class='ht-leyenda'><span><i class='{CLASE_TIPO['E']}'></i>Evento</span>"
                    f"<span><i class='{CLASE_TIPO['N']}'></i>Nota</span>"
                    "<span><i class='ht-cal-vencimiento'></i>Vencimiento</span></div>", unsafe_allow_html=True)
        proximas = svc.proximas_notas_calendario(notas_todas, hoy)
        if proximas:
            st.markdown(f"<div class='ht-ini-dia'>Próximos {svc.DIAS_PROXIMOS_CALENDARIO} días</div>",
                        unsafe_allow_html=True)
            _filas([fila_nota_html(n, con_fecha=True, hoy=hoy) for n in proximas[:3]], "")
            if len(proximas) > 3:
                st.caption(f"… y {len(proximas) - 3} más.")
        st.button(":material/event_note: Abrir calendario", key="ini_ir_calendario", width="stretch",
                  on_click=_ir_calendario, args=(hoy,))


# ---------------------------------------------------------------------------
# Vista
# ---------------------------------------------------------------------------
def render(db) -> None:
    lectura = solo_lectura(db)
    _encabezado(db, lectura)
    mostrar_flash()
    r = svc.resumen_inicio(db, familia_id())
    if r.guia and not lectura:
        with seccion_segura("la guía de primeros pasos", db):
            _guia(r.guia)

    # Primera fila: menú de varios días y calendario. En el teléfono todo se apila y styles.py cambia el orden (claves
    # ini_dia, ini_fin, ini_cocina e ini_graficos): saldo, vencimientos, menú, calendario, presupuesto, cocina y gráficos.
    with st.container(key="ini_dia"):
        c = st.columns([3, 2])
    with c[0]:
        _menu_dias(r.hoy, lectura)
    with c[1], seccion_segura("el calendario", db):
        _calendario(db, r, lectura)

    _periodo(db, r)
    with st.container(key="ini_kpis"), seccion_segura("los indicadores", db):
        _kpis(r)
    if r.cuentas_ocultas:
        st.caption(f":material/lock: Saldos, CDT, créditos, préstamos, deuda en tarjetas y patrimonio no incluyen "
                   f"{plural(r.cuentas_ocultas, 'cuenta privada', 'cuentas privadas')} de otra persona. De sus "
                   "movimientos solo suman los gastos del presupuesto.")
    # Los CDT y préstamos se cuentan aparte: siguen pendientes aunque se haya cerrado su cuenta.
    otra_moneda = [plural(n, uno, varios) for n, uno, varios in (
        (r.cuentas_otra_moneda, "cuenta con sus movimientos", "cuentas con sus movimientos"),
        (r.cdts_otra_moneda, "CDT", "CDT"), (r.prestamos_otra_moneda, "préstamo", "préstamos")) if n]
    if otra_moneda:
        lista = " y ".join(filter(None, (", ".join(otra_moneda[:-1]), otra_moneda[-1])))
        st.caption(f":material/currency_exchange: Los totales son en pesos: no incluyen lo que está en otra moneda "
                   f"({lista}).")

    _seccion("Finanzas")
    # En móvil los gráficos pasan al final (styles.py, .st-key-ini_graficos). El título "Tendencias" solo se ve en móvil, donde quedan separados de Finanzas.
    with st.container(key="ini_graficos"):
        st.markdown("<div class='ht-section-title ht-solo-movil'>Tendencias</div>", unsafe_allow_html=True)
        c = st.columns([3, 2])
        with c[0], seccion_segura("la tendencia", db):
            _grafico_tendencia(r)
        with c[1], seccion_segura("los gastos por categoría", db):
            _grafico_categorias(r)
    with st.container(key="ini_fin"):
        c = st.columns(2)
    with c[0], seccion_segura("los vencimientos", db):
        _vencimientos(r)
    with c[1], seccion_segura("el presupuesto", db):
        _presupuesto(r)

    with st.container(key="ini_cocina"):
        _seccion("Cocina")
        c = st.columns(2)
    with c[0], seccion_segura("la despensa", db):
        _despensa(r)
    with c[1], seccion_segura("las listas de compras", db):
        _listas(r)
