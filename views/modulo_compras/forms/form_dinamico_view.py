import uuid
from datetime import date, datetime

import pandas as pd
import streamlit as st
from st_aggrid import AgGrid, DataReturnMode, GridOptionsBuilder, JsCode

from controllers.compras_tipos_campos_controller import (
    obtener_campos_tipo_ctrl, obtener_catalogo_sae_ctrl, parsear_formula_calculado_ctrl,
)
from controllers.compras_solicitudes_dinamico_controller import crear_solicitud_dinamica_ctrl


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


def _opciones_catalogo_sae(campo: dict) -> list[str]:
    """"clave - nombre" por cada fila del catálogo SAE (proveedores o
    productos) configurado en `campo['opciones']` — mismo formato que ya
    usan los demás formularios de Compras para catálogos SAE."""
    catalogo = str(campo.get("opciones") or "").strip().lower()
    try:
        filas = obtener_catalogo_sae_ctrl(catalogo) or []
    except Exception:
        filas = []
    opciones = []
    vistos = set()
    for r in filas:
        valor = f"{r.get('clave', '')} - {r.get('nombre', '')}".strip(" -")
        if valor and valor not in vistos:
            vistos.add(valor)
            opciones.append(valor)
    return opciones


def _render_campo(campo: dict, key: str, valor_actual=None):
    etiqueta = campo["nombre_campo"] + (" *" if campo["requerido"] else "")
    tipo_dato = campo["tipo_dato"]

    if tipo_dato == "numero":
        return st.number_input(etiqueta, value=float(valor_actual) if valor_actual not in (None, "") else 0.0, key=key)
    if tipo_dato == "fecha":
        return st.date_input(etiqueta, value=valor_actual or date.today(), key=key)
    if tipo_dato == "texto_largo":
        return st.text_area(etiqueta, value=str(valor_actual or ""), key=key)
    if tipo_dato == "seleccion":
        opciones = [o.strip() for o in str(campo.get("opciones") or "").splitlines() if o.strip()]
        opciones_con_vacio = [""] + opciones
        indice = opciones_con_vacio.index(valor_actual) if valor_actual in opciones_con_vacio else 0
        return st.selectbox(etiqueta, options=opciones_con_vacio, index=indice, key=key)
    if tipo_dato == "catalogo_sae":
        opciones_con_vacio = [""] + _opciones_catalogo_sae(campo)
        indice = opciones_con_vacio.index(valor_actual) if valor_actual in opciones_con_vacio else 0
        return st.selectbox(etiqueta, options=opciones_con_vacio, index=indice, key=key)
    return st.text_input(etiqueta, value=str(valor_actual or ""), key=key)


def _fila_vacia(campos_det: list[dict]) -> dict:
    def _valor_default(tipo_dato: str):
        if tipo_dato == "numero":
            return 0.0
        if tipo_dato in ("fecha", "calculado"):
            return None
        return ""
    return {c["clave_campo"]: _valor_default(c["tipo_dato"]) for c in campos_det}


def _nueva_fila_con_id(campos_det: list[dict]) -> dict:
    fila = _fila_vacia(campos_det)
    fila["_fila_id"] = uuid.uuid4().hex[:8]
    return fila


def _a_fecha(valor) -> date | None:
    """date de Python tal cual (cabecera, via st.date_input) o una cadena
    "DD/MM/AAAA" (detalle, el grid regresa texto plano para las celdas de
    fecha — probamos el editor de calendario nativo de AgGrid y en esta
    versión borra el valor en vez de guardarlo, así que se quedó en texto)
    -> date. None si no se puede interpretar."""
    if isinstance(valor, date):
        return valor
    try:
        return datetime.strptime(str(valor).strip(), "%d/%m/%Y").date()
    except (TypeError, ValueError):
        return None


def _calcular_formula(operacion: str, valor_a, valor_b, es_fecha: bool = False):
    """Aplica la operación de un campo "calculado" — con fechas siempre
    resta en días (A − B), con números respeta +/−/×/÷ (división entre 0
    regresa None en vez de tronar). `es_fecha` viene del tipo_dato
    configurado, no se adivina por el tipo de Python del valor: el grid de
    detalle regresa las fechas como texto ("DD/MM/AAAA"), no como objetos
    date."""
    if valor_a in (None, "") or valor_b in (None, ""):
        return None
    if es_fecha:
        da, db = _a_fecha(valor_a), _a_fecha(valor_b)
        return (da - db).days if da is not None and db is not None else None
    try:
        a = float(valor_a)
        b = float(valor_b)
    except (TypeError, ValueError):
        return None
    if operacion == "+":
        return a + b
    if operacion == "-":
        return a - b
    if operacion == "*":
        return a * b
    if operacion == "/":
        return (a / b) if b else None
    return None


