from datetime import date

import pandas as pd
import streamlit as st
from st_aggrid import AgGrid, DataReturnMode, GridOptionsBuilder, JsCode

from controllers.compras_solicitudes_controller import (
    obtener_solicitudes_pendientes_usuario_ctrl,
    obtener_detalle_solicitud_compra_ctrl,
    obtener_cabecera_solicitud_compra_ctrl,
    obtener_cabecera_solicitud_estandar_ctrl,
    obtener_detalle_solicitud_estandar_ctrl,
    obtener_detalle_solicitud_mp_inventario_ctrl,
    enviar_solicitud_compra_ctrl,
    eliminar_solicitud_compra_ctrl,
    actualizar_detalle_mp_inventario_ctrl,
    eliminar_detalle_mp_inventario_ctrl,
    listar_proveedores_mp_sae_ctrl,
    enviar_lineas_mp_inventario_ctrl,
)
from controllers.compras_solicitudes_sae_controller import (
    obtener_vista_previa_requisiciones_sae_ctrl,
    generar_requisicion_sae_ctrl,
)
from controllers.compras_tipos_campos_controller import obtener_campos_tipo_ctrl
from controllers.compras_solicitudes_dinamico_controller import (
    obtener_valores_cabecera_ctrl,
    obtener_detalle_dinamico_ctrl,
)

_VALUE_FORMATTER_MILES_JS = JsCode("""
function(params) {
    if (params.value === null || params.value === undefined || params.value === '') return '';
    return Number(params.value).toLocaleString('en-US', {minimumFractionDigits: 0, maximumFractionDigits: 0});
}
""")

_VALUE_FORMATTER_USD_JS = JsCode("""
function(params) {
    if (params.value === null || params.value === undefined || params.value === '') return '';
    return '$' + Number(params.value).toLocaleString('en-US', {minimumFractionDigits: 2, maximumFractionDigits: 2});
}
""")

_MESES = {1: "ene", 2: "feb", 3: "mar", 4: "abr", 5: "may", 6: "jun",
          7: "jul", 8: "ago", 9: "sep", 10: "oct", 11: "nov", 12: "dic"}

