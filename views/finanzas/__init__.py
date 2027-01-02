"""Vistas del módulo Finanzas: Mis Cuentas, Transacciones (movimientos y transferencias), Tarjetas (estado de
cuenta, compras a cuotas y pago) y Categorías y Etiquetas (una página por opción del menú lateral)."""
from datetime import date
from html import escape
from typing import Iterable

import streamlit as st

import reloj
import services as svc
import styles  # Sistema de Diseño Paper Card (el CSS se inyecta desde app.py)
from database import SessionLocal
from views.common import (MESES, boton_ventana, ejecutar, en_lectura, familia_id, flash, mes_corrido, moneda, mostrar_flash, navegar, num, pedir_recarga, plural, porcentaje,
                          firma_filas, rango_periodo, recargar_si_pedido, restaurar_seleccion, selector_id, usuario_id)
from views.sesion import sesion_ventana

# Texto exacto de la opción del menú lateral (app.py) para los botones que llevan a Tarjetas.
OPCION_TARJETAS = "Tarjetas"
TIPOS_MOV = list(svc.TIPOS_MOVIMIENTO)  # ["Ingreso", "Gasto"]
TABLA_NONCE = "fin_tabla_nonce"
TRA_NONCE = "fin_tabla_tra_nonce"
MOV_RECIENTES = 25


etiqueta_cuenta = svc.etiqueta_cuenta  # "Nombre (Ahorro|Crédito · disponible $X)"


def es_moneda_base(cuenta) -> bool:
    return cuenta.moneda is None or cuenta.moneda.MonedaId == svc.DEFAULT_MONEDA_ID


def monto_cuenta(valor, cuenta) -> str:
    """'$ 1.000.000' para COP; 'US$ 250,00' o '€ 250,00' para otras monedas (el símbolo ya las distingue)."""
    return svc.fmt_monto(valor, cuenta.moneda)


def moneda_de(cuenta):
    """La función que escribe un monto en la moneda de la cuenta: '$ 1.000.000' o 'US$ 45,50'."""
    return lambda valor: svc.fmt_monto(valor, cuenta.moneda)


def formato_campo(base: bool = True) -> dict:
    """Paso y decimales de un campo de dinero: sin decimales en COP (`base`), con 2 en otras monedas."""
    return {"step": 10000.0, "format": "%.0f"} if base else {"step": 10.0, "format": "%.2f"}


AYUDA_SUMA = "Puedes sumar aquí mismo: escribe 12000+8500 y queda el total."


def tasa_cambio(valor: float) -> str:
    """'3.998,00'"""
    return f"{valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def input_monto(contenedor, etiqueta: str, cuenta, key: str, **kwargs) -> float:
    """number_input en la moneda de la cuenta: sin decimales en COP, con 2 decimales en otras monedas."""
    return contenedor.number_input(f"{etiqueta} ({svc.codigo_moneda(cuenta)})", min_value=0.0,
                                   **formato_campo(es_moneda_base(cuenta)), key=key, **kwargs)


def input_sale_de_cuenta(cuenta, importe: float, key: str) -> float | None:
    """Al pagar algo que está en pesos (`importe`: la cuota de un crédito, una lista de compras) con una cuenta en
    otra moneda, pide cuánto salió de ella y muestra la tasa. None si la cuenta es en pesos."""
    if es_moneda_base(cuenta):
        return None
    codigo = svc.codigo_moneda(cuenta)
    monto = input_monto(st, "Sale de la cuenta", cuenta, key,
                        help="Lo que te descontaron, en la moneda de la cuenta, según el cambio que te aplicaron.")
    pesos = svc.fmt_monto(importe, None)
    if monto > 0 and importe > 0:
        st.caption(f":material/currency_exchange: {monto_cuenta(monto, cuenta)} por {pesos}. Tasa aplicada: 1 {codigo} = "
                   f"{tasa_cambio(importe / monto)} COP. Este gasto no suma en los totales del mes ni en el presupuesto.")
    else:
        st.caption(f":material/currency_exchange: La cuenta es en {codigo}: indica cuánto salió de ella para pagar "
                   f"{pesos}.")
    return monto


def texto_disponible(contenedor, cuenta) -> None:
    """Debajo de un selector con `etiqueta_cuenta_corta`: el saldo o el cupo (no el de una cuenta privada ajena)."""
    if not svc.saldo_visible(cuenta):
        contenedor.caption(":material/lock: Cuenta privada")
        return
    tarjeta = cuenta.CuentaTipo == "TCR"
    valor = cuenta.CuentaCupoDisponible if tarjeta else cuenta.CuentaSaldoActual
    contenedor.caption(f"{'Cupo disponible' if tarjeta else 'Disponible'}: {monto_cuenta(valor, cuenta)}")


def avisar_saldo(cuenta, importe: float) -> None:
    """Aviso (no impide guardar) si un gasto deja en negativo una cuenta de ahorros. El cupo de una tarjeta lo valida
    el servicio."""
    if cuenta.CuentaTipo == "TCR" or not svc.saldo_visible(cuenta):
        return
    saldo = num(cuenta.CuentaSaldoActual)
    if importe > 0 and importe > saldo:
        st.warning(f"'{svc.nombre_cuenta(cuenta)}' tiene {monto_cuenta(saldo, cuenta)} y este gasto es de "
                   f"{monto_cuenta(importe, cuenta)}: la cuenta quedará en negativo. Revisa la cuenta o el monto.")


def indice_principal(cuentas: list) -> int:
    """Posición de la cuenta principal en la lista (0 si no está): preselección de los selectores de cuenta."""
    return next((i for i, c in enumerate(cuentas) if c.CuentaEsPrincipal), 0)


def indice_origen_pago(origenes: list, tarjeta, importe: float) -> int:
    """Cuenta para pagar la tarjeta: la principal si le alcanza el saldo; si no, la primera de la misma moneda
    a la que le alcance; si ninguna alcanza, la principal."""
    def alcanza(c) -> bool:
        # Una cuenta privada ajena no se sugiere: hacerlo revelaría si le alcanza el saldo.
        return svc.saldo_visible(c) and c.MonedaId == tarjeta.MonedaId and num(c.CuentaSaldoActual) >= importe

    principal = indice_principal(origenes)
    if alcanza(origenes[principal]):
        return principal
    return next((i for i, c in enumerate(origenes) if alcanza(c)), principal)


def etiqueta_subcategoria(s) -> str:
    return f"{s.categoria.CategoriaNombre} › {s.SubCategoriaNombre}"


def ejecutar_baja(fn, *args, nombre: str, aviso=None) -> None:
    """Elimina o inactiva (si tiene histórico) y avisa cuál de las dos ocurrió. `aviso`: el `st.empty()` con la
    nota de encima del botón, que el error reemplaza; si el botón es lo último de una ventana, debajo no se vería."""
    with SessionLocal() as db:
        try:
            eliminada = fn(db, *args)
        except svc.ServiceError as e:
            (aviso or st).error(str(e))
            return
    flash(f"'{nombre}' eliminada." if eliminada else
          f"'{nombre}' tiene movimientos asociados: se inactivó para conservar el histórico.")
    st.rerun()


# ---------------------------------------------------------------------------
# Mis Cuentas
# ---------------------------------------------------------------------------
def form_editar_tarjeta(t) -> None:
    formato = formato_campo(es_moneda_base(t))["format"]
    with st.form(f"form_edit_tcr_{t.CuentaId}", border=False):
        st.markdown("**:material/edit: Datos de la tarjeta**")
        # "_par2_" en la key: dos campos por línea en el teléfono (ver styles.py).
        with st.container(key=f"cta_tcr_par2_cupo_{t.CuentaId}"):
            cupo = st.number_input("Cupo total", min_value=0.0, value=num(t.CuentaCupoTotal), step=100000.0,
                                   format=formato)
            manejo = st.number_input("Cuota de manejo", min_value=0.0, value=num(t.CuentaCuotaManejo),
                                     step=1000.0, format=formato)
        with st.container(key=f"cta_tcr_par2_dias_{t.CuentaId}"):
            c = st.columns(2)
        corte = c[0].number_input("Día de corte", min_value=1, max_value=31, value=int(t.CuentaDiaCorte or 15))
        pago = c[1].number_input("Día de pago", min_value=1, max_value=31, value=int(t.CuentaDiaPago or 30))
        if st.form_submit_button("Guardar", type="primary"):
            ejecutar(svc.actualizar_cuenta, familia_id(), t.CuentaId, cupo_total=cupo, dia_corte=corte,
                     dia_pago=pago, cuota_manejo=manejo, ok=f"'{t.CuentaNombre}' actualizada.")


AYUDA_PRIVADA = ("Solo el titular ve los saldos, CDT, créditos y préstamos (y, si es una tarjeta de crédito, la tarjeta). De sus movimientos, los demás solo ven los gastos que cuentan "
                 "en el presupuesto. Para marcarla debes ser tú el titular.")


def linea_titular(c, titulares: dict) -> str:
    """'Titular: …' con su ícono, para st.markdown con unsafe_allow_html (Mis Cuentas y Tarjetas)."""
    icono = ":material/person:" if c.CuentaTitularId else ":material/group:"
    privada = " · :material/lock: Privada" if svc.cuenta_privada(c) else ""
    return f"<small>{icono} Titular: {escape(titulares[c.CuentaTitularId])}{privada}</small>"


def selector_titular(contenedor, etiqueta: str, titulares: dict, actual: int | None = None, **kwargs) -> int | None:
    """Elige un miembro o toda la familia (None). En el selector la familia es 0: None sería 'sin selección'."""
    ids = [i or 0 for i in titulares]
    return contenedor.selectbox(etiqueta, ids, index=ids.index(actual or 0),
                                format_func=lambda i: titulares[i or None], **kwargs) or None


def form_titular_cuenta(c, titulares: dict) -> None:
    """Cambiar el titular: un miembro o toda la familia (None)."""
    with st.form(f"form_tit_cta_{c.CuentaId}", border=False):
        st.markdown("**:material/person: Titular**")
        # Sin fila "_par2_": en el teléfono el nombre necesita toda la línea para no cortarse.
        titular_id = selector_titular(st, "Titular de la cuenta", titulares, c.CuentaTitularId)
        privada = st.checkbox("Cuenta privada", value=c.CuentaPrivada, help=AYUDA_PRIVADA)
        if st.form_submit_button("Guardar titular"):
            ejecutar(svc.actualizar_cuenta, familia_id(), c.CuentaId, titular_id=titular_id, privada=privada,
                     ok=f"Titular de '{c.CuentaNombre}': {titulares[titular_id]}"
                        + (" (cuenta privada)." if privada else "."))


AYUDA_COMPARTIR = ("Crea la cuenta en la otra familia con el mismo saldo (o cupo) y su historial, también las compras "
                   "si es una tarjeta. Desde entonces, lo que se registre en cualquiera de las dos aparece en ambas y "
                   "el saldo es siempre el mismo. Las categorías son de cada familia: se usan las del mismo nombre "
                   "si existen allá.")


def linea_compartida(compartida: list) -> str:
    """'Compartida con …', para st.markdown con unsafe_allow_html (vacío si no está compartida)."""
    if not compartida:
        return ""
    return ("<small>:material/share: Compartida con "
            f"{escape(', '.join(v.familia_nombre for v in compartida))}</small>")


def form_compartir_cuenta(db, c, compartida: list) -> None:
    """Compartir la cuenta con otra familia del usuario, o dejar de compartirla."""
    disponibles = svc.familias_para_compartir(db, familia_id(), c, usuario_id())
    if not compartida and not disponibles:
        return
    st.markdown("**:material/share: Compartir con otra familia**")
    for v in compartida:
        st.caption(f"En «{v.familia_nombre}» se llama '{v.cuenta_nombre}'.")
        if st.button(f":material/close: Dejar de compartir con {v.familia_nombre}", width="stretch",
                     key=f"fin_nocomp_{c.CuentaId}_{v.cuenta_id}",
                     help="Esa familia conserva la cuenta con su saldo y sus movimientos, pero ya no se sincronizan."):
            ejecutar(svc.dejar_de_compartir, familia_id(), c.CuentaId, v.familia_id,
                     ok=f"'{c.CuentaNombre}' ya no se comparte con {v.familia_nombre}.")
    if not disponibles:
        return
    por_id = {f.familia_id: f.nombre for f in disponibles}
    with st.form(f"form_comp_cta_{c.CuentaId}", border=False):
        st.caption(AYUDA_COMPARTIR)
        destino = st.selectbox("Familia", list(por_id), format_func=por_id.get)
        if st.form_submit_button(":material/share: Compartir cuenta"):
            ejecutar(svc.compartir_cuenta, familia_id(), c.CuentaId, destino, usuario_id(),
                     ok=f"'{c.CuentaNombre}' ahora también está en {por_id[destino]}.")


def aviso_privada(c, titulares: dict) -> None:
    """Lo que ve de una cuenta privada quien no es su titular, en lugar de los saldos."""
    que = "la deuda, el cupo y las compras" if c.CuentaTipo == "TCR" else "el saldo"
    st.caption(f":material/lock: Cuenta privada: solo {escape(titulares[c.CuentaTitularId])} ve {que}. De sus "
               "movimientos, los demás solo ven los gastos del presupuesto.")


def liberar_privada(db, c) -> None:
    """Para un administrador, si el titular ya no está en la familia."""
    if not svc.puede_liberar_cuenta(db, familia_id(), c):
        return
    st.caption("El titular ya no está en la familia. Como administrador puedes quitar la privacidad.")
    if st.button("Quitar privacidad", key=f"fin_liberar_{c.CuentaId}", width="stretch"):
        ejecutar(svc.liberar_cuenta_privada, familia_id(), c.CuentaId,
                 ok=f"'{c.CuentaNombre}' ya no es privada.")


def form_moneda_cuenta(c, monedas: list) -> None:
    """Cambiar la moneda de una cuenta (solo si aún no tiene movimientos ni bolsillos)."""
    if len(monedas) < 2:
        return
    por_id = {m.MonedaId: m for m in monedas}
    with st.form(f"form_mon_cta_{c.CuentaId}", border=False):
        st.markdown("**:material/currency_exchange: Moneda**")
        ids = list(por_id)
        st.caption("Solo se puede cambiar si la cuenta no tiene movimientos, transferencias ni bolsillos.")
        # Sin fila "_par2_": en el teléfono el nombre de la moneda necesita toda la línea para no cortarse.
        mon_id = st.selectbox("Nueva moneda", ids, index=ids.index(c.MonedaId) if c.MonedaId in ids else 0,
                              format_func=lambda i: etiqueta_moneda(por_id[i]))
        if st.form_submit_button("Cambiar moneda", type="primary"):
            ejecutar(svc.actualizar_cuenta, familia_id(), c.CuentaId, moneda_id=mon_id,
                     ok=f"'{c.CuentaNombre}' ahora está en {por_id[mon_id].MonedaCodigo}.")


def etiqueta_moneda(m) -> str:
    return f"{m.MonedaCodigo} · {m.MonedaNombre} ({m.MonedaSimbolo or m.MonedaCodigo})"


def resumen_cdts_cuenta(c, cdts: list) -> None:
    """CDT activos asociados a la cuenta (la gestión de cada uno está en la página 'CDT')."""
    if not cdts:
        return
    capital = sum(num(x.CDTMontoInvertido) for x in cdts)
    proximo = min(x.CDTFechaVencimiento for x in cdts)
    st.caption(f":material/savings: {plural(len(cdts), 'CDT activo', 'CDT activos')} · capital {monto_cuenta(capital, c)} · próximo vencimiento "
               f"{proximo.strftime('%d/%m/%Y')} — cobros y liquidación en 'CDT'.")


def tarjeta_cuenta(db, c, cuentas_raiz: list, compras_tcr: dict, titulares: dict, estado=None,
                   cdts: list = (), compartida: list = (), bolsillos: list = ()) -> None:
    """`bolsillos`: los activos de la cuenta, por nombre."""
    def moneda(valor) -> str:  # montos en la moneda de esta cuenta
        return svc.fmt_monto(valor, c.moneda)

    with st.container(border=True):
        es_tcr = c.CuentaTipo == "TCR"
        tipo = ("<b style='letter-spacing:1.2px'>TARJETA DE CRÉDITO</b>" if es_tcr
                else svc.TIPOS_CUENTA[c.CuentaTipo])
        detalle = " · ".join(x for x in (svc.codigo_moneda(c), c.CuentaEntidad) if x)
        st.markdown(f"**{':material/star: ' if c.CuentaEsPrincipal else ''}{escape(c.CuentaNombre)}**  \n"
                    f"<small>{':material/credit_card:' if es_tcr else ':material/account_balance:'} {tipo}"
                    f"{' · ' + escape(detalle) if detalle else ''}</small>  \n"
                    f"{linea_titular(c, titulares)}"
                    + (f"  \n{linea_compartida(compartida)}" if compartida else ""), unsafe_allow_html=True)
        if not svc.saldo_visible(c):
            aviso_privada(c, titulares)
            liberar_privada(db, c)
            return
        if es_tcr:
            total = num(c.CuentaCupoTotal)
            disponible = num(c.CuentaCupoDisponible)
            # Con key: en tarjetas angostas las dos métricas se apilan en vez de cortarse (ver styles.py).
            with st.container(key=f"cta_met_{c.CuentaId}"):
                m = st.columns(2)
            m[0].metric("Deuda actual", moneda(max(total - disponible, 0)))
            m[1].metric("Cupo disponible", moneda(disponible))
            st.caption(f"Disponible {moneda(disponible)} de {moneda(total)}")
            usado = min(max((total - disponible) / total, 0.0), 1.0) if total > 0 else 0.0
            st.progress(usado, text=f"Cupo utilizado: {porcentaje(100 * usado, 0)}")
            st.caption(f":material/calendar_month: Día de corte: {c.CuentaDiaCorte or '—'} · Día límite de pago: {c.CuentaDiaPago or '—'}"
                       f" · Cuota de manejo: {moneda(c.CuentaCuotaManejo)}")
            if estado is not None:
                if estado.minimo_pendiente > 0:
                    st.caption(f":material/payments: Pago mínimo {moneda(estado.minimo_pendiente)} · total "
                               f"{moneda(estado.pago_total)} · vence {estado.fecha_pago.strftime('%d/%m/%Y')}")
                if estado.corte_pagado:
                    st.caption(f":material/check_circle: Pago mínimo del corte {estado.corte_pagado.strftime('%d/%m/%Y')} cubierto.")
            if compras_tcr.get(c.CuentaId):
                n, saldo = compras_tcr[c.CuentaId]
                st.caption(f":material/receipt_long: {plural(n, 'compra registrada', 'compras registradas')} · saldo {moneda(saldo)} — detalle y pago en "
                           "'Tarjetas'.")
        else:
            if bolsillos:
                with st.container(key=f"cta_met_{c.CuentaId}"):
                    m = st.columns(2)
                m[0].metric("Saldo total", moneda(svc.saldo_total_cuenta(c, bolsillos)))
                m[1].metric("Disponible", moneda(c.CuentaSaldoActual),
                            help="Saldo libre de la cuenta: lo que no está en ningún bolsillo.")
                lista_bolsillos(c, bolsillos)
            else:
                st.metric("Saldo actual", moneda(c.CuentaSaldoActual))
            if num(c.CuentaSaldoActual) < 0:
                st.caption(":material/warning: Saldo negativo: registra un ingreso o ajusta el saldo inicial.")
            resumen_cdts_cuenta(c, list(cdts))
        if en_lectura():
            return
        # Con key: si la tarjeta es angosta, los dos botones se apilan en vez de cortarse (ver styles.py).
        with st.container(key=f"{'ht_frag_opc' if es_tcr else 'cta_acc'}_{c.CuentaId}"):
            acciones_cuenta(c.CuentaId, c.CuentaNombre, es_tcr)


# Los botones que abren una ventana van en un st.fragment: al pulsarlos solo se ejecutan ellos y la ventana, sin volver
# a cargar la página de detrás. Reciben valores simples; el contenedor donde se llaman lleva una key que styles.py
# conoce (ht_frag_*, cta_acc_*, bol_row_*), porque el del fragmento se vería como otra tarjeta.

