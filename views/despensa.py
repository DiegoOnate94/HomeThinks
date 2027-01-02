"""Vista: Artículos y Despensa."""
from html import escape

import streamlit as st

import services as svc
import styles  # Sistema de Diseño Paper Card (el CSS se inyecta desde app.py)
from database import SessionLocal
from views.common import (plural, boton_ventana, ejecutar, en_lectura, familia_id, flash, form_agregar_compra, moneda, mostrar_flash, nombre_frecuencia,
                          num, panel_carga_masiva)
from views.sesion import sesion_ventana

UNIDADES = ["und", "g", "kg", "ml", "l", "lb", "paquete"]
OPC_FRECUENCIA = [None, *svc.FRECUENCIAS]
AYUDA_MINIMO = ("Cantidad que quieres tener siempre en casa: la lista de su frecuencia repone hasta este "
                "mínimo aunque el artículo no esté en el menú.")
AYUDA_COMESTIBLE = ("Solo los artículos comestibles se pueden usar como ingredientes de recetas. "
                    "Desmárcalo para aseo, empaques, medicamentos, etc.")


AYUDA_PASILLO = (
    "La sección del supermercado donde encuentras el artículo (ej. Lácteos, Frutas y verduras, Aseo). "
    "Sirve para:\n\n"
    "- **Comprar en orden:** en las listas de compras los artículos se agrupan por pasillo, así recorres "
    "el supermercado sin devolverte.\n"
    "- **Filtrar:** en esta página y al marcar artículos para comprar puedes ver un solo pasillo.\n"
    "- **Presupuesto:** con el botón «Pasillos» le asignas a cada pasillo una categoría del presupuesto. "
    "Al cerrar una compra, lo de cada pasillo se registra como gasto en su categoría (por ejemplo, el aseo "
    "aparte del mercado).\n\n"
    "Elige uno de la lista o escribe el nombre de uno nuevo."
)


def selector_pasillo(contenedor, pasillos: list[str], actual: str | None = None, key: str | None = None):
    """Lista desplegable de pasillos existentes; también permite escribir uno nuevo."""
    opciones = list(pasillos)
    if actual and actual not in opciones:
        opciones.append(actual)
    return contenedor.selectbox(
        "Pasillo", opciones, index=opciones.index(actual) if actual else None, key=key,
        accept_new_options=True, placeholder="Elige o escribe uno nuevo", help=AYUDA_PASILLO)


def valor_precio(a) -> float | None:
    """Valor inicial del campo de precio: vacío (muestra "Sin precio") si el artículo no tiene precio."""
    return num(a.ArticuloPrecioReferencia) if a.ArticuloPrecioReferencia else None


def precio_a_guardar(a, nuevo):
    """Precio a enviar al guardar: el escrito si cambió (vacío o 0 = sin precio); si no, el que ya tenía."""
    if (nuevo or 0) == num(a.ArticuloPrecioReferencia):
        return a.ArticuloPrecioReferencia
    return nuevo or None


def form_editar_articulo(a, pasillos: list[str]) -> None:
    """Formulario con toda la información editable de un artículo."""
    k = a.ArticuloId
    unidades = UNIDADES if a.ArticuloUnidad in UNIDADES else [a.ArticuloUnidad, *UNIDADES]
    with st.form(f"form_edit_{k}", border=False):
        nombre = st.text_input("Nombre *", value=a.ArticuloNombre)
        c1, c2, c2b = st.columns(3)
        unidad = c1.selectbox("Unidad", unidades, index=unidades.index(a.ArticuloUnidad))
        pasillo = selector_pasillo(c2, pasillos, a.ArticuloPasillo, key=f"pas_edit_{k}") or ""
        frec_actual = a.ArticuloFrecuenciaCompra if a.ArticuloFrecuenciaCompra in svc.FRECUENCIAS else None
        frecuencia = c2b.selectbox("Frecuencia de compra", OPC_FRECUENCIA, format_func=nombre_frecuencia,
                                   index=OPC_FRECUENCIA.index(frec_actual), placeholder=nombre_frecuencia(None))
        c3, c4, c5 = st.columns(3)
        precio = c3.number_input("Precio ref.", value=valor_precio(a), min_value=0.0, step=100.0,
                                 placeholder="Sin precio")
        # Igual que en la fila de la tabla: sin inventario no hay stock que llevar.
        inv = bool(a.ArticuloManejaInventario)
        sin_inv = "Sin inventario. Marca 'Llevar la cuenta de cuánto queda' y guarda para poder editarlo."
        stock = c4.number_input("Stock", value=num(a.ArticuloStock), min_value=0.0, step=1.0,
                                disabled=not inv, help=None if inv else sin_inv)
        stock_min = c5.number_input("Mínimo", value=num(a.ArticuloStockMinimo), min_value=0.0, step=1.0,
                                    disabled=not inv, help=AYUDA_MINIMO if inv else sin_inv)
        c6, c6b = st.columns(2)
        maneja_inv = c6.checkbox("Llevar la cuenta de cuánto queda", value=bool(a.ArticuloManejaInventario),
                                 help="Desmárcalo para artículos que compras por bolsa/paquete y "
                                      "agregas a mano a la lista cuando se acaban (ej. arroz).")
        comestible = c6b.checkbox(":material/restaurant: Comestible", value=bool(a.ArticuloComestible), help=AYUDA_COMESTIBLE)
        unidad_compra = st.text_input("Unidad de compra (si no lleva inventario)", value=a.ArticuloUnidadCompra or "",
                                      placeholder="bolsa, paquete…")
        if st.form_submit_button("Guardar cambios", type="primary"):
            ejecutar(
                svc.actualizar_articulo, familia_id(), k, nombre=nombre, unidad=unidad,
                pasillo=pasillo, stock=stock, stock_minimo=stock_min,
                maneja_inventario=maneja_inv, unidad_compra=unidad_compra, frecuencia=frecuencia,
                comestible=comestible,
                precio_referencia=precio_a_guardar(a, precio),
                ok=f"'{svc.nombre_propio(nombre.strip())}' actualizado.",
            )