# diagrama del flujo de reglas de autorización + envío por línea de Materia
# Prima (Inventario) — mismo contenido que se compartió como Artifact, pero
# fijo dentro de la app (st.dialog) para que no dependa de un link externo
# de claude.ai ni de que el resto del equipo tenga acceso a esa cuenta.
_FLUJO_MP_INV_HTML = """
<style>
  body { margin:0; background:#fbfaf7; font-family:system-ui,-apple-system,sans-serif; }
  .wrap { overflow-x:auto; padding:8px 4px 16px; }
  .mermaid { min-width:920px; }
  .legend { display:flex; flex-wrap:wrap; gap:8px 18px; font-size:12.5px; color:#5b6560; padding:0 4px 10px; }
  .legend .item { display:flex; align-items:center; gap:6px; }
  .swatch { width:12px; height:12px; border-radius:3px; flex:none; border:1.5px solid transparent; }
  .toolbar { padding:0 4px 10px; }
  #btn-descargar {
    font-family:inherit; font-size:13px; padding:7px 14px; border-radius:7px;
    border:1px solid #2f6b5e; background:#2f6b5e; color:#fff; cursor:pointer;
  }
  #btn-descargar:disabled { opacity:.5; cursor:default; }
</style>
<div class="toolbar">
  <button id="btn-descargar" disabled>⬇️ descargar como imagen (PNG)</button>
</div>
<div class="legend">
  <div class="item"><span class="swatch" style="background:#e3efe9;border-color:#2f6b5e;"></span>Proceso / dato</div>
  <div class="item"><span class="swatch" style="background:#fdf1dd;border-color:#b5760b;"></span>Decisión</div>
  <div class="item"><span class="swatch" style="background:#e6f4ea;border-color:#2f7d4f;"></span>Resultado aprobado</div>
  <div class="item"><span class="swatch" style="background:#fbe9e9;border-color:#b23b3b;"></span>Rechazado / requiere autorización</div>
  <div class="item"><span class="swatch" style="background:#eceeec;border-color:#454f4a;"></span>Estatus de la cabecera</div>
</div>
<div class="wrap">
<pre class="mermaid">
flowchart TD
    classDef proceso fill:#e3efe9,stroke:#2f6b5e,color:#1c3a32
    classDef decision fill:#fdf1dd,stroke:#b5760b,color:#4a3210
    classDef ok fill:#e6f4ea,stroke:#2f7d4f,color:#16401f
    classDef no fill:#fbe9e9,stroke:#b23b3b,color:#541c1c
    classDef cabecera fill:#eceeec,stroke:#454f4a,color:#20251f,stroke-width:2px

    subgraph S1["1 . Generar - Demanda (Forecast)"]
        A1["Calcula necesidad por producto y mes"] --> A2["Captura Precio USD por linea<br/>+ Cantidad a Solicitar"]
        A2 --> A3["Guarda solicitud<br/>cabecera = captura"]
    end

    subgraph S2["2 . Pendientes - tablero de control"]
        B1["Una fila por materia prima<br/>(solo lineas con estatus = captura)"]
        B1 --> B2{"Marca checkbox<br/>y elige accion"}
        B2 -->|eliminar| B3["Sale de la solicitud"]
        B2 -->|"enviar a autorizar"| C1
    end

    subgraph S3["3 . Motor de reglas - por unidad de negocio"]
        C1["Agrupa las lineas marcadas<br/>por linea de negocio"] --> C2{"¿Precio USD completo<br/>en todos los renglones?"}
        C2 -->|no| C6["Sin monto confiable"]
        C2 -->|si| C3["Monto MXN = Σ(kg x USD) x tipo de cambio SAE"]
        C3 --> C4["Busca la regla mas especifica<br/>usuario / tipo / linea"]
        C4 --> C5{"¿monto mayor o igual<br/>al limite por solicitud?"}
        C5 -->|si| C6
        C5 -->|no| C7{"¿acumulado autorizado del mes<br/>+ este monto supera el limite mensual?"}
        C7 -->|si| C6
        C7 -->|no| C8["Se autoriza sola"]
    end

    C8 --> D1["estatus de linea = autorizada"]
    C6 --> D2["estatus de linea = enviada<br/>(receptores de la regla, o el destino<br/>por defecto si ninguna regla aplico)"]

    subgraph S4["4 . Autorizaciones - solo lineas 'enviada'"]
        D2 --> E1["Cola por linea:<br/>receptor asignado o SuperAdmin / forecastAdmin"]
        E1 --> E2{"Autorizar o rechazar"}
        E2 -->|autorizar| D1
        E2 -->|rechazar| D3["estatus de linea = rechazada"]
    end

    D1 --> F1{"¿Quedan lineas<br/>en captura?"}
    D3 --> F1
    F1 -->|si| B1
    F1 -->|no| F2["Cabecera = enviada"]

    F2 --> F3{"¿Quedan lineas<br/>'enviada' sin resolver?"}
    F3 -->|si| E1
    F3 -->|no| F4{"¿alguna linea<br/>quedo autorizada?"}
    F4 -->|si| F5["Cabecera = autorizada<br/>-> lista para generar en SAE (fase 2, pendiente)"]
    F4 -->|no| F6["Cabecera = rechazada"]

    class A1,A2,A3,B1,C1,C3,C4,E1 proceso
    class B2,C2,C5,C7,E2,F1,F3,F4 decision
    class C8,D1,F5 ok
    class C6,D3,F6 no
    class F2 cabecera
</pre>
</div>
<script src="https://cdnjs.cloudflare.com/ajax/libs/mermaid/10.9.1/mermaid.min.js"></script>
<script>
  mermaid.initialize({ startOnLoad: false, theme: "base" });
  mermaid.run().then(function () {
    var btn = document.getElementById("btn-descargar");
    btn.disabled = false;
    btn.addEventListener("click", function () {
      var svg = document.querySelector(".mermaid svg");
      if (!svg) return;
      var rect = svg.getBoundingClientRect();
      var width = Math.ceil(rect.width) || 1200;
      var height = Math.ceil(rect.height) || 800;
      var escala = 2;

      var clon = svg.cloneNode(true);
      clon.setAttribute("xmlns", "http://www.w3.org/2000/svg");
      clon.setAttribute("width", width);
      clon.setAttribute("height", height);

      var svgTexto = new XMLSerializer().serializeToString(clon);
      var svgBlob = new Blob([svgTexto], { type: "image/svg+xml;charset=utf-8" });
      var urlSvg = URL.createObjectURL(svgBlob);

      var img = new Image();
      img.onload = function () {
        var canvas = document.createElement("canvas");
        canvas.width = width * escala;
        canvas.height = height * escala;
        var ctx = canvas.getContext("2d");
        ctx.fillStyle = "#fbfaf7";
        ctx.fillRect(0, 0, canvas.width, canvas.height);
        ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
        URL.revokeObjectURL(urlSvg);
        canvas.toBlob(function (pngBlob) {
          var urlPng = URL.createObjectURL(pngBlob);
          var link = document.createElement("a");
          link.download = "flujo_autorizacion_mp_inventario.png";
          link.href = urlPng;
          document.body.appendChild(link);
          link.click();
          document.body.removeChild(link);
          URL.revokeObjectURL(urlPng);
        }, "image/png");
      };
      img.src = urlSvg;
    });
  });
</script>
"""