@st.fragment
def acciones_cuenta(cuenta_id: int, nombre: str, es_tcr: bool) -> None:
    """"Abrir CDT" (solo débito / ahorros) y "Opciones" de una cuenta."""
    c = [st] if es_tcr else st.columns(2)
    if not es_tcr and c[0].button(":material/savings: Abrir CDT", key=f"fin_cdt_{cuenta_id}", width="stretch",
                                  help="Abre un CDT asociado a esta cuenta: el capital sale de aquí y aquí "
                                       "llegan los intereses."):
        from views.finanzas import cdt  # import diferido: cdt.py importa de este módulo
        cdt.dialogo_nuevo_cdt(cuenta_id)
    if c[-1].button(":material/tune: Opciones", key=f"fin_opc_{cuenta_id}", width="stretch",
                    help=f"{'Datos' if es_tcr else 'Bolsillos'}, titular, compartir, moneda o eliminar '{nombre}'"):
        ventana_opciones_cuenta(cuenta_id, nombre)


# Ventanas corredizas (como en Cocina): st.dialog con position="right", panel a todo el alto que entra desde la
# derecha. Leen con `sesion_ventana()` porque se vuelven a ejecutar solas al cambiar sus campos; al guardar,
# ejecutar() recarga la página y la ventana se cierra. styles.py les pone fondo blanco (st-key-cta_drawer_*).

def _cuentas_en_ventana(db) -> dict:
    """{CuentaId: cuenta o bolsillo} de la familia, para tomar de una sola consulta lo que usa la ventana."""
    return {x.CuentaId: x for x in svc.listar_cuentas(db, familia_id(), con_bolsillos=False)}


def ventana_opciones_cuenta(cuenta_id: int, nombre: str) -> None:
    """Abre la ventana con el nombre de la cuenta en el título (@st.dialog fija el título al decorar)."""
    st.dialog(f"Opciones: {nombre}", width="medium", position="right",
              icon=":material/tune:")(_contenido_opciones_cuenta)(cuenta_id)


def _contenido_opciones_cuenta(cuenta_id: int) -> None:
    with st.container(key="cta_drawer_opciones"), sesion_ventana() as db:
        cuentas = _cuentas_en_ventana(db)
        c = cuentas.get(cuenta_id)
        if c is None or not svc.saldo_visible(c):
            st.info("Esta cuenta ya no está disponible. Cierra la ventana para actualizar la página.")
            return
        opciones_cuenta(db, c, list(cuentas.values()), svc.opciones_titular(db, familia_id(), c),
                        svc.familias_compartidas(db, c), svc.listar_monedas(db))


def opciones_cuenta(db, c, cuentas: list, titulares: dict, compartida: list, monedas: list) -> None:
    """Contenido de "Opciones" de una cuenta, una sección tras otra. `cuentas`: todas, con sus bolsillos en la lista
    (no usar `c.bolsillos`, que consultaría)."""
    es_tcr = c.CuentaTipo == "TCR"
    if not c.CuentaEsPrincipal and st.button(":material/star: Marcar como principal", key=f"fin_ppal_{c.CuentaId}",
                                             width="stretch"):
        ejecutar(svc.actualizar_cuenta, familia_id(), c.CuentaId, es_principal=True,
                 ok=f"'{c.CuentaNombre}' es ahora la cuenta principal.")
    if es_tcr:
        form_editar_tarjeta(c)
    else:
        form_nuevo_bolsillo(c)
    form_compartir_cuenta(db, c, compartida)
    form_titular_cuenta(c, titulares)
    if not es_tcr and not any(x.CuentaPadreId == c.CuentaId for x in cuentas):
        form_mover_a_bolsillo(c, [x for x in cuentas if x.CuentaPadreId is None])
    if not compartida:
        form_moneda_cuenta(c, list(monedas))
    st.divider()
    aviso = st.empty()
    aviso.caption("Si la cuenta tiene movimientos se inactiva en lugar de eliminarse.")
    if st.button(":material/delete: Eliminar cuenta", key=f"fin_del_cta_{c.CuentaId}", width="stretch"):
        ejecutar_baja(svc.eliminar_cuenta, familia_id(), c.CuentaId, nombre=c.CuentaNombre, aviso=aviso)


def lista_bolsillos(padre, bolsillos) -> None:
    """Bolsillos de la cuenta con su saldo, % del total y acciones."""
    total = num(svc.saldo_total_cuenta(padre, bolsillos))

    def moneda(valor) -> str:  # los bolsillos van en la moneda de su cuenta
        return svc.fmt_monto(valor, padre.moneda)

    st.markdown("<small style='font-weight:700;letter-spacing:1.2px;text-transform:uppercase;"
                f"color:{styles.SUBTITULO}'>:material/wallet: Bolsillos</small>", unsafe_allow_html=True)
    for b in bolsillos:
        # El contenedor con key mantiene barra y botón en una fila en móvil (ver styles.py), para que el
        # "Opciones" del bolsillo no se confunda con el de la cuenta.
        with st.container(key=f"bol_row_{b.CuentaId}"):
            saldo = num(b.CuentaSaldoActual)
            fila_bolsillo(b.CuentaId, b.CuentaNombre, min(max(saldo / total, 0.0), 1.0) if total > 0 else 0.0,
                          f"{':material/star: ' if b.CuentaEsPrincipal else ''}{b.CuentaNombre} · {moneda(saldo)}")


@st.fragment
def fila_bolsillo(bolsillo_id: int, nombre: str, parte: float, texto: str) -> None:
    """Un bolsillo: barra con su saldo (`parte` del total de la cuenta) y "Gestionar", que abre su ventana."""
    if en_lectura():
        st.progress(parte, text=texto)
        return
    c = st.columns([3.4, 1.6], vertical_alignment="center")
    c[0].progress(parte, text=texto)
    if c[1].button(":material/tune: Gestionar", key=f"fin_opc_bol_{bolsillo_id}", width="stretch",
                   help=f"Mover dinero, renombrar o eliminar '{nombre}'"):
        ventana_opciones_bolsillo(bolsillo_id, nombre)


def ventana_opciones_bolsillo(bolsillo_id: int, nombre: str) -> None:
    st.dialog(f"Bolsillo: {nombre}", width="medium", position="right",
              icon=":material/wallet:")(_contenido_opciones_bolsillo)(bolsillo_id)


def _contenido_opciones_bolsillo(bolsillo_id: int) -> None:
    with st.container(key="cta_drawer_bolsillo"), sesion_ventana() as db:
        cuentas = _cuentas_en_ventana(db)
        b = cuentas.get(bolsillo_id)
        padre = cuentas.get(b.CuentaPadreId) if b is not None else None
        if padre is None:
            st.info("Este bolsillo ya no está disponible. Cierra la ventana para actualizar la página.")
            return
        opciones_bolsillo(padre, b)


def opciones_bolsillo(padre, b) -> None:
    """Contenido de "Opciones" de un bolsillo: mover dinero, renombrar, independizar o eliminar."""
    form_mover_dinero_bolsillo(padre, b)
    st.divider()
    with st.form(f"form_ren_bol_{b.CuentaId}", border=False):
        with st.container(key=f"bol_ren_par2_{b.CuentaId}"):
            nuevo = st.text_input("Nombre", value=b.CuentaNombre)
            renombrar = st.form_submit_button("Renombrar")
        if renombrar:
            ejecutar(svc.actualizar_cuenta, familia_id(), b.CuentaId, nombre=nuevo,
                     ok=f"Bolsillo renombrado a '{nuevo}'.")
    if st.button(":material/north_east: Convertir en cuenta independiente", key=f"fin_sacar_bol_{b.CuentaId}"):
        ejecutar(svc.mover_cuenta, familia_id(), b.CuentaId, None,
                 ok=f"'{b.CuentaNombre}' es ahora una cuenta independiente.")
    aviso = st.empty()
    aviso.caption("Si el bolsillo tiene movimientos se inactiva en lugar de eliminarse. Antes devuelve su "
                  "saldo a la cuenta con **Mover dinero**.")
    if st.button(":material/delete: Eliminar bolsillo", key=f"fin_del_bol_{b.CuentaId}"):
        ejecutar_baja(svc.eliminar_cuenta, familia_id(), b.CuentaId, nombre=b.CuentaNombre, aviso=aviso)


def form_mover_dinero_bolsillo(padre, bolsillo) -> None:
    """Transferencia entre la cuenta y uno de sus bolsillos (no cuenta como ingreso ni gasto)."""
    hacia = f"De {padre.CuentaNombre} al bolsillo"
    desde = f"Del bolsillo a {padre.CuentaNombre}"
    with st.form(f"form_mov_bol_{bolsillo.CuentaId}", clear_on_submit=True, border=False):
        st.markdown("**:material/sync_alt: Mover dinero**")
        sentido = st.radio("Sentido", [hacia, desde], key=f"fin_mov_bol_sentido_{bolsillo.CuentaId}")
        st.caption(f"Disponible en la cuenta {svc.fmt_monto(padre.CuentaSaldoActual, padre.moneda)} · en el "
                   f"bolsillo {svc.fmt_monto(bolsillo.CuentaSaldoActual, padre.moneda)}. No cuenta como gasto.")
        with st.container(key=f"bol_mov_par2_{bolsillo.CuentaId}"):
            monto = input_monto(st, "Monto", padre, f"fin_mov_bol_monto_{bolsillo.CuentaId}")
            mover = st.form_submit_button("Mover", type="primary")
        if mover:
            if monto <= 0:
                st.error("Escribe un monto mayor que cero.")
                return
            origen, destino = (padre, bolsillo) if sentido == hacia else (bolsillo, padre)
            with SessionLocal() as s:
                try:
                    svc.registrar_transferencia(s, origen.CuentaId, destino.CuentaId, monto, reloj.hoy(),
                                                usuario_id(), "", familia_id=familia_id())
                except svc.ServiceError as e:
                    st.error(str(e))
                    return
            st.session_state[TRA_NONCE] = st.session_state.get(TRA_NONCE, 0) + 1
            flash(f"Se movieron {svc.fmt_monto(monto, padre.moneda)} de '{origen.CuentaNombre}' a "
                  f"'{destino.CuentaNombre}'.")
            st.rerun()


def form_nuevo_bolsillo(padre) -> None:
    with st.form(f"form_nuevo_bol_{padre.CuentaId}", clear_on_submit=True, border=False):
        st.markdown("**:material/wallet: Nuevo bolsillo**")
        with st.container(key=f"cta_bol_par2_{padre.CuentaId}"):
            nombre = st.text_input("Nombre", placeholder="Ej: Viaje")
            saldo = input_monto(st, "Saldo inicial", padre, f"fin_nuevo_bol_saldo_{padre.CuentaId}",
                                help="Dinero que ya tienes separado en este bolsillo.")
        if st.form_submit_button("Crear bolsillo", type="primary"):
            ejecutar(svc.crear_cuenta, familia_id(), nombre, "AHO", saldo_inicial=saldo, padre_id=padre.CuentaId,
                     usuario_id=usuario_id(), ok=f"Bolsillo '{nombre}' creado en {padre.CuentaNombre}.")


def form_mover_a_bolsillo(cuenta, cuentas_raiz) -> None:
    destinos = {c.CuentaId: c for c in cuentas_raiz if c.CuentaTipo == "AHO" and c.CuentaId != cuenta.CuentaId
                and c.MonedaId == cuenta.MonedaId}
    if not destinos:
        return
    with st.form(f"form_mover_bol_{cuenta.CuentaId}", border=False):
        st.markdown("**:material/south_east: Convertir en bolsillo de otra cuenta**")
        with st.container(key=f"cta_conv_par2_{cuenta.CuentaId}"):
            padre_id = st.selectbox("Cuenta", list(destinos), format_func=lambda i: destinos[i].CuentaNombre)
            convertir = st.form_submit_button("Convertir", type="primary")
        if convertir:
            ejecutar(svc.mover_cuenta, familia_id(), cuenta.CuentaId, padre_id,
                     ok=f"'{cuenta.CuentaNombre}' es ahora un bolsillo de {destinos[padre_id].CuentaNombre}.")


@st.dialog("Nueva cuenta", width="medium", position="right", icon=":material/add:")
def ventana_nueva_cuenta() -> None:
    with st.container(key="cta_drawer_nueva"):
        with sesion_ventana() as db:
            monedas = svc.listar_monedas(db)
            titulares = svc.opciones_titular(db, familia_id())
        form_nueva_cuenta(monedas, titulares)


def form_nueva_cuenta(monedas: list, titulares: dict) -> None:
    # Sin st.form: los campos cambian en vivo según el tipo (saldo para AHO; cupo y fechas para TCR).
    nonce_key = "fin_cta_nonce"
    n = st.session_state.get(nonce_key, 0)
    tipos = {"AHO": "Cuenta de Ahorro / Efectivo", "TCR": "Tarjeta de Crédito"}
    tipo = st.radio("Tipo de cuenta", list(tipos), format_func=tipos.get, horizontal=True,
                    key="fin_tipo_cuenta")
    # Grupo "_grupo2_": en el teléfono todas las filas se reparten de a dos campos por línea (ver styles.py).
    with st.container(key="cta_nueva_grupo2_cuenta"):
        filas = [st.columns(3) for _ in range(2 if tipo == "AHO" else 3)]
    c = filas[0]
    nombre = c[0].text_input("Nombre", placeholder="Ej: Bancolombia Ahorros" if tipo == "AHO"
                             else "Ej: Visa Oro", key=f"fin_cta_nombre_{n}")
    entidad = c[1].text_input("Entidad (opcional)", key=f"fin_cta_entidad_{n}")
    por_id = {m.MonedaId: m for m in monedas}
    moneda_id = c[2].selectbox("Moneda", list(por_id), format_func=lambda i: etiqueta_moneda(por_id[i]),
                               key=f"fin_cta_moneda_{n}")
    formato = formato_campo(moneda_id == svc.DEFAULT_MONEDA_ID)["format"]
    saldo = cupo = disponible = corte = pago = manejo = None
    if tipo == "AHO":
        c = filas[1]
        saldo = c[0].number_input("Saldo inicial", min_value=0.0, step=10000.0, format=formato,
                                  key=f"fin_cta_saldo_{n}")
        col_titular = c[1]
    else:
        c = filas[1]
        cupo = c[0].number_input("Cupo total", min_value=0.0, step=100000.0, format=formato,
                                 key=f"fin_cta_cupo_{n}")
        corte = c[1].number_input("Día de corte", min_value=1, max_value=31, value=15, step=1,
                                  key=f"fin_cta_corte_{n}")
        pago = c[2].number_input("Día de pago", min_value=1, max_value=31, value=30, step=1,
                                 key=f"fin_cta_pago_{n}")
        manejo = filas[2][0].number_input(
            "Cuota de manejo mensual", min_value=0.0, step=1000.0, format=formato, key=f"fin_cta_manejo_{n}",
            help="Cobro fijo del banco en cada corte; se suma al pago mínimo.")
        col_titular = filas[2][1]
        sin_deuda = st.checkbox("La tarjeta no tiene deuda (cupo disponible = cupo total)", value=True,
                                key=f"fin_cta_sin_deuda_{n}")
        if sin_deuda:
            disponible = cupo
            st.caption("Si la tarjeta ya tiene compras en cuotas, regístralas después en 'Tarjetas' "
                       "con **Registrar como gasto** desactivado: el cupo disponible se ajusta solo.")
        else:
            with st.container(key="cta_nueva_disponible"):
                c = st.columns(3)
            disponible = c[0].number_input(
                "Cupo disponible actual", min_value=0.0, max_value=max(cupo, 0.0), value=0.0,
                step=100000.0, format=formato, key=f"fin_cta_disp_{n}")
    titular_id = selector_titular(col_titular, "Titular", titulares, key=f"fin_cta_titular_{n}")
    privada = st.checkbox("Cuenta privada (solo el titular ve los saldos)", key=f"fin_cta_privada_{n}",
                          help=AYUDA_PRIVADA)
    principal = st.checkbox("Usar como cuenta principal (se preselecciona al cerrar compras)",
                            key=f"fin_cta_ppal_{n}")
    if st.button("Crear cuenta", type="primary", key="fin_cta_crear"):
        with SessionLocal() as db:
            try:
                svc.crear_cuenta(db, familia_id(), nombre, tipo, saldo_inicial=saldo, cupo_total=cupo,
                                 cupo_disponible=disponible, dia_corte=corte, dia_pago=pago, entidad=entidad,
                                 es_principal=principal, usuario_id=usuario_id(),
                                 cuota_manejo=manejo, moneda_id=moneda_id, titular_id=titular_id,
                                 privada=privada)
            except svc.ServiceError as e:
                st.error(str(e))
                return
        st.session_state[nonce_key] = n + 1  # limpia los campos
        flash(f"Cuenta '{nombre}' creada.")
        st.rerun()


def _ordenar_en_ventana(fn, *args, ok: str | None = None) -> None:
    """Como ejecutar(), pero solo redibuja la ventana (para subir o bajar varias cuentas seguidas)."""
    with SessionLocal() as db:
        try:
            fn(db, *args)
        except svc.ServiceError as e:
            st.toast(str(e), icon=":material/error:")
        else:
            if ok:
                st.toast(ok, icon=":material/check_circle:")
    st.rerun(scope="fragment")


@st.dialog("Ordenar cuentas", width="medium", position="right", icon=":material/swap_vert:",
           on_dismiss=pedir_recarga)
def ventana_orden_cuentas() -> None:
    with st.container(key="cta_drawer_orden"):
        with sesion_ventana() as db:
            raiz = [x for x in svc.listar_cuentas(db, familia_id(), con_bolsillos=False) if x.CuentaPadreId is None]
        panel_orden_cuentas(raiz)
        st.divider()
        if st.button("Listo", width="stretch", key="fin_orden_listo"):
            st.rerun()


def panel_orden_cuentas(raiz: list) -> None:
    """Ordena las cuentas a mano (subir/bajar) o automáticamente por un criterio."""
    with st.container(key="fin_orden_auto"):
        c = st.columns([3, 1], vertical_alignment="bottom")
    criterio = c[0].selectbox("Orden automático", list(svc.CRITERIOS_ORDEN_CUENTA),
                              format_func=svc.CRITERIOS_ORDEN_CUENTA.get, key="fin_orden_criterio")
    if c[1].button("Aplicar", type="primary", key="fin_orden_aplicar", width="stretch"):
        _ordenar_en_ventana(svc.ordenar_cuentas, familia_id(), criterio, ok="Cuentas ordenadas.")
    st.caption("O ajusta el orden a mano. Se aplica también en los selectores de cuenta.")
    for i, cta in enumerate(raiz):
        # fin_ordrow_: en móvil nombre y flechas quedan en una fila (ver styles.py).
        with st.container(key=f"fin_ordrow_{cta.CuentaId}"):
            fila = st.columns([6, 1, 1], vertical_alignment="center")
        icono = ":material/credit_card:" if cta.CuentaTipo == "TCR" else ":material/account_balance:"
        fila[0].markdown(f"{i + 1}. {icono} {':material/star: ' if cta.CuentaEsPrincipal else ''}{escape(cta.CuentaNombre)}")
        if fila[1].button(":material/arrow_upward:", key=f"fin_orden_up_{cta.CuentaId}", disabled=i == 0, help="Subir"):
            _ordenar_en_ventana(svc.mover_orden_cuenta, familia_id(), cta.CuentaId, -1)
        if fila[2].button(":material/arrow_downward:", key=f"fin_orden_down_{cta.CuentaId}", disabled=i == len(raiz) - 1,
                          help="Bajar"):
            _ordenar_en_ventana(svc.mover_orden_cuenta, familia_id(), cta.CuentaId, 1)


def aviso_ocultas(n: int, tarjetas: int = 0) -> None:
    if n:
        st.caption(f":material/lock: Los totales no incluyen {plural(n, 'cuenta privada', 'cuentas privadas')} "
                   "de otra persona." + (" Sus tarjetas de crédito no se muestran." if tarjetas else ""))