def vista_previa_articulos(validos: list[dict]) -> list[dict]:
    """Filas de la tabla de vista previa de la carga masiva de artículos."""
    return [{
        "Fila": d["fila"], "Nombre": d["nombre"], "Unidad": d["unidad"], "Pasillo": d["pasillo"] or "—",
        "Precio ref.": num(d["precio_referencia"]) if d["precio_referencia"] is not None else None,
        "Stock": num(d["stock"]), "Mínimo": num(d["stock_minimo"]),
        "Inventario": "Sí" if d["maneja_inventario"] else "No", "Unidad compra": d["unidad_compra"] or "—",
        "Frecuencia": nombre_frecuencia(d["frecuencia"]),
    } for d in validos]


def cambiar_orden_articulos(clave: str) -> None:
    """Clic en un título: ordena por esa columna; si ya lo estaba, invierte el sentido."""
    actual, desc = st.session_state.get("art_orden", ("nombre", False))
    st.session_state["art_orden"] = (clave, not desc) if clave == actual else (clave, False)


TODAS_FREC = "*"  # opción "(Todas)" del filtro de frecuencia ("" = sin frecuencia)
TODOS_PASILLOS, SIN_PASILLO = "(Todos)", "(Sin pasillo)"


def filtros_activos(busqueda: str, pasillo: str, frecuencia: str, solo_bajo: bool,
                    solo_inventario: bool = False) -> list[str]:
    """Descripción corta de cada filtro aplicado, para el mensaje de "sin resultados"."""
    activos = []
    if busqueda.strip():
        activos.append(f"Nombre: «{busqueda.strip()}»")
    if pasillo != TODOS_PASILLOS:
        activos.append(f"Pasillo: {pasillo}")
    if frecuencia != TODAS_FREC:
        activos.append(f"Frecuencia: {nombre_frecuencia(frecuencia or None)}")
    if solo_bajo:
        activos.append("Solo bajo stock")
    if solo_inventario:
        activos.append("Solo con inventario")
    return activos


def limpiar_filtros_articulos() -> None:
    st.session_state.update(art_f_nombre="", art_f_pasillo=TODOS_PASILLOS, art_f_frec=TODAS_FREC, art_f_bajo=False,
                            art_f_inv=False)


def etiqueta_pasillo(opcion: str) -> str:
    """'Pasillo: Todos', 'Pasillo: Sin pasillo', 'Pasillo: Aseo'."""
    return f"Pasillo: {opcion[1:-1] if opcion in (TODOS_PASILLOS, SIN_PASILLO) else opcion}"


def etiqueta_frecuencia(codigo: str) -> str:
    return f"Frecuencia: {'Todas' if codigo == TODAS_FREC else nombre_frecuencia(codigo or None)}"


# ---------- Filtros del móvil ----------
# Son otros widgets (claves art_fm_*) que leen y escriben los filtros de escritorio (art_f_*): Streamlit no
# deja dibujar el mismo widget dos veces. Antes de dibujarlos se copian los valores de escritorio y al cambiar
# un filtro del móvil su callback los devuelve, así ambos muestran siempre lo mismo.

def sincronizar_filtros_movil() -> None:
    st.session_state["art_f_pasillo"] = st.session_state["art_fm_pasillo"]
    st.session_state["art_f_frec"] = st.session_state["art_fm_frec"]