@st.dialog("flujo de autorización — materia prima (inventario)", width="large")
def _mostrar_dialog_flujo_mp_inv():
    st.caption(
        "Mismo diagrama que el resto del proceso explicó por fuera — queda fijo aquí para no "
        "depender de un link externo."
    )
    st.components.v1.html(_FLUJO_MP_INV_HTML, height=690, scrolling=True)


def _get_usuario_actual():
    return st.session_state.get("usuario") or {}


def _get_solicitante_actual() -> str:
    usuario = _get_usuario_actual()
    return (
        str(usuario.get("nombre") or "").strip()
        or str(usuario.get("username") or "").strip()
        or str(usuario.get("email") or "").strip()
        or ""
    )


def _mostrar_detalle_materias_primas(id_solicitud: int):
    detalle = obtener_detalle_solicitud_compra_ctrl(id_solicitud)

    if detalle.empty:
        st.info("esta solicitud no tiene detalle.")
        return

    cols_det = [
        "cliente",
        "cliente_sae",
        "numero_pedido",
        "persona_solicita",
        "producto",
        "producto_sae",
        "cantidad",
        "unidad_empaque",
        "fecha_entrega",
        "direccion_entrega",
        "observaciones",
    ]
    cols_det = [c for c in cols_det if c in detalle.columns]

    st.dataframe(
        detalle[cols_det],
        use_container_width=True,
        hide_index=True,
    )


def _ventana_meses_actual(n: int = 3) -> list[int]:
    """Mes actual + (n-1) siguientes (con vuelta de año) — mismo criterio
    que Compras -> Demanda (Forecast) para la ventana de compra, para que
    Pendientes siempre muestre el mismo contexto sin importar qué meses
    haya guardados en el detalle."""
    hoy = date.today()
    meses, anio, mes = [], hoy.year, hoy.month
    for _ in range(n):
        meses.append(mes)
        mes += 1
        if mes > 12:
            mes = 1
            anio += 1
    return meses


def _pivotear_detalle_mp_inventario(detalle: pd.DataFrame, meses_ventana: list[int]) -> list[dict]:
    """Una fila por materia prima: Cant. Requerida fija a la ventana de 3
    meses (mes actual + 2 siguientes, siempre, en 0 si no hay nada ese mes)
    + Total Requerido + UNA sola Cantidad Solicitada editable (la suma de lo
    ya guardado para ese producto, sin importar en qué mes quedó) +
    Resultado. "_ids" guarda TODOS los id_detalle_mp_inv de ese producto en
    esta solicitud, para poder colapsarlos en uno solo al guardar."""
    filas = []
    for cve_mp, grupo in detalle.groupby("cve_mp", sort=False):
        proveedor_actual = (
            str(grupo["proveedor_nombre"].dropna().iloc[0])
            if "proveedor_nombre" in grupo.columns and grupo["proveedor_nombre"].notna().any()
            else ""
        )
        precio_usd_actual = (
            float(grupo["precio_usd"].dropna().iloc[0])
            if "precio_usd" in grupo.columns and grupo["precio_usd"].notna().any()
            else 0.0
        )
        fila = {
            "cve MP": cve_mp,
            "Materia Prima": str(grupo["mp_nombre"].iloc[0] or ""),
            "Línea": str(grupo["linea"].iloc[0] or "") or "-",
            "Proveedor": proveedor_actual,
            "Precio USD": round(precio_usd_actual, 4),
        }
        total_req = 0.0
        for mes in meses_ventana:
            mn = _MESES.get(mes, str(mes)).upper()
            fila_mes = grupo[grupo["mes"] == mes]
            req = float(fila_mes["cantidad_requerida_kg"].sum()) if not fila_mes.empty else 0.0
            fila[f"{mn} Cant. Requerida"] = round(req, 2)
            total_req += req
        total_sol = float(grupo["cantidad_kg"].sum())
        fila["Total Requerido"] = round(total_req, 2)
        fila["Cantidad Solicitada"] = round(total_sol, 2)
        fila["Resultado"] = round(total_sol - total_req, 2)
        fila["Costo Total USD"] = round(total_sol * precio_usd_actual, 2)
        folios = [str(f) for f in grupo["folio_sae"].dropna().unique() if str(f).strip()]
        fila["Orden SAE"] = ", ".join(folios) if folios else "—"
        obs = " | ".join(str(o) for o in grupo["observaciones"].dropna().unique() if str(o).strip())
        fila["Trazabilidad"] = obs
        fila["_ids"] = [int(i) for i in grupo["id_detalle_mp_inv"].dropna().tolist()]
        filas.append(fila)
    return filas


