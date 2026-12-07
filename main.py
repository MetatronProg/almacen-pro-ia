#Parte 1 Importaciones, rutas de almacenamiento Android y persistencia
import json
import importlib
import os
import shutil
import threading
import flet as ft
from pydantic import BaseModel

try:
    genai = importlib.import_module("google.genai")
    types = importlib.import_module("google.genai.types")
except ImportError:
    genai = None
    types = None

DIR_DATOS = os.getenv("FLET_APP_STORAGE_DATA", ".")
ARCHIVO_DATOS = os.path.join(DIR_DATOS, "inventario_almacen.json")
ARCHIVO_CONFIG = os.path.join(DIR_DATOS, "config_ia.json")
CARPETA_IMAGENES = os.path.join(DIR_DATOS, "imagenes_almacen")

os.makedirs(CARPETA_IMAGENES, exist_ok=True)

CATEGORIAS_BASE = {
    "Neumática y Fluidos": ["Cilindros", "Válvulas neumáticas", "Mangueras"],
    "Sensores y Cableado": ["Sensores", "Cable de sensor", "Conectores para cable"],
    "Control y Potencia": ["Módulos de potencia", "Variadores", "Tarjetas de regulación", "Escalas lineales", "Encoders"],
    "Herramientas y Consumibles": ["Herramientas", "Brocas", "Lijas"],
}

class ResultadoBusquedaIA(BaseModel):
    codigos_coincidentes: list[str]
    explicacion: str

def cargar_api_key():
    if os.path.exists(ARCHIVO_CONFIG):
        try:
            with open(ARCHIVO_CONFIG, "r", encoding="utf-8") as f:
                return json.load(f).get("api_key", "")
        except Exception:
            pass
    return os.environ.get("GEMINI_API_KEY", "")

def guardar_api_key(clave):
    with open(ARCHIVO_CONFIG, "w", encoding="utf-8") as f:
        json.dump({"api_key": clave.strip()}, f, indent=4)