def boton_filtros_movil(pasillos: list[str]) -> None:
    """Botón con embudo junto al buscador: abre Pasillo y Frecuencia."""
    ss = st.session_state
    ss["art_fm_pasillo"] = ss.get("art_f_pasillo", TODOS_PASILLOS)
    ss["art_fm_frec"] = ss.get("art_f_frec", TODAS_FREC)
    with st.container(key="art_fm_boton"), st.popover(":material/filter_alt:", help="Filtrar por pasillo y frecuencia"):
        st.selectbox("Pasillo", [TODOS_PASILLOS, *pasillos, SIN_PASILLO], key="art_fm_pasillo",
                     format_func=lambda o: o[1:-1] if o in (TODOS_PASILLOS, SIN_PASILLO) else o,
                     on_change=sincronizar_filtros_movil)
        st.selectbox("Frecuencia", [TODAS_FREC, *svc.FRECUENCIAS, ""], key="art_fm_frec",
                     format_func=lambda c: "Todas" if c == TODAS_FREC else nombre_frecuencia(c or None),
                     on_change=sincronizar_filtros_movil)


def elegir_chips_movil() -> None:
    """Chips del móvil: activan Bajo stock / Solo inventario; quitar el chip de pasillo o frecuencia lo limpia."""
    ss = st.session_state
    elegidos = set(ss.get("art_fm_chips") or [])
    ss["art_f_bajo"] = "bajo" in elegidos
    ss["art_f_inv"] = "inv" in elegidos
    if "pasillo" not in elegidos:
        ss["art_f_pasillo"] = TODOS_PASILLOS
    if "frec" not in elegidos:
        ss["art_f_frec"] = TODAS_FREC


def chips_filtros_movil(pasillo: str, frecuencia: str) -> None:
    """Fila de chips bajo el buscador: Bajo stock, Solo inventario y, si hay, el pasillo y la frecuencia elegidos."""
    ss = st.session_state
    opciones = {"bajo": ":material/warning: Bajo stock", "inv": "Solo inventario"}
    if pasillo != TODOS_PASILLOS:
        opciones["pasillo"] = etiqueta_pasillo(pasillo)
    if frecuencia != TODAS_FREC:
        opciones["frec"] = etiqueta_frecuencia(frecuencia)
    ss["art_fm_chips"] = [c for c in opciones if c in ("pasillo", "frec")
                          or (c == "bajo" and ss.get("art_f_bajo")) or (c == "inv" and ss.get("art_f_inv"))]
    with st.container(key="art_filtros_movil"):
        st.pills("Filtros rápidos", list(opciones), format_func=opciones.get, selection_mode="multi",
                 key="art_fm_chips", on_change=elegir_chips_movil, label_visibility="collapsed")


@st.fragment
def encabezado_articulos() -> None:
    """Título a la izquierda y, a la derecha, "Nuevo artículo" e "Importar Excel", que abren su ventana corrediza."""
    with st.container(key="art_encabezado"):
        c = st.columns([3, 2], vertical_alignment="center")
    with c[0]:
        styles.render_page_header("Artículos y Despensa", "Inventario, stock mínimo y precios de referencia")
    if en_lectura():
        return
    with c[1], st.container(horizontal=True, horizontal_alignment="right", gap="small"):
        nuevo = st.button(":material/add: Nuevo artículo", type="primary", key="art_btn_nuevo",
                          help="Crear un artículo")
        importar = st.button(":material/download: Importar Excel", key="art_btn_importar",
                             help="Crear muchos artículos a la vez con una plantilla de Excel")
        ver_pasillos = st.button(":material/signpost: Pasillos", key="art_btn_pasillos",
                                 help="Elige la categoría del presupuesto de cada pasillo")
    if nuevo:
        ventana_nuevo_articulo()
    elif importar:
        ventana_importar_articulos()
    elif ver_pasillos:
        ventana_pasillos()


# Ventanas corredizas: st.dialog con position="right" es un panel a todo el alto que entra desde la derecha
# (el usuario puede ajustar su ancho). Al guardar, ejecutar() recarga la página y la ventana se cierra; si hay
# un error, queda abierta con el aviso.

@st.dialog("Nuevo artículo", width="medium", position="right", icon=":material/add:")
def ventana_nuevo_articulo() -> None:
    with st.container(key="art_drawer_nuevo"), sesion_ventana() as db:  # la key le da el fondo blanco (styles.py)
        form_nuevo_articulo(svc.listar_pasillos(db, familia_id()))


@st.dialog("Elige tus productos", width="medium", position="right", icon=":material/checklist:")
def ventana_productos_comunes() -> None:
    """También la abre la guía de Inicio."""
    with st.container(key="art_drawer_comunes"), sesion_ventana() as db:
        form_productos_comunes(svc.productos_sugeridos(db, familia_id()))