def _mostrar_detalle_mp_inventario(id_solicitud: int, editable: bool = False):
    """Pivotea el detalle (una fila por cve_mp×mes en la BD) a una fila por
    materia prima — ver _pivotear_detalle_mp_inventario.

    `editable=True` (solo mientras la solicitud sigue en 'captura'): deja
    cambiar la **Cantidad Solicitada** (un solo total por producto —
    Resultado se recalcula solo) y quitar materias primas completas de la
    solicitud desmarcando su checkbox, ambos hasta presionar "guardar
    cambios". Al guardar, los renglones mensuales de un producto que sigue
    incluido se colapsan en uno solo (ya no se distingue por mes — la
    decisión de compra es un total, el detalle mensual era solo para saber
    cuánto se necesitaba)."""
    detalle = obtener_detalle_solicitud_mp_inventario_ctrl(id_solicitud)

    if detalle.empty:
        st.info("esta solicitud no tiene detalle de materia prima.")
        return

    versiones = detalle["id_version_forecast"].dropna().unique() if "id_version_forecast" in detalle.columns else []
    if len(versiones) > 0:
        lista_versiones = ", ".join(str(int(v)) for v in versiones)
        st.caption(f"generado desde forecast versión(es): {lista_versiones}")

    detalle = detalle.copy()
    detalle["cantidad_kg"] = pd.to_numeric(detalle["cantidad_kg"], errors="coerce").fillna(0.0)
    if "cantidad_requerida_kg" in detalle.columns:
        detalle["cantidad_requerida_kg"] = pd.to_numeric(detalle["cantidad_requerida_kg"], errors="coerce")
    else:
        detalle["cantidad_requerida_kg"] = None
    if "linea" not in detalle.columns:
        detalle["linea"] = None
    if "precio_usd" in detalle.columns:
        detalle["precio_usd"] = pd.to_numeric(detalle["precio_usd"], errors="coerce")
    else:
        detalle["precio_usd"] = None
    if "estatus_linea" in detalle.columns:
        detalle["estatus_linea"] = detalle["estatus_linea"].fillna("captura")
    else:
        detalle["estatus_linea"] = "captura"

    meses_ventana = _ventana_meses_actual()
    meses_ventana_txt = ", ".join(_MESES[m].upper() for m in meses_ventana)
    st.caption(f"Cant. Requerida mostrada para: {meses_ventana_txt}")

    if not editable:
        filas = _pivotear_detalle_mp_inventario(detalle, meses_ventana)
        df_show = pd.DataFrame(filas).drop(columns=["_ids"])
        st.dataframe(df_show, use_container_width=True, hide_index=True)
        return

    # tablero de control: solo las líneas que todavía no se enviaron a
    # autorizar — las ya enviadas/autorizadas/rechazadas desaparecen de esta
    # cola (se revisan en Autorizaciones), hasta que no quede ninguna.
    detalle_pendiente = detalle[detalle["estatus_linea"] == "captura"]
    if detalle_pendiente.empty:
        st.success("todas las líneas de esta solicitud ya se enviaron a autorización.")
        return

    filas = _pivotear_detalle_mp_inventario(detalle_pendiente, meses_ventana)
    col_req = [f"{_MESES[m].upper()} Cant. Requerida" for m in meses_ventana]
    ids_por_fila = {f["cve MP"]: f["_ids"] for f in filas}

    # el detalle se vuelve a leer de la BD en cada rerun — sin cachear la
    # edición en session_state, "Resultado" (y la propia Cantidad
    # Solicitada editada) se perdía en el rerun que dispara
    # cellValueChanged y volvía a mostrar el valor original guardado.
    preview_key = f"pend_mp_inv_preview_{id_solicitud}"
    if preview_key not in st.session_state:
        st.session_state[preview_key] = pd.DataFrame(filas).drop(columns=["_ids"])
    df_preview = st.session_state[preview_key]

    gb = GridOptionsBuilder.from_dataframe(df_preview)
    gb.configure_grid_options(autoSizeStrategy=None)
    gb.configure_default_column(
        editable=False, resizable=True, filter=True, sortable=True,
        wrapHeaderText=True, autoHeaderHeight=True,
    )
    gb.configure_side_bar()
    # el checkbox aquí significa "marcar para eliminar" (no "mantener") —
    # arranca sin nada marcado, y el botón "eliminar seleccionadas" es la
    # única acción que lo usa; "guardar cambios" ya no depende de esto.
    gb.configure_selection(
        selection_mode="multiple", use_checkbox=True, header_checkbox=True,
    )
    gb.configure_column("cve MP", pinned="left", width=110)
    gb.configure_column("Materia Prima", pinned="left", width=200)
    gb.configure_column("Línea", pinned="left", width=120)
    proveedores_sae = listar_proveedores_mp_sae_ctrl()
    cve_por_proveedor = {p["nombre"]: p["cve_prov"] for p in proveedores_sae}
    nombres_proveedores = list(cve_por_proveedor.keys())
    gb.configure_column(
        "Proveedor", pinned="left", width=180, editable=True,
        cellEditor="agSelectCellEditor",
        cellEditorParams={"values": [""] + nombres_proveedores},
        cellStyle=JsCode("function(p){return {backgroundColor:'#fff8e1'};}"),
    )
    gb.configure_column(
        "Precio USD", pinned="left", width=130, editable=True,
        type=["numericColumn"], cellEditor="agNumberCellEditor",
        valueFormatter=_VALUE_FORMATTER_USD_JS,
        cellStyle=JsCode("function(p){return {backgroundColor:'#fff8e1'};}"),
    )
    for c in col_req:
        gb.configure_column(c, type=["numericColumn"], width=120, valueFormatter=_VALUE_FORMATTER_MILES_JS)
    gb.configure_column("Total Requerido", type=["numericColumn"], width=130, valueFormatter=_VALUE_FORMATTER_MILES_JS)
    gb.configure_column(
        "Cantidad Solicitada", type=["numericColumn"], width=140, editable=True,
        cellEditor="agNumberCellEditor", valueFormatter=_VALUE_FORMATTER_MILES_JS,
        cellStyle=JsCode("function(p){return {backgroundColor:'#fff8e1'};}"),
    )
    gb.configure_column(
        "Resultado", type=["numericColumn"], width=110, valueFormatter=_VALUE_FORMATTER_MILES_JS,
        # calculado en el navegador a partir de la fila — se recalcula solo
        # al editar Cantidad Solicitada, sin ida y vuelta a Python
        valueGetter=JsCode("""
        function(params) {
            var sol = Number(params.data['Cantidad Solicitada']) || 0;
            var req = Number(params.data['Total Requerido']) || 0;
            return Math.round((sol - req) * 100) / 100;
        }
        """),
    )
    gb.configure_column(
        "Costo Total USD", type=["numericColumn"], width=140, valueFormatter=_VALUE_FORMATTER_USD_JS,
        valueGetter=JsCode("""
        function(params) {
            var sol = Number(params.data['Cantidad Solicitada']) || 0;
            var precio = Number(params.data['Precio USD']) || 0;
            return Math.round(sol * precio * 100) / 100;
        }
        """),
    )
    gb.configure_column("Trazabilidad", width=280, wrapText=True, autoHeight=True)

    cols_orden = (
        ["cve MP", "Materia Prima", "Línea", "Proveedor", "Precio USD"] + col_req
        + ["Total Requerido", "Cantidad Solicitada", "Resultado", "Costo Total USD", "Orden SAE", "Trazabilidad"]
    )

    st.caption(
        "✏️ edita **Cantidad Solicitada** y presiona \"guardar cambios\" — o marca el checkbox "
        "de una o varias materias primas para \"eliminar seleccionadas\" (las quita de la "
        "solicitud) o \"enviar seleccionadas a autorizar\" (las saca de esta cola y, según las "
        "reglas de autorización, se autorizan solas o se mandan a quien corresponda). Puedes ir "
        "enviando de unas en unas hasta vaciar la lista."
    )
    grid_resp = AgGrid(
        df_preview[cols_orden],
        gridOptions=gb.build(),
        update_on=[("cellValueChanged", 600)],
        data_return_mode=DataReturnMode.AS_INPUT,
        fit_columns_on_grid_load=False,
        allow_unsafe_jscode=True,
        enable_enterprise_modules=True,
        height=min(56 + len(df_preview) * 35, 450),
        key=f"pend_mp_inv_grid_{id_solicitud}",
    )

    df_actual = pd.DataFrame(grid_resp.get("data", []))
    if not df_actual.empty:
        st.session_state[preview_key] = df_actual

    seleccionadas = grid_resp.get("selected_rows")
    cves_marcadas = (
        set(seleccionadas["cve MP"].astype(str)) if isinstance(seleccionadas, pd.DataFrame) else set()
    )

    col_g1, col_g2, col_g3 = st.columns(3)
    with col_g1:
        if st.button(
            "💾 guardar cambios", type="primary", use_container_width=True,
            key=f"pend_mp_inv_guardar_{id_solicitud}",
        ):
            cambios = []
            for _, r in df_actual.iterrows():
                cve = str(r["cve MP"])
                ids_fila = ids_por_fila.get(cve, [])
                if not ids_fila:
                    continue
                # colapsa todos los renglones mensuales de este producto en
                # el primero — la Cantidad Solicitada ya es un total único,
                # no tiene sentido seguir repartida por mes
                total_requerido = float(pd.to_numeric(r.get("Total Requerido"), errors="coerce") or 0.0)
                cantidad_solicitada = pd.to_numeric(r.get("Cantidad Solicitada"), errors="coerce")
                proveedor_nombre = str(r.get("Proveedor") or "").strip() or None
                precio_usd = pd.to_numeric(r.get("Precio USD"), errors="coerce")
                cambios.append({
                    "id_detalle_mp_inv": ids_fila[0],
                    "cantidad_kg": float(cantidad_solicitada) if pd.notna(cantidad_solicitada) else 0.0,
                    "cantidad_requerida_kg": total_requerido,
                    "mes": meses_ventana[0],
                    "proveedor_nombre": proveedor_nombre,
                    "cve_proveedor": cve_por_proveedor.get(proveedor_nombre) if proveedor_nombre else None,
                    "precio_usd": float(precio_usd) if pd.notna(precio_usd) and precio_usd > 0 else None,
                })
                if len(ids_fila) > 1:
                    eliminar_detalle_mp_inventario_ctrl(ids_fila[1:])

            if cambios:
                ok_count, fail_count = actualizar_detalle_mp_inventario_ctrl(cambios)
                st.session_state.pop(preview_key, None)
                if fail_count:
                    st.warning(f"{ok_count} renglón(es) actualizados, {fail_count} no se pudieron actualizar.")
                else:
                    st.success("cambios guardados.")
                st.rerun()
            else:
                st.info("sin cambios para guardar.")

    with col_g2:
        if st.button(
            "🗑️ eliminar seleccionadas", use_container_width=True,
            disabled=not cves_marcadas,
            key=f"pend_mp_inv_eliminar_{id_solicitud}",
        ):
            ids_a_eliminar = [i for cve in cves_marcadas for i in ids_por_fila.get(cve, [])]
            ok_count, fail_count = eliminar_detalle_mp_inventario_ctrl(ids_a_eliminar)
            st.session_state.pop(preview_key, None)
            if fail_count:
                st.warning(f"{ok_count} renglón(es) eliminados, {fail_count} no se pudieron eliminar.")
            else:
                st.success(f"{ok_count} materia(s) prima(s) eliminada(s) de la solicitud.")
            st.rerun()

    with col_g3:
        if st.button(
            "📤 enviar seleccionadas a autorizar", use_container_width=True,
            disabled=not cves_marcadas,
            key=f"pend_mp_inv_enviar_lineas_{id_solicitud}",
        ):
            ids_a_enviar = [i for cve in cves_marcadas for i in ids_por_fila.get(cve, [])]
            token = st.session_state.get("microsoft_token")
            ok, mensaje = enviar_lineas_mp_inventario_ctrl(ids_a_enviar, token=token)
            st.session_state.pop(preview_key, None)
            if ok:
                st.success(mensaje)
            else:
                st.error(mensaje)
            st.rerun()


