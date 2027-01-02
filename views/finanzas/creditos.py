"""Vista: Créditos (préstamos, tasas y tabla de amortización)."""
from html import escape

import pandas as pd
import streamlit as st

import reloj
import services as svc
import styles
from database import SessionLocal
from views.common import (boton_ventana, cuando, ejecutar, en_lectura, familia_id, firma_filas, flash, moneda, mostrar_flash, num, plural, porcentaje,
                          selector_id, usuario_id)
from views.finanzas import input_sale_de_cuenta, monto_cuenta
from views.sesion import sesion_ventana

NONCE = "cre_form_nonce"


def _etiqueta_sub(s) -> str:
    return f"{s.categoria.CategoriaNombre} › {s.SubCategoriaNombre}"


SIN_CUENTA = 0


def _selector_cuenta(cuentas: list, key: str, preferida: int | None = None):
    por_id = {c.CuentaId: c for c in cuentas}
    ids = list(por_id)
    principal = (ids.index(preferida) if preferida in ids
                 else next((i for i, c in enumerate(cuentas) if c.CuentaEsPrincipal), 0))
    return st.selectbox("Cuenta de pago", ids, index=principal, key=key,
                        format_func=lambda i: svc.etiqueta_cuenta(por_id[i]))


def _selector_cuenta_asociada(cuentas: list, key: str, actual: int | None = None):
    """Cuenta asociada al crédito: solo las que ve quien usa la app (una privada oculta el crédito a los demás)."""
    por_id = {c.CuentaId: c for c in cuentas
              if c.CuentaTipo == "AHO" and c.CuentaPadreId is None and svc.saldo_visible(c)}
    ids = [SIN_CUENTA, *por_id]
    return st.selectbox("Cuenta asociada (opcional)", ids, index=ids.index(actual) if actual in ids else 0,
                        key=key, format_func=lambda i: "Ninguna" if i == SIN_CUENTA else svc.etiqueta_cuenta(por_id[i]),
                        help="Cuenta de donde suelen salir las cuotas. Si es una cuenta privada, solo su titular "
                             "ve el crédito.") or None


def _selector_subcategoria(subcategorias: list, key: str):
    por_id = {s.SubCategoriaId: s for s in subcategorias}
    return st.selectbox("Subcategoría del gasto", [None, *por_id], key=key, placeholder="Sin subcategoría",
                        format_func=lambda i: "Sin subcategoría" if i is None else _etiqueta_sub(por_id[i]),
                        help="El pago se registra como gasto y cuenta en el presupuesto de esta subcategoría.")


# ---------------------------------------------------------------------------
# Métricas
# ---------------------------------------------------------------------------
def seccion_metricas(creditos: list) -> None:
    r = svc.resumen_creditos(creditos)
    with st.container(border=True):
        with st.container(key="cred_resumen"):
            c = st.columns(3)
        c[0].metric("Deuda total a capital", moneda(r.deuda_capital))
        c[1].metric("Compromiso mensual", moneda(r.compromiso_mensual),
                    help="Suma de la próxima cuota pendiente (capital + interés + seguro) de cada crédito activo.")
        if r.proximo_vencimiento:
            dias = (r.proximo_vencimiento - reloj.hoy()).days
            estado = ("vencida " if dias < 0 else "") + cuando(r.proximo_vencimiento)
            c[2].metric("Próximo vencimiento", r.proximo_vencimiento.strftime("%d/%m/%Y"),
                        delta=f"{r.proximo_credito} · {estado}", delta_color="off" if dias >= 0 else "inverse")
        else:
            c[2].metric("Próximo vencimiento", "—")