def form_productos_comunes(sugeridos: list) -> None:
    """Productos comunes de cada pasillo, ya elegidos, para quitar o agregar antes de guardar."""
    if not sugeridos:
        st.info("Ya tienes todos los productos de la lista. Crea los demás con «Nuevo artículo».")
        return
    st.caption("Quita con la ✕ lo que no compras y escribe lo que falte. Quedan sin precio y en cero; los completas "
               "cuando quieras. Si ya tienes tu lista en Excel, súbela en Artículos y Despensa › Importar Excel.")
    with st.form("form_productos_comunes", border=False, enter_to_submit=False):
        elegidos = []
        for g, nombres in sugeridos:
            with st.container(key=f"art_comunes_{g.clave}"):
                elegidos.append((g, st.multiselect(g.pasillo, nombres, default=nombres, accept_new_options=True,
                                                   select_all=False, key=f"art_com_{g.clave}",
                                                   placeholder="Elige o escribe otro")))
        if st.form_submit_button("Guardar mis productos", type="primary"):
            ejecutar(svc.crear_productos_comunes, familia_id(), elegidos, ok="Productos guardados en tu despensa.")


@st.dialog("Importar artículos desde Excel", width="medium", position="right", icon=":material/upload_file:")
def ventana_importar_articulos() -> None:
    # Sesión propia: la ventana se vuelve a ejecutar sola (sin el resto de la página) al subir el archivo.
    with st.container(key="art_drawer_importar"), sesion_ventana() as db:
        panel_carga_masiva(
            db, clave="art", entidad="artículos", plantilla=svc.plantilla_articulos,
            analizar=svc.analizar_importacion_articulos, importar=svc.importar_articulos,
            filas_vista_previa=vista_previa_articulos, en_ventana=True,
            ayuda="Descarga la plantilla de Excel y llena la hoja 'Datos' (una fila por artículo). "
                  "Las instrucciones y un ejemplo están en la hoja 'Instrucciones'. "
                  "Los artículos que ya existen se omiten; las filas con errores no se importan.")


SIN_SUBCATEGORIA = "Sin categoría (la que elijas al cerrar)"


@st.dialog("Pasillos y presupuesto", width="medium", position="right", icon=":material/signpost:")
def ventana_pasillos() -> None:
    with st.container(key="art_drawer_pasillos"), sesion_ventana() as db:
        subcategorias, mapa = svc.subcategorias_y_pasillos(db, familia_id())
        form_pasillos(svc.pasillos_presupuesto(db, familia_id(), mapa), subcategorias)


def form_pasillos(pasillos: list, subcategorias: list) -> None:
    """Una subcategoría de gasto por pasillo: al cerrar una lista, lo comprado en cada pasillo se carga a la
    suya (así cuenta en su presupuesto) en vez de cargar toda la compra a una sola."""
    if not pasillos:
        st.info("Aún no hay pasillos. Asigna un pasillo a tus artículos y vuelve aquí.")
        return
    por_sub = {s.SubCategoriaId: s for s in subcategorias}
    opciones = [None, *por_sub]
    st.caption("Al cerrar una lista de compras, lo comprado en cada pasillo se registra como un gasto en su "
               "categoría, y cuenta en su presupuesto. Varios pasillos pueden ir a la misma. Lo de pasillos "
               "sin categoría va a la que elijas al cerrar la compra.")
    with st.form("form_pasillos", border=False):
        elegidas = {}
        for pasillo, sub in pasillos:
            actual = sub.SubCategoriaId if sub is not None and sub.SubCategoriaId in por_sub else None
            elegidas[pasillo] = st.selectbox(
                pasillo, opciones, index=opciones.index(actual), key=f"art_pas_sub_{pasillo}",
                placeholder=SIN_SUBCATEGORIA,
                format_func=lambda i: SIN_SUBCATEGORIA if i is None
                else f"{por_sub[i].categoria.CategoriaNombre} › {por_sub[i].SubCategoriaNombre}")
        if st.form_submit_button("Guardar", type="primary"):
            ejecutar(svc.asignar_subcategorias_pasillos, familia_id(), elegidas,
                     ok="Categorías de los pasillos guardadas.")


