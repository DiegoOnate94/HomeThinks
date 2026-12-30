"""Vista: Recetario."""
from decimal import Decimal
from html import escape

import streamlit as st

import services as svc
import styles  # Sistema de Diseño Paper Card (el CSS se inyecta desde app.py)
from database import SessionLocal
from views.common import (plural, boton_ventana, color_ui, icono_html, ejecutar, en_lectura, etiqueta_articulo, familia_id, moneda, mostrar_flash, num,
                          nombre_frecuencia, panel_carga_masiva, pedir_recarga, usuario_id)
from views.despensa import OPC_FRECUENCIA, UNIDADES, selector_pasillo
from views.sesion import sesion_ventana


def vista_previa_recetas(validos: list[dict]) -> list[dict]:
    """Filas de la tabla de vista previa de la carga masiva de recetas."""
    return [{
        "Fila": r["fila"], "Receta": r["nombre"], "Porciones": r["porciones"],
        "Tiempo (min)": r["tiempo"], "Ingredientes": len(r["ingredientes"]),
        "Detalle": "; ".join(f"{i['articulo']} {svc.fmt_cantidad(i['cantidad'])} {i['unidad']}" for i in r["ingredientes"]) or "—",
    } for r in validos]

def tarjeta_receta(r) -> str:
    color = escape(color_ui(r.RecetaColorUI))
    desc = f"<div style='opacity:.8;margin-top:4px'>{escape(r.RecetaDescripcion)}</div>" if r.RecetaDescripcion else ""
    costo = Decimal(r.RecetaCostoEstimado or 0)
    if costo > 0:
        por_porcion = costo / max(r.RecetaPorcionesBase, 1)
        costos = (f"<span>{icono_html('payments')} <b>{moneda(costo)}</b> estimado</span>"
                  f"<span>{icono_html('person')} {moneda(por_porcion)} / porción</span>")
    else:
        costos = ("<span title='Agrega el precio de referencia de los ingredientes en Artículos y Despensa'>"
                  f"{icono_html('payments')} Sin precio</span>")
    tiempo = f"<span>{icono_html('timer')} {r.RecetaTiempoMin} min</span>" if r.RecetaTiempoMin else ""
    # Solo el borde izquierdo con el color de la receta: la tarjeta blanca ya la da st.container(border=True).
    # Se arma en una sola línea: en Markdown, una línea vacía seguida de líneas sangradas se vuelve un
    # bloque de código (pasaba cuando faltaba la descripción o el tiempo).
    return "".join([
        f"<div style='border-left:6px solid {color};padding:2px 0 2px 14px;margin-bottom:6px;'>",
        f"<div style='font-size:1.15rem;font-weight:700;'>{escape(r.RecetaNombre)}</div>",
        desc,
        "<div style='display:flex;gap:6px 18px;flex-wrap:wrap;margin-top:8px;'>",
        f"<span>{icono_html('restaurant')} <b>{r.RecetaPorcionesBase}</b> porciones</span>",
        tiempo,
        costos,
        f"<span>{icono_html('grocery')} {plural(len(r.ingredientes), 'ingrediente')}</span>",
        "</div></div>",
    ])


MSG_DIALOGO = "_receta_dlg_msg"
AYUDA_PORCIONES = "Para cuántas personas están pensadas las cantidades de los ingredientes."


def ejecutar_en_dialogo(fn, *args, ok: str, **kwargs) -> None:
    """Como `ejecutar`, pero refresca solo el popup (no lo cierra) y deja el resultado como mensaje."""
    with SessionLocal() as db:
        try:
            fn(db, *args, **kwargs)
        except svc.ServiceError as e:
            st.session_state[MSG_DIALOGO] = ("error", str(e))
        else:
            st.session_state[MSG_DIALOGO] = ("success", ok)
    st.rerun(scope="fragment")