def seccion_cuentas(db, todas: list, cdts: list) -> None:
    """`todas`: las cuentas de la familia, también las tarjetas ocultas (solo para contarlas). `cdts`: los activos."""
    cuentas = svc.sin_tarjetas_ocultas(db, familia_id(), todas)
    por_moneda: dict[int, list] = {}
    visibles = [x for x in cuentas if svc.saldo_visible(x)]  # sin las privadas de otra persona
    for x in visibles:
        por_moneda.setdefault(x.MonedaId, []).append(x)
    with st.container(border=True):
        # Un bloque de totales por moneda: no se suman montos de monedas distintas.
        for mon_id, grupo in sorted(por_moneda.items(), key=lambda kv: kv[0] != svc.DEFAULT_MONEDA_ID):
            mon = grupo[0].moneda
            fm = lambda v, mon=mon: svc.fmt_monto(v, mon)  # noqa: E731
            ahorro_g = [x for x in grupo if x.CuentaTipo == "AHO"]
            tcr_g = [x for x in grupo if x.CuentaTipo == "TCR"]
            if len(por_moneda) > 1:
                st.caption(f":material/currency_exchange: {etiqueta_moneda(mon) if mon else 'COP'}")
            with st.container(key=f"cta_resumen_{mon_id}"):
                c = st.columns(3)
            c[0].metric("Saldo en débito / ahorros", fm(sum(num(x.CuentaSaldoActual) for x in ahorro_g)))
            if tcr_g:  # sin tarjetas en esa moneda, serían dos ceros sin sentido
                c[1].metric("Cupo disponible en tarjetas", fm(sum(num(x.CuentaCupoDisponible) for x in tcr_g)))
                c[2].metric("Deuda en tarjetas",
                            fm(sum(num(x.CuentaCupoTotal) - num(x.CuentaCupoDisponible) for x in tcr_g)))
        ocultas = [x for x in todas if x.CuentaPadreId is None and not svc.saldo_visible(x)]
        aviso_ocultas(len(ocultas), sum(1 for x in ocultas if x.CuentaTipo == "TCR"))
    raiz = [c for c in cuentas if c.CuentaPadreId is None]  # los bolsillos se muestran dentro de su cuenta
    bolsillos: dict[int, list] = {}  # listar_cuentas() ya los da por nombre
    for x in cuentas:
        if x.CuentaPadreId is not None:
            bolsillos.setdefault(x.CuentaPadreId, []).append(x)
    # Los miembros solo hacen falta para el nombre del titular.
    miembros = svc.listar_miembros(db, familia_id()) if any(x.CuentaTitularId for x in raiz) else []
    # Sin las tarjetas que no tienen días de corte / pago: solo si hay alguna se consultan aparte sus compras.
    estados = svc.estados_cuenta_tarjetas(db, visibles, con_reparto=False)
    sin_estado = any(x.CuentaTipo == "TCR" and x.CuentaId not in estados for x in visibles)
    resumen = svc.resumen_compras_tarjetas(db, familia_id()) if sin_estado else {
        i: (e.n_compras, e.saldo_compras) for i, e in estados.items() if e.n_compras}
    compras_tcr = {i: (n, num(saldo)) for i, (n, saldo) in resumen.items()}
    compartidas = svc.familias_compartidas_de(db, raiz)
    cdts_por_cuenta: dict[int, list] = {}
    for x in cdts:
        if x.CuentaId is not None:
            cdts_por_cuenta.setdefault(x.CuentaId, []).append(x)
    if cuentas:
        # Una sola fila de columnas que se reparte según el ancho (ver st-key-cta_grid en styles.py):
        # tres tarjetas por fila en pantallas anchas, dos en medianas y una en angostas.
        with st.container(key="cta_grid"):
            cols = st.columns(len(raiz))
        for col, cuenta in zip(cols, raiz):
            with col:
                tarjeta_cuenta(db, cuenta, raiz, compras_tcr,
                               svc.opciones_titular(db, familia_id(), cuenta, miembros=miembros),
                               estados.get(cuenta.CuentaId), cdts_por_cuenta.get(cuenta.CuentaId, []),
                               compartidas[cuenta.CuentaId], bolsillos.get(cuenta.CuentaId, []))
    else:
        st.info("Aún no hay cuentas." if en_lectura() else "Aún no tienes cuentas. Crea la primera con «Nueva cuenta», arriba.")


AUTO = "auto"


def selector_compra_pago(db, tarjeta, monto: float, key: str) -> tuple:
    """Elige a qué compra(s) de la tarjeta se aplica un pago y muestra cómo quedarán sus saldos.

    Devuelve (compra_id | None, aplicar_a_compras).
    """
    moneda = moneda_de(tarjeta)  # montos en la moneda de la tarjeta
    if not svc.saldo_visible(tarjeta):
        st.caption(":material/lock: Tarjeta privada: el pago se aplica a las compras más antiguas primero.")
        return None, True
    compras = svc.listar_compras_tarjeta(db, familia_id(), tarjeta.CuentaId, solo_con_saldo=True)
    if not compras:
        return None, True
    por_id = {x.CompraTarjetaId: x for x in compras}
    opciones = [AUTO, *por_id, None]
    eleccion = st.selectbox(
        "Aplicar el pago a", opciones, key=key, placeholder="No reducir el saldo de las compras",
        format_func=lambda i: "Automático: compras más antiguas primero" if i == AUTO else (
            "No reducir el saldo de las compras" if i is None else
            f"{por_id[i].CompraTarjetaDescripcion} · saldo {moneda(por_id[i].CompraTarjetaSaldo)} · "
            f"{por_id[i].CompraTarjetaFecha.strftime('%d/%m/%Y')}"),
        help="Lo que exceda la compra elegida se aplica a las más antiguas. Lo que supere el saldo de todas "
             "las compras solo reduce la deuda de la tarjeta.")
    if eleccion is None:
        return None, False
    compra_id = None if eleccion == AUTO else eleccion
    if monto > 0:
        plan = svc.previsualizar_pago_tarjeta(db, familia_id(), tarjeta.CuentaId, monto, compra_id)
        st.dataframe([{
            "Compra": c.CompraTarjetaDescripcion,
            "Saldo actual": moneda(c.CompraTarjetaSaldo),
            "Abono": moneda(parte),
            "Saldo nuevo": moneda(num(c.CompraTarjetaSaldo) - num(parte)),
        } for c, parte in plan], hide_index=True, width="stretch")
    return compra_id, True


def texto_aplicaciones(aplicadas, tarjeta) -> str:
    moneda = moneda_de(tarjeta)
    return "".join(f"\n- {desc}: −{moneda(m)}" for desc, m in aplicadas)


# ---------------------------------------------------------------------------
# Registrar Movimiento
# ---------------------------------------------------------------------------
def guardar_movimiento(nonce_key: str, **kwargs) -> None:
    with SessionLocal() as db:
        try:
            mov = svc.registrar_movimiento(db, familia_id(), usuario_id=usuario_id(), **kwargs)
            aplicadas = svc.aplicaciones_pago(db, movimiento_id=mov.MovimientoId)
            cuenta = svc.obtener_cuenta(db, familia_id(), mov.CuentaId)
            monto_txt = f"{svc.fmt_monto(kwargs['monto'], cuenta.moneda)} {svc.codigo_moneda(cuenta)}"
            abonado = texto_aplicaciones(aplicadas, cuenta)
        except svc.ServiceError as e:
            st.error(str(e))
            return
    st.session_state[nonce_key] = st.session_state.get(nonce_key, 0) + 1  # limpia monto y descripción
    st.session_state[TABLA_NONCE] = st.session_state.get(TABLA_NONCE, 0) + 1  # la tabla cambió: sin selección
    flash(f"{kwargs['tipo']} de {monto_txt} registrado."
          + (f"\n\nAbonado a las compras de la tarjeta:{abonado}" if aplicadas else ""))
    st.rerun()


def texto_devolucion(cuenta) -> str:
    """La cuenta donde se deshace un movimiento, para los textos de anular y eliminar."""
    destino = svc.cuenta_devolucion(cuenta)
    return f"'{destino.CuentaNombre}'" + ("" if destino is cuenta else
                                          f" (el bolsillo '{cuenta.CuentaNombre}' ya se eliminó)")


def panel_eliminacion(mov) -> None:
    """Confirma y ejecuta la eliminación definitiva del movimiento seleccionado."""
    activo = mov.MovimientoEstado == "A"
    es_ingreso = mov.TipoMovimientoId == svc.TIPOS_MOVIMIENTO["Ingreso"]
    cuenta = mov.cuenta
    with st.popover(f":material/delete: Eliminar movimiento #{mov.MovimientoId}"):
        st.markdown(f"**{'Ingreso' if es_ingreso else 'Gasto'} de {svc.fmt_monto_movimiento(mov)} "
                    f"{svc.codigo_moneda(cuenta)}** · "
                    f"{escape(cuenta.CuentaNombre)}", unsafe_allow_html=True)
        if activo:
            efecto = ("se resta del" if es_ingreso else "se devuelve al") + (
                " cupo disponible" if cuenta.CuentaTipo == "TCR" else " saldo")
            st.caption(f"El monto {efecto} de {texto_devolucion(cuenta)} y el movimiento se borra del histórico "
                       "(no se puede deshacer). Si era el gasto de una lista de compras, la lista queda sin gasto "
                       "registrado.")
        else:
            st.caption("El movimiento ya está anulado (su efecto en la cuenta ya se revirtió): solo se borra del "
                       "histórico. No se puede deshacer.")
        if st.button(":material/delete: Confirmar eliminación", type="primary", key=f"fin_eliminar_{mov.MovimientoId}"):
            with SessionLocal() as db:
                try:
                    lista_id = svc.eliminar_movimiento(db, mov.MovimientoId, familia_id=familia_id())
                except svc.ServiceError as e:
                    st.error(str(e))
                    return
            extra = f" La lista de compras #{lista_id} quedó sin gasto registrado." if lista_id else ""
            flash(f"Movimiento #{mov.MovimientoId} eliminado.{extra}")
            st.session_state[TABLA_NONCE] = st.session_state.get(TABLA_NONCE, 0) + 1
            st.rerun()


def con_subcategoria_actual(subcategorias: list, mov) -> list:
    """`subcategorias` más la que ya tiene el movimiento si está desactivada: sin ella, el selector mostraría «Sin
    subcategoría» y al guardar otro dato se perdería."""
    if mov.SubCategoriaId is None or any(s.SubCategoriaId == mov.SubCategoriaId for s in subcategorias):
        return subcategorias
    return [*subcategorias, mov.subcategoria]


def panel_subcategoria(mov, subcategorias: list) -> None:
    """Reclasifica el movimiento seleccionado en otra subcategoría (pasa al presupuesto de esa subcategoría)."""
    if mov.MovimientoEstado != "A" or mov.TransferenciaId is not None:
        return
    propias = [s for s in subcategorias if s.categoria.TipoMovimientoId == mov.TipoMovimientoId]
    por_sub = {s.SubCategoriaId: s for s in con_subcategoria_actual(propias, mov)}
    opciones = [None, *por_sub]
    es_gasto = mov.TipoMovimientoId == svc.TIPOS_MOVIMIENTO["Gasto"]
    titulo = "Subcategoría y presupuesto" if es_gasto else "Subcategoría"
    with st.popover(f":material/edit: {titulo} del movimiento #{mov.MovimientoId}", width="stretch"):
        sub_id = st.selectbox("Subcategoría", opciones, key=f"fin_mov_editsub_{mov.MovimientoId}",
                              placeholder="Sin subcategoría",
                              index=opciones.index(mov.SubCategoriaId) if mov.SubCategoriaId in opciones else 0,
                              format_func=lambda i: "Sin subcategoría" if i is None
                              else etiqueta_subcategoria(por_sub[i]))
        afecta = bool(mov.MovimientoAfectaPresupuesto)
        if es_gasto:
            afecta = toggle_presupuesto(mov, key=f"fin_mov_editpres_{mov.MovimientoId}")
        st.caption("Solo cambia la clasificación: el monto y la cuenta no se modifican."
                   + (" Un gasto pasa a contar en el presupuesto de la nueva subcategoría."
                      if es_gasto and es_moneda_base(mov.cuenta) else ""))
        sin_cambios = sub_id == mov.SubCategoriaId and afecta == bool(mov.MovimientoAfectaPresupuesto)
        if st.button("Guardar", type="primary", disabled=sin_cambios, key=f"fin_mov_editsub_ok_{mov.MovimientoId}"):
            st.session_state[TABLA_NONCE] = st.session_state.get(TABLA_NONCE, 0) + 1
            ejecutar(svc.actualizar_subcategoria_movimiento, familia_id(), mov.MovimientoId, sub_id,
                     afecta_presupuesto=afecta if es_gasto else None,
                     ok=f"Movimiento #{mov.MovimientoId} actualizado.")


def toggle_presupuesto(mov, key: str) -> bool:
    """Interruptor «Cuenta en el presupuesto» de un gasto (MovimientoAfectaPresupuesto). En otra moneda no se ofrece:
    esos gastos nunca suman al presupuesto."""
    if not es_moneda_base(mov.cuenta):
        st.caption(":material/currency_exchange: Los gastos en otra moneda no suman en los gastos del mes ni en el "
                   "presupuesto.")
        return bool(mov.MovimientoAfectaPresupuesto)
    return st.toggle("Cuenta en el presupuesto", value=bool(mov.MovimientoAfectaPresupuesto), key=key,
                     disabled=not svc.saldo_visible(mov.cuenta),
                     help="Desactívalo para que este gasto no sume al presupuesto de su subcategoría (por ejemplo, "
                          "un gasto que te reembolsan). Sigue contando en los gastos del mes y en el saldo.")


def panel_acciones(mov, subcategorias: list) -> None:
    """Acciones sobre el movimiento seleccionado: cambiar subcategoría, anular (conserva histórico) o eliminar."""
    if mov is None:
        st.caption("Selecciona una fila de la tabla para cambiar su subcategoría, anularlo o eliminarlo.")
        return
    panel_subcategoria(mov, subcategorias)
    c = st.columns(2)
    with c[0]:
        panel_anulacion(mov)
    with c[1]:
        panel_eliminacion(mov)


def panel_anulacion(mov) -> None:
    """Confirma y ejecuta la anulación del movimiento seleccionado."""
    if mov.MovimientoEstado != "A":
        st.caption(f"El movimiento #{mov.MovimientoId} ya está anulado.")
        return
    es_ingreso = mov.TipoMovimientoId == svc.TIPOS_MOVIMIENTO["Ingreso"]
    cuenta = mov.cuenta
    if cuenta.CuentaTipo == "TCR":
        efecto = "resta ese valor del cupo disponible" if es_ingreso else "devuelve ese valor al cupo disponible"
    else:
        efecto = "resta ese valor del saldo" if es_ingreso else "devuelve ese valor al saldo"
    with st.popover(f":material/block: Anular movimiento #{mov.MovimientoId}"):
        st.markdown(f"**{'Ingreso' if es_ingreso else 'Gasto'} de {svc.fmt_monto_movimiento(mov)} "
                    f"{svc.codigo_moneda(cuenta)}** · "
                    f"{escape(cuenta.CuentaNombre)}  \n<small>{escape(mov.MovimientoDescripcion or '')}</small>",
                    unsafe_allow_html=True)
        st.caption(f"La anulación {efecto} de {texto_devolucion(cuenta)}. El movimiento queda en el histórico como "
                   "anulado. Si era el gasto de una lista de compras, podrás volver a registrarlo desde esa lista.")
        if st.button(":material/block: Confirmar anulación", type="primary", key=f"fin_anular_{mov.MovimientoId}"):
            with SessionLocal() as db:
                try:
                    res = svc.anular_movimiento(db, familia_id(), mov.MovimientoId)
                except svc.ServiceError as e:
                    st.error(str(e))
                    return
            extra = (f" La lista de compras #{res.lista_compra_id} quedó sin gasto registrado."
                     if res.lista_compra_id else "")
            flash(f"Movimiento #{mov.MovimientoId} anulado; '{svc.cuenta_devolucion(cuenta).CuentaNombre}' quedó ajustada.{extra}")
            st.session_state[TABLA_NONCE] = st.session_state.get(TABLA_NONCE, 0) + 1  # limpia la selección
            st.rerun()


def form_movimiento(db) -> None:
    """Registro rápido de un Ingreso o Gasto."""
    cuentas = svc.listar_cuentas(db, familia_id(), con_bolsillos=False)
    nonce_key = "fin_mov_nonce"
    n = st.session_state.get(nonce_key, 0)
    if not cuentas:
        st.info("Primero crea una cuenta en 'Mis Cuentas'.")
    else:
        # Sin st.form: la categoría filtra las subcategorías en vivo.
        # Primero el monto, que es lo que la persona ya sabe. Filas con key: en el teléfono, Monto | Fecha y
        # Categoría | Subcategoría van de a dos (styles.py).
        with st.container(key="fin_mov_fila_1"):
            arriba = st.columns([2, 3, 3])
        with st.container(key="fin_mov_fila_2"):
            c = st.columns([3, 3, 3])
        tipo = arriba[0].radio("Tipo", TIPOS_MOV, index=1, horizontal=True, key="fin_mov_tipo")
        categorias = svc.listar_categorias(db, familia_id(), tipo)
        por_cat = {cat.CategoriaId: cat for cat in categorias}
        if creada := st.session_state.pop(f"fin_mov_nueva_{tipo}_creada", None):  # la que se acaba de crear, ya elegida
            st.session_state[f"fin_mov_cat_{tipo}"] = creada[0]
            st.session_state[f"fin_mov_sub_{tipo}_{creada[0]}"] = creada[1]
        sin_cat = "Elige una" if tipo == "Gasto" and categorias else "Sin categoría"  # obligatoria en un gasto
        # Otra clave sin categorías: el navegador guarda el texto de la opción y seguiría diciendo «Sin categoría».
        cat_id = c[1].selectbox("Categoría", [None, *por_cat],
                                key=f"fin_mov_cat_{tipo}" if por_cat else f"fin_mov_cat_vacia_{tipo}",
                                placeholder=sin_cat,
                                format_func=lambda i: sin_cat if i is None else por_cat[i].CategoriaNombre)
        subs = svc.subcategorias_activas(por_cat[cat_id]) if cat_id else []
        por_sub = {s.SubCategoriaId: s for s in subs}
        sub_id = c[2].selectbox("Subcategoría", [None, *por_sub], key=f"fin_mov_sub_{tipo}_{cat_id}",
                                placeholder="Ninguna",
                                format_func=lambda i: "Ninguna" if i is None
                                else por_sub[i].SubCategoriaNombre, disabled=not subs)
        por_cta = {cta.CuentaId: cta for cta in cuentas}
        cuenta_id = c[0].selectbox("Cuenta", list(por_cta), format_func=lambda i: svc.etiqueta_cuenta_corta(por_cta[i]),
                                   index=indice_principal(cuentas), key="fin_mov_cuenta")
        # La clave incluye la moneda: al cambiar a una cuenta en otra moneda el campo se recrea con su formato.
        cuenta_sel = por_cta[cuenta_id]
        texto_disponible(c[0], cuenta_sel)
        monto = input_monto(arriba[1], "Monto", cuenta_sel, f"fin_mov_monto_{n}_{cuenta_sel.MonedaId}",
                            help=f"{AYUDA_SUMA} El movimiento se registra en la moneda de la cuenta elegida.")
        fecha = arriba[2].date_input("Fecha", value=reloj.hoy(), format="DD/MM/YYYY", key=f"fin_mov_fecha_{n}")
        sin_ninguna = tipo == "Gasto" and not categorias  # familia nueva: nace sin categorías
        if sin_ninguna:
            st.info("Aún no tienes categorías de gasto. Crea una para este gasto o arma todas de una vez.",
                    icon=":material/category:")
        crear_categoria_aqui(tipo, [cat.CategoriaNombre for cat in categorias], f"fin_mov_nueva_{tipo}", abierta=sin_ninguna)
        omitir_cat = False
        if sin_ninguna:
            with st.expander("Armar todas mis categorías", key="fin_mov_armar"):
                form_armar_categorias(db, en_formulario=True)
            omitir_cat = st.checkbox("Registrar sin categoría", key="fin_mov_sin_cat",
                                     help="El gasto no contará en ningún presupuesto. Puedes clasificarlo después en "
                                          "Transacciones.")
        descripcion = st.text_input("Descripción (opcional)", key=f"fin_mov_desc_{n}", max_chars=250)
        extra = {}
        es_tarjeta = cuenta_sel.CuentaTipo == "TCR"
        # Un gasto con tarjeta se guarda como compra (CompraTarjeta): sin ella no saldría en Tarjetas.
        es_compra = es_tarjeta and tipo == "Gasto"
        compra, valido = {}, True
        if es_compra:
            st.markdown("##### :material/credit_card: Compra con tarjeta")
            with st.container(key="trx_tcr_opciones"):
                propuestas = svc.etiquetas_con_subcategoria(db, familia_id())
                compra, valido = opciones_compra(cuenta_sel, monto, f"fin_mov_tcr_{cuenta_id}_{n}", propuestas,
                                                 sugerir_sin_gasto=False)
                if compra["registrar_gasto"]:
                    compra["subcategorias_etiquetas"] = selector_subcategorias_etiquetas(
                        compra["etiquetas"], [s for cat in categorias for s in svc.subcategorias_activas(cat)],
                        f"fin_mov_tcr_{cuenta_id}_{n}", propuestas)
        elif es_tarjeta:
            st.caption(":material/credit_card: Un **Ingreso** en una tarjeta de crédito registra un pago (libera cupo y "
                       "reduce el saldo de las compras).")
            compra_id, aplicar = selector_compra_pago(db, cuenta_sel, monto, key=f"fin_mov_compra_{cuenta_id}")
            extra = {"compra_tarjeta_id": compra_id, "aplicar_a_compras": aplicar}
        elif not es_moneda_base(cuenta_sel):
            st.caption(f":material/currency_exchange: Este {tipo.lower()} es en otra moneda: no suma en los totales del mes"
                       f"{' ni en el presupuesto' if tipo == 'Gasto' else ''}.")
        # Un gasto sin subcategoría no suma a ningún presupuesto: se exige (la elección se conserva al
        # registrar, porque las claves de categoría y subcategoría no dependen del nonce).
        con_gasto = tipo == "Gasto" and compra.get("registrar_gasto", True)
        subs_etq = compra.get("subcategorias_etiquetas") or {}
        repartido = monto > 0 and sum(m for e, m in compra.get("etiquetas", []) if subs_etq.get(e)) >= monto
        falta_sub = con_gasto and not repartido and not omitir_cat and (cat_id is None or (bool(subs) and sub_id is None))
        if tipo == "Gasto":
            avisar_saldo(cuenta_sel, monto)
        # Por qué el botón está deshabilitado.
        falta = [texto for texto, si in (("escribir el monto", monto <= 0),
                                         ("elegir la categoría" if categorias else "crear la categoría", falta_sub and cat_id is None),
                                         ("elegir la subcategoría", falta_sub and cat_id is not None),
                                         ("corregir el reparto entre etiquetas", not valido)) if si]
        if falta:
            lista = " y ".join([", ".join(falta[:-1]), falta[-1]] if len(falta) > 1 else falta)
            st.caption(f":material/info: Para registrar falta {lista}.")
        if st.button(f"Registrar {tipo.lower()}", type="primary", disabled=monto <= 0 or falta_sub or not valido,
                     key="fin_mov_guardar"):
            if es_compra:
                # La compra exige descripción: si falta, el nombre de su clasificación.
                nombre = (descripcion.strip() or (por_sub[sub_id].SubCategoriaNombre if sub_id else "")
                          or (por_cat[cat_id].CategoriaNombre if cat_id else "") or "Compra con tarjeta")
                guardar_compra(nonce_key, cuenta_sel, nombre, monto, fecha, categoria_id=cat_id,
                               subcategoria_id=sub_id, **compra)
                return
            guardar_movimiento(nonce_key, cuenta_id=cuenta_id, tipo=tipo, monto=monto, fecha=fecha,
                               categoria_id=cat_id, subcategoria_id=sub_id, descripcion=descripcion, **extra)