def form_nuevo_articulo(pasillos: list[str]) -> None:
    """Formulario de la ventana corrediza: pensado para su ancho (750 px), de a dos o tres campos por fila."""
    with st.form("form_articulo", clear_on_submit=True, border=False):
        nombre = st.text_input("Nombre *")
        c1, c2, c3 = st.columns(3)
        unidad = c1.selectbox("Unidad", UNIDADES)
        pasillo = selector_pasillo(c2, pasillos, key="pas_nuevo") or ""
        frecuencia = c3.selectbox("Frecuencia de compra", OPC_FRECUENCIA, format_func=nombre_frecuencia,
                                  index=OPC_FRECUENCIA.index("S"), placeholder=nombre_frecuencia(None))
        c5, c6, c7 = st.columns(3)
        precio = c5.number_input("Precio ref. (por unidad)", min_value=0.0, step=100.0)
        stock = c6.number_input("Stock actual", min_value=0.0, step=1.0)
        stock_min = c7.number_input("Stock mínimo", min_value=0.0, step=1.0, help=AYUDA_MINIMO)
        c8, c9 = st.columns(2)
        maneja_inv = c8.checkbox(
            "Llevar la cuenta de cuánto queda", value=True,
            help="Se descuenta al preparar comidas. Desmárcalo para artículos que compras por bolsa/paquete y "
                 "agregas a mano a la lista de compras cuando se acaban (ej. arroz). En las recetas puedes "
                 "seguir indicando la cantidad en gramos.")
        comestible = c9.checkbox(":material/restaurant: Comestible", value=True, help=AYUDA_COMESTIBLE)
        unidad_compra = st.text_input("Unidad de compra (si no lleva inventario)", placeholder="bolsa, paquete…")
        st.caption("El nombre se guarda con mayúscula inicial en cada palabra (menos «de», «con», «y»…).")
        if st.form_submit_button("Guardar artículo", type="primary"):
            ejecutar(
                svc.crear_articulo, familia_id(), nombre, unidad=unidad, pasillo=pasillo,
                precio_referencia=precio or None, stock=stock,
                stock_minimo=stock_min, maneja_inventario=maneja_inv, unidad_compra=unidad_compra,
                frecuencia=frecuencia, comestible=comestible,
                ok=f"Artículo '{svc.nombre_propio(nombre.strip())}' creado.",
            )


def render(db) -> None:
    # Una sola consulta para toda la página: con los inactivos, porque sus pasillos también se ofrecen.
    con_inactivos = svc.listar_articulos(db, familia_id(), incluir_inactivos=True)
    pasillos = svc.pasillos_de_articulos(con_inactivos)
    todos = [v for v in con_inactivos if v.articulo.ArticuloEstado == "A"]
    with st.container(key="ht_frag_encabezado_art"):
        encabezado_articulos()
    mostrar_flash()

    st.session_state.setdefault("art_orden", ("nombre", False))
    # Barra de filtros sin tarjeta, sobre el fondo; en el teléfono va en dos columnas (ver styles.py).
    # Escritorio: buscador, pasillo, frecuencia e interruptores en una fila. Móvil (styles.py): solo el buscador
    # con el botón de filtros (5.ª columna) y, debajo, los chips de art_filtros_movil.
    with st.container(key="art_filtros"):
        f = st.columns([2.4, 1.5, 1.7, 3.2, 0.5], vertical_alignment="center")
    busqueda = f[0].text_input("Buscar artículo", placeholder="Buscar artículo…", key="art_f_nombre",
                               icon=":material/search:", label_visibility="collapsed")
    sel = f[1].selectbox("Pasillo", [TODOS_PASILLOS, *pasillos, SIN_PASILLO], key="art_f_pasillo",
                         format_func=etiqueta_pasillo, label_visibility="collapsed")
    sel_frec = f[2].selectbox("Frecuencia", [TODAS_FREC, *svc.FRECUENCIAS, ""], key="art_f_frec",
                              format_func=etiqueta_frecuencia, label_visibility="collapsed")
    # Los dos interruptores en la misma celda: siempre juntos, también cuando la barra pasa a otra línea.
    with f[3], st.container(horizontal=True, gap="small", vertical_alignment="center", key="art_filtros_si"):
        solo_bajo = st.toggle("Solo bajo stock", key="art_f_bajo")
        solo_inv = st.toggle("Solo con inventario", key="art_f_inv",
                             help="Oculta los artículos sin inventario, que se compran a mano cuando se acaban.")
    with f[4]:
        boton_filtros_movil(pasillos)
    chips_filtros_movil(sel, sel_frec)
    filtro = None if sel == TODOS_PASILLOS else ("" if sel == SIN_PASILLO else sel)

    orden, desc = st.session_state["art_orden"]
    articulos = svc.ordenar_articulos(
        svc.filtrar_articulos(todos, pasillo=filtro, solo_bajo_stock=solo_bajo, solo_con_inventario=solo_inv,
                              frecuencia=None if sel_frec == TODAS_FREC else sel_frec, nombre=busqueda), orden, desc)
    bajos = [v for v in todos if v.bajo_stock]
    if bajos:
        st.warning(
            f":material/warning: {plural(len(bajos), 'artículo')} con bajo stock: "
            + ", ".join(v.articulo.ArticuloNombre for v in bajos)
        )

    if not articulos:
        activos = filtros_activos(busqueda, sel, sel_frec, solo_bajo, solo_inv)
        with st.container(border=True):
            if activos:
                st.markdown(f"**Ningún artículo coincide con los filtros**  \n"
                            f"<small>{escape(' · '.join(activos))}</small>", unsafe_allow_html=True)
                st.button("Limpiar filtros", key="art_limpiar", on_click=limpiar_filtros_articulos)
            else:
                st.markdown("**Aún no hay artículos**" if en_lectura() else "**Aún no tienes artículos**  \n"
                            "<small>Empieza con una lista de productos comunes, o usa «Nuevo artículo» o "
                            "«Importar Excel», arriba.</small>", unsafe_allow_html=True)
                boton_ventana(":material/checklist: Elegir productos comunes", ventana_productos_comunes,
                              key="art_btn_comunes", ancho="content")
        return

    with st.container(border=True):
        # Contenedor con key: el CSS de styles.py mide su ancho para pasar a tarjetas compactas.
        with st.container(key="art_tabla"):
            tabla_articulos(articulos, orden, desc,
                            firma=(busqueda.strip().casefold(), sel, sel_frec, solo_bajo, solo_inv))