# ---------------------------------------------------------------------------
# Nuevo crédito
# ---------------------------------------------------------------------------
def form_nuevo_credito(cuentas: list) -> None:
    n = st.session_state.get(NONCE, 0)
    k = f"cre_new_{n}"
    # Grupos "_grupo2_": en el teléfono sus filas de tres se reparten de a dos campos por línea (styles.py).
    with st.container(key=f"{k}_grupo2_datos"):
        c = st.columns(3)
    nombre = c[0].text_input("Nombre del crédito", placeholder="Ej: Hipotecario, Vehículo", key=f"{k}_nombre")
    entidad = c[1].text_input("Entidad (opcional)", placeholder="Ej: Bancolombia", key=f"{k}_entidad")
    numero = c[2].text_input("N.º (opcional)", max_chars=50, key=f"{k}_numero")
    cuenta_id = _selector_cuenta_asociada(cuentas, f"{k}_cuenta")
    with st.container(key=f"{k}_grupo2_valores"):
        fila_monto, fila_tasa, fila_seguros = st.columns(3), st.columns(3), st.columns(3)
    c = fila_monto
    monto = c[0].number_input("Monto prestado", min_value=0.0, step=1_000_000.0, format="%.0f",
                              key=f"{k}_monto")
    plazo = c[1].number_input("Plazo (meses)", min_value=1, max_value=svc.MAX_PLAZO_CREDITO, value=12,
                              step=1, key=f"{k}_plazo")
    tipo = c[2].radio("Tipo de tasa", list(svc.TIPOS_TASA_CREDITO), horizontal=True, key=f"{k}_tipo",
                      format_func=lambda t: "E.A." if t == "EA" else "M.V.")
    c = fila_tasa
    tasa = c[0].number_input(f"Tasa (% {'E.A.' if tipo == 'EA' else 'M.V.'})", min_value=0.0,
                             max_value=1000.0 if tipo == "EA" else 25.0, step=0.01, format="%.2f",
                             key=f"{k}_tasa_{tipo}",
                             help="Usa la tasa *cobrada* del extracto (no la pactada si el banco aplica otra).")
    primera = c[1].date_input("Próxima cuota", value=reloj.hoy(), format="DD/MM/YYYY",
                              key=f"{k}_fecha")
    dia = c[2].number_input("Día de pago", min_value=1, max_value=31, value=primera.day, step=1,
                            key=f"{k}_dia_{primera.isoformat()}")
    c = fila_seguros
    seg_vida = c[0].number_input("Seguro de vida", min_value=0.0, step=1000.0, format="%.0f", key=f"{k}_svida")
    seg_inmueble = c[1].number_input("Seguro inmueble", min_value=0.0, step=1000.0, format="%.0f",
                                     key=f"{k}_sinm", help="Seguros de incendio y terremoto.")
    seg_otros = c[2].number_input("Comisiones / otros cargos", min_value=0.0, step=1000.0, format="%.0f",
                                  key=f"{k}_sotros")
    seguro = seg_vida + seg_inmueble + seg_otros
    iniciado = st.toggle("El crédito ya está en curso (tiene cuotas pagadas)", key=f"{k}_iniciado")
    previas, saldo, cuota_banco = 0, monto, 0.0
    if iniciado:
        with st.container(key=f"{k}_grupo2_curso"):
            c = st.columns(3)
        previas = c[0].number_input("Cuotas pagadas", min_value=0, max_value=max(int(plazo) - 1, 0), value=0,
                                    step=1, key=f"{k}_previas",
                                    help="Si el extracto dice 'Nro. cuota a cancelar: 018', ya pagaste 17.")
        saldo = c[1].number_input("Saldo a capital", min_value=0.0, max_value=max(monto, 0.0),
                                  value=monto, step=100_000.0, format="%.2f", key=f"{k}_saldo_{int(monto)}",
                                  help="Tómalo del extracto: capital que aún debes.")
        cuota_banco = c[2].number_input("Cuota sin seguros (opcional)", min_value=0.0, step=1000.0,
                                        format="%.2f", key=f"{k}_cuota",
                                        help="Cuota que cobra el banco. Si la indicas se respeta tal cual (cuota constante del banco). "
                                             "Vacía (0): se calcula con el saldo y los meses restantes.")
    if monto > 0 and saldo > 0 and plazo > previas:
        try:
            tasa_mv = svc.tasa_mensual_credito(tasa, tipo)
            restantes = int(plazo - previas)
            cuota = cuota_banco or svc.cuota_fija_credito(saldo, tasa_mv, restantes)
            texto = f"durante {restantes} meses"
            if cuota_banco:
                meses = svc.meses_para_saldar(saldo, tasa_mv, cuota_banco)
                texto = (":material/warning: no alcanza a cubrir los intereses" if meses is None
                         else f"salda el crédito en ~{min(meses, restantes)} meses (quedan {restantes} de plazo)")
            st.caption(f":material/info: Cuota: **{moneda(cuota)}** + seguros {moneda(seguro)} = "
                       f"**{moneda(num(cuota) + seguro)}** {texto} · tasa {float(tasa_mv) * 100:.4f} % M.V.")
        except svc.ServiceError as e:
            st.caption(f":material/warning: {e}")
    if st.button("Crear crédito", type="primary", disabled=monto <= 0, key=f"{k}_crear"):
        with SessionLocal() as db:
            try:
                svc.crear_credito(db, familia_id(), nombre, entidad, monto, saldo_actual=saldo, tasa_interes=tasa,
                                  tipo_tasa=tipo, plazo_meses=int(plazo), cuotas_pagadas_previas=int(previas),
                                  seguro_mensual=seguro, dia_pago=int(dia), fecha_proxima_cuota=primera,
                                  usuario_id=usuario_id(), cuota_fija=cuota_banco or None, numero=numero,
                                  cuenta_id=cuenta_id, seguro_vida=seg_vida, seguro_inmueble=seg_inmueble,
                                  seguro_otros=seg_otros)
            except svc.ServiceError as e:
                st.error(str(e))
                return
        st.session_state[NONCE] = n + 1
        flash(f"Crédito '{nombre}' creado con su tabla de amortización.")
        st.rerun()


# ---------------------------------------------------------------------------
# Detalle por crédito
# ---------------------------------------------------------------------------
def tabla_cuotas(credito) -> None:
    filas = [{
        "Cuota": q.CreditoCuotaNumero,
        "Fecha": q.CreditoCuotaFechaVence,
        "Capital": moneda(q.CreditoCuotaCapital),
        "Interés": moneda(q.CreditoCuotaInteres),
        "Seguro": moneda(q.CreditoCuotaSeguro),
        "Total": moneda(svc.total_cuota_credito(q)),
        "Abono extra": moneda(q.CreditoCuotaAbono) if num(q.CreditoCuotaAbono) > 0 else "",
        "Saldo": moneda(q.CreditoCuotaSaldo),
        "Estado": ("Pagada (histórica)" if svc.es_cuota_historica(q) else "Pagada")
        if q.CreditoCuotaEstado == "C" else (
            "Vencida" if q.CreditoCuotaFechaVence < reloj.hoy() else "Pendiente"),
    } for q in sorted(credito.cuotas, key=lambda q: q.CreditoCuotaNumero)]
    solo_pendientes = st.toggle("Ver solo cuotas pendientes", key=f"cre_tabla_pend_{credito.CreditoId}")
    if solo_pendientes:
        filas = [f for f in filas if not f["Estado"].startswith("Pagada")]
    st.dataframe(filas, hide_index=True, width="stretch", height=min(38 + 35 * len(filas), 320),
                 column_config={"Fecha": st.column_config.DateColumn(format="DD/MM/YYYY"),
                                "Abono extra": st.column_config.TextColumn(
                                    help="Abonos extra a capital (propios o subsidios) hechos en el periodo de la "
                                         "cuota: Saldo = saldo anterior − capital − abono extra.")})