# ---------------------------------------------------------------------------
# Transferencias y pago de tarjetas
# ---------------------------------------------------------------------------
def form_transferencia(db) -> None:
    """Transferencia entre cuentas propias (incluye pago de tarjeta, avance y bolsillos)."""
    cuentas = svc.listar_cuentas(db, familia_id(), con_bolsillos=False)
    nonce_key = "fin_tra_nonce"
    n = st.session_state.get(nonce_key, 0)
    if len(cuentas) < 2:
        st.info("Necesitas al menos dos cuentas activas para transferir entre ellas.")
    else:
        por_cta = {c.CuentaId: c for c in cuentas}
        ids = list(por_cta)
        # Filas con key: en el teléfono las cuentas van a todo el ancho y Monto | Fecha juntos (styles.py).
        with st.container(key="fin_tra_fila_1"):
            c = st.columns(2)
        origen_id = c[0].selectbox("Cuenta origen", ids, format_func=lambda i: svc.etiqueta_cuenta_corta(por_cta[i]),
                                   index=indice_principal(cuentas), key="fin_tra_origen")
        destinos = [i for i in ids if i != origen_id]
        destino_id = c[1].selectbox("Cuenta destino", destinos,
                                    format_func=lambda i: svc.etiqueta_cuenta_corta(por_cta[i]),
                                    key=f"fin_tra_destino_{origen_id}")
        origen, destino = por_cta[origen_id], por_cta[destino_id]
        texto_disponible(c[0], origen)
        texto_disponible(c[1], destino)
        cambio = origen.MonedaId != destino.MonedaId
        par = f"{origen_id}_{destino_id}"  # el formato del monto depende de las monedas elegidas
        with st.container(key="fin_tra_fila_2"):
            c = st.columns([2, 2, 3])
        monto = input_monto(c[0], "Sale de origen" if cambio else "Monto", origen, f"fin_tra_monto_{n}_{par}",
                            help=AYUDA_SUMA)
        fecha = c[1].date_input("Fecha", value=reloj.hoy(), format="DD/MM/YYYY", key=f"fin_tra_fecha_{n}")
        descripcion = c[2].text_input("Descripción (opcional)", max_chars=250, key=f"fin_tra_desc_{n}")
        monto_destino = None
        if cambio:
            c = st.columns([2, 5], vertical_alignment="bottom")
            monto_destino = input_monto(c[0], "Llega a destino", destino, f"fin_tra_monto_dest_{n}_{par}",
                                        help="Lo que efectivamente recibe la cuenta destino según el cambio "
                                             "que te aplicaron.")
            if monto > 0 and monto_destino > 0:
                cod_o, cod_d = svc.codigo_moneda(origen), svc.codigo_moneda(destino)
                if monto_destino >= monto:
                    tasa = f"1 {cod_o} = {tasa_cambio(monto_destino / monto)} {cod_d}"
                else:
                    tasa = f"1 {cod_d} = {tasa_cambio(monto / monto_destino)} {cod_o}"
                c[1].caption(f":material/currency_exchange: Cambio de moneda {cod_o} → {cod_d}. Tasa aplicada: {tasa}")
            else:
                c[1].caption(f":material/currency_exchange: Cambio de moneda {svc.codigo_moneda(origen)} → {svc.codigo_moneda(destino)}: "
                             "indica lo que sale de la cuenta origen y lo que llega a la destino.")
        llega = monto_destino if cambio else monto
        pago = {}
        if destino.CuentaTipo == "TCR":
            deuda = num(destino.CuentaCupoTotal) - num(destino.CuentaCupoDisponible)
            st.caption(f":material/credit_card: Pago de tarjeta: libera cupo en '{destino.CuentaNombre}'"
                       + (f" (deuda actual {monto_cuenta(deuda, destino)})." if svc.saldo_visible(destino) else "."))
            compra_id, aplicar = selector_compra_pago(db, destino, llega, key=f"fin_tra_compra_{destino_id}")
            pago = {"compra_tarjeta_id": compra_id, "aplicar_a_compras": aplicar}
        elif origen.CuentaTipo == "TCR":
            st.caption(f":material/credit_card: Avance: consume cupo de '{origen.CuentaNombre}'.")
        st.caption("Las transferencias no cuentan como ingreso ni gasto en los totales ni en el presupuesto.")
        if st.button("Transferir", type="primary", disabled=monto <= 0 or (cambio and not monto_destino),
                     key="fin_tra_guardar"):
            with SessionLocal() as s:
                try:
                    t = svc.registrar_transferencia(s, origen_id, destino_id, monto, fecha, usuario_id(),
                                                    descripcion, familia_id=familia_id(),
                                                    monto_destino=monto_destino, **pago)
                    aplicadas = svc.aplicaciones_pago(s, transferencia_id=t.TransferenciaId)
                except svc.ServiceError as e:
                    st.error(str(e))
                else:
                    st.session_state[nonce_key] = n + 1
                    st.session_state[TRA_NONCE] = st.session_state.get(TRA_NONCE, 0) + 1
                    recibido = f" (llegaron {monto_cuenta(monto_destino, destino)})" if cambio else ""
                    flash(f"Transferencia de {monto_cuenta(monto, origen)} de '{origen.CuentaNombre}' a "
                          f"'{destino.CuentaNombre}' registrada{recibido}."
                          + (f"\n\nAbonado a las compras de la tarjeta:{texto_aplicaciones(aplicadas, destino)}"
                             if aplicadas else ""))
                    st.rerun()


def texto_tasa(t) -> str:
    """Tasa de una transferencia con cambio, expresada como '1 <moneda fuerte> = X <moneda débil>'."""
    if t.TransferenciaMontoDestino is None:
        return "—"
    sale, llega = num(t.TransferenciaMonto), num(t.TransferenciaMontoDestino)
    cod_o, cod_d = svc.codigo_moneda(t.cuenta_origen), svc.codigo_moneda(t.cuenta_destino)
    if not sale or not llega:
        return "—"
    if llega >= sale:
        return f"1 {cod_o} = {tasa_cambio(llega / sale)} {cod_d}"
    return f"1 {cod_d} = {tasa_cambio(sale / llega)} {cod_o}"


def panel_reversar(t) -> None:
    """Confirma y reversa la transferencia seleccionada en el historial."""
    if t is None:
        st.caption("Selecciona una transferencia de la tabla para reversarla.")
        return
    if t.TransferenciaEstado != "A":
        st.caption(f"La transferencia #{t.TransferenciaId} ya está reversada.")
        return
    origen, destino = svc.nombre_cuenta(t.cuenta_origen), svc.nombre_cuenta(t.cuenta_destino)
    sale = monto_cuenta(t.TransferenciaMonto, t.cuenta_origen)
    llega = monto_cuenta(svc.monto_destino_transferencia(t), t.cuenta_destino)
    with st.popover(f":material/block: Reversar transferencia #{t.TransferenciaId}"):
        st.markdown(f"**{escape(sale)}** · {escape(origen)} → {escape(destino)}"
                    + (f"  \n<small>Llegaron {escape(llega)}</small>" if t.TransferenciaMontoDestino is not None
                       else ""), unsafe_allow_html=True)
        efecto_dest = ("vuelve a ser deuda de la tarjeta" if t.cuenta_destino.CuentaTipo == "TCR"
                       else f"sale de '{destino}'")
        if t.TransferenciaMontoDestino is not None:
            st.caption(f"{llega} {efecto_dest} y regresan {sale} a '{origen}' (con la misma tasa del registro, "
                       "no la de hoy). La transferencia queda en el historial como reversada.")
        else:
            st.caption(f"El monto {efecto_dest} y regresa a '{origen}'. La transferencia queda en el historial "
                       "como reversada.")
        if st.button(":material/block: Confirmar reversión", type="primary", key=f"fin_rev_tra_{t.TransferenciaId}"):
            with SessionLocal() as db:
                try:
                    svc.reversar_transferencia(db, familia_id(), t.TransferenciaId)
                except svc.ServiceError as e:
                    st.error(str(e))
                    return
            st.session_state[TRA_NONCE] = st.session_state.get(TRA_NONCE, 0) + 1
            flash(f"Transferencia #{t.TransferenciaId} reversada: {sale} regresó a '{origen}'.")
            st.rerun()


# ---------------------------------------------------------------------------
# Compras con tarjeta de crédito
# ---------------------------------------------------------------------------
COMPRAS_NONCE = "fin_tabla_ctc_nonce"


def editor_reparto(catalogo: Iterable[str], valor: float, key: str,
                   actual: list[tuple[str, float]] | None = None, *, tarjeta) -> tuple[list[tuple[str, float]], bool]:
    """Reparto opcional del valor entre etiquetas (ej. 200.000 = Diego 50.000 + Alex 50.000 + Ahorro 100.000).

    Devuelve ([(etiqueta, monto)], es_valido). Sin etiquetas elegidas devuelve ([], True).
    """
    en_pesos = es_moneda_base(tarjeta)
    moneda = moneda_de(tarjeta)
    montos_actuales = dict(actual or [])
    opciones = list(dict.fromkeys([*catalogo, *montos_actuales]))
    elegidas = st.multiselect(
        "Etiquetas (opcional)", opciones, default=list(montos_actuales), accept_new_options=True,
        key=f"{key}_sel", placeholder="Elige o escribe etiquetas (Ana, Luis, Ahorro…)",
        help="Reparte el valor de la compra entre etiquetas. Lo que no asignes queda sin etiqueta.")
    if not elegidas:
        return [], True
    if valor <= 0:
        st.caption("Escribe el valor total para repartirlo.")
        return [], False
    with st.container(key=f"{key}_par2_montos"):  # de a dos en el teléfono (styles.py, _par2_)
        cols = st.columns(min(len(elegidas), 3))
    filas = []
    base = round(valor / len(elegidas), None if en_pesos else 2)
    valor_key = int(valor) if en_pesos else f"{valor:.2f}"
    for i, nombre in enumerate(elegidas):
        defecto = montos_actuales.get(nombre, valor if len(elegidas) == 1 else
                                      (round(valor - base * (len(elegidas) - 1), 2) if i == len(elegidas) - 1 else base))
        monto = cols[i % 3].number_input(nombre, min_value=0.0, value=float(defecto),
                                         **formato_campo(en_pesos),
                                         key=f"{key}_m_{nombre}_{len(elegidas)}_{valor_key}")
        if monto > 0:
            filas.append((nombre, monto))
    suma = round(sum(m for _, m in filas), 2)
    if suma > valor:
        st.error(f"El reparto ({moneda(suma)}) supera el valor de la compra ({moneda(valor)}).")
        return filas, False
    st.caption(f"Repartido {moneda(suma)} de {moneda(valor)}"
               + (f" · sin etiqueta {moneda(valor - suma)}" if suma < valor else " ✓"))
    return filas, True


def fecha_min_compra() -> date:
    """Fecha más antigua permitida para una compra con tarjeta (MAX_CUOTAS meses atrás)."""
    hoy = reloj.hoy()
    total = hoy.year * 12 + hoy.month - 1 - svc.MAX_CUOTAS
    anio, mes = total // 12, total % 12 + 1
    import calendar
    return date(anio, mes, min(hoy.day, calendar.monthrange(anio, mes)[1]))


TIPOS_TASA = {"EA": "E.A. (anual)", "MV": "M.V. (mensual)"}
TASA_MAX = {"EA": 1000.0, "MV": 100.0}  # 100 % M.V. es el límite que valida el servicio


def input_tasa(k: str, actual_mv: float = 0.0, cuotas_n: int = 2, tipo_defecto: str = "EA") -> float:
    """Tasa de interés en E.A. o M.V. (como aparezca en el extracto); devuelve la tasa % M.V. que se guarda."""
    with st.container(key=f"{k}_par2_tasa"):
        c = st.columns([3, 2])
    tipo = c[1].radio("Tipo de tasa", list(TIPOS_TASA), format_func=TIPOS_TASA.get, key=f"{k}_tipo_tasa",
                      index=list(TIPOS_TASA).index(tipo_defecto),
                      help="Los bancos publican la tasa efectiva anual (E.A.) y su equivalente mensual (M.V.).")
    maximo = TASA_MAX[tipo]
    if tipo == "MV":
        defecto = actual_mv
    elif actual_mv > float(svc.TASA_MV_SOSPECHOSA):
        defecto = actual_mv  # casi seguro era la E.A. digitada como M.V.: se propone ese mismo número como E.A.
    else:
        defecto = float(svc.tasa_mv_a_ea(actual_mv))
    defecto = min(max(defecto, 0.0), maximo)  # nunca fuera de los límites del campo (evita el error de Streamlit)
    valor = c[0].number_input(f"Tasa (% {tipo[0]}.{tipo[1]}.)", min_value=0.0, max_value=maximo,
                              value=defecto, step=0.01, format="%.2f", key=f"{k}_tasa_{tipo}")
    mv = float(svc.tasa_ea_a_mv(valor)) if tipo == "EA" else valor
    if valor > 0:
        otra = (f"{porcentaje(svc.tasa_mv_a_ea(mv), 2)} E.A." if tipo == "MV" else f"{porcentaje(mv, 2)} M.V.")
        st.caption(f"Equivale a {otra}" + (" · las compras a 1 cuota no generan intereses."
                                           if cuotas_n == 1 else ""))
    if mv > float(svc.TASA_MV_SOSPECHOSA):
        st.warning(f":material/warning: {porcentaje(mv, 2)} mensual es muy alta (la usura ronda 2,5 % M.V.). Si tu extracto dice "
                   "E.A., elige 'E.A. (anual)'.")
    return round(mv, 4)


def crear_categoria_aqui(tipo: str, categorias: Iterable[str], key: str, abierta: bool = False) -> None:
    """«¿No está la que buscas?»: crea una categoría o subcategoría sin salir del formulario. Los ids creados quedan en
    `st.session_state[f"{key}_creada"]` para que el formulario los elija al volver a dibujarse (antes de sus
    selectores: después no se puede cambiar su valor). `abierta`: empieza desplegada."""
    n = st.session_state.get(f"{key}_n", 0)  # va en las claves: al crear, los campos quedan vacíos y se pliega
    gasto = tipo == "Gasto"
    with st.expander("Crear solo una" if abierta else "¿No está la que buscas? Crear una", key=f"{key}_exp_{n}_{abierta}",
                     expanded=abierta):
        nueva = "Una categoría nueva"
        en = st.selectbox("Crear en", [nueva, *categorias], key=f"{key}_en_{n}")
        c = st.columns(2)
        cat = en if en != nueva else c[0].text_input("Nombre de la categoría", max_chars=100, key=f"{key}_cat_{n}",
                                                     placeholder="Ej: Transporte" if gasto else "Ej: Trabajo")
        sub = c[1 if en == nueva else 0].text_input(
            "Subcategoría" if gasto else "Subcategoría (opcional)", max_chars=100, key=f"{key}_sub_{n}",
            placeholder="Ej: Taxi" if gasto else "Ej: Primas")
        crear = st.button("Crear y elegir", key=f"{key}_crear_{n}")
        if crear:
            with SessionLocal() as s:
                try:
                    st.session_state[f"{key}_creada"] = svc.crear_clasificacion(s, familia_id(), tipo, cat, sub)
                except svc.ServiceError as e:
                    st.error(str(e))  # junto al formulario, que conserva lo escrito
                    return
            st.session_state[f"{key}_n"] = n + 1
            st.rerun(scope="fragment")


def selector_subcategoria_gasto(subcategorias: list, key: str, actual=None, disabled: bool = False):
    """Subcategoría de gasto (Categoría › Subcategoría) a la que se asocia el gasto y su presupuesto."""
    por_sub = {s.SubCategoriaId: s for s in subcategorias}
    opciones = [None, *por_sub]
    return st.selectbox("Subcategoría (gasto y presupuesto)", opciones, key=key, disabled=disabled,
                        placeholder="Sin subcategoría",
                        index=opciones.index(actual) if actual in opciones else 0,
                        format_func=lambda i: "Sin subcategoría" if i is None else etiqueta_subcategoria(por_sub[i]),
                        help="El gasto de la compra se clasifica aquí y cuenta en el presupuesto de esta "
                             "subcategoría en el mes de la compra.")


def selector_subcategorias_etiquetas(reparto: list[tuple[str, float]], subcategorias: list, key: str,
                                     propuestas: dict, actuales: dict | None = None) -> dict:
    """Subcategoría del presupuesto en la que cuenta la parte de cada etiqueta: {etiqueta: SubCategoriaId, o None
    para la de la compra}. Parte de la que ya tenía (`actuales`, al editar) o de la que se le propone en Categorías."""
    if not reparto:
        return {}
    por_sub = {s.SubCategoriaId: s for s in subcategorias}
    opciones = [None, *por_sub]
    st.caption(":material/sell: Subcategoría del presupuesto en la que cuenta la parte de cada etiqueta. Con «La de la "
               "compra», cuenta en la subcategoría de la compra.")
    elegidas = {}
    with st.container(key=f"{key}_par2_etqsub"):
        for nombre, _ in reparto:
            defecto = (actuales or {}).get(nombre) if nombre in (actuales or {}) else propuestas.get(nombre)
            elegidas[nombre] = st.selectbox(
                f"Subcategoría de {nombre}", opciones, key=f"{key}_etqsub_{nombre}",
                index=opciones.index(defecto) if defecto in opciones else 0, placeholder="La de la compra",
                format_func=lambda i: "La de la compra" if i is None else etiqueta_subcategoria(por_sub[i]))
    return elegidas


def clasificacion_compra(compra) -> str:
    """«Mercado › Carnes», o «Diego: Gustos Diego · Alex: Gustos Alex» si sus etiquetas tienen subcategoría propia
    (al final, la de la compra si queda valor para ella). Vacío si no tiene ninguna."""
    sub = svc.subcategoria_compra_tarjeta(compra)
    if compra.movimiento is None or compra.movimiento.MovimientoEstado != "A":
        return ""
    propias = [d for d in compra.distribucion if d.subcategoria is not None]
    partes = [f"{d.etiqueta.EtiquetaNombre}: {d.subcategoria.SubCategoriaNombre}" for d in propias]
    if sub and sum(num(d.CompraTarjetaEtiquetaMonto) for d in propias) < num(compra.CompraTarjetaValorTotal):
        partes.append(etiqueta_subcategoria(sub))
    return " · ".join(partes)