def cargar_datos():
    if os.path.exists(ARCHIVO_DATOS):
        try:
            with open(ARCHIVO_DATOS, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {
        "categorias": CATEGORIAS_BASE,
        "componentes": [
            {
                "codigo": "SMC-CDJ2B16-50",
                "nombre": "Cilindro Neumático Doble Efecto",
                "familia": "Neumática y Fluidos",
                "subcategoria": "Cilindros",
                "localizacion": "Pasillo A - Rack 3 - Nivel 2",
                "stock": 4,
                "stock_minimo": 2,
                "palabras_clave": "piston, aire, actuador, 16mm, smc",
                "comentarios": "Se usa en la estación 4 de prensado y alimentador de línea 2.",
                "imagen": ""
            }
        ]
    }

def guardar_datos(datos):
    with open(ARCHIVO_DATOS, "w", encoding="utf-8") as f:
        json.dump(datos, f, indent=4, ensure_ascii=False)
#Parte 2 
def main(page: ft.Page):
    page.title = "Almacén Pro + IA"
    page.theme_mode = ft.ThemeMode.LIGHT
    page.padding = 10

    datos = cargar_datos()
    filtro_subcategoria = None
    codigos_filtrados_ia = None
    ruta_imagen_temporal = ""
    indice_edicion = None

    def mostrar_aviso(mensaje, color=ft.Colors.BLUE_700):
        page.snack_bar = ft.SnackBar(ft.Text(mensaje, color=ft.Colors.WHITE), bgcolor=color)
        page.snack_bar.open = True
        page.update()

    txt_busqueda = ft.TextField(
        hint_text="Código, ubicación o pregunta para IA...",
        prefix_icon=ft.Icons.SEARCH,
        expand=True,
        border_radius=10,
        text_size=14,
        on_change=lambda e: limpiar_filtro_ia_y_actualizar()
    )

    txt_respuesta_ia = ft.Text("", expand=True, size=12, color=ft.Colors.INDIGO_900)
    banner_ia = ft.Container(
        visible=False,
        bgcolor=ft.Colors.INDIGO_50,
        border=ft.Border.all(1, ft.Colors.INDIGO_200),
        padding=8,
        border_radius=8,
        content=ft.Row([
            ft.Icon(ft.Icons.AUTO_AWESOME, color=ft.Colors.INDIGO_700, size=18),
            txt_respuesta_ia,
            ft.IconButton(ft.Icons.CLOSE, icon_size=18, on_click=lambda e: limpiar_filtro_ia_y_actualizar(limpiar_texto=True))
        ])
    )

    lbl_filtro_activo = ft.Text("Mostrando: Todo el inventario", weight=ft.FontWeight.BOLD, size=13, color=ft.Colors.BLUE_700)
    lista_componentes = ft.ListView(spacing=12, expand=True, padding=ft.Padding.only(bottom=70))

    def limpiar_filtro_ia_y_actualizar(limpiar_texto=False):
        nonlocal codigos_filtrados_ia
        codigos_filtrados_ia = None
        banner_ia.visible = False
        if limpiar_texto:
            txt_busqueda.value = ""
        actualizar_lista()

    def buscar_con_ia(e):
        consulta = txt_busqueda.value.strip()
        if not consulta:
            mostrar_aviso("Escribe qué buscas o en qué máquina se usa.", ft.Colors.ORANGE_700)
            return

        if genai is None:
            mostrar_aviso("Falta la dependencia google-genai. Instálala para usar la búsqueda IA.", ft.Colors.RED_700)
            return

        api_key = cargar_api_key()
        if not api_key:
            abrir_modal_api(None)
            mostrar_aviso("Configura primero tu API Key de Gemini.", ft.Colors.RED_700)
            return

        btn_ia.disabled = True
        btn_ia.content = ft.Text("...")
        page.update()

        def tarea_ia():
            nonlocal codigos_filtrados_ia
            try:
                resumen_inventario = [
                    {
                        "codigo": c["codigo"],
                        "nombre": c["nombre"],
                        "subcategoria": c["subcategoria"],
                        "localizacion": c.get("localizacion", ""),
                        "palabras_clave": c.get("palabras_clave", ""),
                        "comentarios": c.get("comentarios", "")
                    }
                    for c in datos["componentes"]
                ]
                prompt = (
                    "Eres un asistente de almacén industrial. Analiza la consulta y devuelve "
                    "los códigos exactos del inventario que coincidan o sirvan para la tarea. "
                    f"\nConsulta: '{consulta}'\nInventario: {json.dumps(resumen_inventario, ensure_ascii=False)}"
                )
                client = genai.Client(api_key=api_key)
                response = client.models.generate_content(
                    model="gemini-2.5-flash",
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        response_json_schema=ResultadoBusquedaIA.model_json_schema(),
                        temperature=0.2
                    )
                )
                resultado = ResultadoBusquedaIA.model_validate_json(response.text)
                codigos_filtrados_ia = [c.lower() for c in resultado.codigos_coincidentes]
                txt_respuesta_ia.value = f"IA: {resultado.explicacion}"
                banner_ia.visible = True
            except Exception as ex:
                mostrar_aviso(f"Error IA: {str(ex)}", ft.Colors.RED_700)
            finally:
                btn_ia.disabled = False
                btn_ia.content = ft.Text("IA ✨")
                actualizar_lista()

        threading.Thread(target=tarea_ia, daemon=True).start()

    btn_ia = ft.Button(
        content=ft.Text("IA ✨"),
        bgcolor=ft.Colors.INDIGO_600,
        color=ft.Colors.WHITE,
        on_click=buscar_con_ia
    )
  #Parte 3 Tarjetas adaptadas a celular y menú lateral desplegable (NavigationDrawer)
    def eliminar_componente(idx):
        datos["componentes"].pop(idx)
        guardar_datos(datos)
        actualizar_lista()
        mostrar_aviso("Componente eliminado.", ft.Colors.GREY_800)

    def crear_tarjeta(comp, idx):
        stock = int(comp.get("stock", 0))
        minimo = int(comp.get("stock_minimo", 1))
        stock_bajo = stock <= minimo

        tiene_img = comp.get("imagen") and os.path.exists(comp["imagen"])
        img_widget = ft.Image(
            src=comp["imagen"] if tiene_img else "https://placeholder.com",
            height=140,
            fit=ft.BoxFit.COVER,
            border_radius=8
        )

        return ft.Card(
            elevation=2,
            content=ft.Container(
                padding=12,
                content=ft.Column([
                    img_widget if tiene_img else ft.Container(),
                    ft.Row([
                        ft.Text(comp["codigo"], weight=ft.FontWeight.BOLD, size=15, color=ft.Colors.BLUE_900, expand=True),
                        ft.Container(
                            bgcolor=ft.Colors.RED_100 if stock_bajo else ft.Colors.GREEN_100,
                            padding=ft.Padding.symmetric(horizontal=10, vertical=4),
                            border_radius=12,
                            content=ft.Text(
                                f"Stock: {stock}",
                                size=12,
                                weight=ft.FontWeight.BOLD,
                                color=ft.Colors.RED_900 if stock_bajo else ft.Colors.GREEN_900
                            )
                        )
                    ]),
                    ft.Text(comp["nombre"], size=14, weight=ft.FontWeight.W_600),
                    ft.Container(
                        bgcolor=ft.Colors.AMBER_100,
                        padding=8,
                        border_radius=6,
                        content=ft.Row([
                            ft.Icon(ft.Icons.LOCATION_ON, size=18, color=ft.Colors.RED_700),
                            ft.Text(comp.get("localizacion", "Sin ubicación"), size=13, weight=ft.FontWeight.BOLD, expand=True)
                        ])
                    ),
                    ft.Text(f"📂 {comp['familia']} > {comp['subcategoria']}", size=12, color=ft.Colors.GREY_700),
                    ft.Container(
                        bgcolor=ft.Colors.BLUE_GREY_50,
                        padding=8,
                        border_radius=6,
                        content=ft.Text(
                            f"📝 {comp.get('comentarios', 'Sin comentarios')}",
                            size=12,
                            italic=True,
                            color=ft.Colors.BLUE_GREY_900
                        )
                    ),
                    ft.Row([
                        ft.Text(f"🏷️ {comp.get('palabras_clave', '')}", size=11, color=ft.Colors.GREY_600, expand=True),
                        ft.IconButton(ft.Icons.EDIT, icon_size=22, tooltip="Editar", on_click=lambda e, i=idx: abrir_modal_edicion(i)),
                        ft.IconButton(ft.Icons.DELETE_OUTLINE, icon_size=22, icon_color=ft.Colors.RED_600, tooltip="Eliminar", on_click=lambda e, i=idx: eliminar_componente(i))
                    ], alignment=ft.MainAxisAlignment.END)
                ], spacing=6)
            )
        )

    def actualizar_lista():
        termino = txt_busqueda.value.strip().lower()
        lista_componentes.controls.clear()
        for idx, comp in enumerate(datos["componentes"]):
            if codigos_filtrados_ia is not None:
                if comp["codigo"].lower() not in codigos_filtrados_ia:
                    continue
            else:
                if filtro_subcategoria and comp["subcategoria"] != filtro_subcategoria:
                    continue
                texto_completo = f"{comp['codigo']} {comp['nombre']} {comp.get('localizacion','')} {comp.get('palabras_clave','')} {comp.get('comentarios','')} {comp['subcategoria']}".lower()
                if termino and termino not in texto_completo:
                    continue
            lista_componentes.controls.append(crear_tarjeta(comp, idx))
        page.update()

    columna_menu = ft.Column(scroll=ft.ScrollMode.AUTO, spacing=4, expand=True)

    def seleccionar_filtro(subcat):
        nonlocal filtro_subcategoria, codigos_filtrados_ia
        codigos_filtrados_ia = None
        banner_ia.visible = False
        filtro_subcategoria = subcat
        lbl_filtro_activo.value = f"Mostrando: {subcat if subcat else 'Todo el inventario'}"
        drawer.open = False
        actualizar_lista()

    def construir_menu():
        columna_menu.controls.clear()
        columna_menu.controls.append(
            ft.Button("Ver Todo el Inventario", icon=ft.Icons.ALL_INBOX, width=250, on_click=lambda e: seleccionar_filtro(None))
        )
        for familia, subs in datos["categorias"].items():
            tiles = [
                ft.ListTile(
                    title=ft.Text(s, size=14),
                    on_click=lambda e, sub=s: seleccionar_filtro(sub)
                ) for s in subs
            ]
            columna_menu.controls.append(
                ft.ExpansionTile(title=ft.Text(familia, size=14, weight=ft.FontWeight.BOLD), controls=tiles)
            )
        page.update()