MODOS_PROYECCION = {"plazo": "Reducir el número de cuotas", "cuota": "Reducir el valor de la cuota"}
COL_ABONO = "Abono extra"


@st.fragment
def proyeccion_abonos(credito) -> None:
    """Simulación: los abonos se digitan en la misma tabla y las cuotas se recalculan. No guarda nada.

    Es un fragmento: al digitar solo se recalcula esta pestaña. Usa el crédito que cargó render(), cuya sesión ya
    está cerrada: no consultar la BD aquí. La tabla conserva lo digitado aunque cambien los demás valores porque
    su clave, sus columnas y su número de filas no cambian; por eso las cuotas que ya no se pagan quedan en blanco.
    """
    k = f"cre_proy_{credito.CreditoId}"
    pendientes = svc.cuotas_pendientes_credito(credito)
    if not pendientes:
        st.caption("El crédito no tiene cuotas pendientes.")
        return
    st.caption("Escribe en la columna «Abono extra» lo que abonarías en cada cuota (doble clic en la celda): la "
               "tabla se recalcula. Es una simulación: no registra abonos ni cambia el crédito, y se borra al salir "
               "de la página.")
    modo = st.radio("Al abonar", list(MODOS_PROYECCION), format_func=MODOS_PROYECCION.get, horizontal=True,
                    key=f"{k}_modo")
    # Las ediciones se guardan por posición: si cambia el plan (pago, abono, extracto), la tabla empieza de nuevo.
    firma = firma_filas([credito.CreditoSaldo, credito.CreditoCuotaValor, *(q.CreditoCuotaId for q in pendientes)])
    vez = st.session_state.get(f"{k}_vez", 0)
    clave = f"{k}_tabla_{firma}_{vez}"
    editadas = (st.session_state.get(clave) or {}).get("edited_rows", {})
    abonos = {pendientes[int(i)].CreditoCuotaNumero: fila[COL_ABONO]
              for i, fila in editadas.items() if fila.get(COL_ABONO)}
    try:
        proy = svc.proyectar_abonos_credito(credito, abonos, modo)
    except svc.ServiceError as e:
        st.error(str(e))
        return

    # Los tres indicadores llevan siempre su texto inferior: si apareciera con el primer abono, correría la tabla.
    with st.container(key=f"cred_ind_proy_{credito.CreditoId}"):
        c = st.columns(3)
    c[0].metric("Ahorro en intereses y seguros", moneda(proy.ahorro), delta_color="off", delta_arrow="off",
                delta=f"Con {moneda(proy.total_abonos)} en abonos" if proy.total_abonos > 0 else "Sin abonos",
                help="Frente al plan actual, sin los abonos de esta simulación.")
    if modo == "plazo":
        c[1].metric("Cuotas menos", str(proy.cuotas_menos), delta_color="off", delta_arrow="off",
                    delta=f"Quedan {len(pendientes) - proy.cuotas_menos} de {len(pendientes)}")
    else:
        # La última cuota solo cierra el saldo: la penúltima muestra el valor de la cuota tras el último abono.
        cobradas = [q for q in proy.cuotas if q.total > 0]
        final = cobradas[-2:][0].total if cobradas else 0
        c[1].metric("Cuota tras los abonos", moneda(final), delta_color="off", delta_arrow="off",
                    delta=f"Hoy {moneda(svc.total_cuota_credito(pendientes[0]))}", help="Con seguros.")
    c[2].metric("Termina", proy.fecha_fin.strftime("%m/%Y"), delta_color="off", delta_arrow="off",
                delta=f"Plan actual: {pendientes[-1].CreditoCuotaFechaVence.strftime('%m/%Y')}")

    por_numero = {q.numero: q for q in proy.cuotas}
    filas = [por_numero.get(q.CreditoCuotaNumero) for q in pendientes]
    tabla = pd.DataFrame({
        "Cuota": [q.CreditoCuotaNumero for q in pendientes],
        "Fecha": [q.CreditoCuotaFechaVence for q in pendientes],
        COL_ABONO: pd.Series([None] * len(pendientes), dtype="float64"),
        "Capital": [moneda(q.capital) if q else "" for q in filas],
        "Interés": [moneda(q.interes) if q else "" for q in filas],
        "Seguro": [moneda(q.seguro) if q else "" for q in filas],
        "Total": [moneda(q.total) if q else "" for q in filas],
        "Saldo": [moneda(q.saldo) if q else "" for q in filas],
    })
    st.data_editor(
        tabla, hide_index=True, width="stretch", height=min(38 + 35 * len(filas), 420), num_rows="fixed", key=clave,
        placeholder="—",
        disabled=[col for col in tabla.columns if col != COL_ABONO],
        column_config={"Fecha": st.column_config.DateColumn(format="DD/MM/YYYY"),
                       COL_ABONO: st.column_config.NumberColumn(
                           min_value=0, step=1, format="localized",
                           help="Se aplica al saldo antes de la cuota de ese mes. Total no lo incluye.")})
    if proy.abonos_sin_usar > 0:
        st.caption(f":orange[:material/warning:] {moneda(proy.abonos_sin_usar)} de lo digitado no se usa: supera el "
                   "saldo o cae después de terminar el crédito.")
    if abonos and st.button(":material/restart_alt: Limpiar abonos", key=f"{k}_limpiar"):
        st.session_state[f"{k}_vez"] = vez + 1  # clave nueva: la tabla se recrea sin ediciones
        st.rerun(scope="fragment")