def cuotas_y_tasa(k: str) -> tuple[int, float]:
    """Número de cuotas de una compra nueva y su tasa % M.V., que se pide solo a más de una cuota (a una no hay
    intereses)."""
    cuotas = int(st.number_input("Número de cuotas", min_value=1, max_value=svc.MAX_CUOTAS, value=1, step=1,
                                 key=f"{k}_cuotas", help="A 1 cuota no se cobran intereses. Con más cuotas se pide la "
                                                         "tasa de interés."))
    return cuotas, input_tasa(k, cuotas_n=cuotas) if cuotas > 1 else 0.0


def opciones_compra(tarjeta, valor: float, k: str, etiquetas: Iterable[str], *, sugerir_sin_gasto: bool = True
                    ) -> tuple[dict, bool]:
    """Opciones de una compra con tarjeta, iguales en Tarjetas y en Transacciones. A la vista van las cuotas (con la
    tasa si son varias) y las etiquetas; en «Más opciones», lo que solo sirve para compras anteriores (saldo, cupo y
    gasto). Devuelve (argumentos de `svc.registrar_compra_tarjeta`, es_valido).

    `sugerir_sin_gasto`: en una tarjeta sin deuda registrada propone cargarle compras anteriores, sin gasto."""
    cuotas, tasa = cuotas_y_tasa(k)
    reparto, valido = editor_reparto(etiquetas, valor, key=f"{k}_rep", tarjeta=tarjeta)
    # Sin deuda registrada
    nueva = sugerir_sin_gasto and num(tarjeta.CuentaCupoDisponible) >= num(tarjeta.CuentaCupoTotal)
    # Abierto si el gasto viene desactivado, para que se vea.
    with st.expander(":material/tune: Más opciones (compras anteriores)", expanded=nueva):
        if nueva:
            st.info(":material/lightbulb: ¿Tarjeta nueva que ya tiene deuda? Registra sus compras con **Afecta el cupo** activado y "
                    "**Registrar como gasto** desactivado: así se ajusta el cupo sin inflar tus gastos.")
        # Sugerido: el valor total (la clave cambia con el valor para volver a sugerirlo al editarlo).
        saldo = st.number_input("Saldo pendiente", min_value=0.0, max_value=max(valor, 0.0), value=valor,
                                **formato_campo(es_moneda_base(tarjeta)),
                                key=f"{k}_saldo_{valor:.2f}",
                                help="Capital que falta por pagar de esta compra. Sugerido: el valor total; "
                                     "redúcelo si ya pagaste cuotas.")
        afecta_cupo = st.toggle("Afecta el cupo disponible", value=True, key=f"{k}_afecta_cupo",
                                help="Desactívalo si la compra ya está incluida en el cupo disponible actual.")
        registrar_gasto = st.toggle("Registrar como gasto", value=not nueva, key=f"{k}_gasto",
                                    disabled=not afecta_cupo,
                                    help="Desactívalo para ajustar el cupo con compras anteriores sin que "
                                         "cuenten en gastos ni presupuesto.") and afecta_cupo
    # Fuera de «Más opciones»: qué se va a guardar, también con ella plegada.
    if not afecta_cupo:
        st.caption(":material/info: Solo se guarda el detalle: el cupo disponible no cambia.")
    elif valor <= 0:
        pass  # aún no hay nada que resumir
    elif registrar_gasto:
        st.caption(f":material/info: Se descuentan {monto_cuenta(valor, tarjeta)} del cupo y se registra un gasto "
                   f"{'(cuenta en el presupuesto)' if es_moneda_base(tarjeta) else '(en otra moneda: no suma al presupuesto)'}.")
    else:
        st.caption(f":material/info: Se descuentan {monto_cuenta(saldo, tarjeta)} (saldo pendiente) del cupo **sin registrar gasto**.")
    if saldo < valor and (registrar_gasto or not afecta_cupo):
        st.caption(f":material/info: De la compra quedan por pagar {monto_cuenta(saldo, tarjeta)}.")
    return {"cuotas": cuotas, "tasa": tasa, "saldo": saldo, "etiquetas": reparto,
            "descontar_cupo": afecta_cupo, "registrar_gasto": registrar_gasto}, valido


def guardar_compra(nonce_key: str, tarjeta, descripcion: str, valor: float, fecha: date, **kwargs) -> None:
    """Registra la compra con tarjeta, limpia el formulario y cierra la ventana."""
    with SessionLocal() as db:
        try:
            svc.registrar_compra_tarjeta(db, familia_id(), tarjeta.CuentaId, descripcion, valor, fecha,
                                         usuario_id=usuario_id(), **kwargs)
        except svc.ServiceError as e:
            st.error(str(e))
            return
    st.session_state[nonce_key] = st.session_state.get(nonce_key, 0) + 1  # limpia el formulario
    flash(f"Compra '{descripcion}' registrada en {tarjeta.CuentaNombre}.")
    st.rerun()


def form_nueva_compra(tarjeta, etiquetas: dict, subcategorias: list) -> None:
    """`etiquetas`: {nombre: subcategoría que se le propone} (`svc.etiquetas_con_subcategoria`)."""
    # Sin st.form: al elegir etiquetas aparecen en vivo los montos a repartir.
    nonce_key = f"fin_ctc_nonce_{tarjeta.CuentaId}"
    n = st.session_state.get(nonce_key, 0)
    k = f"fin_ctc_{tarjeta.CuentaId}_{n}"
    descripcion = st.text_input("Descripción", placeholder="Ej: Nevera, Tiquetes Cartagena", key=f"{k}_desc")
    # Filas "_par2_": dos campos por línea en el teléfono (styles.py).
    with st.container(key="tcr_compra_par2_valor"):
        c = st.columns(2)
    valor = c[0].number_input("Valor total", min_value=0.0, **formato_campo(es_moneda_base(tarjeta)),
                              key=f"{k}_valor", help=AYUDA_SUMA)
    fecha = c[1].date_input("Fecha de compra", value=reloj.hoy(), format="DD/MM/YYYY", key=f"{k}_fecha",
                            min_value=fecha_min_compra(), max_value=reloj.hoy(),
                            help=f"No puede ser futura ni de hace más de {svc.MAX_CUOTAS} meses.")
    zona_sub = st.container()  # antes de las opciones de la tarjeta, pero depende de «Registrar como gasto»
    opciones, valido = opciones_compra(tarjeta, valor, k, etiquetas)
    registrar_gasto = opciones["registrar_gasto"]
    with zona_sub:
        if creada := st.session_state.pop(f"{k}_nueva_creada", None):
            st.session_state[f"{k}_sub"] = creada[1]
        sub_id = selector_subcategoria_gasto(subcategorias, key=f"{k}_sub", disabled=not registrar_gasto)
        if registrar_gasto:
            crear_categoria_aqui("Gasto", dict.fromkeys(s.categoria.CategoriaNombre for s in subcategorias), f"{k}_nueva")
    if registrar_gasto:
        opciones["subcategorias_etiquetas"] = selector_subcategorias_etiquetas(
            opciones["etiquetas"], subcategorias, k, etiquetas)
    else:
        sub_id = None
    if st.button("Registrar compra", type="primary", disabled=not valido or valor <= 0, key=f"{k}_guardar"):
        guardar_compra(nonce_key, tarjeta, descripcion, valor, fecha, subcategoria_id=sub_id, **opciones)


def panel_compra(compra) -> None:
    """Edición y anulación de la compra seleccionada."""
    if en_lectura():
        return
    if compra is None:
        st.caption("Selecciona una compra de la tabla para actualizar su saldo o anularla.")
        return
    if compra.CompraTarjetaEstado != "A":
        st.caption(f"La compra '{compra.CompraTarjetaDescripcion}' está anulada.")
        return
    with st.container(key="ht_frag_compra"):
        acciones_compra(compra.CuentaId, compra.CompraTarjetaId, compra.CompraTarjetaDescripcion)


@st.fragment
def acciones_compra(tarjeta_id: int, compra_id: int, descripcion: str) -> None:
    k = compra_id
    c = st.columns(2)
    if c[0].button(f":material/edit: Editar '{descripcion}'", width="stretch", key=f"fin_ctc_editar_{k}"):
        ventana_editar_compra(tarjeta_id, k)
    with c[1].popover(":material/block: Anular compra", width="stretch"):
        st.caption("La compra queda anulada en el historial. Si descontó cupo con gasto, el gasto se anula y "
                   "el valor vuelve al cupo disponible; si lo descontó sin gasto, vuelve al cupo su saldo pendiente.")
        if st.button(":material/block: Confirmar anulación", type="primary", key=f"fin_ctc_anular_{k}"):
            st.session_state[COMPRAS_NONCE] = st.session_state.get(COMPRAS_NONCE, 0) + 1
            ejecutar(svc.anular_compra_tarjeta, familia_id(), k,
                     ok=f"Compra '{descripcion}' anulada.")


@st.dialog("Editar compra", width="medium", position="right", icon=":material/edit:")
def ventana_editar_compra(tarjeta_id: int, compra_id: int) -> None:
    with st.container(key="tcr_drawer_editar"), sesion_ventana() as db:
        compra = next((x for x in svc.listar_compras_tarjeta(db, familia_id(), tarjeta_id, incluir_anuladas=False)
                       if x.CompraTarjetaId == compra_id), None)
        if compra is None:
            st.info("Esta compra ya no está disponible. Cierra la ventana para actualizar la página.")
            return
        form_editar_compra(compra, svc.etiquetas_con_subcategoria(db, familia_id()),
                           svc.listar_subcategorias(db, familia_id(), "Gasto"))


@st.dialog("Pasar compras al próximo corte", width="medium", position="right", icon=":material/event_upcoming:")
def ventana_mover_corte(tarjeta_id: int) -> None:
    """Las compras del corte vigente, con una casilla: marcada = se paga en el próximo. Desmarcarla la devuelve."""
    with st.container(key="tcr_drawer_corte"), sesion_ventana() as db:
        estado = svc.estado_cuenta_tarjeta(db, familia_id(), tarjeta_id)
        lineas = [l for l in estado.lineas if l.cuota > 0 or l.pasada]
        if not lineas:
            st.info("No hay compras en este corte.")
            return
        moneda = moneda_de(estado.cuenta)
        st.caption(f"Marca las compras que no se pagan en el corte del {estado.corte.strftime('%d/%m/%Y')} sino en el "
                   "siguiente. Conservan su fecha y siguen contando en el presupuesto del mismo mes.")
        # Con el corte en la clave: al cambiar de corte, las casillas empiezan de nuevo.
        claves = {l.compra.CompraTarjetaId: f"fin_corte_{l.compra.CompraTarjetaId}_{estado.corte:%Y%m%d}_{int(l.pasada)}"
                  for l in lineas}
        libres = [claves[l.compra.CompraTarjetaId] for l in lineas if l.pasada or l.abonado <= 0]
        if len(libres) > 1:
            todas = all(st.session_state.get(claves[l.compra.CompraTarjetaId], l.pasada) for l in lineas
                        if claves[l.compra.CompraTarjetaId] in libres)
            st.button("Desmarcar todas" if todas else "Marcar todas", key="fin_corte_todas", on_click=_marcar_claves,
                      args=(libres, not todas))
        pasar, devolver = [], []
        for l in lineas:
            x, pagada = l.compra, not l.pasada and l.abonado > 0
            clave = claves[x.CompraTarjetaId]
            st.session_state.setdefault(clave, l.pasada)
            detalle = "pasada al próximo corte" if l.pasada else f"cuota {l.texto_cuota} · {moneda(l.total)}"
            texto = f"**{x.CompraTarjetaDescripcion}** · {x.CompraTarjetaFecha.strftime('%d/%m/%Y')} · {detalle}"
            marcada = st.checkbox(texto.replace("$", "\\$"), key=clave, disabled=pagada,
                                  help="Ya tiene pagos en este corte." if pagada else None)
            if marcada != l.pasada:
                (pasar if marcada else devolver).append(x.CompraTarjetaId)
        n = len(pasar) + len(devolver)
        if st.button("Guardar", type="primary", disabled=not n, key="fin_corte_guardar"):
            ejecutar(svc.mover_compras_de_corte, familia_id(), tarjeta_id, pasar=pasar, devolver=devolver,
                     ok=f"{plural(n, 'compra cambió', 'compras cambiaron')} de corte.")


def _marcar_claves(claves: list[str], valor: bool) -> None:
    for clave in claves:
        st.session_state[clave] = valor


def form_editar_compra(compra, etiquetas: dict, subcategorias: list) -> None:
    k = compra.CompraTarjetaId
    moneda = moneda_de(compra.cuenta)
    st.markdown(f"**{escape(compra.CompraTarjetaDescripcion)}**  \n<small>{escape(compra.cuenta.CuentaNombre)} · "
                f"{compra.CompraTarjetaFecha.strftime('%d/%m/%Y')} · valor {moneda(compra.CompraTarjetaValorTotal)}"
                "</small>", unsafe_allow_html=True)
    p = f"fin_ctc_edit_{k}"
    descripcion = st.text_input("Descripción", value=compra.CompraTarjetaDescripcion, key=f"{p}_desc")
    with st.container(key=f"{p}_par2_saldo"):
        saldo = st.number_input("Saldo pendiente", min_value=0.0, max_value=num(compra.CompraTarjetaValorTotal),
                                value=num(compra.CompraTarjetaSaldo), **formato_campo(es_moneda_base(compra.cuenta)),
                                key=f"{p}_saldo")
        cuotas = st.number_input("Cuotas", min_value=1, max_value=svc.MAX_CUOTAS,
                                 value=int(compra.CompraTarjetaCuotas), step=1, key=f"{p}_cuotas")
    actual_mv = num(compra.CompraTarjetaTasa)
    # Una tasa guardada sospechosa se muestra como M.V. para que se vea el error y se corrija.
    tasa = input_tasa(p, actual_mv, cuotas_n=cuotas,
                      tipo_defecto="MV" if actual_mv > float(svc.TASA_MV_SOSPECHOSA) else "EA")
    fecha = st.date_input("Fecha de compra", value=compra.CompraTarjetaFecha, format="DD/MM/YYYY",
                          key=f"{p}_fecha", min_value=min(fecha_min_compra(), compra.CompraTarjetaFecha),
                          max_value=reloj.hoy())
    actual = [(x.etiqueta.EtiquetaNombre, num(x.CompraTarjetaEtiquetaMonto)) for x in compra.distribucion]
    reparto, valido = editor_reparto(etiquetas, num(compra.CompraTarjetaValorTotal), key=f"{p}_rep",
                                     actual=actual, tarjeta=compra.cuenta)
    extra = {}
    if compra.movimiento is not None and compra.movimiento.MovimientoEstado == "A":
        sub = svc.subcategoria_compra_tarjeta(compra)
        extra["subcategoria_id"] = selector_subcategoria_gasto(
            con_subcategoria_actual(subcategorias, compra.movimiento), key=f"{p}_sub", actual=sub.SubCategoriaId if sub else None)
        actuales = {x.etiqueta.EtiquetaNombre: x.SubCategoriaId for x in compra.distribucion}
        # Con las que ya tiene, aunque estén desactivadas (como con_subcategoria_actual).
        por_sub = {s.SubCategoriaId: s for s in [*subcategorias, *(x.subcategoria for x in compra.distribucion
                                                                   if x.subcategoria is not None)]}
        extra["subcategorias_etiquetas"] = selector_subcategorias_etiquetas(
            reparto, list(por_sub.values()), p, etiquetas, actuales)
        extra["afecta_presupuesto"] = toggle_presupuesto(compra.movimiento, key=f"{p}_pres")
    else:
        st.caption("Esta compra no registró gasto: no cuenta en gastos ni presupuesto.")
    if st.button("Guardar", type="primary", disabled=not valido, key=f"{p}_guardar"):
        ejecutar(svc.actualizar_compra_tarjeta, familia_id(), k, descripcion=descripcion, saldo=saldo,
                 cuotas=cuotas, tasa=tasa, fecha=fecha, etiquetas=reparto, ok="Compra actualizada.", **extra)


def avisos_tarjeta(tarjeta, activas: list, estado=None) -> None:
    """Avisos de consistencia entre la deuda de la tarjeta y el saldo de sus compras más los intereses y la
    cuota de manejo del corte ya cargados (como en svc.cargos_cargados_tarjeta)."""
    moneda = moneda_de(tarjeta)
    deuda = num(tarjeta.CuentaCupoTotal) - num(tarjeta.CuentaCupoDisponible)
    compras = sum(num(x.CompraTarjetaSaldo) for x in activas)
    cargos = num(estado.cargados_por_pagar) if estado is not None else 0.0
    detallado = compras + cargos
    texto_cargos = f" más {moneda(cargos)} de intereses y cuota de manejo cargados" if cargos else ""
    altas = [x.CompraTarjetaDescripcion for x in activas
             if num(x.CompraTarjetaTasa) > float(svc.TASA_MV_SOSPECHOSA)]
    if altas:
        st.warning(f":material/warning: Tasa mensual sospechosamente alta en: {', '.join(altas)}. Probablemente se digitó "
                   "la tasa E.A. como M.V. y los intereses salen inflados: selecciona la compra › Editar, "
                   "elige 'E.A. (anual)' y escribe la tasa.")
    if not activas or abs(detallado - deuda) < 1:
        return
    if detallado > deuda:
        st.warning(f":material/warning: La deuda registrada de la tarjeta ({moneda(deuda)}) es menor que el saldo de sus "
                   f"compras ({moneda(compras)}){texto_cargos}: hay compras que no se descontaron del cupo "
                   "disponible, y así no se puede pagar el mínimo completo.")
    else:
        st.caption(f":material/info: La deuda de la tarjeta ({moneda(deuda)}) supera en {moneda(deuda - detallado)} el "
                   f"saldo de las compras ({moneda(compras)}){texto_cargos}: cargos de cortes anteriores "
                   "o compras sin registrar.")
    if not en_lectura():
        recalcular_cupo(tarjeta, deuda, compras, cargos)


def recalcular_cupo(tarjeta, deuda: float, compras: float, cargos: float) -> None:
    """«Recalcular cupo»: deja la deuda igual al saldo de las compras registradas más los intereses y la
    cuota de manejo del corte ya cargados, con confirmación."""
    moneda = moneda_de(tarjeta)
    detallado = compras + cargos
    disponible = num(tarjeta.CuentaCupoTotal) - detallado
    with st.popover(":material/refresh: Recalcular cupo",
                    help="Deja la deuda de la tarjeta igual al saldo de las compras registradas más los "
                         "intereses y la cuota de manejo del corte ya cargados."):
        lineas = [f"**Deuda actual:** {moneda(deuda)}", f"**Saldo de las compras:** {moneda(compras)}"]
        if cargos:
            lineas += [f"**Intereses y cuota de manejo cargados:** {moneda(cargos)}",
                       f"**Deuda nueva:** {moneda(detallado)}"]
        lineas.append(f"**Cupo disponible nuevo:** {moneda(disponible)} (cupo total "
                      f"{moneda(tarjeta.CuentaCupoTotal)} − deuda nueva)")
        st.markdown("  \n".join(lineas))
        if deuda > detallado:
            st.caption(f":material/warning: La deuda baja {moneda(deuda - detallado)}: se pierden los cargos de cortes "
                       "anteriores o las compras sin registrar que estén en esa diferencia.")
        else:
            st.caption(f"La deuda sube {moneda(detallado - deuda)}.")
        st.caption("No registra gastos ni pagos: solo cambia el cupo disponible.")
        if st.button(":material/refresh: Recalcular", type="primary", key=f"fin_recalc_cupo_{tarjeta.CuentaId}"):
            ejecutar(svc.recalcular_cupo_tarjeta, familia_id(), tarjeta.CuentaId,
                     ok=f"Cupo de '{tarjeta.CuentaNombre}' recalculado: deuda {moneda(detallado)}, "
                        f"disponible {moneda(disponible)}.")