def _valuegetter_calculado_js(campo: dict, campos_por_clave: dict) -> str | None:
    """JS que AgGrid ejecuta en el navegador para mostrar el valor de un
    campo "calculado" en vivo dentro del mismo renglón, sin ida y vuelta a
    Python — mismo patrón ya usado para columnas derivadas en
    tab_solicitudes_pendientes_view.py / tab_demanda_forecast_view.py.
    clave_a/clave_b salen de generar_clave_campo (solo [a-z0-9_]), no hay
    riesgo de inyectar JS al interpolarlas aquí."""
    formula = parsear_formula_calculado_ctrl(campo.get("opciones"))
    if not formula:
        return None
    clave_a, operacion, clave_b = formula
    tipo_a = (campos_por_clave.get(clave_a) or {}).get("tipo_dato")
    if tipo_a == "fecha":
        # "DD/MM/AAAA" — new Date(string) de JS no la interpreta bien
        # (solo confía en ISO o MM/DD/AAAA), se parsea a mano.
        return f"""
        function(params) {{
            function parseFecha(s) {{
                if (!s) return null;
                var p = String(s).split('/');
                if (p.length !== 3) return null;
                var d = parseInt(p[0], 10), m = parseInt(p[1], 10), y = parseInt(p[2], 10);
                if (!d || !m || !y) return null;
                var dt = new Date(y, m - 1, d);
                return isNaN(dt.getTime()) ? null : dt;
            }}
            var da = parseFecha(params.data['{clave_a}']);
            var db = parseFecha(params.data['{clave_b}']);
            if (!da || !db) return null;
            return Math.round((da - db) / 86400000);
        }}
        """
    if operacion == "/":
        cuerpo = "return b ? Math.round((a / b) * 100) / 100 : null;"
    else:
        cuerpo = f"return Math.round((a {operacion} b) * 100) / 100;"
    return f"""
    function(params) {{
        var a = Number(params.data['{clave_a}']) || 0;
        var b = Number(params.data['{clave_b}']) || 0;
        {cuerpo}
    }}
    """


def _normalizar_valor_fecha(valor):
    """El grid de detalle regresa las fechas como texto "DD/MM/AAAA" — al
    guardar se convierten a un date real (así el bloque de guardado, que
    ya sabe serializar cualquier `date` a ISO, lo hace sin más casos
    especiales). Vacío o no interpretable -> None, nunca se manda la
    cadena cruda a la base de datos."""
    return _a_fecha(valor)


def _recalcular_calculados_detalle(df: pd.DataFrame, campos_det: list[dict]) -> pd.DataFrame:
    """Resuelve el valor real de los campos "calculado" a partir de los
    demás valores del renglón — se usa solo al guardar: en pantalla, el
    grid ya muestra el resultado en vivo vía valueGetter (JS), por lo que
    aquí no hace falta recalcular en cada render."""
    campos_por_clave = {c["clave_campo"]: c for c in campos_det}
    df = df.copy()
    for campo in campos_det:
        if campo["tipo_dato"] == "fecha" and campo["clave_campo"] in df.columns:
            df[campo["clave_campo"]] = df[campo["clave_campo"]].map(_normalizar_valor_fecha)
        if campo["tipo_dato"] != "calculado":
            continue
        clave = campo["clave_campo"]
        formula = parsear_formula_calculado_ctrl(campo.get("opciones"))
        if not formula or df.empty or formula[0] not in df.columns or formula[2] not in df.columns:
            df[clave] = None
            continue
        clave_a, operacion, clave_b = formula
        es_fecha = (campos_por_clave.get(clave_a) or {}).get("tipo_dato") == "fecha"
        valores = [
            _calcular_formula(operacion, fila.get(clave_a), fila.get(clave_b), es_fecha)
            for fila in df.to_dict("records")
        ]
        df[clave] = pd.to_numeric(pd.Series(valores, index=df.index), errors="coerce")
    return df