def _tiempo(meses: int) -> str:
    anios, resto = divmod(meses, 12)
    partes = [f"{anios} año{'s' if anios != 1 else ''}" if anios else "",
              f"{resto} mes{'es' if resto != 1 else ''}" if resto else ""]
    return " y ".join(p for p in partes if p) or "0 meses"


def indicadores(credito) -> None:
    ind = svc.indicadores_credito(credito)
    # Con key: los valores pueden pasar a otra línea ("17 años y / 9 meses") en vez de cortarse (ver styles.py).
    with st.container(key=f"cred_ind_{credito.CreditoId}"):
        c = st.columns(3)
    c[0].metric("Tiempo restante", _tiempo(ind.cuotas_pendientes), delta_color="off",
                delta=f"Termina {ind.fecha_fin.strftime('%m/%Y')}" if ind.fecha_fin else None,
                help=f"{ind.cuotas_pendientes} cuotas pendientes.")
    if not ind.cuotas_ahorradas and abs(ind.ahorro) < 1:
        return  # sin abonos no hay nada ahorrado: dos ceros no dicen nada
    c[1].metric("Cuotas ahorradas", f"{ind.cuotas_ahorradas}",
                delta=f"{ind.plazo_proyectado} de {ind.plazo_original} pactadas" if ind.cuotas_ahorradas else None,
                delta_color="off",
                help="Plazo pactado − plazo proyectado con la cuota actual (por abonos y subsidios a capital).")
    # Espacio duro: el monto no se parte entre "$" y la cifra cuando el valor pasa a otra línea.
    c[2].metric("Ahorro frente a lo pactado", moneda(ind.ahorro).replace(" ", " "), delta_color="off",
                delta=f"{porcentaje(100 * ind.ahorro / ind.costo_esperado, 0)} menos en intereses y seguros"
                if ind.costo_esperado > 0 and ind.ahorro > 0 else None,
                help=f"Intereses + seguros del plan original ({ind.plazo_original} cuotas de "
                     f"{moneda(credito.CreditoCuotaOriginal or credito.CreditoCuotaValor)} + seguros): "
                     f"{moneda(ind.costo_esperado)}. Pagados + proyectados ahora: {moneda(ind.costo_real)}.")


def form_pagar(credito, cuentas: list, subcategorias: list) -> None:
    cuota = svc.proxima_cuota_credito(credito)
    if cuota is None:
        return
    k = f"cre_pay_{credito.CreditoId}"
    total = svc.total_cuota_credito(cuota)
    st.markdown(f"**{moneda(total)}** · vence {cuota.CreditoCuotaFechaVence.strftime('%d/%m/%Y')}")
    st.caption(f"Capital {moneda(cuota.CreditoCuotaCapital)} · Interés {moneda(cuota.CreditoCuotaInteres)} · "
               f"Seguro {moneda(cuota.CreditoCuotaSeguro)}. Solo el capital reduce el saldo del crédito.")
    cuenta_id = _selector_cuenta(cuentas, f"{k}_cta", credito.CuentaId)
    cuenta = next((c for c in cuentas if c.CuentaId == cuenta_id), None)
    sale = input_sale_de_cuenta(cuenta, num(total), f"{k}_sale_{cuenta_id}") if cuenta else None
    sub_id = _selector_subcategoria(subcategorias, f"{k}_sub")
    fecha = st.date_input("Fecha de pago", value=reloj.hoy(), format="DD/MM/YYYY", key=f"{k}_fecha")
    if st.button("Confirmar pago", type="primary", key=f"{k}_ok", disabled=cuenta is None or sale == 0):
        ejecutar(svc.pagar_cuota_credito, familia_id(), credito.CreditoId, cuota.CreditoCuotaNumero, cuenta_id,
                 sub_id, fecha, usuario_id(), monto_cuenta=sale,
                 logro=(f"Terminaste de pagar '{credito.CreditoNombre}'"
                        if len(svc.cuotas_pendientes_credito(credito)) == 1 else None),
                 ok=f"Cuota #{cuota.CreditoCuotaNumero} de '{credito.CreditoNombre}' pagada ({moneda(total)})"
                    + (f": salieron {monto_cuenta(sale, cuenta)} de '{cuenta.CuentaNombre}'." if sale else "."))


ORIGENES_ABONO = {"cuenta": "Desde una de mis cuentas", "tercero": "Subsidio o tercero (no sale de mis cuentas)"}