def _mostrar_accion_generar_sae(cab: dict):
    """Fase 2 del plan: genera la Requisición real en SAE (COMPQ01/
    PAR_COMPQ01, folio propio "OneCore") a partir de las líneas ya
    autorizadas — una requisición por proveedor. Escritura real y no
    reversible en el ERP: siempre se muestra la vista previa exacta y se
    exige una casilla de confirmación aparte del botón.

    Por línea, no por solicitud completa: una materia prima ya autorizada
    se puede generar aunque otras líneas de la misma solicitud sigan en
    captura/enviada — no depende del estatus de la cabecera."""
    usuario = st.session_state.get("usuario") or {}
    roles = usuario.get("roles", [])
    if not ("SuperAdmin" in roles or "forecastAdmin" in roles):
        return

    id_solicitud = int(cab["id_solicitud_compra"])
    previews = obtener_vista_previa_requisiciones_sae_ctrl(id_solicitud)

    st.divider()
    st.markdown("#### generar requisición en SAE")

    if not previews:
        st.success("✅ todas las líneas autorizadas de esta solicitud ya se generaron en SAE.")
        return

    st.caption(
        "Una requisición por proveedor (folio OneCore, consecutivo propio). Revisa los valores "
        "exactos antes de generar — es una escritura real en SAE y no se puede deshacer desde aquí."
    )

    for i, preview in enumerate(previews):
        with st.container(border=True):
            st.markdown(f"**proveedor:** {preview['proveedor_nombre']}")
            if preview["sin_proveedor"]:
                st.error("falta asignar un proveedor SAE a estas líneas — vuelve a Pendientes y asígnalo.")
                continue
            if preview["sin_precio"]:
                st.error("falta el precio USD en alguna línea — vuelve a Pendientes y complétalo.")
                continue

            df_prev = pd.DataFrame([{
                "cve MP": l["cve_art"], "materia prima": l["descr_art"],
                "cantidad (kg)": l["cant"], "precio USD": l["cost"], "total USD": l["total_usd"],
            } for l in preview["lineas"]])
            st.dataframe(df_prev, use_container_width=True, hide_index=True)
            st.caption(
                f"folio candidato: **{preview['cve_doc_candidato'].strip()}** · "
                f"tipo de cambio: {preview['tipo_cambio']:,.4f} · "
                f"total: **${preview['total_usd']:,.2f} USD**"
            )

            confirmado = st.checkbox(
                "confirmo que estos valores son correctos y quiero generar esta requisición en SAE",
                key=f"sae_confirma_{id_solicitud}_{i}",
            )
            if st.button(
                "🏭 generar requisición en SAE", type="primary", disabled=not confirmado,
                key=f"sae_generar_{id_solicitud}_{i}",
            ):
                ok, mensaje = generar_requisicion_sae_ctrl(id_solicitud, preview["proveedor_nombre"])
                if ok:
                    st.success(mensaje)
                    st.rerun()
                else:
                    st.error(mensaje)