def compras_registradas(db, tarjeta, compras: list, estado) -> None:
    """`compras`: todas las de la tarjeta, también las anuladas. La cuota del corte de cada compra se reparte
    en una columna por etiqueta (suman «Total cuota»); debajo va lo que paga cada una en este corte, como en «Pagar tarjeta», y su saldo."""
    todas = compras
    moneda, unidad = moneda_de(tarjeta), svc.unidad_moneda(tarjeta)
    with st.container(border=True):
        # Con key: el interruptor toma el ancho de su texto y baja de fila si no cabe (ver styles.py).
        with st.container(key="tcr_hdr"):
            c = st.columns([3, 1.3], vertical_alignment="center")
        c[0].markdown("#### :material/receipt_long: Compras registradas")
        ver_anuladas = c[1].toggle("Ver anuladas", key="fin_ctc_anuladas")
        if not ver_anuladas:
            compras = [x for x in compras if x.CompraTarjetaEstado == "A"]
        if not compras:
            st.caption("Aún no hay compras registradas en esta tarjeta.")
            return
        # firma_filas: una compra nueva o editada cambia las filas; la selección (por posición) no debe pasar
        # a otra compra.
        clave = (f"fin_tabla_ctc_{tarjeta.CuentaId}_{st.session_state.get(COMPRAS_NONCE, 0)}_{int(ver_anuladas)}_"
                 f"{firma_filas((x.CompraTarjetaId, x.CompraTarjetaEstado) for x in compras)}")
        etiquetas = svc.etiquetas_de_compras(compras)
        # Con prefijo: una etiqueta puede llamarse como otra columna («Cuota», «Saldo»…).
        # Sin cuota en este corte (pagada, anulada o del próximo corte) van en «—».
        cuotas_compra = {l.compra.CompraTarjetaId: svc.repartir_por_etiqueta(l.compra, l.total, unidad)
                         for l in (estado.lineas if estado else [])}
        filas_tabla = [fila_compra(x, estado, moneda) | {f"etq_{e}": moneda(r[e]) if e in r else "—" for e in etiquetas}
                       for x in compras for r in [cuotas_compra.get(x.CompraTarjetaId, {})]]
        # El valor va junto a la fecha para que se vea sin desplazar la tabla en móvil.
        evento = st.dataframe(filas_tabla, hide_index=True, width="stretch",
                              key=clave, on_select="rerun", selection_mode="single-row",
                              column_order=("Fecha", "Valor total", "Descripción", "Saldo",
                                            *(f"etq_{e}" for e in etiquetas), "Subcategoría", "Cuota", "Tasa",
                                            "Capital del mes", "Interés del mes", "Total cuota"),
                              column_config={f"etq_{e}": st.column_config.TextColumn(
                                  e, help="Parte de la cuota de este corte (capital e intereses) que le corresponde")
                                  for e in etiquetas})
        filas = evento.selection.rows if evento else []
        panel_compra(compras[filas[0]] if filas and filas[0] < len(compras) else None)
        if estado and any(l.cuota > 0 or l.pasada for l in estado.lineas):
            boton_ventana(":material/event_upcoming: Pasar compras al próximo corte", ventana_mover_corte,
                          tarjeta.CuentaId, key=f"fin_ctc_corte_{tarjeta.CuentaId}")
        if etiquetas and estado:
            cuotas = svc.cuotas_por_etiqueta(estado)
            activas = [svc.repartir_por_etiqueta(x, x.CompraTarjetaSaldo, unidad) for x in todas
                       if x.CompraTarjetaEstado == "A"]
            saldos = {e: sum(num(r.get(e, 0)) for r in activas) for e in dict.fromkeys([*etiquetas, *cuotas])}
            totales = {e: num(cuotas.get(e, 0)) for e in saldos if saldos[e] or cuotas.get(e)}
            pendiente = None
            if estado.pagado > 0:  # lo mismo que muestra «Pagar tarjeta» con el pago mínimo
                pagos, _ = svc.reparto_pago_tarjeta(db, estado, "minimo", compras=todas)
                pendiente = {e: sum(num(f.por_etiqueta.get(e, 0)) for f in pagos) for e in totales}
            if totales:
                tabla_total_etiquetas(totales, moneda, pendiente, saldos)
                st.caption(f"Total a pagar: cuotas, intereses y cuota de manejo del corte "
                           f"{estado.corte.strftime('%d/%m/%Y')}. Las compras del próximo corte solo están en "
                           "«Saldo de las compras».")


TARJETA_ELEGIDA = "fin_tar_tarjeta"  # selector de tarjeta de la página (lo lee también el encabezado)


def seccion_tarjetas(db, tarjetas: list, hay_ocultas: bool) -> None:
    """Tarjetas de crédito: estado de cuenta arriba y las compras registradas. "Nueva compra" y "Pagar tarjeta"
    están en el encabezado y abren su ventana corrediza."""
    if hay_ocultas:
        st.caption(":material/lock: No se muestran las tarjetas de crédito privadas de otra persona.")
    if not tarjetas:
        with st.container(border=True):
            st.info("No tienes tarjetas de crédito. Créala en 'Mis Cuentas' eligiendo Tarjeta de Crédito.")
        return
    por_id = {t.CuentaId: t for t in tarjetas}
    with st.container(border=True):
        # selector_id: el texto lleva el cupo disponible, que cambia con cada compra o pago.
        tarjeta = por_id[selector_id("Tarjeta", list(por_id), lambda i: svc.etiqueta_cuenta(por_id[i]),
                                     TARJETA_ELEGIDA)]
        # Los miembros solo hacen falta para el nombre del titular.
        titulares = svc.opciones_titular(db, familia_id(), tarjeta, miembros=None if tarjeta.CuentaTitularId else [])
        compartida = svc.familias_compartidas(db, tarjeta)
        st.markdown(linea_titular(tarjeta, titulares)
                    + (f"  \n{linea_compartida(compartida)}" if compartida else ""), unsafe_allow_html=True)
        if not svc.saldo_visible(tarjeta):
            aviso_privada(tarjeta, titulares)
            return
        compras = svc.listar_compras_tarjeta(db, familia_id(), tarjeta.CuentaId, incluir_anuladas=True)
        try:
            estado = svc.estado_cuenta_tarjeta(db, familia_id(), tarjeta.CuentaId, cuenta=tarjeta, compras=compras)
        except svc.ServiceError as e:
            estado = None
            st.warning(f"{e} (en 'Mis Cuentas' › Opciones de la tarjeta).")
        if estado:
            resumen_estado(estado)
        avisos_tarjeta(tarjeta, [x for x in compras if x.CompraTarjetaEstado == "A"], estado)

    compras_registradas(db, tarjeta, compras, estado)


# Ventanas corredizas de Tarjetas (como en Mis Cuentas y Transacciones): actúan sobre la tarjeta elegida en la
# página. styles.py les pone fondo blanco (st-key-tcr_drawer_*).

def _tarjeta_en_ventana(cuentas: list, tarjeta_id: int):
    t = next((x for x in cuentas if x.CuentaId == tarjeta_id and x.CuentaTipo == "TCR"), None)
    if t is None or not svc.saldo_visible(t):
        st.info("Esta tarjeta ya no está disponible. Cierra la ventana para actualizar la página.")
        return None
    return t


def ventana_nueva_compra(tarjeta_id: int, nombre: str) -> None:
    st.dialog(f"Nueva compra · {nombre}", width="medium", position="right",
              icon=":material/add:")(_contenido_nueva_compra)(tarjeta_id)


def _contenido_nueva_compra(tarjeta_id: int) -> None:
    with st.container(key="tcr_drawer_compra"), sesion_ventana() as db:
        t = _tarjeta_en_ventana(svc.listar_cuentas(db, familia_id(), tipo="TCR", con_bolsillos=False), tarjeta_id)
        if t is not None:
            form_nueva_compra(t, svc.etiquetas_con_subcategoria(db, familia_id()),
                              svc.listar_subcategorias(db, familia_id(), "Gasto"))


def ventana_pagar_tarjeta(tarjeta_id: int, nombre: str) -> None:
    st.dialog(f"Registrar pago de {nombre}", width="medium", position="right",
              icon=":material/payments:")(_contenido_pagar_tarjeta)(tarjeta_id)


def _contenido_pagar_tarjeta(tarjeta_id: int) -> None:
    with st.container(key="tcr_drawer_pagar"), sesion_ventana() as db:
        cuentas = svc.listar_cuentas(db, familia_id(), con_bolsillos=False)  # la tarjeta y de dónde se paga
        t = _tarjeta_en_ventana(cuentas, tarjeta_id)
        if t is None:
            return
        try:
            estado = svc.estado_cuenta_tarjeta(db, familia_id(), tarjeta_id, cuenta=t)
        except svc.ServiceError:
            st.info("Completa los días de corte y de pago de la tarjeta (en 'Mis Cuentas' › Opciones) para "
                    "calcular el pago.")
            return
        form_pagar_tarjeta(db, t, estado, [c for c in cuentas if c.CuentaTipo == "AHO"])


def encabezado_tarjetas(todas: list) -> None:
    """Encabezado con las acciones de la tarjeta elegida."""
    restaurar_seleccion(TARJETA_ELEGIDA, [t.CuentaId for t in todas])
    tarjetas = [t for t in todas if svc.saldo_visible(t)]
    por_id = {t.CuentaId: t for t in tarjetas}
    # La tarjeta elegida en el selector de la página (se dibuja después); por defecto, la primera.
    sel = st.session_state.get(TARJETA_ELEGIDA)
    elegida = por_id.get(sel) if sel is not None else (todas[0] if todas and todas[0] in tarjetas else None)
    with st.container(key="ht_frag_encabezado_tcr"):
        _encabezado_tarjetas(*((elegida.CuentaId, elegida.CuentaNombre) if elegida else (None, "")))


@st.fragment
def _encabezado_tarjetas(tarjeta_id: int | None, nombre: str) -> None:
    """Título a la izquierda y, a la derecha, "Nueva compra" y "Pagar tarjeta" para esa tarjeta."""
    elegida = tarjeta_id is not None
    with st.container(key="tcr_encabezado"):
        c = st.columns([3, 2], vertical_alignment="center")
    with c[0]:
        styles.render_page_header("Tarjetas", "Estado de cuenta, compras a cuotas y pago de tus tarjetas de crédito")
    if en_lectura():
        return
    sin = None if elegida else "No hay una tarjeta de crédito que puedas gestionar."
    with c[1], st.container(horizontal=True, horizontal_alignment="right", gap="small"):
        nueva = st.button(":material/add: Nueva compra", type="primary", key="tcr_btn_compra", disabled=not elegida,
                          help=sin or f"Registra una compra (a una o varias cuotas) en '{nombre}'")
        pagar = st.button(":material/payments: Pagar tarjeta", key="tcr_btn_pagar", disabled=not elegida,
                          help=sin or f"Anota un pago de '{nombre}' que ya hiciste en tu banco")
    if nueva and elegida:
        ventana_nueva_compra(tarjeta_id, nombre)
    elif pagar and elegida:
        ventana_pagar_tarjeta(tarjeta_id, nombre)


def render_tarjetas(db) -> None:
    todas = svc.listar_cuentas(db, familia_id(), tipo="TCR", incluir_tarjetas_ocultas=True, con_bolsillos=False)
    tarjetas = svc.sin_tarjetas_ocultas(db, familia_id(), todas)
    encabezado_tarjetas(tarjetas)
    mostrar_flash()
    seccion_tarjetas(db, tarjetas, hay_ocultas=len(todas) > len(tarjetas))


def panel_etiquetas(db, rubros: set[str] = frozenset(), subcategorias: list = ()) -> None:
    """Catálogo de etiquetas del reparto de compras con tarjeta: subcategoría del presupuesto que se propone para cada
    una (`subcategorias`: las de gasto activas) y opción de eliminarlas.

    No lista los rubros de las categorías (misma tabla) salvo que también se usen en compras."""
    etiquetas = [x for x in svc.etiquetas_con_uso(db, familia_id()) if x[0].EtiquetaNombre not in rubros or x[1]]
    por_sub = {s.SubCategoriaId: s for s in subcategorias}
    opciones = [None, *por_sub]
    with st.container(border=True):
        st.markdown("#### :material/sell: Etiquetas de compras")
        st.caption("Reparten una compra con tarjeta entre personas o bolsillos (Ana, Luis…). Las categorías "
                   "se agrupan por rubro, en 'Categorías de gasto'.")
        if not etiquetas:
            st.caption("Aún no hay etiquetas. Se crean al escribirlas en el reparto de una compra.")
            return
        for e, n, sub_id in etiquetas:
            fila = st.container(key=f"etq_row_{e.EtiquetaId}")
            c = fila.columns([4, 1], vertical_alignment="center")
            c[0].markdown(f"**{escape(e.EtiquetaNombre)}** <small>· {plural(n, 'compra')}"
                          + (f" · {escape(por_sub[sub_id].SubCategoriaNombre)}" if en_lectura() and sub_id in por_sub else "")
                          + "</small>", unsafe_allow_html=True)
            if en_lectura():
                continue
            texto = por_sub[sub_id].SubCategoriaNombre if sub_id in por_sub else "Elegir subcategoría"
            # Debajo, en su propia línea: junto a "Eliminar" el texto salía cortado.
            with fila.popover(f":material/edit: {texto}", width="stretch",
                              help="Subcategoría del presupuesto en la que cuenta su parte"):
                with st.form(f"form_etq_sub_{e.EtiquetaId}", border=False):
                    elegida = st.selectbox(
                        f"Subcategoría de {e.EtiquetaNombre}", opciones, key=f"fin_etq_sub_{e.EtiquetaId}_{sub_id}",
                        index=opciones.index(sub_id) if sub_id in opciones else 0, placeholder="Ninguna",
                        format_func=lambda i: "Ninguna" if i is None else etiqueta_subcategoria(por_sub[i]))
                    st.caption("Se propone en las compras nuevas, donde la puedes cambiar. Las ya registradas no cambian: "
                               "ajústalas con «Editar» en Tarjetas.")
                    if st.form_submit_button("Guardar", type="primary"):
                        ejecutar(svc.asignar_subcategoria_etiqueta, familia_id(), e.EtiquetaId, elegida,
                                 ok=f"Subcategoría de '{e.EtiquetaNombre}' guardada.")
            with c[1].popover(":material/delete: Eliminar", width="stretch", help=f"Eliminar '{e.EtiquetaNombre}'"):
                st.markdown(f"**Eliminar '{escape(e.EtiquetaNombre)}'**")
                quitar = False
                if n:
                    quitar = st.checkbox(f"Quitarla también de {'la compra donde se usa' if n == 1 else f'las {n} compras donde se usa'}", value=True,
                                         key=f"fin_etq_quitar_{e.EtiquetaId}",
                                         help="Su valor en esas compras queda 'Sin etiqueta'. Si no la quitas, "
                                              "solo desaparece de las listas y las compras la conservan.")
                st.caption("Si también la usa una categoría o un movimiento, se inactiva en lugar de borrarse.")
                if st.button(":material/delete: Confirmar", type="primary", key=f"fin_etq_del_{e.EtiquetaId}"):
                    with SessionLocal() as s:
                        try:
                            borrada = svc.eliminar_etiqueta(s, familia_id(), e.EtiquetaId, quitar_de_compras=quitar)
                        except svc.ServiceError as ex:
                            st.error(str(ex))
                            return
                    st.session_state[COMPRAS_NONCE] = st.session_state.get(COMPRAS_NONCE, 0) + 1
                    flash(f"Etiqueta '{e.EtiquetaNombre}' " + ("eliminada." if borrada else
                                                               "inactivada (se conserva en el histórico)."))
                    st.rerun()


def texto_cargos_faltantes(estado, con_monto: bool = False) -> str:
    """«intereses y cuota de manejo», o solo el que falta por cargar en este corte."""
    moneda = moneda_de(estado.cuenta)
    partes = [(art, nombre, monto) for art, nombre, monto, cargado in (
        ("los ", "intereses", estado.intereses, estado.intereses_cargados),
        ("la ", "cuota de manejo", estado.cuota_manejo, estado.manejo_cargado)) if monto > 0 and not cargado]
    return " y ".join(f"{art}{nombre} ({moneda(monto)})" if con_monto else nombre for art, nombre, monto in partes)


def resumen_estado(estado) -> None:
    """Estado de cuenta vigente: fechas, pago mínimo, intereses, cuota de manejo y pago total."""
    moneda = moneda_de(estado.cuenta)
    st.markdown(f"<small style='font-weight:700;letter-spacing:1.2px;text-transform:uppercase;"
                f"color:{styles.SUBTITULO}'>:material/description: Estado de cuenta · corte {estado.corte.strftime('%d/%m/%Y')} · "
                f"pagar antes del {estado.fecha_pago.strftime('%d/%m/%Y')}</small>", unsafe_allow_html=True)
    m = st.columns(3)
    m[0].metric("Pago mínimo", moneda(estado.minimo),
                help="Capital de las cuotas del corte + intereses del mes + cuota de manejo.")
    m[1].metric("Pago total", moneda(estado.pago_total),
                help="Toda la deuda de la tarjeta más los cargos del corte que aún no se han cargado.")
    m[2].metric("Pagado en el periodo", moneda(estado.pagado),
                help="Pagos que ya hiciste para este corte." if estado.corte_pagado else
                f"Pagos a la tarjeta desde el {estado.desde.strftime('%d/%m/%Y')} (después del límite de "
                "pago del corte anterior).")
    m = st.columns(3)
    m[0].metric("Capital de las cuotas", moneda(estado.capital))
    m[1].metric("Intereses del mes", moneda(estado.intereses),
                help="Saldo de capital al corte × tasa % M.V. de cada compra (las compras a 1 cuota no generan "
                     "intereses). Valor estimado: el banco puede calcularlo por días.")
    m[2].metric("Cuota de manejo", moneda(estado.cuota_manejo))
    if estado.corte_pagado:
        st.success(f":material/check_circle: El pago mínimo del corte {estado.corte_pagado.strftime('%d/%m/%Y')} ya está "
                   f"cubierto. Lo que ves es el siguiente corte ({estado.corte.strftime('%d/%m/%Y')})"
                   + (", con lo registrado hasta hoy." if estado.corte > reloj.hoy() else "."))
    if estado.pagado > 0:
        st.caption(f"Falta {moneda(estado.minimo_pendiente)} para cubrir el pago mínimo.")
    if estado.cargos > 0:
        if estado.cargos_registrados:
            st.caption(":material/credit_card: Los intereses y la cuota de manejo de este corte ya están cargados a la tarjeta.")
        elif not en_lectura():
            # Plegado: «Pagar tarjeta» ya los suma, y a la vista competía con ese botón.
            with st.expander("¿Pagas esta tarjeta sin usar «Pagar tarjeta»?"):
                st.caption("Entonces carga aquí los cobros del corte: se registran como gasto y aumentan la deuda. Con "
                           "«Pagar tarjeta» se cargan solos.")
                if st.button(f":material/add: Cargar {texto_cargos_faltantes(estado)}", key=f"fin_cargos_{estado.cuenta.CuentaId}"):
                    ejecutar(svc.registrar_cargos_tarjeta, familia_id(), estado.cuenta.CuentaId, usuario_id=usuario_id(),
                             ok=f"Cargos del corte registrados: {moneda(estado.cargos_sin_registrar)}.")


def fila_compra(x, estado, moneda) -> dict:
    linea = estado.linea(x.CompraTarjetaId) if estado and x.CompraTarjetaEstado == "A" else None
    if x.CompraTarjetaEstado != "A":
        cuota = "Anulada"
    elif linea:
        cuota = linea.texto_cuota
    elif num(x.CompraTarjetaSaldo) <= 0:
        cuota = "Pagada"
    else:
        cuota = "—"
    return {
        "Fecha": x.CompraTarjetaFecha.strftime("%d/%m/%Y"),
        "Descripción": ("Anulada · " if x.CompraTarjetaEstado != "A" else "") + x.CompraTarjetaDescripcion,
        "Subcategoría": clasificacion_compra(x) or ("—" if x.MovimientoId else "Sin gasto"),
        "Valor total": moneda(x.CompraTarjetaValorTotal),
        "Saldo": moneda(x.CompraTarjetaSaldo),
        "Cuota": cuota,
        "Tasa": (f"{porcentaje(x.CompraTarjetaTasa, 2)} M.V. · "
                 f"{porcentaje(svc.tasa_mv_a_ea(x.CompraTarjetaTasa), 2)} E.A."
                 +(" · revisar" if num(x.CompraTarjetaTasa) > float(svc.TASA_MV_SOSPECHOSA) else "")
                 if num(x.CompraTarjetaTasa) > 0 else "—"),
        "Capital del mes": moneda(linea.capital) if linea else "—",
        "Interés del mes": moneda(linea.interes) if linea else "—",
        "Total cuota": moneda(linea.total) if linea else "—",
    }