def form_abono(credito, cuentas: list, subcategorias: list) -> None:
    k = f"cre_abo_{credito.CreditoId}"
    saldo = num(credito.CreditoSaldo)
    with st.container(key=f"{k}_par2_monto"):
        monto = st.number_input("Monto", min_value=0.0, max_value=saldo, step=100_000.0, format="%.2f",
                                key=f"{k}_monto", help=f"Máximo el saldo a capital: {moneda(saldo)}.")
        fecha = st.date_input("Fecha", value=reloj.hoy(), format="DD/MM/YYYY", key=f"{k}_fecha")
    origen = st.radio("Origen del dinero", list(ORIGENES_ABONO), format_func=ORIGENES_ABONO.get,
                      key=f"{k}_origen",
                      help="Ej.: 'Pago Subsidio Regional' del extracto es un abono de un tercero.")
    modo = st.radio("Al abonar", list(svc.MODOS_ABONO_CREDITO), format_func=svc.MODOS_ABONO_CREDITO.get,
                    key=f"{k}_modo", index=1 if origen == "tercero" else 0)
    cuenta_id = sub_id = cuenta = sale = None
    if origen == "cuenta":
        cuenta_id = _selector_cuenta(cuentas, f"{k}_cta", credito.CuentaId)
        cuenta = next((c for c in cuentas if c.CuentaId == cuenta_id), None)
        sale = input_sale_de_cuenta(cuenta, monto, f"{k}_sale_{cuenta_id}") if cuenta else None
        sub_id = _selector_subcategoria(subcategorias, f"{k}_sub")
    else:
        st.caption("No se registra gasto ni se descuenta de tus cuentas.")
    st.caption("Las cuotas pendientes se recalculan con el nuevo saldo.")
    if st.button("Registrar abono", type="primary", key=f"{k}_ok",
                 disabled=monto <= 0 or sale == 0 or (origen == "cuenta" and cuenta is None)):
        ejecutar(svc.registrar_abono_capital_credito, familia_id(), credito.CreditoId, monto, cuenta_id, modo,
                 sub_id, fecha, usuario_id(), monto_cuenta=sale,
                 logro=f"Terminaste de pagar '{credito.CreditoNombre}'" if monto == saldo else None,
                 ok=f"Abono de {moneda(monto)} aplicado a '{credito.CreditoNombre}'"
                    + (f": salieron {monto_cuenta(sale, cuenta)} de '{cuenta.CuentaNombre}'." if sale else "."))


def form_extracto(credito) -> None:
    """Ajusta el crédito a los datos del último extracto del banco."""
    proxima = svc.proxima_cuota_credito(credito)
    # La clave cambia con el saldo y la cuota: tras un pago o abono los campos muestran los datos nuevos.
    k = f"cre_ext_{credito.CreditoId}_{proxima.CreditoCuotaNumero if proxima else 0}_{int(num(credito.CreditoSaldo) * 100)}"
    st.caption("Copia los datos del extracto: se regeneran las cuotas pendientes desde la cuota a cancelar. "
               "Las cuotas anteriores sin pagar en la app quedan como pagadas (histórica), y la diferencia de "
               "saldo se anota como abono extra para que la tabla cuadre al centavo.")
    with st.container(key=f"{k}_par2_saldo"):
        c = st.columns(2)
    saldo = c[0].number_input("Saldo a capital", min_value=0.0, value=num(credito.CreditoSaldo),
                              step=100_000.0, format="%.2f", key=f"{k}_saldo")
    tasa = c[1].number_input("Tasa (% E.A.)", min_value=0.0, max_value=1000.0,
                             value=num(credito.CreditoTasaEA), step=0.01, format="%.2f", key=f"{k}_tasa",
                             help="La tasa cobrada del extracto.")
    with st.container(key=f"{k}_par2_numero"):
        c = st.columns(2)
    numero = c[0].number_input("Cuota a cancelar", min_value=1, max_value=svc.MAX_PLAZO_CREDITO,
                               value=proxima.CreditoCuotaNumero if proxima else 1, step=1, key=f"{k}_num")
    fecha = c[1].date_input("Fecha de pago", format="DD/MM/YYYY", key=f"{k}_fecha",
                            value=proxima.CreditoCuotaFechaVence if proxima else reloj.hoy())
    with st.container(key=f"{k}_par2_cuota"):
        c = st.columns(2)
    cuota = c[0].number_input("Valor de cuota", min_value=0.0, value=num(credito.CreditoCuotaValor),
                              step=1000.0, format="%.2f", key=f"{k}_cuota",
                              help="Sin seguros. 0 = calcularla para terminar en el plazo actual.")
    seguro = c[1].number_input("Seguros y otros", min_value=0.0, value=num(credito.CreditoSeguro),
                               step=1000.0, format="%.2f", key=f"{k}_seguro")
    if st.button("Actualizar crédito", type="primary", disabled=saldo <= 0, key=f"{k}_ok"):
        ejecutar(svc.sincronizar_credito_extracto, familia_id(), credito.CreditoId, saldo, int(numero), fecha,
                 cuota_sin_seguros=cuota or None, seguro_mensual=seguro, tasa_interes=tasa, tipo_tasa="EA",
                 ok=f"'{credito.CreditoNombre}' actualizado con el extracto.")