def _mostrar_detalle_dinamico(id_solicitud: int):
    """Muestra una solicitud de tipo DINAMICO — los campos de cabecera y
    detalle se definen en Compras → 🧩 Formularios Dinámicos (solo Admin),
    nunca en código."""
    cab = obtener_cabecera_solicitud_compra_ctrl(id_solicitud)
    id_tipo_compra = cab.get("id_tipo_compra")
    if not id_tipo_compra:
        st.info("no se encontró el tipo de compra de esta solicitud.")
        return

    campos_cab = obtener_campos_tipo_ctrl(id_tipo_compra, "cabecera")
    campos_det = obtener_campos_tipo_ctrl(id_tipo_compra, "detalle")

    st.markdown("#### cabecera")
    if not campos_cab:
        st.caption("este tipo de compra no tiene campos de cabecera configurados.")
    else:
        valores = obtener_valores_cabecera_ctrl(id_solicitud)
        cols = st.columns(2)
        for i, campo in enumerate(campos_cab):
            with cols[i % 2]:
                st.text_input(
                    campo["nombre_campo"], value=str(valores.get(campo["clave_campo"]) or ""),
                    disabled=True, key=f"sdin_show_cab_{id_solicitud}_{campo['id']}",
                )

    st.markdown("#### detalle")
    if not campos_det:
        st.caption("este tipo de compra no tiene campos de detalle configurados.")
        return

    df_detalle = obtener_detalle_dinamico_ctrl(id_solicitud)
    if df_detalle.empty:
        st.info("esta solicitud no tiene renglones de detalle.")
        return

    cols_orden = ["orden"] + [c["clave_campo"] for c in campos_det if c["clave_campo"] in df_detalle.columns]
    nombres = {"orden": "orden"} | {c["clave_campo"]: c["nombre_campo"] for c in campos_det}
    st.dataframe(
        df_detalle[cols_orden].rename(columns=nombres),
        use_container_width=True, hide_index=True,
    )