def mostrar_formulario_compra_dinamico(id_tipo_compra: int, id_subtipo: int | None = None):
    campos_cab = obtener_campos_tipo_ctrl(id_tipo_compra, "cabecera")
    campos_det = obtener_campos_tipo_ctrl(id_tipo_compra, "detalle")

    nonce_key = f"sdin_editor_nonce_{id_tipo_compra}"
    if nonce_key not in st.session_state:
        st.session_state[nonce_key] = 0

    detalle_key = f"sdin_detalle_{id_tipo_compra}_{st.session_state[nonce_key]}"
    version_key = f"sdin_detalle_version_{id_tipo_compra}_{st.session_state[nonce_key]}"
    if version_key not in st.session_state:
        st.session_state[version_key] = 0

    claves_actuales = [c["clave_campo"] for c in campos_det]
    df_guardado = st.session_state.get(detalle_key)
    claves_guardadas = (
        [c for c in df_guardado.columns if c != "_fila_id"] if isinstance(df_guardado, pd.DataFrame) else None
    )
    # si Configuración → Formularios Dinámicos agregó/quitó/reordenó campos
    # desde la última vez que se abrió este formulario en esta sesión, las
    # columnas guardadas ya no coinciden con las actuales — se reconstruye
    # conservando lo capturado en los campos que sigan existiendo (por
    # clave_campo), en vez de quedarse con el esquema viejo para siempre.
    if df_guardado is None or claves_guardadas != claves_actuales:
        if isinstance(df_guardado, pd.DataFrame) and not df_guardado.empty and campos_det:
            filas_reconciliadas = []
            for _, fila_vieja in df_guardado.iterrows():
                fila_nueva = _fila_vacia(campos_det)
                for clave in claves_actuales:
                    if clave in fila_vieja.index:
                        fila_nueva[clave] = fila_vieja[clave]
                fila_nueva["_fila_id"] = fila_vieja.get("_fila_id") or uuid.uuid4().hex[:8]
                filas_reconciliadas.append(fila_nueva)
            st.session_state[detalle_key] = pd.DataFrame(filas_reconciliadas)
        else:
            st.session_state[detalle_key] = (
                pd.DataFrame([_nueva_fila_con_id(campos_det)]) if campos_det else pd.DataFrame()
            )
        st.session_state[version_key] += 1

    st.markdown("#### cabecera")
    fecha_solicitud = st.date_input("fecha de solicitud", value=date.today(), key=f"sdin_fecha_{id_tipo_compra}")
    observaciones_generales = st.text_area(
        "observaciones generales", key=f"sdin_obs_{id_tipo_compra}",
    )

    valores_cabecera = {}
    if campos_cab:
        campos_cab_normales = [c for c in campos_cab if c["tipo_dato"] != "calculado"]
        campos_cab_calculados = [c for c in campos_cab if c["tipo_dato"] == "calculado"]

        cols = st.columns(2)
        for i, campo in enumerate(campos_cab_normales):
            with cols[i % 2]:
                valores_cabecera[campo["clave_campo"]] = _render_campo(
                    campo, key=f"sdin_cab_{id_tipo_compra}_{campo['clave_campo']}",
                )

        # los campos calculados se resuelven en una segunda pasada, ya que
        # dependen de los valores que el usuario acaba de capturar arriba.
        if campos_cab_calculados:
            campos_cab_por_clave = {c["clave_campo"]: c for c in campos_cab}
            cols_calc = st.columns(2)
            for i, campo in enumerate(campos_cab_calculados):
                formula = parsear_formula_calculado_ctrl(campo.get("opciones"))
                valor_calculado = None
                if formula:
                    clave_a, operacion, clave_b = formula
                    es_fecha = (campos_cab_por_clave.get(clave_a) or {}).get("tipo_dato") == "fecha"
                    valor_calculado = _calcular_formula(
                        operacion, valores_cabecera.get(clave_a), valores_cabecera.get(clave_b), es_fecha,
                    )
                valores_cabecera[campo["clave_campo"]] = valor_calculado
                with cols_calc[i % 2]:
                    st.text_input(
                        campo["nombre_campo"],
                        value="" if valor_calculado is None else str(valor_calculado),
                        disabled=True,
                        key=f"sdin_cab_calc_{id_tipo_compra}_{campo['clave_campo']}",
                    )
    else:
        st.caption("este tipo de compra no tiene campos de cabecera configurados.")

    if campos_det:
        st.markdown("#### detalle")
        campos_por_clave = {c["clave_campo"]: c for c in campos_det}

        gb = GridOptionsBuilder.from_dataframe(st.session_state[detalle_key])
        gb.configure_default_column(editable=False, resizable=True)
        gb.configure_column("_fila_id", hide=True)
        gb.configure_selection(selection_mode="multiple", use_checkbox=True, header_checkbox=True)

        for campo in campos_det:
            clave = campo["clave_campo"]
            etiqueta = campo["nombre_campo"] + (" *" if campo["requerido"] else "")
            tipo_dato = campo["tipo_dato"]
            if tipo_dato == "numero":
                gb.configure_column(
                    clave, headerName=etiqueta, editable=True,
                    type=["numericColumn"], cellEditor="agNumberCellEditor",
                )
            elif tipo_dato == "fecha":
                gb.configure_column(clave, headerName=f"{etiqueta} (DD/MM/AAAA)", editable=True)
            elif tipo_dato == "seleccion":
                opciones = [o.strip() for o in str(campo.get("opciones") or "").splitlines() if o.strip()]
                gb.configure_column(
                    clave, headerName=etiqueta, editable=True,
                    cellEditor="agSelectCellEditor", cellEditorParams={"values": [""] + opciones},
                )
            elif tipo_dato == "catalogo_sae":
                gb.configure_column(
                    clave, headerName=etiqueta, editable=True,
                    cellEditor="agSelectCellEditor",
                    cellEditorParams={"values": [""] + _opciones_catalogo_sae(campo)},
                )
            elif tipo_dato == "calculado":
                js = _valuegetter_calculado_js(campo, campos_por_clave)
                gb.configure_column(
                    clave, headerName=etiqueta, editable=False, type=["numericColumn"],
                    valueGetter=JsCode(js) if js else None,
                    cellStyle=JsCode("function(p){return {backgroundColor:'#f0f0f0', color:'#555'};}"),
                )
            else:
                gb.configure_column(clave, headerName=etiqueta, editable=True)

        grid_key = f"sdin_grid_{id_tipo_compra}_{st.session_state[nonce_key]}_{st.session_state[version_key]}"
        grid_resp = AgGrid(
            st.session_state[detalle_key],
            gridOptions=gb.build(),
            update_on=[("cellValueChanged", 600)],
            data_return_mode=DataReturnMode.AS_INPUT,
            fit_columns_on_grid_load=False,
            allow_unsafe_jscode=True,
            height=min(56 + len(st.session_state[detalle_key]) * 35, 420),
            key=grid_key,
        )
        df_detalle = pd.DataFrame(grid_resp.get("data", []))
        if not df_detalle.empty:
            st.session_state[detalle_key] = df_detalle

        col_add, col_del, _ = st.columns([1, 1, 3])
        with col_add:
            if st.button("➕ agregar renglón", key=f"sdin_add_{id_tipo_compra}"):
                st.session_state[detalle_key] = pd.concat(
                    [st.session_state[detalle_key], pd.DataFrame([_nueva_fila_con_id(campos_det)])],
                    ignore_index=True,
                )
                st.session_state[version_key] += 1
                st.rerun()
        with col_del:
            seleccionadas = grid_resp.get("selected_rows")
            ids_marcados = (
                set(seleccionadas["_fila_id"]) if isinstance(seleccionadas, pd.DataFrame) and not seleccionadas.empty else set()
            )
            if st.button("🗑️ eliminar seleccionado(s)", key=f"sdin_del_{id_tipo_compra}", disabled=not ids_marcados):
                st.session_state[detalle_key] = st.session_state[detalle_key][
                    ~st.session_state[detalle_key]["_fila_id"].isin(ids_marcados)
                ].reset_index(drop=True)
                st.session_state[version_key] += 1
                st.rerun()
    else:
        st.caption("este tipo de compra no tiene campos de detalle configurados.")

    if st.button("guardar solicitud", type="primary", key=f"sdin_btn_guardar_{id_tipo_compra}"):
        df_detalle_crudo = st.session_state.get(detalle_key, pd.DataFrame()) if campos_det else pd.DataFrame()
        errores_fecha = []
        for campo in campos_det:
            clave = campo["clave_campo"]
            if campo["tipo_dato"] != "fecha" or clave not in df_detalle_crudo.columns:
                continue
            for i, valor in enumerate(df_detalle_crudo[clave], start=1):
                texto = str(valor or "").strip()
                if texto and _a_fecha(texto) is None:
                    errores_fecha.append(
                        f"renglón {i}, \"{campo['nombre_campo']}\": \"{texto}\" no es una fecha válida (usa DD/MM/AAAA)."
                    )

        if errores_fecha:
            for e in errores_fecha:
                st.error(e)
            st.stop()

        df_detalle_guardar = pd.DataFrame()
        if campos_det:
            df_detalle_guardar = _recalcular_calculados_detalle(
                df_detalle_crudo, campos_det,
            ).drop(columns=["_fila_id"], errors="ignore")
        renglones = [
            {k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in row.items()}
            for row in df_detalle_guardar.to_dict("records")
        ] if not df_detalle_guardar.empty else []
        valores_cabecera_serial = {
            k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in valores_cabecera.items()
        }
        ok, mensaje = crear_solicitud_dinamica_ctrl(
            id_tipo_compra=id_tipo_compra,
            fecha_solicitud=fecha_solicitud,
            solicitante=_get_solicitante_actual(),
            observaciones_generales=observaciones_generales,
            valores_cabecera=valores_cabecera_serial,
            renglones=renglones,
            id_subtipo=id_subtipo,
        )
        if ok:
            st.success(mensaje)
            st.session_state[nonce_key] += 1
            st.rerun()
        else:
            st.error(mensaje)