def form_seguros(credito) -> None:
    """Edita los seguros (o los endosa a una póliza externa) y recalcula la cuota de las cuotas pendientes."""
    pendientes = svc.cuotas_pendientes_credito(credito)
    if not pendientes:
        return
    seg = svc.seguros_credito(credito)
    # La clave cambia con los seguros y la próxima cuota: tras guardar, los campos muestran los datos nuevos.
    k = (f"cre_seg_{credito.CreditoId}_{pendientes[0].CreditoCuotaNumero}_"
         f"{int(seg.total * 100)}_{int(seg.endoso_vida)}{int(seg.endoso_inmueble)}")
    st.caption("Si endosas una póliza externa, el banco deja de cobrar ese seguro en la cuota. Las cuotas "
               "pendientes se recalculan con los nuevos seguros; capital, interés y saldo no cambian.")
    if not seg.con_desglose and seg.total > 0:
        st.caption(":material/info: Este crédito no tenía los seguros desglosados: el valor actual aparece "
                   "en «Comisiones / otros». Repártelo si lo conoces.")
    with st.container(key=f"{k}_par2_vida"):
        c = st.columns(2, vertical_alignment="bottom")
    endoso_vida = c[1].toggle("Endosado", value=seg.endoso_vida, key=f"{k}_evida",
                              help="Póliza de vida propia endosada al banco: no se cobra en la cuota.")
    vida = c[0].number_input("Seguro de vida", min_value=0.0, value=0.0 if endoso_vida else num(seg.vida),
                             step=1000.0, format="%.2f", key=f"{k}_vida_{int(endoso_vida)}",
                             disabled=endoso_vida)
    with st.container(key=f"{k}_par2_inm"):
        c = st.columns(2, vertical_alignment="bottom")
    endoso_inm = c[1].toggle("Endosado", value=seg.endoso_inmueble, key=f"{k}_einm",
                             help="Póliza de incendio y terremoto propia endosada al banco.")
    inmueble = c[0].number_input("Seguro inmueble", min_value=0.0,
                                 value=0.0 if endoso_inm else num(seg.inmueble), step=1000.0, format="%.2f",
                                 key=f"{k}_inm_{int(endoso_inm)}", disabled=endoso_inm,
                                 help="Seguros de incendio y terremoto.")
    with st.container(key=f"{k}_par2_otros"):
        c = st.columns(2, vertical_alignment="bottom")
    otros = c[0].number_input("Comisiones / otros", min_value=0.0, value=num(seg.otros), step=1000.0,
                              format="%.2f", key=f"{k}_otros")
    numeros = [q.CreditoCuotaNumero for q in pendientes]
    desde = c[1].selectbox("Aplicar desde la cuota", numeros, key=f"{k}_desde",
                           format_func=lambda n: f"#{n}")
    nuevo = (0.0 if endoso_vida else vida) + (0.0 if endoso_inm else inmueble) + otros
    cuota = next(q for q in pendientes if q.CreditoCuotaNumero == desde)
    base = num(cuota.CreditoCuotaCapital) + num(cuota.CreditoCuotaInteres)
    diferencia = nuevo - num(cuota.CreditoCuotaSeguro)
    cambio = (f" ({'+' if diferencia > 0 else '−'}{moneda(abs(diferencia))} al mes)"
              if abs(diferencia) >= 0.005 else "")
    st.caption(f":material/info: Cuota #{desde}: **{moneda(base)}** + seguros {moneda(nuevo)} = "
               f"**{moneda(base + nuevo)}**{cambio}.")
    if st.button("Recalcular cuotas", type="primary", key=f"{k}_ok"):
        ejecutar(svc.actualizar_seguros_credito, familia_id(), credito.CreditoId, vida, inmueble, otros,
                 endoso_vida=endoso_vida, endoso_inmueble=endoso_inm, desde_cuota=desde,
                 ok=f"Seguros de '{credito.CreditoNombre}' actualizados: cuotas desde la #{desde} recalculadas.")


def _texto_seguros(credito) -> str:
    seg = svc.seguros_credito(credito)
    texto = f"Seguros: {moneda(seg.total)}"
    endosos = [n for n, e in (("vida", seg.endoso_vida), ("inmueble", seg.endoso_inmueble)) if e]
    return texto + (f" (endoso de {' e '.join(endosos)})" if endosos else "")


def form_editar(credito, cuentas: list) -> None:
    """Cambia el nombre, la entidad, el número y la cuenta asociada del crédito."""
    with st.form(f"cre_edit_{credito.CreditoId}", border=False):
        nombre = st.text_input("Nombre del crédito", value=credito.CreditoNombre, max_chars=100)
        with st.container(key=f"cred_edit_par2_{credito.CreditoId}"):
            entidad = st.text_input("Entidad", value=credito.CreditoEntidad or "", max_chars=100)
            numero = st.text_input("Número de crédito", value=credito.CreditoNumero or "", max_chars=50)
        cuenta_id = _selector_cuenta_asociada(cuentas, f"cre_edit_cta_{credito.CreditoId}", credito.CuentaId)
        if st.form_submit_button("Guardar", type="primary"):
            ejecutar(svc.actualizar_datos_credito, familia_id(), credito.CreditoId, nombre, entidad, numero,
                     cuenta_id=cuenta_id, ok=f"Crédito '{nombre.strip()}' actualizado.")


def form_eliminar(credito) -> None:
    """Confirma el borrado del crédito y qué hacer con los pagos registrados desde la app."""
    k = f"cre_del_{credito.CreditoId}"
    st.markdown(f"¿Eliminar **{escape(credito.CreditoNombre)}** con su tabla de {plural(len(credito.cuotas), 'cuota')}? "
                "No se puede deshacer.")
    if credito.CreditoEstado == "ACT":
        st.caption(f"Su saldo de {moneda(credito.CreditoSaldo)} deja de contar en tus deudas.")
    pagos = svc.pagos_registrados_credito(credito)
    anular = False
    if pagos:
        total = moneda(sum(num(c.CreditoCuotaPagada) for c in pagos))
        anular = st.checkbox(f"Anular también {plural(len(pagos), 'pago de cuota', 'pagos de cuotas')} ({total})",
                             key=f"{k}_pagos",
                             help="Úsalo si los pagos se registraron por error: el dinero vuelve a las cuentas de "
                                  "donde salió.")
        st.caption("Esos gastos quedan anulados y el dinero vuelve a sus cuentas." if anular else
                   "Los gastos de las cuotas pagadas se conservan en Transacciones y el saldo de tus cuentas no cambia.")
    if any(num(c.CreditoCuotaAbono) > 0 for c in credito.cuotas):
        st.caption("Si algún abono a capital salió de una cuenta, su gasto se conserva; puedes anularlo en "
                   "Transacciones.")
    confirmar = st.checkbox("Confirmo que quiero eliminarlo", key=f"{k}_conf")
    if st.button(":material/delete: Eliminar crédito", type="primary", disabled=not confirmar, key=f"{k}_ok"):
        ejecutar(svc.eliminar_credito, familia_id(), credito.CreditoId, anular,
                 ok=f"Crédito '{credito.CreditoNombre}' eliminado.")