def tabla_total_etiquetas(totales: dict[str, float], moneda, pendiente: dict[str, float] | None = None,
                          saldos: dict[str, float] | None = None) -> None:
    """Cuadro «Total por etiqueta». `moneda`: la que escribe los montos (`moneda_de(tarjeta)`). `pendiente`: lo que falta por pagar de cada una, si ya hubo pagos en el periodo.
    `saldos`: saldo de las compras de cada una, también las del próximo corte."""
    st.markdown("<small style='font-weight:700;letter-spacing:1.2px;text-transform:uppercase;"
                f"color:{styles.SUBTITULO}'>Total por etiqueta</small>", unsafe_allow_html=True)
    total = sum(totales.values()) or 1
    st.dataframe([{"Etiqueta": e, "Total a pagar": moneda(v),
                   **({"Falta por pagar": moneda(pendiente[e])} if pendiente is not None else {}),
                   "% del pago": porcentaje(100 * v / total),
                   **({"Saldo de las compras": moneda(saldos[e])} if saldos is not None else {})} for e, v in totales.items()],
                 hide_index=True, width="stretch")


def tabla_reparto_pago(filas, etiquetas: list[str], moneda) -> None:
    """Detalle del pago por compra (capital, interés y, si se paga, cuota de manejo) con una columna por etiqueta y
    fila de totales."""
    if not filas:
        return
    st.markdown("<small style='font-weight:700;letter-spacing:1.2px;text-transform:uppercase;"
                f"color:{styles.SUBTITULO}'>Detalle por compra</small>", unsafe_allow_html=True)
    con_manejo = any(f.manejo for f in filas)

    def importes(capital, interes, manejo) -> dict:
        valores = {"Capital": capital, "Interés": interes, **({"Cuota de manejo": manejo} if con_manejo else {})}
        return {n: moneda(v) if v else "—" for n, v in valores.items()}

    datos = [{"Concepto": f.concepto, "Cuota": f.cuota, **importes(f.capital, f.interes, f.manejo),
              "Total": moneda(f.total), **{e: moneda(f.por_etiqueta[e]) if e in f.por_etiqueta else "—"
                                           for e in etiquetas}} for f in filas]
    totales = {e: sum(num(f.por_etiqueta.get(e, 0)) for f in filas) for e in etiquetas}
    datos.append({"Concepto": "TOTAL", "Cuota": "",
                  **importes(*(sum(num(getattr(f, n)) for f in filas) for n in ("capital", "interes", "manejo"))),
                  "Total": moneda(sum(num(f.total) for f in filas)), **{e: moneda(v) for e, v in totales.items()}})
    st.dataframe(datos, hide_index=True, width="stretch")
    if etiquetas:
        tabla_total_etiquetas(totales, moneda)


CUENTA_EXTERNA = 0  # opción de «Pagar desde»: una cuenta que no está registrada en la app


def form_pagar_tarjeta(db, tarjeta, estado, origenes: list) -> None:
    k = f"fin_pagar_{tarjeta.CuentaId}"
    moneda = moneda_de(tarjeta)
    st.caption(":material/info: Anota aquí el pago que hiciste en tu banco. La app **no mueve dinero**: solo descuenta el "
               "pago de la cuenta que elijas y libera el cupo de la tarjeta en tus registros.")
    if estado.corte_pagado:
        st.caption(f":material/check_circle: El corte del {estado.corte_pagado.strftime('%d/%m/%Y')} ya está pagado: este "
                   f"pago es para el del {estado.corte.strftime('%d/%m/%Y')}.")
    modo = st.radio("Modalidad", list(svc.MODOS_PAGO_TARJETA), format_func=svc.MODOS_PAGO_TARJETA.get,
                    horizontal=True, key=f"{k}_modo")
    por_id = {c.CuentaId: c for c in origenes}
    origen_id = st.selectbox("Pagar desde", [*por_id, CUENTA_EXTERNA],
                             format_func=lambda i: svc.etiqueta_cuenta_corta(por_id[i]) if i in por_id
                             else "Otra cuenta (no está en la app)",
                             index=indice_origen_pago(origenes, tarjeta, num(estado.minimo)) if origenes else 0,
                             key=f"{k}_origen")
    origen = por_id.get(origen_id)  # None = cuenta externa
    if origen is None:
        st.caption("No se descuenta de ninguna de tus cuentas ni cuenta como ingreso del mes. Si te equivocas, anúlalo "
                   "en Transacciones.")
    else:
        texto_disponible(st, origen)
    cambio = origen is not None and origen.MonedaId != tarjeta.MonedaId
    with st.container(key="tcr_pago_par2_monto"):
        c = st.columns(2)
    monto = None
    if modo == "otro":
        monto = input_monto(c[0], "Monto", tarjeta, f"{k}_monto", help=AYUDA_SUMA)
    fecha = c[1].date_input("Fecha del pago", value=reloj.hoy(), format="DD/MM/YYYY", key=f"{k}_fecha")
    try:
        importe = num(svc.monto_pago_tarjeta(estado, modo, monto)) if modo != "otro" or monto else 0.0
    except svc.ServiceError:
        importe = 0.0
    monto_origen = None
    if cambio:
        c = st.columns([2, 5], vertical_alignment="bottom")
        monto_origen = input_monto(c[0], "Sale de la cuenta", origen, f"{k}_monto_origen_{origen_id}",
                                   help="Lo que se descuenta de la cuenta de origen por el cambio de moneda.")
        cod_o, cod_d = svc.codigo_moneda(origen), svc.codigo_moneda(tarjeta)
        c[1].caption(f":material/currency_exchange: La tarjeta está en {cod_d} y la cuenta en {cod_o}"
                     + (f". Tasa aplicada: 1 {cod_d} = {tasa_cambio(monto_origen / importe)} {cod_o}"
                        if importe > 0 and monto_origen else ": indica cuánto sale de la cuenta."))
    saldo_origen = num(origen.CuentaSaldoActual) if origen is not None else 0.0
    sale = (monto_origen or 0.0) if cambio else importe  # en la moneda de la cuenta
    if origen is not None and sale > saldo_origen and svc.saldo_visible(origen):
        st.warning(f"'{origen.CuentaNombre}' tiene {monto_cuenta(saldo_origen, origen)} disponibles y no alcanza para "
                   f"pagar {monto_cuenta(sale, origen)}. Elige otra cuenta en Pagar desde o cambia el monto.")
    if modo == "minimo":
        st.caption(f"Pago mínimo pendiente: **{moneda(importe)}**"
                   + (f" (ya pagaste {moneda(estado.pagado)} de {moneda(estado.minimo)})" if estado.pagado else ""))
    elif modo == "total":
        st.caption(f"Pago total: **{moneda(importe)}** (deja todas las compras en cero)."
                   + (" No incluye los intereses ni la cuota de manejo del próximo corte, que aún no se cobran."
                      if estado.total_adelantado and estado.cargos > 0 else ""))
    # El botón va antes de la tabla, que es larga: en el teléfono quedaba al final de la página.
    zona_pagar = st.container(key="tcr_pago_accion")
    if importe > 0:
        tabla_reparto_pago(*svc.reparto_pago_tarjeta(db, estado, modo, monto), moneda)
    with zona_pagar:
        if not estado.cargos_registrados and estado.cargos > 0 and not (modo == "total" and estado.total_adelantado):
            st.caption(f"Al registrar el pago también se suma a la deuda de la tarjeta, de este corte: "
                       f"{texto_cargos_faltantes(estado, con_monto=True)}.")
        if st.button("Registrar pago", type="primary", disabled=importe <= 0 or (cambio and not monto_origen),
                     key=f"{k}_guardar"):
            with SessionLocal() as s:
                try:
                    filas, etqs = svc.reparto_pago_tarjeta(s, svc.estado_cuenta_tarjeta(s, familia_id(), tarjeta.CuentaId),
                                                           modo, monto)
                    por_etq = {e: sum(num(f.por_etiqueta.get(e, 0)) for f in filas) for e in etqs}
                    t = svc.pagar_tarjeta(s, familia_id(), tarjeta.CuentaId, origen_id or None, modo, monto, fecha,
                                          usuario_id=usuario_id(), monto_origen=monto_origen)
                    aplicadas = (svc.aplicaciones_pago(s, movimiento_id=t.MovimientoId) if origen is None else
                                 svc.aplicaciones_pago(s, transferencia_id=t.TransferenciaId))
                except svc.ServiceError as e:
                    st.error(str(e))
                    return
            st.session_state[COMPRAS_NONCE] = st.session_state.get(COMPRAS_NONCE, 0) + 1
            flash(f"{svc.MODOS_PAGO_TARJETA[modo]} de {monto_cuenta(importe, tarjeta)} a '{tarjeta.CuentaNombre}' "
                  "registrado." + (f" Salieron {monto_cuenta(monto_origen, origen)} de '{origen.CuentaNombre}'."
                                   if cambio else "")
                  + (f"\n\nPor etiqueta:" + "".join(f"\n- {e}: {moneda(v)}" for e, v in por_etq.items())
                     if por_etq else "")
                  + (f"\n\nAbonado a las compras:{texto_aplicaciones(aplicadas, tarjeta)}" if aplicadas else ""))
            st.rerun()


# ---------------------------------------------------------------------------
# Categorías
# ---------------------------------------------------------------------------
SIN_ETIQUETA = "Sin etiqueta"


SIN_RUBRO = "Sin rubro"


def selector_etiqueta(rubros: list[str], actual: str | None = None, key: str | None = None) -> str | None:
    """Selector del rubro de una categoría; también permite escribir uno nuevo (se crea al guardar).

    En la BD el rubro es una `Etiqueta`, la misma tabla de las etiquetas de compras con tarjeta; en la
    interfaz se llama "rubro" y solo se ofrecen los que ya usan otras categorías, para no mezclarlos con
    las etiquetas de compras (Alex, Diego…)."""
    opciones = [SIN_RUBRO, *rubros]
    if actual and actual not in opciones:
        opciones.append(actual)
    valor = st.selectbox("Rubro", opciones, index=opciones.index(actual) if actual in opciones else 0,
                         accept_new_options=True, key=key,
                         help="Agrupa categorías en Presupuestos (Vivienda, Ocio, Deudas…). Escribe un nombre "
                              "para crear uno nuevo.")
    return None if valor in (None, SIN_RUBRO) else valor


def fila_subcategoria(s, pasillos: list[str]) -> None:
    """Subcategoría con los pasillos de la despensa que se cargan a ella (se eligen en Artículos y Despensa)."""
    # fin_subrow_: en móvil el botón de eliminar queda junto al nombre (ver styles.py).
    fila = st.container(key=f"fin_subrow_{s.SubCategoriaId}")
    c = fila.columns([6, 1], vertical_alignment="center")
    c[0].markdown(f"• {s.SubCategoriaNombre}"
                  + (f"  \n<small>:material/signpost: {escape(', '.join(pasillos))}</small>" if pasillos else ""),
                  unsafe_allow_html=True)
    if not en_lectura() and c[-1].button(":material/close:", key=f"fin_del_sub_{s.SubCategoriaId}", help="Eliminar subcategoría"):
        ejecutar_baja(svc.eliminar_subcategoria, familia_id(), s.SubCategoriaId, nombre=s.SubCategoriaNombre)


def bloque_categoria(cat, etiquetas: list[str], pasillos: dict[int, list[str]]) -> None:
    """Dibuja la categoría, con «Editar categoría», que abre su ventana."""
    subs = svc.subcategorias_activas(cat)
    color = cat.CategoriaColor or styles.STEEL_MIST
    etiqueta = cat.etiqueta.EtiquetaNombre if cat.etiqueta else None
    with st.expander(f"{cat.CategoriaNombre} · {plural(len(subs), 'subcategoría')}"
                     + (f" · :material/sell: {etiqueta}" if etiqueta else "")):
        st.markdown(f"<span style='display:inline-block;width:12px;height:12px;border-radius:3px;"
                    f"background:{escape(color)};vertical-align:middle'></span> "
                    f"<small>{escape(color)}</small>"
                    + (f" &nbsp;<span style='background:{styles.MUTED_GOLD};color:{styles.SLATE_CHARCOAL};font-weight:600;"
                       f"font-size:0.7rem;letter-spacing:1.2px;text-transform:uppercase;padding:2px 8px;"
                       f"border-radius:6px'>{escape(etiqueta)}</span>" if etiqueta else ""),
                    unsafe_allow_html=True)
        for s in subs:
            fila_subcategoria(s, pasillos.get(s.SubCategoriaId, []))
        if en_lectura():
            return
        with st.form(f"form_sub_{cat.CategoriaId}", clear_on_submit=True, border=False):
            with st.container(key=f"cat_fila_sub_{cat.CategoriaId}"):  # campo y botón en una línea en el teléfono
                c = st.columns([4, 2], vertical_alignment="bottom")
            nombre = c[0].text_input("Nueva subcategoría", key=f"fin_sub_nombre_{cat.CategoriaId}")
            # Secundario: hay uno por categoría y no debe competir con "Crear categoría".
            if c[1].form_submit_button(":material/add: Agregar", width="stretch"):
                ejecutar(svc.crear_subcategoria, familia_id(), cat.CategoriaId, nombre,
                         ok=f"Subcategoría '{nombre}' agregada a {cat.CategoriaNombre}.")
        boton_ventana(":material/edit: Editar categoría", ventana_editar_categoria, cat.CategoriaId,
                      cat.CategoriaNombre, key=f"fin_edit_cat_{cat.CategoriaId}",
                      help=f"Cambiar nombre, rubro o color de '{cat.CategoriaNombre}', desactivarla o eliminarla")


def categorias_desactivadas(categorias: list, tipo: str) -> None:
    """Categorías desactivadas de un tipo, plegadas al final de su tarjeta, para reactivarlas."""
    if not categorias:
        return
    with st.expander(f":material/visibility_off: Desactivadas · {len(categorias)}", key=f"cat_inactivas_{tipo}"):
        st.caption("No aparecen al registrar movimientos ni al definir presupuestos. Su historial se conserva.")
        for cat in categorias:
            with st.container(key=f"etq_row_cat_{cat.CategoriaId}"):  # nombre y botón en una línea (styles.py)
                c = st.columns([4, 1], vertical_alignment="center")
            c[0].markdown(f"**{escape(cat.CategoriaNombre)}**")
            if not en_lectura() and c[1].button(":material/check_circle: Reactivar", key=f"fin_react_cat_{cat.CategoriaId}",
                           width="stretch"):
                ejecutar(svc.reactivar_categoria, familia_id(), cat.CategoriaId,
                         ok=f"Categoría '{cat.CategoriaNombre}' reactivada.")


def form_editar_categoria(cat, etiquetas: list[str]) -> None:
    color = cat.CategoriaColor or styles.STEEL_MIST
    etiqueta = cat.etiqueta.EtiquetaNombre if cat.etiqueta else None
    with st.form(f"form_edit_cat_{cat.CategoriaId}", border=False):
        nuevo = st.text_input("Nombre", value=cat.CategoriaNombre)
        with st.container(key=f"cat_rubro_{cat.CategoriaId}"):  # Rubro | Color (styles.py)
            nueva_etiqueta = selector_etiqueta(etiquetas, etiqueta, key=f"fin_cat_etq_{cat.CategoriaId}")
            nuevo_color = st.color_picker("Color", value=color)
        if st.form_submit_button("Guardar", type="primary"):
            ejecutar(svc.actualizar_categoria, familia_id(), cat.CategoriaId, nombre=nuevo,
                     color=nuevo_color, etiqueta=nueva_etiqueta, ok="Categoría actualizada.")
    st.caption("Al desactivarla deja de aparecer en los formularios, conserva su historial y la puedes reactivar "
               "cuando quieras. Al eliminarla, si tiene movimientos, solo se desactiva.")
    if st.button(":material/visibility_off: Desactivar categoría", key=f"fin_desact_cat_{cat.CategoriaId}"):
        ejecutar(svc.desactivar_categoria, familia_id(), cat.CategoriaId,
                 ok=f"Categoría '{cat.CategoriaNombre}' desactivada. Puedes reactivarla en «Desactivadas».")
    if st.button(":material/delete: Eliminar categoría", key=f"fin_del_cat_{cat.CategoriaId}"):
        ejecutar_baja(svc.eliminar_categoria, familia_id(), cat.CategoriaId, nombre=cat.CategoriaNombre)


# Ventanas corredizas de Categorías (como en Mis Cuentas): nueva y editar. Leen con `sesion_ventana()`; al
# guardar, ejecutar() recarga la página y la ventana se cierra. styles.py les pone fondo blanco
# (st-key-cat_drawer_*).

def _rubros(categorias) -> list[str]:
    """Rubros = etiquetas que agrupan categorías; las demás son etiquetas del reparto de compras."""
    return sorted({c.etiqueta.EtiquetaNombre for c in categorias if c.etiqueta}, key=str.casefold)


def ventana_editar_categoria(categoria_id: int, nombre: str) -> None:
    st.dialog(f"Editar: {nombre}", width="medium", position="right",
              icon=":material/edit:")(_contenido_editar_categoria)(categoria_id)


def _contenido_editar_categoria(categoria_id: int) -> None:
    with st.container(key="cat_drawer_editar"), sesion_ventana() as db:
        categorias = svc.listar_categorias(db, familia_id())
        cat = next((c for c in categorias if c.CategoriaId == categoria_id), None)
        if cat is None:
            st.info("Esta categoría ya no existe. Cierra la ventana para actualizar la página.")
            return
        tipo = "ingreso" if cat.TipoMovimientoId == svc.TIPOS_MOVIMIENTO["Ingreso"] else "gasto"
        st.caption(f"Categoría de {tipo} · {plural(len(svc.subcategorias_activas(cat)), 'subcategoría')}")
        form_editar_categoria(cat, _rubros(categorias))


@st.dialog("Nueva categoría", width="medium", position="right", icon=":material/add:")
def ventana_nueva_categoria() -> None:
    with st.container(key="cat_drawer_nueva"), sesion_ventana() as db:
        form_nueva_categoria(_rubros(svc.listar_categorias(db, familia_id())))


@st.dialog("Arma tus categorías", width="medium", position="right", icon=":material/category:")
def ventana_armar_categorias() -> None:
    """También la abre la guía de Inicio."""
    with st.container(key="cat_drawer_armar"), sesion_ventana() as db:
        form_armar_categorias(db)


AYUDA_ARMAR = {
    "mercado": "Cada una queda también como **pasillo** de tu despensa: al cerrar una compra, lo de ese pasillo cuenta "
               "en su presupuesto.",
    "ingresos": "Si entra más de un salario, puedes llevar cada uno aparte.",
}


def form_armar_categorias(db, en_formulario: bool = False) -> None:
    """Las categorías sugeridas (`svc.GRUPOS_SUGERIDOS`), ya elegidas, para quitar, cambiar o agregar antes de guardar.
    `en_formulario`: dentro de «Ingreso / gasto»; al guardar se redibuja solo esa ventana, que conserva lo escrito."""
    k = "cat_armar_mov" if en_formulario else "cat_armar"
    personas = [nombre for uid, nombre in svc.opciones_titular(db, familia_id()).items() if uid is not None]
    st.caption("Quita con la ✕ lo que no uses y escribe lo que falte. Todo se puede cambiar después en Categorías.")
    with st.form(f"form_{k}", border=False, enter_to_submit=False):
        elegidos = []
        for g in svc.GRUPOS_SUGERIDOS:
            ingreso = g.tipo == "Ingreso"
            opciones = [f"{g.nombre} de {p.split()[0]}" for p in personas] if ingreso and len(personas) > 1 else g.subcategorias
            opciones = list(dict.fromkeys(opciones))
            with st.container(key=f"{k}_{g.clave}"):
                nombre = st.text_input("Categoría de ingreso" if ingreso else "Categoría de gasto", value=g.nombre,
                                       max_chars=100, key=f"{k}_nom_{g.clave}")
                subs = st.multiselect("Subcategorías (opcional)" if ingreso else "Subcategorías", opciones,
                                      default=[] if ingreso else opciones, accept_new_options=True, select_all=False,
                                      key=f"{k}_sub_{g.clave}", placeholder="Elige o escribe otra",
                                      help=AYUDA_ARMAR.get(g.clave))
            elegidos.append((g, nombre, subs))
        if not st.form_submit_button("Guardar mis categorías", type="secondary" if en_formulario else "primary"):
            return
    if not en_formulario:
        ejecutar(svc.armar_categorias, familia_id(), elegidos, ok="Categorías listas.")
        return
    with SessionLocal() as s:
        try:
            svc.armar_categorias(s, familia_id(), elegidos)
        except svc.ServiceError as e:
            st.error(str(e))
            return
    st.toast("Categorías listas. Elige la de este gasto.", icon=":material/check_circle:")
    st.rerun(scope="fragment")