def gestor_ingredientes(r, opciones_art: dict, pasillos: list[str]) -> None:
    """Ingredientes editables dentro del popup de la receta: guardar no cierra la ventana."""
    rid = r.RecetaId
    ingredientes = sorted(r.ingredientes, key=lambda i: svc.clave_alfabetica(i.articulo.ArticuloNombre))
    if ingredientes:
        anchos = [3, 2, 2, 1.3]
        # Contenedores con key: con el popup angosto (móvil) cada fila pasa a tarjeta compacta y la
        # cabecera se oculta (ver .st-key-rec_ing en styles.py).
        with st.container(key="rec_ing_cab"):
            cab = st.columns(anchos)
        for col, t in zip(cab, ["Ingrediente", "Cantidad", "Unidad · costo"]):
            col.caption(f"**{t}**")
        cambios = []
        for ing in ingredientes:
            a = ing.articulo
            iid = ing.RecetaArticuloId
            nombre = a.ArticuloNombre
            precio = Decimal(a.ArticuloPrecioReferencia or 0)
            costo_ing = moneda(Decimal(ing.RecetaArticuloCantidad or 0) * precio) if precio else "Sin precio"
            with st.container(key=f"ing_row_{iid}"):
                c = st.columns(anchos, vertical_alignment="center")
            c[0].write(f"{nombre}" + (f" — _{ing.RecetaArticuloNota}_" if ing.RecetaArticuloNota else "")
                       + ("" if a.ArticuloManejaInventario else "  \n:material/shopping_cart: _sin inventario_"))
            cant = c[1].number_input(f"Cantidad de {nombre}", value=num(ing.RecetaArticuloCantidad),
                                     min_value=0.0001, step=1.0, format="%.2f", key=f"cant_{iid}",
                                     label_visibility="collapsed")
            c[2].write(f"{ing.RecetaArticuloUnidad or a.ArticuloUnidad} · {costo_ing}")
            if cant != num(ing.RecetaArticuloCantidad):
                cambios.append((iid, cant))
            # Quitar pide confirmación: borra el ingrediente al instante y no hay deshacer.
            with c[3].popover(":material/delete: Quitar", help=f"Quitar {nombre} de la receta", width="stretch"):
                st.write(f"¿Quitar **{nombre}** de la receta?")
                if st.button(":material/delete: Quitar", key=f"ing_del_{iid}", type="primary"):
                    ejecutar_en_dialogo(svc.quitar_ingrediente, familia_id(), iid, ok=f"'{nombre}' quitado.")
        # Un solo botón para guardar cantidades, visible solo cuando hay cambios.
        if cambios and st.button(f"Guardar {plural(len(cambios), 'cantidad modificada', 'cantidades modificadas')}", key=f"ing_save_all_{rid}",
                                 type="primary", width="stretch"):
            ejecutar_en_dialogo(svc.actualizar_cantidades_ingredientes, familia_id(), cambios,
                                ok=f"{plural(len(cambios), 'cantidad actualizada', 'cantidades actualizadas')}.")
    else:
        st.caption("Sin ingredientes todavía.")

    usados = {i.ArticuloId for i in r.ingredientes}
    disponibles = {n: i for n, i in opciones_art.items() if i not in usados}
    st.markdown("**:material/add: Agregar ingrediente**")
    if not disponibles:
        st.caption("No hay más artículos comestibles disponibles.")
        form_articulo_ingrediente(rid, pasillos)
        return
    with st.form(f"form_ing_{rid}", clear_on_submit=True, border=False):
        c = st.columns([3, 2, 3, 2], vertical_alignment="bottom")
        art_nombre = c[0].selectbox("Artículo", list(disponibles), index=None, placeholder="Busca un artículo")
        cantidad = c[1].number_input("Cantidad", min_value=0.0, step=1.0, format="%.2f")
        nota = c[2].text_input("Nota", placeholder="Opcional")
        if c[3].form_submit_button(":material/add: Añadir", width="stretch"):
            if art_nombre is None:
                st.session_state[MSG_DIALOGO] = ("error", "Elige el artículo que quieres agregar.")
                st.rerun(scope="fragment")
            ejecutar_en_dialogo(svc.agregar_ingrediente, familia_id(), rid, disponibles[art_nombre], cantidad,
                                nota=nota, ok=f"'{art_nombre}' agregado.")
    form_articulo_ingrediente(rid, pasillos)
    st.caption("Solo aparecen los artículos marcados como :material/restaurant: comestibles. "
               "Indica la cantidad que usa la receta en la unidad del artículo (ej. 200 g de arroz). "
               "Los artículos :material/shopping_cart: sin inventario no se descuentan del inventario ni entran en la lista "
               "generada: los agregas tú a la lista de compras cuando se acaban.")