@st.fragment
def acciones_credito(credito_id: int, nombre: str, proxima: int | None, con_pendientes: bool, con_cuentas: bool) -> None:
    """Botones del crédito. Es un fragmento: su ventana se abre sin recargar la página. `proxima` = número de la
    próxima cuota."""
    accion = None
    k = credito_id
    c = st.columns(5)
    if c[2].button(":material/refresh: Actualizar extracto", width="stretch", key=f"cred_btn_extracto_{k}",
                   help="Ajustar el crédito con los datos del último extracto"):
        accion = "extracto"
    if con_pendientes and c[3].button(":material/shield: Seguros", width="stretch", key=f"cred_btn_seguros_{k}",
                                      help="Editar o endosar los seguros y recalcular la cuota"):
        accion = "seguros"
    if c[4].button(":material/delete: Eliminar", width="stretch", key=f"cred_btn_eliminar_{k}",
                   help="Eliminar el crédito y su tabla de cuotas"):
        accion = "eliminar"
    if con_cuentas:
        if proxima is not None and c[0].button(f":material/payments: Pagar cuota #{proxima}", width="stretch",
                                               key=f"cred_btn_pagar_{k}"):
            accion = "pagar"
        if c[1].button(":material/add: Abono a capital", width="stretch", key=f"cred_btn_abono_{k}",
                       help="Abono extra a capital, propio o de un subsidio"):
            accion = "abono"
    if accion:
        ventana_accion(accion, credito_id, nombre)


def tarjeta_credito(credito, cuentas: list) -> None:
    """Dibuja el crédito; devuelve la acción pulsada ("pagar", "abono"…), cuya ventana se abre después."""
    k = credito.CreditoId
    with st.container(border=True):
        numero = f"N.º {credito.CreditoNumero}" if credito.CreditoNumero else None
        tasa_ea = f"{num(credito.CreditoTasaEA):.2f}".replace(".", ",")
        tasa_mv = f"{num(credito.CreditoTasaMV):.4f}".replace(".", ",")
        cuenta = f"Cuenta: {svc.nombre_cuenta(credito.cuenta)}" if credito.cuenta else None
        detalle = " · ".join(x for x in (credito.CreditoEntidad, numero, f"{tasa_ea} % E.A.", f"{tasa_mv} % M.V.",
                                         cuenta) if x)
        # Con key: el botón Editar toma el ancho de su texto y el título el resto (ver styles.py).
        with st.container(key=f"cred_cab_{credito.CreditoId}"):
            cab = st.columns([6, 1], vertical_alignment="center")
        cab[0].markdown(f"#### :material/credit_card: {escape(credito.CreditoNombre)}")
        with cab[1]:
            boton_ventana(":material/edit: Editar", ventana_accion, "editar", k, credito.CreditoNombre,
                          key=f"cred_btn_editar_{k}", help="Editar nombre, entidad, número y cuenta asociada")
        st.caption(detalle)  # fuera del encabezado: usa todo el ancho y no queda apretado junto a Editar
        proxima = svc.proxima_cuota_credito(credito)
        c = st.columns(3)
        c[0].metric("Saldo a capital", moneda(credito.CreditoSaldo))
        c[1].metric("Próxima cuota", moneda(svc.total_cuota_credito(proxima)) if proxima else "—",
                    help=f"Vence {proxima.CreditoCuotaFechaVence.strftime('%d/%m/%Y')}" if proxima else None)
        c[2].metric("Total pendiente", moneda(credito.CreditoMontoPendiente),
                    help="Suma de capital + interés + seguro de las cuotas pendientes.")
        monto = num(credito.CreditoMonto)
        amortizado = min(max((monto - num(credito.CreditoSaldo)) / monto, 0.0), 1.0) if monto > 0 else 0.0
        pagadas = proxima.CreditoCuotaNumero - 1 if proxima else credito.CreditoPlazoMeses
        st.progress(amortizado, text=f"Capital amortizado: {porcentaje(amortizado * 100)} de {moneda(monto)}")
        st.caption(f"Cuotas pagadas: {pagadas} de {credito.CreditoPlazoMeses} (plazo proyectado) · "
                   f"Cuota sin seguros: {moneda(credito.CreditoCuotaValor)} · Día de pago: "
                   f"{credito.CreditoDiaPago or '—'} · {_texto_seguros(credito)}")
        st.markdown("<small style='font-weight:700;letter-spacing:1.2px;text-transform:uppercase;"
                    f"color:{styles.SUBTITULO}'>:material/trending_up: Avance del crédito</small>",
                    unsafe_allow_html=True)
        indicadores(credito)
        # Con key: en la pestaña de proyección, styles.py oculta los botones de abajo (actúan sobre el crédito real).
        with st.container(key=f"cred_tabla_{k}"), st.expander(":material/table_rows: Tabla de amortización"):
            actual, proyeccion = st.tabs(["Plan actual", "Proyección con abonos"])
            with actual:
                tabla_cuotas(credito)
            with proyeccion:
                proyeccion_abonos(credito)
        if en_lectura():
            return
        # Con key: los botones bajan de fila cuando no caben completos (ver styles.py).
        with st.container(key=f"cred_acc_{credito.CreditoId}"), st.container(key=f"ht_frag_cred_{k}"):
            acciones_credito(k, credito.CreditoNombre, proxima.CreditoCuotaNumero if proxima else None,
                             bool(svc.cuotas_pendientes_credito(credito)), bool(cuentas))
        if not cuentas:
            st.info("Crea una cuenta en 'Mis Cuentas' para registrar pagos.")