@st.fragment
def encabezado_categorias() -> None:
    """Título a la izquierda y "Nueva categoría" a la derecha, que abre su ventana corrediza."""
    with st.container(key="cat_encabezado"):
        c = st.columns([3, 2], vertical_alignment="center")
    with c[0]:
        styles.render_page_header("Categorías y Etiquetas", "Organiza ingresos y gastos para reportes y presupuestos")
    if en_lectura():
        return
    with c[1], st.container(horizontal=True, horizontal_alignment="right", gap="small"):
        nueva = st.button(":material/add: Nueva categoría", type="primary", key="cat_btn_nueva",
                          help="Crea una categoría de ingreso o de gasto")
    if nueva:
        ventana_nueva_categoria()


def render_categorias(db) -> None:
    with st.container(key="ht_frag_encabezado_cat"):
        encabezado_categorias()
    mostrar_flash()
    seccion_categorias(db)


def seccion_categorias(db) -> None:
    categorias = svc.listar_categorias(db, familia_id(), incluir_inactivas=True)
    etiquetas = _rubros(categorias)
    por_pasillo = svc.pasillos_con_subcategoria(db, familia_id())
    pasillos = svc.pasillos_por_subcategoria(por_pasillo)
    libres = [p for p, sub_id in por_pasillo if sub_id is None]
    if libres:
        st.caption(":material/signpost: Pasillos sin categoría del presupuesto (su gasto va a la subcategoría elegida al "
                   f"cerrar la compra): {', '.join(libres)}. Asígnala en Artículos y Despensa › Pasillos.")
    de_gasto = [s for c in categorias if c.TipoMovimientoId == svc.TIPOS_MOVIMIENTO["Gasto"] and c.CategoriaEstado == "A"
                for s in svc.subcategorias_activas(c)]
    if len(de_gasto) < svc.POCAS_SUBCATEGORIAS and not en_lectura():
        with st.container(border=True):
            st.markdown("**Empieza con una lista sugerida** · mercado, servicios, otros gastos y salario. Quitas lo que no "
                        "uses y agregas lo tuyo antes de guardar.")
            boton_ventana(":material/checklist: Armar mis categorías", ventana_armar_categorias, key="cat_btn_armar",
                          ancho="content")
    # Con key: si no caben lado a lado, la columna derecha baja debajo de la izquierda (ver styles.py).
    with st.container(key="cat_cols"):
        izq, der = st.columns([3, 2])
    with izq:
        for tipo in TIPOS_MOV:
            with st.container(border=True):
                st.markdown(f"#### {':green[:material/arrow_upward:]' if tipo == 'Ingreso' else ':red[:material/arrow_downward:]'} Categorías de {tipo.lower()}")
                propias = [c for c in categorias if c.TipoMovimientoId == svc.TIPOS_MOVIMIENTO[tipo]]
                activas = [c for c in propias if c.CategoriaEstado == "A"]
                if not activas:
                    st.caption("Sin categorías activas." if propias else "Sin categorías.")
                for cat in activas:
                    bloque_categoria(cat, etiquetas, pasillos)
                categorias_desactivadas([c for c in propias if c.CategoriaEstado != "A"], tipo)
    with der:
        gastos = [c for c in categorias if c.TipoMovimientoId == svc.TIPOS_MOVIMIENTO["Gasto"] and c.CategoriaEstado == "A"]
        panel_etiquetas(db, set(etiquetas), [s for c in gastos for s in svc.subcategorias_activas(c)])


def form_nueva_categoria(etiquetas: list[str]) -> None:
    with st.form("form_nueva_categoria", clear_on_submit=True, border=False):
        nombre = st.text_input("Nombre", placeholder="Ej: Transporte")
        tipo = st.radio("Tipo", TIPOS_MOV, index=1, horizontal=True, key="cat_nueva_tipo")
        with st.container(key="cat_rubro_nueva"):  # Rubro | Color (styles.py)
            etiqueta = selector_etiqueta(etiquetas, key="fin_cat_nueva_etq")
            color = st.color_picker("Color", value=styles.MUTED_GOLD)
        if st.form_submit_button("Crear categoría", type="primary"):
            ejecutar(svc.crear_categoria, familia_id(), nombre, tipo, color, etiqueta=etiqueta,
                     ok=f"Categoría '{nombre}' creada.")


# ---------------------------------------------------------------------------
# Transacciones: movimientos, transferencias y compras con tarjeta en una sola vista
# ---------------------------------------------------------------------------
TRX_TIPOS = {"M": "Movimientos", "T": "Transferencias", "C": "Compras con tarjeta"}


def tipo_transferencia(t) -> str:
    if t.TransferenciaEstado != "A":
        return "Reversada"
    if t.cuenta_destino.CuentaTipo == "TCR":
        return "Pago de tarjeta"
    if t.cuenta_origen.CuentaTipo == "TCR":
        return "Avance"
    if t.cuenta_origen.CuentaPadreId or t.cuenta_destino.CuentaPadreId:
        return "Bolsillo"
    return "Transferencia"


def gasto_de_transaccion(x):
    """El Movimiento de gasto que cuenta (o no) en el presupuesto: el propio movimiento o el gasto de la compra."""
    if x.tipo == "M":
        return x.objeto
    return x.objeto.movimiento if x.tipo == "C" else None


def fila_transaccion(x, presupuesto: dict | None = None) -> dict:
    """Columnas comunes del historial unificado para un movimiento, una transferencia o una compra.
    `presupuesto` es {MovimientoId: código} de svc.estado_presupuesto_movimientos()."""
    o = x.objeto
    gasto = gasto_de_transaccion(x)
    estado = (presupuesto or {}).get(gasto.MovimientoId) if gasto is not None else None
    return {**_fila_transaccion(x, o), "Presupuesto": svc.ESTADOS_PRESUPUESTO.get(estado, "—")}


def _fila_transaccion(x, o) -> dict:
    if x.tipo == "M":
        es_ingreso = o.TipoMovimientoId == svc.TIPOS_MOVIMIENTO["Ingreso"]
        clasif = " › ".join(n for n in (o.categoria.CategoriaNombre if o.categoria else None,
                                         o.subcategoria.SubCategoriaNombre if o.subcategoria else None) if n)
        return {
            "Tipo": "Anulado" if not x.activa else ("Ingreso" if es_ingreso else "Gasto"),
            "Cuenta": svc.nombre_cuenta(o.cuenta) if o.cuenta else "—",
            "Clasificación": clasif or "—",
            "Descripción": o.MovimientoDescripcion or "",
            "Monto": ("+ " if es_ingreso else "− ") + monto_cuenta(o.MovimientoMonto, o.cuenta),
            "Detalle": "Recurrente" if o.MovimientoRecurrenteId else "",
        }
    if x.tipo == "T":
        cambio = o.TransferenciaMontoDestino is not None
        return {
            "Tipo": tipo_transferencia(o),
            "Cuenta": f"{svc.nombre_cuenta(o.cuenta_origen)} → {svc.nombre_cuenta(o.cuenta_destino)}",
            "Clasificación": "—",
            "Descripción": o.TransferenciaDescripcion or "",
            "Monto": "↔ " + monto_cuenta(o.TransferenciaMonto, o.cuenta_origen),
            "Detalle": (f"Llegaron {monto_cuenta(o.TransferenciaMontoDestino, o.cuenta_destino)} · {texto_tasa(o)}"
                        if cambio else ""),
        }
    cuotas = int(o.CompraTarjetaCuotas)
    return {
        "Tipo": "Anulada" if not x.activa else "Compra TC",
        "Cuenta": o.cuenta.CuentaNombre,
        "Clasificación": clasificacion_compra(o) or "—",
        "Descripción": o.CompraTarjetaDescripcion,
        "Monto": "− " + monto_cuenta(o.CompraTarjetaValorTotal, o.cuenta),
        "Detalle": (f"{cuotas} cuota{'s' if cuotas != 1 else ''}"
                    + (f" · saldo {monto_cuenta(o.CompraTarjetaSaldo, o.cuenta)}" if svc.saldo_visible(o.cuenta) else "")
                    + ("" if o.MovimientoId else " · sin gasto")),
    }


def ancho_columna(textos, minimo: int = 110, maximo: int = 320) -> int:
    """Ancho en px para que el texto más largo de una columna de st.dataframe no se corte: unos 8,5 px por
    carácter (Inter a 16 px, el tamaño mayor de la tabla) más el margen de la celda, entre `minimo` y `maximo`."""
    largo = max((len(t or "") for t in textos), default=0)
    return max(minimo, min(maximo, round(largo * 8.5) + 20))


def historial_transacciones(db) -> None:
    import zlib

    with st.container(border=True):
        st.markdown("#### :material/receipt_long: Historial de transacciones")
        # Con key: si no caben en una fila, "Ver anuladas" baja a su propia línea (ver styles.py).
        with st.container(key="trx_filtros"):
            c = st.columns([3, 2, 2, 1.6], vertical_alignment="bottom")
        # Vacío = todos: así el campo ocupa una sola línea (con los tres valores puestos, en móvil eran tres).
        tipos = c[0].multiselect("Tipo", list(TRX_TIPOS), format_func=TRX_TIPOS.get, placeholder="Todos",
                                 key="fin_trx_tipos") or list(TRX_TIPOS)
        dia_inicio = svc.dia_inicio_mes(db, familia_id())
        en_curso = svc.periodo_de_fecha(reloj.hoy(), dia_inicio)
        n_mes = en_curso.anio * 12 + en_curso.mes - 1
        meses = [((n_mes - i) // 12, (n_mes - i) % 12 + 1)
                 for i in range(24)]

        def nombre_periodo(p) -> str:
            if p is None:
                return f"Últimas {MOV_RECIENTES}"
            fechas = svc.periodo_mes(*p, dia_inicio)
            if not mes_corrido(fechas):
                return f"{MESES[p[1] - 1]} {p[0]}"
            # Solo las fechas, con el año corto: el campo es angosto y el nombre del mes sale debajo al elegirlo.
            ini, fin = fechas.inicio, fechas.fin
            return (f"{ini.day} {MESES[ini.month - 1][:3].lower()} – {fin.day} {MESES[fin.month - 1][:3].lower()} "
                    f"{fin.year % 100:02d}")

        periodo = c[1].selectbox("Periodo", [None, *meses], key="fin_trx_periodo",
                                 placeholder=f"Últimas {MOV_RECIENTES}",
                                 format_func=nombre_periodo)
        # También las inactivas: así ya se sabe qué cuentas están ocultas y listar_transacciones() no lo consulta.
        cuentas = [x for x in svc.listar_cuentas(db, familia_id(), incluir_inactivas=True, con_bolsillos=False)
                   if x.CuentaEstado == "A"]
        por_cta = {cta.CuentaId: cta for cta in cuentas}
        cuenta_id = c[2].selectbox("Cuenta", [None, *por_cta], key="fin_trx_cuenta", placeholder="Todas",
                                   format_func=lambda i: "Todas" if i is None else svc.nombre_cuenta(por_cta[i]))
        ver_inactivas = c[3].toggle("Ver anuladas", key="fin_trx_inactivas",
                                    help="Incluye movimientos y compras anulados y transferencias reversadas.")
        if periodo and dia_inicio != 1:
            st.caption(f"{MESES[periodo[1] - 1]}: {rango_periodo(svc.periodo_mes(*periodo, dia_inicio))}")
        filtro = {"anio": periodo[0], "mes": periodo[1], "limite": None} if periodo else {"limite": MOV_RECIENTES}
        if cuenta_id is not None and por_cta[cuenta_id].CuentaTipo != "TCR":
            tipos = [x for x in tipos if x != "C"]  # solo las tarjetas tienen compras
        transacciones = svc.listar_transacciones(db, familia_id(), tipos=tipos, cuenta_id=cuenta_id,
                                                 incluir_inactivas=ver_inactivas, **filtro)
        if any(not svc.saldo_visible(x) for x in cuentas):
            st.caption(":material/lock: De las cuentas privadas de otra persona solo se muestran los gastos del "
                       "presupuesto y las transferencias con cuentas que puedes ver.")
        if not transacciones:
            st.caption("No hay transacciones con estos filtros.")
            return
        # La clave cambia con el contenido para que la selección por índice no apunte a otra fila.
        firma = zlib.crc32(",".join(x.clave for x in transacciones).encode())
        nonces = "_".join(str(st.session_state.get(k, 0)) for k in (TABLA_NONCE, TRA_NONCE, COMPRAS_NONCE))
        presupuesto = svc.estado_presupuesto_movimientos(
            db, familia_id(), [gasto_de_transaccion(x) for x in transacciones],
            compras=[x.objeto for x in transacciones if x.tipo == "C"])
        filas_tabla = [{"#": x.clave, "Fecha": x.fecha.strftime("%d/%m/%Y"), **fila_transaccion(x, presupuesto)}
                       for x in transacciones]
        evento = st.dataframe(
            filas_tabla,
            hide_index=True, width="stretch", key=f"fin_tabla_trx_{firma}_{nonces}",
            on_select="rerun", selection_mode="single-row",
            # Fecha, monto y descripción primero: es lo que se ve en móvil sin desplazar la tabla. El código, al final.
            column_order=("Fecha", "Monto", "Descripción", "Tipo", "Cuenta", "Clasificación", "Presupuesto", "Detalle",
                          "#"),
            column_config={"#": st.column_config.TextColumn(help="M = movimiento, T = transferencia, "
                                                                 "C = compra con tarjeta"),
                           "Monto": st.column_config.TextColumn(
                               width=ancho_columna((f["Monto"] for f in filas_tabla), minimo=90, maximo=220)),
                           # Tope mayor: una transferencia muestra origen → destino.
                           "Cuenta": st.column_config.TextColumn(
                               width=ancho_columna((f["Cuenta"] for f in filas_tabla), maximo=480)),
                           "Clasificación": st.column_config.TextColumn(
                               width=ancho_columna(f["Clasificación"] for f in filas_tabla)),
                           # Con tope: una descripción larga (hasta 250) no se lleva toda la tabla.
                           "Descripción": st.column_config.TextColumn(
                               width=ancho_columna((f["Descripción"] for f in filas_tabla), maximo=300)),
                           # Cuotas y saldo de las compras, o lo que llegó en una transferencia con cambio de moneda.
                           "Detalle": st.column_config.TextColumn(
                               width=ancho_columna((f["Detalle"] for f in filas_tabla), maximo=420)),
                           # Ancho fijo: en el móvil la tabla lo reparte y cortaba «Sin subcategoría».
                           "Presupuesto": st.column_config.TextColumn(
                               width=150,
                               help="Si el gasto cuenta en el presupuesto. Cuenta: su subcategoría tiene tope ese "
                                    "mes · Cuenta en parte: solo la de algunas etiquetas de la compra · Excluido: se marcó para no contar · Sin tope: su subcategoría no tiene "
                                    "presupuesto ese mes · Sin subcategoría · Otra moneda: solo suman los gastos en "
                                    "pesos. Se cambia al seleccionar la fila.")})
        if periodo is None and len(transacciones) == MOV_RECIENTES:
            st.caption("Se muestran solo las más recientes: elige un mes en **Periodo** para ver las anteriores.")
        st.caption("Las transferencias no cuentan como ingreso ni gasto. El gasto de una compra con tarjeta se "
                   "muestra en la fila de la compra, que está también en **Tarjetas**.")
        filas = evento.selection.rows if evento else []
        sel = transacciones[filas[0]] if filas and filas[0] < len(transacciones) else None
        if en_lectura():
            return
        if sel is None:
            st.caption("Selecciona una fila para ver sus acciones (reclasificar, anular, eliminar, reversar o editar).")
        elif sel.tipo == "M":
            panel_acciones(sel.objeto, svc.listar_subcategorias(db, familia_id()))
        elif sel.tipo == "T":
            panel_reversar(sel.objeto)
        elif not svc.saldo_visible(sel.objeto.cuenta):
            st.caption(":material/lock: La compra es de una tarjeta privada: solo su titular puede cambiarla.")
        else:
            panel_compra(sel.objeto)


# Ventanas corredizas (como en Mis Cuentas): registran sin salir de la página; al guardar, la página se recarga y
# la ventana se cierra. styles.py les pone fondo blanco (st-key-trx_drawer_*).

@st.dialog("Registrar ingreso o gasto", width="medium", position="right", icon=":material/bolt:")
def ventana_movimiento() -> None:
    with st.container(key="trx_drawer_movimiento"), sesion_ventana() as db:
        form_movimiento(db)


@st.dialog("Transferir o pagar tarjeta", width="medium", position="right", icon=":material/sync_alt:")
def ventana_transferencia() -> None:
    with st.container(key="trx_drawer_transferencia"), sesion_ventana() as db:
        form_transferencia(db)


@st.fragment
def encabezado_transacciones() -> None:
    """Título a la izquierda y, a la derecha, "Ingreso / gasto" y "Transferir", que abren su ventana corrediza."""
    with st.container(key="trx_encabezado"):
        c = st.columns([3, 2], vertical_alignment="center")
    with c[0]:
        styles.render_page_header("Transacciones", "Registra ingresos, gastos y transferencias, y consulta el historial")
    if en_lectura():
        return
    with c[1], st.container(horizontal=True, horizontal_alignment="right", gap="small"):
        movimiento = st.button(":material/add: Ingreso / gasto", type="primary", key="trx_btn_movimiento",
                               help="Registra un ingreso o un gasto en una cuenta")
        transferir = st.button(":material/sync_alt: Transferir", key="trx_btn_transferir",
                               help="Entre cuentas propias: también pago de tarjeta, avance y bolsillos")
    if movimiento:
        ventana_movimiento()
    elif transferir:
        ventana_transferencia()


def render_transacciones(db) -> None:
    with st.container(key="ht_frag_encabezado_trx"):
        encabezado_transacciones()
    mostrar_flash()
    seccion_transacciones(db)


def seccion_transacciones(db) -> None:
    pendientes = svc.pendientes_recurrentes(svc.recurrentes_visibles(db, familia_id()))
    if pendientes:
        c = st.columns([4, 1.4], vertical_alignment="center")
        c[0].info(f":material/event_repeat: Tienes {plural(len(pendientes), 'movimiento recurrente pendiente', 'movimientos recurrentes pendientes')} por registrar.")
        c[1].button("Ir a Recurrentes", key="fin_trx_ir_recurrentes", width="stretch", on_click=navegar,
                    args=("finanzas", "Recurrentes"))
    historial_transacciones(db)


# ---------------------------------------------------------------------------
# Páginas del módulo Finanzas (cada una es una opción del menú lateral)
# ---------------------------------------------------------------------------
@st.fragment
def encabezado_cuentas(n_cuentas: int) -> None:
    """Título a la izquierda y, a la derecha, "Nueva cuenta" y "Ordenar cuentas", que abren su ventana corrediza."""
    recargar_si_pedido()
    with st.container(key="cta_encabezado"):
        c = st.columns([3, 2], vertical_alignment="center")
    with c[0]:
        styles.render_page_header("Mis Cuentas", "Saldos de cuentas, bolsillos y tarjetas de crédito")
    if en_lectura():
        return
    with c[1], st.container(horizontal=True, horizontal_alignment="right", gap="small"):
        nueva = st.button(":material/add: Nueva cuenta", type="primary", key="cta_btn_nueva",
                          help="Cuenta de ahorro, efectivo o tarjeta de crédito")
        ordenar = st.button(":material/swap_vert: Ordenar cuentas", key="cta_btn_ordenar", disabled=n_cuentas < 2,
                            help="Cambia el orden de las cuentas (también en los selectores)" if n_cuentas > 1
                            else "Hace falta más de una cuenta")
    if nueva:
        ventana_nueva_cuenta()
    elif ordenar:
        ventana_orden_cuentas()


def render_cuentas(db) -> None:
    cdts = svc.listar_cdts(db, familia_id(), con_pagos=False)
    todas = svc.listar_cuentas(db, familia_id(), incluir_tarjetas_ocultas=True, con_bolsillos=False)
    visibles = svc.sin_tarjetas_ocultas(db, familia_id(), todas)
    with st.container(key="ht_frag_encabezado_cta"):
        encabezado_cuentas(sum(1 for x in visibles if x.CuentaPadreId is None))
    mostrar_flash()
    seccion_cuentas(db, todas, cdts)