def _mostrar_detalle_estandar(id_solicitud: int):
    cab_est = obtener_cabecera_solicitud_estandar_ctrl(id_solicitud)

    if not cab_est:
        st.info("esta solicitud no tiene cabecera estándar.")
        return

    st.markdown("#### detalle del formato estándar")

    c1, c2, c3 = st.columns(3)

    with c1:
        st.text_input("folio", value=str(cab_est.get("folio") or ""), disabled=True)
        st.text_input("departamento", value=str(cab_est.get("departamento") or ""), disabled=True)

    with c2:
        st.text_input("fecha elaboración", value=str(cab_est.get("fecha_elaboracion") or ""), disabled=True)
        st.text_input("forma de pago", value=str(cab_est.get("forma_pago") or ""), disabled=True)

    with c3:
        st.text_area(
            "observaciones",
            value=str(cab_est.get("observaciones") or ""),
            disabled=True,
            height=100,
        )

    detalle = obtener_detalle_solicitud_estandar_ctrl(id_solicitud)

    if detalle.empty:
        st.info("esta solicitud no tiene detalle estándar.")
        return

    cols_det = [
        "cantidad",
        "descripcion_producto_servicio",
        "unidad_negocio_sigla",
        "porcentaje",
        "fecha_requerida",
        "proveedor",
        "precio_unitario",
        "costo_total_sin_iva",
    ]
    cols_det = [c for c in cols_det if c in detalle.columns]

    st.dataframe(
        detalle[cols_det],
        use_container_width=True,
        hide_index=True,
    )