# ---------------------------------------------------------------------------
# Ventanas corredizas (como en Mis Cuentas): nuevo crédito y las acciones de cada crédito. Leen con `sesion_ventana()`
# porque se vuelven a ejecutar solas; al guardar, ejecutar() recarga la página y la ventana se cierra.
# styles.py les pone fondo blanco (st-key-cred_drawer_*).
# ---------------------------------------------------------------------------
@st.dialog("Nuevo crédito", width="medium", position="right", icon=":material/add:")
def ventana_nuevo() -> None:
    with st.container(key="cred_drawer_nuevo"), sesion_ventana() as db:
        form_nuevo_credito(svc.listar_cuentas(db, familia_id(), con_bolsillos=False))


# acción: (título, ícono)
ACCIONES = {
    "pagar": ("Pagar cuota", ":material/payments:"),
    "abono": ("Abono a capital", ":material/add:"),
    "extracto": ("Actualizar extracto", ":material/refresh:"),
    "seguros": ("Seguros", ":material/shield:"),
    "editar": ("Editar crédito", ":material/edit:"),
    "eliminar": ("Eliminar crédito", ":material/delete:"),
}


def ventana_accion(accion: str, credito_id: int, nombre: str) -> None:
    titulo, icono = ACCIONES[accion]
    st.dialog(f"{titulo} · {nombre}", width="medium", position="right",
              icon=icono)(_contenido_accion)(accion, credito_id)


def _contenido_accion(accion: str, credito_id: int) -> None:
    with st.container(key=f"cred_drawer_{accion}"), sesion_ventana() as db:
        # Un crédito pagado solo se puede eliminar.
        credito = next((c for c in svc.listar_creditos(db, familia_id(), incluir_pagados=accion == "eliminar")
                        if c.CreditoId == credito_id), None)
        if credito is None:
            st.info("Este crédito ya no está disponible. Cierra la ventana para actualizar la página.")
            return
        if accion == "eliminar":
            form_eliminar(credito)
            return
        if accion == "extracto":
            form_extracto(credito)
            return
        if accion == "seguros":
            form_seguros(credito)
            return
        cuentas = svc.listar_cuentas(db, familia_id(), con_bolsillos=False)  # solo estas acciones las usan
        if accion == "pagar":
            if svc.proxima_cuota_credito(credito) is None:
                st.info("Este crédito no tiene cuotas pendientes.")
            form_pagar(credito, cuentas, svc.listar_subcategorias(db, familia_id(), "Gasto"))
        elif accion == "abono":
            form_abono(credito, cuentas, svc.listar_subcategorias(db, familia_id(), "Gasto"))
        else:
            form_editar(credito, cuentas)


@st.fragment
def encabezado() -> None:
    """Título a la izquierda y "Nuevo crédito" a la derecha, que abre su ventana corrediza."""
    with st.container(key="cred_encabezado"):
        c = st.columns([3, 2], vertical_alignment="center")
    with c[0]:
        styles.render_page_header("Créditos", "Control de préstamos, tasas y tabla de amortización")
    if en_lectura():
        return
    with c[1], st.container(horizontal=True, horizontal_alignment="right", gap="small"):
        nuevo = st.button(":material/add: Nuevo crédito", type="primary", key="cred_btn_nuevo",
                          help="Registra un crédito nuevo o uno que ya estás pagando")
    if nuevo:
        ventana_nuevo()


def seccion_pagados(creditos: list) -> None:
    """Créditos pagados, con «Eliminar» para el elegido."""
    pagados = [c for c in creditos if c.CreditoEstado == "PAG"]
    if not pagados:
        return
    with st.expander(f":material/check_circle: Créditos pagados ({len(pagados)})"):
        st.dataframe([{
            "Crédito": c.CreditoNombre,
            "Entidad": c.CreditoEntidad or "—",
            "Monto original": moneda(c.CreditoMonto),
            "Cuotas": c.CreditoPlazoMeses,
            "Último pago": max((q.CreditoCuotaFechaPago for q in c.cuotas if q.CreditoCuotaFechaPago),
                               default=None),
        } for c in pagados], hide_index=True, width="stretch")
        if en_lectura():
            return
        por_id = {c.CreditoId: c for c in pagados}
        with st.container(horizontal=True, vertical_alignment="bottom"):
            elegido = selector_id("Crédito pagado", list(por_id), key="cred_pagado",
                                  format_func=lambda i: por_id[i].CreditoNombre)
            boton_ventana(":material/delete: Eliminar", ventana_accion, "eliminar", elegido,
                          por_id[elegido].CreditoNombre, key="cred_btn_eliminar_pagado", ancho="content",
                          help="Eliminar el crédito elegido y su tabla de cuotas")


def render(db) -> None:
    with st.container(key="ht_frag_encabezado_cred"):
        encabezado()
    mostrar_flash()
    creditos = svc.listar_creditos(db, familia_id(), incluir_pagados=True)
    activos = [c for c in creditos if c.CreditoEstado == "ACT"]
    seccion_metricas(activos)
    cuentas = svc.listar_cuentas(db, familia_id(), con_bolsillos=False)
    if any(not svc.saldo_visible(c) for c in cuentas):
        st.caption(":material/lock: No se muestran los créditos asociados a cuentas privadas de otra persona.")
    for credito in activos:
        tarjeta_credito(credito, cuentas)
    if not creditos:
        with st.container(border=True):
            st.info("Aún no hay créditos." if en_lectura() else
                    "Aún no tienes créditos. Registra el primero con «Nuevo crédito», arriba.")
    elif not activos:
        st.info("No tienes créditos activos.")
    seccion_pagados(creditos)