#Parte 4 Modales, respaldo en Google Drive / Descargas y arranque móvil
    in_codigo = ft.TextField(label="Número de Parte / Código*")
    in_nombre = ft.TextField(label="Nombre del Componente*")
    in_localizacion = ft.TextField(label="Localización (Ej: Pasillo B - Gaveta 12)*", prefix_icon=ft.Icons.LOCATION_ON)
    in_stock = ft.TextField(label="Stock actual", value="1", keyboard_type=ft.KeyboardType.NUMBER, expand=True)
    in_stock_min = ft.TextField(label="Stock mínimo", value="1", keyboard_type=ft.KeyboardType.NUMBER, expand=True)
    in_familia = ft.Dropdown(label="Familia", options=[ft.dropdown.Option(k) for k in datos["categorias"].keys()])
    in_subcat = ft.Dropdown(label="Subcategoría")
    in_nueva_familia = ft.TextField(label="O nueva familia (opcional)")
    in_nueva_subcat = ft.TextField(label="O nueva subcategoría (opcional)")
    in_tags = ft.TextField(label="Palabras clave (separadas por coma)")
    in_comentarios = ft.TextField(
        label="Comentarios / Notas (Ej: Se usa en máquina CNC-02)",
        multiline=True,
        min_lines=2,
        max_lines=4
    )
    lbl_img_estado = ft.Text("Ninguna imagen seleccionada", size=12)

    def al_cambiar_familia(e):
        fam = in_familia.value
        if fam in datos["categorias"]:
            in_subcat.options = [ft.dropdown.Option(s) for s in datos["categorias"][fam]]
            page.update()

    in_familia.on_change = al_cambiar_familia

    async def seleccionar_imagen_click(e):
        nonlocal ruta_imagen_temporal
        archivos = await ft.FilePicker().pick_files(allow_multiple=False, file_type=ft.FilePickerFileType.IMAGE)
        if archivos:
            origen = archivos[0].path
            destino = os.path.join(CARPETA_IMAGENES, os.path.basename(origen))
            if os.path.abspath(origen) != os.path.abspath(destino):
                shutil.copy(origen, destino)
            ruta_imagen_temporal = destino
            lbl_img_estado.value = f"Foto lista: {os.path.basename(origen)}"
            page.update()

    async def respaldar_click(e):
        drawer.open = False
        page.update()
        try:
            with open(ARCHIVO_DATOS, "rb") as f:
                contenido_bytes = f.read()
            ruta_guardada = await ft.FilePicker().save_file(
                file_name="respaldo_almacen_pro.json",
                src_bytes=contenido_bytes
            )
            if ruta_guardada:
                mostrar_aviso("Respaldo exportado con éxito.", ft.Colors.GREEN_700)
        except Exception as ex:
            mostrar_aviso(f"Error al respaldar: {ex}", ft.Colors.RED_700)

    def abrir_modal_nuevo(e):
        nonlocal indice_edicion, ruta_imagen_temporal
        indice_edicion = None
        ruta_imagen_temporal = ""
        dialogo_agregar.title.value = "Nuevo Componente"
        for campo in [in_codigo, in_nombre, in_localizacion, in_nueva_familia, in_nueva_subcat, in_tags, in_comentarios]:
            campo.value = ""
        in_stock.value = "1"
        in_stock_min.value = "1"
        lbl_img_estado.value = "Ninguna imagen seleccionada"
        dialogo_agregar.open = True
        page.update()

    def abrir_modal_edicion(idx):
        nonlocal indice_edicion, ruta_imagen_temporal
        indice_edicion = idx
        comp = datos["componentes"][idx]
        dialogo_agregar.title.value = f"Editar: {comp['codigo']}"
        in_codigo.value = comp["codigo"]
        in_nombre.value = comp["nombre"]
        in_localizacion.value = comp.get("localizacion", "")
        in_stock.value = str(comp.get("stock", 1))
        in_stock_min.value = str(comp.get("stock_minimo", 1))
        in_familia.value = comp["familia"]
        al_cambiar_familia(None)
        in_subcat.value = comp["subcategoria"]
        in_nueva_familia.value = ""
        in_nueva_subcat.value = ""
        in_tags.value = comp.get("palabras_clave", "")
        in_comentarios.value = comp.get("comentarios", "")
        ruta_imagen_temporal = comp.get("imagen", "")
        lbl_img_estado.value = f"Foto: {os.path.basename(ruta_imagen_temporal)}" if ruta_imagen_temporal else "Sin imagen"
        dialogo_agregar.open = True
        page.update()

    def guardar_componente(e):
        nonlocal ruta_imagen_temporal, indice_edicion
        fam = in_nueva_familia.value.strip() or in_familia.value
        sub = in_nueva_subcat.value.strip() or in_subcat.value
        if not in_codigo.value or not in_nombre.value or not fam or not sub:
            mostrar_aviso("Llena código, nombre, familia y subcategoría.", ft.Colors.RED_700)
            return

        if fam not in datos["categorias"]:
            datos["categorias"][fam] = []
        if sub not in datos["categorias"][fam]:
            datos["categorias"][fam].append(sub)

        registro = {
            "codigo": in_codigo.value.strip(),
            "nombre": in_nombre.value.strip(),
            "familia": fam,
            "subcategoria": sub,
            "localizacion": in_localizacion.value.strip() or "Sin localización",
            "stock": int(in_stock.value) if in_stock.value.isdigit() else 0,
            "stock_minimo": int(in_stock_min.value) if in_stock_min.value.isdigit() else 1,
            "palabras_clave": in_tags.value.strip(),
            "comentarios": in_comentarios.value.strip() or "Sin comentarios",
            "imagen": ruta_imagen_temporal
        }

        if indice_edicion is not None:
            datos["componentes"][indice_edicion] = registro
            mostrar_aviso("Componente actualizado.", ft.Colors.GREEN_700)
        else:
            datos["componentes"].append(registro)
            mostrar_aviso("Componente guardado.", ft.Colors.GREEN_700)

        guardar_datos(datos)
        in_familia.options = [ft.dropdown.Option(k) for k in datos["categorias"].keys()]
        dialogo_agregar.open = False
        construir_menu()
        actualizar_lista()

    dialogo_agregar = ft.AlertDialog(
        title=ft.Text("Nuevo Componente"),
        content=ft.Container(
            width=340,
            height=460,
            content=ft.Column([
                in_codigo, in_nombre, in_localizacion,
                ft.Row([in_stock, in_stock_min], spacing=10),
                in_familia, in_subcat, in_nueva_familia, in_nueva_subcat,
                in_tags, in_comentarios,
                ft.Button("Adjuntar Foto", icon=ft.Icons.IMAGE, on_click=seleccionar_imagen_click),
                lbl_img_estado
            ], scroll=ft.ScrollMode.AUTO)
        ),
        actions=[
            ft.TextButton("Cancelar", on_click=lambda _: setattr(dialogo_agregar, "open", False) or page.update()),
            ft.Button("Guardar", on_click=guardar_componente)
        ]
    )
    page.overlay.append(dialogo_agregar)

    in_api_key = ft.TextField(label="Pega tu Gemini API Key", password=True, can_reveal_password=True, value=cargar_api_key())

    def guardar_clave_modal(e):
        guardar_api_key(in_api_key.value)
        dialogo_api.open = False
        mostrar_aviso("API Key guardada.", ft.Colors.GREEN_700)

    dialogo_api = ft.AlertDialog(
        title=ft.Text("Configurar Gemini API Key"),
        content=ft.Container(width=320, content=in_api_key),
        actions=[
            ft.TextButton("Cerrar", on_click=lambda _: setattr(dialogo_api, "open", False) or page.update()),
            ft.Button("Guardar", on_click=guardar_clave_modal)
        ]
    )
    page.overlay.append(dialogo_api)

    def abrir_modal_api(e):
        drawer.open = False
        in_api_key.value = cargar_api_key()
        dialogo_api.open = True
        page.update()

    drawer = ft.NavigationDrawer(
        controls=[
            ft.Container(
                padding=15,
                height=650,
                content=ft.Column([
                    ft.Text("Categorías de Almacén", size=17, weight=ft.FontWeight.BOLD, color=ft.Colors.BLUE_900),
                    ft.Divider(),
                    columna_menu,
                    ft.Divider(),
                    ft.OutlinedButton("Configurar API Key IA", icon=ft.Icons.KEY, width=250, on_click=abrir_modal_api),
                    ft.OutlinedButton("Respaldar (Drive / Local)", icon=ft.Icons.CLOUD_UPLOAD, width=250, on_click=respaldar_click)
                ])
            )
        ]
    )
    page.drawer = drawer

    def abrir_menu(e):
        drawer.open = True
        page.update()

    page.appbar = ft.AppBar(
        leading=ft.IconButton(ft.Icons.MENU, on_click=abrir_menu),
        title=ft.Text("Almacén Pro + IA", size=18, weight=ft.FontWeight.BOLD),
        bgcolor=ft.Colors.BLUE_800,
        color=ft.Colors.WHITE
    )

    page.floating_action_button = ft.FloatingActionButton(
        icon=ft.Icons.ADD,
        bgcolor=ft.Colors.BLUE_700,
        on_click=abrir_modal_nuevo
    )

    construir_menu()
    actualizar_lista()

    page.add(
        ft.Column([
            ft.Row([txt_busqueda, btn_ia], spacing=6),
            banner_ia,
            lbl_filtro_activo,
            lista_componentes
        ], expand=True)
    )

ft.run(main)