def form_articulo_ingrediente(rid: int, pasillos: list[str]) -> None:
    """Crea un artículo que aún no existe y lo agrega a la receta, sin salir de la ventana."""
    # El número va en las claves: al guardar cambia y los campos quedan vacíos; con un error se conservan.
    k_num = f"_ing_nuevo_n_{rid}"
    n = st.session_state.get(k_num, 0)
    with st.expander("¿No está en la lista? Crear un artículo"):
        with st.form(f"form_ing_nuevo_{rid}_{n}", border=False):
            c = st.columns([3, 2, 2])
            nombre = c[0].text_input("Nombre *", key=f"ing_nuevo_nombre_{rid}_{n}")
            unidad = c[1].selectbox("Unidad", UNIDADES, key=f"ing_nuevo_unidad_{rid}_{n}")
            cantidad = c[2].number_input("Cantidad *", min_value=0.0, step=1.0, format="%.2f",
                                         key=f"ing_nuevo_cant_{rid}_{n}",
                                         help="Cantidad que usa la receta, en la unidad del artículo.")
            c = st.columns([3, 2, 2])
            pasillo = selector_pasillo(c[0], pasillos, key=f"ing_nuevo_pasillo_{rid}_{n}")
            frecuencia = c[1].selectbox("Frecuencia", OPC_FRECUENCIA, placeholder=nombre_frecuencia(None),
                                        format_func=nombre_frecuencia,
                                        index=OPC_FRECUENCIA.index("S"), key=f"ing_nuevo_frec_{rid}_{n}",
                                        help="Cada cuánto se compra.")
            precio = c[2].number_input("Precio ref.", min_value=0.0, step=100.0, key=f"ing_nuevo_precio_{rid}_{n}",
                                       help="Precio por unidad del artículo. En 0 queda sin precio.")
            nota = st.text_input("Nota", placeholder="Opcional", key=f"ing_nuevo_nota_{rid}_{n}")
            maneja_inv = st.checkbox(
                "Llevar la cuenta de cuánto queda", value=True, key=f"ing_nuevo_inv_{rid}_{n}",
                help="Se descuenta al preparar comidas. Desmárcalo para artículos que compras por bolsa o paquete "
                     "y agregas a mano a la lista de compras cuando se acaban (ej. arroz).")
            crear = st.form_submit_button(":material/add: Crear y añadir")
        if crear:
            with SessionLocal() as db:
                try:
                    svc.crear_articulo_ingrediente(
                        db, familia_id(), rid, nombre, cantidad, nota=nota, unidad=unidad, pasillo=pasillo,
                        precio_referencia=precio or None, maneja_inventario=maneja_inv, frecuencia=frecuencia)
                except svc.ServiceError as e:
                    st.error(str(e))  # junto al formulario, que conserva lo escrito
                    return
            st.session_state[k_num] = n + 1
            st.session_state[MSG_DIALOGO] = (
                "success", f"Artículo '{svc.nombre_propio(nombre)}' creado y agregado a la receta.")
            st.rerun(scope="fragment")
        st.caption("Queda guardado en Artículos y Despensa, donde puedes completar su stock y los demás datos.")


# Ventanas corredizas (como en Artículos y Despensa): st.dialog con position="right" es un panel a todo el alto
# que entra desde la derecha. styles.py les pone fondo blanco por el contenedor st-key-rec_drawer_*.

def dialogo_receta(receta_id: int, nombre: str) -> None:
    """Abre la ventana con el nombre de la receta en el título (@st.dialog fija el título al decorar).
    Guarda sin cerrarse: al cerrarla con la X, `pedir_recarga` hace que se actualice la página."""
    st.session_state.pop(MSG_DIALOGO, None)
    st.dialog(f"Editar: {nombre}", width="medium", position="right", icon=":material/edit:",
              on_dismiss=pedir_recarga)(_contenido_dialogo_receta)(receta_id)