ART_POR_PAGINA = 25


def mover_pagina_articulos(delta: int) -> None:
    st.session_state["art_pagina"] = st.session_state.get("art_pagina", 1) + delta


def rango_pagina_articulos(total: int, firma: tuple) -> tuple[int, int, int, int]:
    """Página actual. Vuelve a la página 1 si cambian filtros u orden (`firma`).

    Devuelve (pagina, paginas, inicio, fin), con [inicio, fin) los artículos a mostrar.
    """
    if st.session_state.get("art_firma") != firma:
        st.session_state["art_firma"] = firma
        st.session_state["art_pagina"] = 1
    paginas = max((total - 1) // ART_POR_PAGINA + 1, 1)
    pagina = min(max(st.session_state.get("art_pagina", 1), 1), paginas)
    st.session_state["art_pagina"] = pagina
    inicio = (pagina - 1) * ART_POR_PAGINA
    return pagina, paginas, inicio, min(inicio + ART_POR_PAGINA, total)


def controles_pagina_articulos(pagina: int, paginas: int, inicio: int, fin: int, total: int) -> None:
    """◀ · Página 1 de 6 · artículos 1–25 de 148 · ▶, en el pie de la tabla."""
    with st.container(horizontal=True, vertical_alignment="center", gap="small", key="art_pag"):
        st.button(":material/chevron_left:", key="art_pag_prev", disabled=pagina == 1, help="Página anterior",
                  on_click=mover_pagina_articulos, args=(-1,))
        st.markdown(f"<span class='ht-pag-palabra'>Página </span><b>{pagina}</b> de <b>{paginas}</b>"
                    f"<span class='ht-pag-rango'> · artículos {inicio + 1}–{fin} de {total}</span>",
                    unsafe_allow_html=True, width="content")
        st.button(":material/chevron_right:", key="art_pag_next", disabled=pagina == paginas,
                  help="Página siguiente", on_click=mover_pagina_articulos, args=(1,))


@st.dialog("Editar artículo", width="medium", position="right", icon=":material/edit:")
def ventana_editar_articulo(articulo_id: int) -> None:
    """Ventana corrediza de "Editar" (como "Nuevo artículo"): editar, agregar a una lista de compras o eliminar.
    Lee con `sesion_ventana()`: la ventana se vuelve a ejecutar sola al cambiar sus campos."""
    with st.container(key="art_drawer_editar"), sesion_ventana() as db:
        articulos = svc.listar_articulos(db, familia_id(), incluir_inactivos=True)
        v = next((x for x in articulos if x.articulo.ArticuloId == articulo_id and x.articulo.ArticuloEstado == "A"),
                 None)
        if v is None:
            st.info("Este artículo ya no existe. Cierra la ventana para actualizar la lista.")
            return
        panel_acciones_articulo(v, svc.listar_listas_compra(db, familia_id(), estado="P"),
                                svc.listar_pasillos(db, familia_id()))


def panel_acciones_articulo(v, pendientes: list, pasillos: list[str]) -> None:
    """Pestañas Editar / Agregar a lista de compras / Eliminar del artículo, dentro de su ventana."""
    a = v.articulo
    k = a.ArticuloId
    st.markdown(f"**{escape(a.ArticuloNombre)}**  \n<small>{escape(a.ArticuloUnidad)} · "
                f"{plural(v.usos_en_recetas, 'receta')}</small>", unsafe_allow_html=True)
    t_editar, t_compra, t_borrar = st.tabs([":material/edit: Editar", ":material/shopping_cart: Lista de compras", ":material/delete: Eliminar"])
    with t_editar:
        form_editar_articulo(a, pasillos)
    with t_compra:
        if a.ArticuloPorComprar:
            c = st.columns([4, 2], vertical_alignment="center")
            c[0].info(f":material/shopping_cart: Marcado para la próxima lista "
                      f"({svc.fmt_cantidad(a.ArticuloCantidadPorComprar or 1)} {svc.unidad_compra_articulo(a)}).")
            if c[1].button(":material/close: Quitar marca", key=f"art_desmarcar_{k}", width="stretch"):
                ejecutar(svc.desmarcar_para_comprar, familia_id(), k, ok=f"'{a.ArticuloNombre}' ya no está marcado.")
        else:
            c = st.columns([2, 2], vertical_alignment="bottom")
            cant = c[0].number_input(f"Cantidad ({svc.unidad_compra_articulo(a)})", min_value=0.0, value=1.0,
                                     step=1.0, format="%.2f", key=f"art_marcar_cant_{k}")
            if c[1].button(":material/add_shopping_cart: Marcar para la próxima lista", key=f"art_marcar_{k}", width="stretch",
                           help="Se incluye al generar la próxima lista de compras."):
                ejecutar(svc.marcar_para_comprar, familia_id(), k, cant,
                         ok=f"'{a.ArticuloNombre}' marcado para comprar.")
        st.divider()
        form_agregar_compra(f"art_{k}", [a], pendientes)
    with t_borrar:
        st.write(f"¿Eliminar **{a.ArticuloNombre}**?")
        forzar = False
        if v.usos_en_recetas:
            forzar = st.checkbox(f"Quitarlo también de {'la receta que lo usa' if v.usos_en_recetas == 1 else f'las {v.usos_en_recetas} recetas que lo usan'}",
                                 key=f"frz_{k}")
        if st.button(":material/delete: Eliminar", key=f"del_{k}", type="primary"):
            ejecutar(svc.eliminar_articulo, familia_id(), k, forzar=forzar,
                     ok=f"'{a.ArticuloNombre}' eliminado.")


SIN_INVENTARIO = "Sin inventario: se compra a mano cuando se acaba"


def tabla_articulos(articulos: list, orden: str, desc: bool, firma: tuple = ()) -> None:
    """Tabla de artículos con cabeceras ordenables, paginada.

    Las filas van en un contenedor de alto fijo con su propio scroll (la tabla queda quieta en la pantalla) y
    el pie, siempre a la vista, lleva la paginación y Guardar / Descartar. Stock y mínimo se editan en la
    fila (solo los artículos que manejan inventario); el resto, con "Editar", que abre su ventana corrediza.
    """
    pagina, paginas, inicio, fin = rango_pagina_articulos(len(articulos), firma + (orden, desc))
    anchos = [3.2, 1.4, 1.3, 1.7, 1.3, 1.7, 1.3]
    cambios: dict[int, dict] = {}  # ArticuloId -> campos editados en esta página
    nombres: dict[int, str] = {}
    # Va en la clave de las casillas: al descartar cambia y las casillas se redibujan con lo guardado
    # (borrar su estado no basta: el navegador conserva lo escrito).
    n = st.session_state.get("art_nonce", 0)
    # El alto real lo fija styles.py (.st-key-art_scroll): el que quepa en la ventana.
    with st.container(height=520, border=False, key="art_scroll"):
        # Cabecera fija dentro del scroll (ver .st-key-art_cab en styles.py).
        with st.container(key="art_cab"):
            cab = st.columns(anchos, vertical_alignment="center")
        titulos = [("Artículo", "nombre"), ("Pasillo", "pasillo"), ("Frecuencia", "frecuencia"),
                   ("Stock", "stock"), ("Precio ref.", "precio"), ("Mínimo", "minimo")]
        for col, (titulo, clave) in zip(cab, titulos):
            icono = ("arrow_downward" if desc else "arrow_upward") if clave == orden else "unfold_more"
            col.button(f"{titulo} :material/{icono}:", key=f"art_ord_{clave}", type="tertiary",
                       on_click=cambiar_orden_articulos, args=(clave,), help=f"Ordenar por {titulo.lower()}")
        if not en_lectura():
            cab[6].markdown("Acciones")

        for v in articulos[inicio:fin]:
            a = v.articulo
            k = a.ArticuloId
            inv = bool(a.ArticuloManejaInventario)
            nombre = a.ArticuloNombre
            # Contenedor con key: en móvil la fila se reacomoda como tarjeta compacta (ver styles.py).
            with st.container(key=f"art_row_{k}"):
                c = st.columns(anchos, vertical_alignment="center")
            c[1].markdown(escape(a.ArticuloPasillo or "—"))
            c[2].markdown(nombre_frecuencia(a.ArticuloFrecuenciaCompra)
                          if a.ArticuloFrecuenciaCompra in svc.FRECUENCIAS else "—")
            editado = False
            if inv and en_lectura():
                c[3].markdown(svc.fmt_cantidad(a.ArticuloStock))
                c[5].markdown(svc.fmt_cantidad(a.ArticuloStockMinimo))
            elif inv:
                # Rótulos ocultos con el nombre del artículo: un lector de pantalla anuncia "Stock de Arroz",
                # no 25 casillas iguales.
                nuevo_stock = c[3].number_input(f"Stock de {nombre}", value=num(a.ArticuloStock), min_value=0.0,
                                                step=1.0, format="%g", key=f"stk_{k}_{n}_{num(a.ArticuloStock):g}",
                                                label_visibility="collapsed")
                nuevo_min = c[5].number_input(f"Mínimo de {nombre}", value=num(a.ArticuloStockMinimo),
                                              min_value=0.0, step=1.0, format="%g",
                                              key=f"min_{k}_{n}_{num(a.ArticuloStockMinimo):g}",
                                              label_visibility="collapsed", help=AYUDA_MINIMO)
                editado = nuevo_stock != num(a.ArticuloStock) or nuevo_min != num(a.ArticuloStockMinimo)
                if editado:
                    cambios[k] = {"stock": nuevo_stock, "stock_minimo": nuevo_min}
                    nombres[k] = nombre
            else:
                c[3].markdown(f"<span class='ht-art-manual' title='{SIN_INVENTARIO}'>"
                              f"<span class='ht-art-guion'>— </span>(Manual)</span>", unsafe_allow_html=True)
                c[5].markdown(f"<span class='ht-art-manual' title='{SIN_INVENTARIO}'>—</span>",
                              unsafe_allow_html=True)
            c[4].markdown(moneda(a.ArticuloPrecioReferencia) if a.ArticuloPrecioReferencia
                          else "<span class='ht-art-manual' title='Sin precio'>$ —</span>", unsafe_allow_html=True)
            # El nombre se escribe después de leer las casillas para marcar la fila editada.
            alerta = ":red[:material/error:] " if v.bajo_stock else ""
            marca = " <span class='ht-chip ht-chip-warn'>Sin guardar</span>" if editado else ""
            detalle = [a.ArticuloUnidad, plural(v.usos_en_recetas, "receta")]
            if a.ArticuloPasillo:
                detalle.append(a.ArticuloPasillo)
            c[0].markdown(f"{alerta}**{escape(nombre)}**{marca}  \n<small>{escape(' · '.join(detalle))}</small>",
                          unsafe_allow_html=True)
            with c[6]:
                boton_ventana(":material/edit: Editar", ventana_editar_articulo, k, key=f"acc_{k}", derecha=True,
                              help="Editar, agregar a una lista de compras o eliminar")
    pie_tabla(cambios, nombres, pagina, paginas, inicio, fin, len(articulos))


def descartar_cambios() -> None:
    """Devuelve las casillas editadas a lo guardado: con claves nuevas se redibujan con el valor de la BD."""
    st.session_state["art_nonce"] = st.session_state.get("art_nonce", 0) + 1


def pie_tabla(cambios: dict[int, dict], nombres: dict[int, str], pagina: int, paginas: int, inicio: int,
              fin: int, total: int) -> None:
    """Pie de la tabla, siempre a la vista: paginación a la izquierda y un solo Guardar / Descartar para todas
    las filas editadas de la página."""
    n = len(cambios)
    with st.container(key="art_pie"):
        c = st.columns([3, 4], vertical_alignment="center")
    with c[0]:
        controles_pagina_articulos(pagina, paginas, inicio, fin, total)
    if en_lectura():
        return
    with c[1], st.container(horizontal=True, horizontal_alignment="right", vertical_alignment="center",
                            gap="small"):
        st.markdown(f"**{plural(n, 'artículo')} sin guardar** <small>· se pierden si cambias de página</small>"
                    if n else "<small>Ajusta stock o mínimo y guarda todo junto.</small>",
                    unsafe_allow_html=True, width="content")
        st.button("Descartar", disabled=not n, key="art_descartar", on_click=descartar_cambios)
        guardar = st.button(f"Guardar cambios ({n})" if n else "Guardar cambios", type="primary",
                            disabled=not n, key="art_guardar_todo")
    if not guardar:
        return
    guardados, errores = [], []
    with SessionLocal() as db:
        for k, campos in cambios.items():
            try:
                svc.actualizar_articulo(db, familia_id(), k, **campos)
                guardados.append(nombres[k])
            except svc.ServiceError as e:
                errores.append(f"{nombres[k]}: {e}")
    # Se recarga siempre: los guardados muestran su valor nuevo y los que fallaron conservan lo escrito.
    hechos = (f"{len(guardados)} artículo{'s' if len(guardados) != 1 else ''} actualizado"
              f"{'s' if len(guardados) != 1 else ''}: {', '.join(guardados)}." if guardados else "")
    # El pie queda lejos del aviso de arriba: el resultado va en un toast. El detalle de los errores (largo)
    # queda además arriba, en el aviso de siempre.
    if errores:
        flash((hechos + "\n\n" if hechos else "") + "No se guardaron:\n\n" + "\n".join(f"- {x}" for x in errores),
              tipo="error", toast=f"{plural(len(errores), 'artículo')} sin guardar. El detalle está arriba.")
    else:
        flash("", toast=hechos)
    st.rerun()