def mostrar_tab_solicitudes_pendientes():
    usuario = _get_usuario_actual()
    roles = usuario.get("roles", [])
    es_superadmin = "SuperAdmin" in roles

    st.subheader("todas las solicitudes pendientes" if es_superadmin else "mis solicitudes pendientes")

    solicitante_actual = _get_solicitante_actual()

    if not solicitante_actual:
        st.warning("no se pudo identificar el usuario actual.")
        return

    df = obtener_solicitudes_pendientes_usuario_ctrl(solicitante_actual, ver_todas=es_superadmin)

    if df.empty:
        st.info("no hay solicitudes pendientes." if es_superadmin else "no tienes solicitudes pendientes.")
        return

    cols_show = [
        "id_solicitud_compra",
        "fecha_solicitud",
        "tipo_compra",
        "subtipo",
        "solicitante",
        "estatus",
        "total_renglones",
        "observaciones_generales",
        "created_at",
    ]
    if not es_superadmin:
        cols_show.remove("solicitante")
    cols_show = [c for c in cols_show if c in df.columns]

    st.dataframe(
        df[cols_show],
        use_container_width=True,
        hide_index=True,
    )

    st.divider()
    st.markdown("### detalle de solicitud")

    def _etiqueta_tipo_compra(row) -> str:
        tipo = str(row["tipo_compra"] or "").strip()
        subtipo = str(row.get("subtipo") or "").strip()
        return f"{tipo} ({subtipo})" if subtipo else tipo

    if es_superadmin:
        opciones = {
            f'{int(row["id_solicitud_compra"])} - {str(row["solicitante"] or "").strip()} - {_etiqueta_tipo_compra(row)} - {str(row["estatus"] or "").strip()}': int(row["id_solicitud_compra"])
            for _, row in df.iterrows()
        }
    else:
        opciones = {
            f'{int(row["id_solicitud_compra"])} - {_etiqueta_tipo_compra(row)} - {str(row["estatus"] or "").strip()}': int(row["id_solicitud_compra"])
            for _, row in df.iterrows()
        }

    seleccion = st.selectbox(
        "selecciona una solicitud",
        options=list(opciones.keys()),
        key="scp_pendientes_sel",
    )

    id_solicitud = opciones[seleccion]

    cab = obtener_cabecera_solicitud_compra_ctrl(id_solicitud)
    estatus_actual = str(cab.get("estatus") or "").strip().lower()
    tipo_formulario = str(cab.get("tipo_formulario") or "").strip().upper()

    c1, c2, c3, c4 = st.columns([2, 2, 2, 4])

    with c1:
        # Materia Prima (Inventario) ya no se envía de un solo golpe — se
        # va enviando línea por línea desde el detalle de abajo (ver
        # _mostrar_detalle_mp_inventario), así que este botón no aplica ahí.
        if tipo_formulario == "MP_INV":
            st.button(
                "enviar solicitud", use_container_width=True, disabled=True,
                key=f"btn_enviar_sol_compra_{id_solicitud}",
                help="Materia Prima (Inventario) se envía línea por línea desde el detalle de abajo.",
            )
        elif st.button(
            "enviar solicitud",
            use_container_width=True,
            disabled=(estatus_actual != "captura"),
            key=f"btn_enviar_sol_compra_{id_solicitud}",
        ):
            token = st.session_state.get("microsoft_token")
            ok, mensaje = enviar_solicitud_compra_ctrl(id_solicitud, token=token)

            if ok:
                st.success(mensaje)
                st.rerun()
            else:
                st.error(mensaje)

    with c2:
        if st.button(
            "eliminar solicitud",
            use_container_width=True,
            disabled=(estatus_actual != "captura"),
            key=f"btn_eliminar_sol_compra_{id_solicitud}",
        ):
            ok, mensaje = eliminar_solicitud_compra_ctrl(id_solicitud)

            if ok:
                st.success(mensaje)
                st.rerun()
            else:
                st.error(mensaje)

    with c3:
        st.caption(f"estatus actual: {cab.get('estatus', '')}")

    st.markdown("#### cabecera general")
    g1, g2, g3 = st.columns(3)

    with g1:
        st.text_input("id solicitud", value=str(cab.get("id_solicitud_compra") or ""), disabled=True)
        st.text_input("tipo de compra", value=str(cab.get("tipo_compra") or ""), disabled=True)
        if cab.get("subtipo"):
            st.text_input("subtipo", value=str(cab.get("subtipo") or ""), disabled=True)

    with g2:
        st.text_input("fecha solicitud", value=str(cab.get("fecha_solicitud") or ""), disabled=True)
        st.text_input("solicitante", value=str(cab.get("solicitante") or ""), disabled=True)

    with g3:
        st.text_input("estatus", value=str(cab.get("estatus") or ""), disabled=True)
        st.text_area(
            "observaciones generales",
            value=str(cab.get("observaciones_generales") or ""),
            disabled=True,
            height=90,
        )

    st.divider()

    if tipo_formulario == "MP":
        st.markdown("#### detalle de materias primas")
        _mostrar_detalle_materias_primas(id_solicitud)
    elif tipo_formulario == "MP_INV":
        col_h1, col_h2 = st.columns([4, 1])
        with col_h1:
            st.markdown("#### detalle de materia prima (inventario)")
        with col_h2:
            if st.button(
                "📊 ver flujo", use_container_width=True,
                key=f"btn_ver_flujo_mp_inv_{id_solicitud}",
            ):
                _mostrar_dialog_flujo_mp_inv()
        _mostrar_detalle_mp_inventario(id_solicitud, editable=(estatus_actual == "captura"))
        _mostrar_accion_generar_sae(cab)
    elif tipo_formulario == "DINAMICO":
        _mostrar_detalle_dinamico(id_solicitud)
    else:
        _mostrar_detalle_estandar(id_solicitud)