def _contenido_dialogo_receta(receta_id: int) -> None:
    """Ventana para editar los datos de la receta y sus ingredientes sin que se cierre al guardar."""
    with st.container(key="rec_drawer_editar"), sesion_ventana() as db:
        try:
            r = svc.obtener_receta(db, familia_id(), receta_id)
        except svc.ServiceError as e:
            st.error(str(e))
            return
        articulos = svc.listar_articulos(db, familia_id(), incluir_inactivos=True)  # también da los pasillos
        opciones_art = {etiqueta_articulo(v.articulo): v.articulo.ArticuloId for v in articulos
                        if v.articulo.ArticuloEstado == "A" and v.articulo.ArticuloComestible}

        if MSG_DIALOGO in st.session_state:
            tipo, msg = st.session_state.pop(MSG_DIALOGO)
            getattr(st, tipo)(msg)

        with st.form(f"form_edit_receta_{receta_id}", border=False):
            nombre = st.text_input("Nombre", value=r.RecetaNombre)
            c2, c3, c4 = st.columns([2, 2, 1])
            porciones = c2.number_input("Porciones", min_value=1, value=int(r.RecetaPorcionesBase),
                                        help=AYUDA_PORCIONES)
            tiempo = c3.number_input("Tiempo (min)", min_value=0, value=int(r.RecetaTiempoMin or 0), step=5)
            color = c4.color_picker("Color", value=color_ui(r.RecetaColorUI))
            descripcion = st.text_input("Descripción", value=r.RecetaDescripcion or "")
            instrucciones = st.text_area("Instrucciones", value=r.RecetaInstrucciones or "", height=100)
            if st.form_submit_button("Guardar datos de la receta", type="primary"):
                ejecutar_en_dialogo(svc.actualizar_receta, familia_id(), receta_id, nombre=nombre,
                                    porciones_base=porciones, color_ui=color, descripcion=descripcion,
                                    instrucciones=instrucciones, tiempo_min=tiempo or None,
                                    ok="Datos de la receta guardados.")

        costo = Decimal(r.RecetaCostoEstimado or 0)
        st.markdown(f"#### :material/grocery: Ingredientes ({len(r.ingredientes)}) · "
                    + (f"{moneda(costo)} estimado" if costo > 0 else "Sin precio"))
        with st.container(key="rec_ing"):  # styles.py mide su ancho para compactar las filas
            gestor_ingredientes(r, opciones_art, svc.pasillos_de_articulos(articulos))

    st.divider()
    if st.button("Listo", width="stretch", key=f"dlg_listo_{receta_id}"):
        st.rerun()


@st.dialog("Nueva receta", width="medium", position="right", icon=":material/add:")
def ventana_nueva_receta() -> None:
    with st.container(key="rec_drawer_nueva"), st.form("form_receta", clear_on_submit=True, border=False):
        nombre = st.text_input("Nombre *")
        c2, c3, c4 = st.columns([2, 2, 1])
        porciones = c2.number_input("Porciones", min_value=1, value=2, step=1, help=AYUDA_PORCIONES)
        tiempo = c3.number_input("Tiempo (min)", min_value=0, value=0, step=5)
        color = c4.color_picker("Color", value=svc.COLOR_DEFECTO)
        descripcion = st.text_input("Descripción")
        instrucciones = st.text_area("Instrucciones")
        st.caption("Los ingredientes se agregan después, con «Editar receta».")
        if st.form_submit_button("Crear receta", type="primary"):
            ejecutar(svc.crear_receta, familia_id(), nombre, porciones_base=porciones, color_ui=color,
                     descripcion=descripcion, instrucciones=instrucciones, tiempo_min=tiempo or None,
                     usuario_id=usuario_id(), ok=f"Receta '{nombre}' creada.")


@st.dialog("Importar recetas desde Excel", width="medium", position="right", icon=":material/upload_file:")
def ventana_importar_recetas() -> None:
    # Sesión propia: la ventana se vuelve a ejecutar sola (sin el resto de la página) al subir el archivo.
    with st.container(key="rec_drawer_importar"), sesion_ventana() as db:
        panel_carga_masiva(
            db, clave="rec", entidad="recetas", plantilla=svc.plantilla_recetas,
            analizar=svc.analizar_importacion_recetas, importar=svc.importar_recetas,
            filas_vista_previa=vista_previa_recetas, usuario_id=usuario_id(), en_ventana=True,
            ayuda="Descarga la plantilla de Excel y llena la hoja 'Datos' con una fila por ingrediente (repite el "
                  "nombre de la receta). Los ingredientes deben existir en 'Artículos y Despensa'. "
                  "Las recetas que ya existen se omiten; una receta con errores en alguna fila no se importa.")


@st.fragment
def encabezado_recetario() -> None:
    """Título a la izquierda y, a la derecha, "Nueva receta" e "Importar Excel", que abren su ventana corrediza."""
    with st.container(key="rec_encabezado"):
        c = st.columns([3, 2], vertical_alignment="center")
    with c[0]:
        styles.render_page_header("Recetario", "Recetas, ingredientes y costo estimado por porción")
    if en_lectura():
        return
    with c[1], st.container(horizontal=True, horizontal_alignment="right", gap="small"):
        nueva = st.button(":material/add: Nueva receta", type="primary", key="rec_btn_nueva",
                          help="Crear una receta")
        importar = st.button(":material/download: Importar Excel", key="rec_btn_importar",
                             help="Crear muchas recetas a la vez con una plantilla de Excel")
    if nueva:
        ventana_nueva_receta()
    elif importar:
        ventana_importar_recetas()


def render(db) -> None:
    with st.container(key="ht_frag_encabezado_rec"):
        encabezado_recetario()
    mostrar_flash()

    with st.container(border=True):
        busqueda = st.text_input("Buscar receta", placeholder="Buscar: pollo, arroz…", key="rec_f_nombre")
    recetas = svc.listar_recetas(db, familia_id(), nombre=busqueda)
    if not recetas:
        if busqueda.strip():
            with st.container(border=True):
                st.markdown(f"**Ninguna receta coincide con «{escape(busqueda.strip())}»**")
                st.button("Limpiar búsqueda", key="rec_limpiar",
                          on_click=lambda: st.session_state.update(rec_f_nombre=""))
        else:
            with st.container(border=True):
                st.markdown("**Aún no hay recetas**" if en_lectura() else "**Aún no tienes recetas**  \n"
                            "<small>Crea la primera con «Nueva receta» o súbelas todas de una vez con "
                            "«Importar Excel», arriba.</small>", unsafe_allow_html=True)
        return

    # Filas de dos tarjetas (no dos columnas largas): al apilarse en pantallas angostas se conserva el
    # orden alfabético. Con keys: styles.py pasa a una sola columna según el ancho de la lista.
    with st.container(key="rec_lista"):
        for i in range(0, len(recetas), 2):
            with st.container(key=f"rec_fila_{i}"):
                cols = st.columns(2)
            for col, r in zip(cols, recetas[i:i + 2]):
                with col:
                    tarjeta_con_acciones(r)


def botones_receta(r) -> None:
    with st.container(key=f"rec_acc_{r.RecetaId}"):
        b = st.columns([3, 1], vertical_alignment="center")
    with b[0]:
        boton_ventana("Editar receta", dialogo_receta, r.RecetaId, r.RecetaNombre, key=f"edit_rec_{r.RecetaId}",
                      width="stretch", help="Editar los datos y los ingredientes")
    # Eliminar va dentro de "Más": no compite con Editar, que es la acción frecuente.
    with b[1].popover("⋯ Más", help=f"Más acciones de {r.RecetaNombre}", width="stretch"):
        st.markdown(f"**:material/delete: Eliminar '{escape(r.RecetaNombre)}'**")
        st.caption("Se borra con sus ingredientes. Si está en el menú, quítala primero del planificador.")
        if st.button(":material/delete: Eliminar receta", key=f"del_rec_{r.RecetaId}", type="primary"):
            ejecutar(svc.eliminar_receta, familia_id(), r.RecetaId, ok=f"'{r.RecetaNombre}' eliminada.")


def tarjeta_con_acciones(r) -> None:
    """Tarjeta de una receta con sus botones Editar / Eliminar y los desplegables de detalle."""
    with st.container(border=True):
        st.markdown(tarjeta_receta(r), unsafe_allow_html=True)
        if not en_lectura():
            botones_receta(r)
        if r.ingredientes:
            with st.expander(f":material/grocery: Ver ingredientes ({len(r.ingredientes)})"):
                st.markdown("\n".join(
                    f"- {escape(i.articulo.ArticuloNombre)}: {svc.fmt_cantidad(i.RecetaArticuloCantidad)} "
                    f"{escape(i.RecetaArticuloUnidad or i.articulo.ArticuloUnidad)}"
                    for i in sorted(r.ingredientes, key=lambda i: svc.clave_alfabetica(i.articulo.ArticuloNombre))))
        if r.RecetaInstrucciones:
            with st.expander(":material/notes: Instrucciones"):
                st.write(r.RecetaInstrucciones)
