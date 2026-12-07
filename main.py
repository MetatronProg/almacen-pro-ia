##Parte 1 de 5: Importaciones, rutas y esquemas estructurados de IA
import asyncio
import json
import os
import shutil
import threading
import uuid
import certifi
import flet as ft
from google import genai
from google.genai import types
from pydantic import BaseModel

# Configurar certificados SSL para Android (Google GenAI)
os.environ["SSL_CERT_FILE"] = certifi.where()
os.environ["REQUESTS_CA_BUNDLE"] = certifi.where()

# Rutas de almacenamiento persistente
DATA_DIR = os.getenv("FLET_APP_STORAGE_DATA") or os.path.dirname(os.path.abspath(__file__))
os.makedirs(DATA_DIR, exist_ok=True)

IMG_DIR = os.path.join(DATA_DIR, "imagenes_almacen")
os.makedirs(IMG_DIR, exist_ok=True)

INVENTARIO_FILE = os.path.join(DATA_DIR, "inventario_almacen.json")
CONFIG_FILE = os.path.join(DATA_DIR, "config_almacen.json")

CATEGORIAS_BASE = [
    "Todas",
    "Neumática y fluidos",
    "Sensores y cableado",
    "Control y potencia",
    "Herramientas y consumibles",
]


class ResultadoBusquedaIA(BaseModel):
    ids_relevantes: list[str]
    explicacion: str


class ComponenteGeneradoIA(BaseModel):
    codigo: str
    nombre: str
    categoria: str
    ubicacion: str
    stock: int
    notas: str


class ListaComponentesIA(BaseModel):
    componentes: list[ComponenteGeneradoIA]


def cargar_config() -> dict:
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {"api_key": ""}


def guardar_config(config: dict):
    try:
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(config, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"Error guardando config: {e}")


def cargar_inventario() -> list[dict]:
    if os.path.exists(INVENTARIO_FILE):
        try:
            with open(INVENTARIO_FILE, "r", encoding="utf-8") as f:
                datos = json.load(f)
                if isinstance(datos, list):
                    return datos
        except Exception:
            pass
    return []


def guardar_inventario(inventario: list[dict]):
    try:
        tmp_file = INVENTARIO_FILE + ".tmp"
        with open(tmp_file, "w", encoding="utf-8") as f:
            json.dump(inventario, f, ensure_ascii=False, indent=2)
        os.replace(tmp_file, INVENTARIO_FILE)
    except Exception as e:
        print(f"Error guardando inventario: {e}")
##Parte 2 de 5: Funciones de Gemini IA (Búsqueda + Generación rápida) y Tarjetas
def consultar_gemini_ia(api_key: str, consulta: str, inventario: list[dict]) -> ResultadoBusquedaIA:
    client = genai.Client(api_key=api_key)
    resumen_inv = [
        {
            "id": it.get("id"),
            "codigo": it.get("codigo"),
            "nombre": it.get("nombre"),
            "categoria": it.get("categoria"),
            "ubicacion": it.get("ubicacion"),
            "notas": it.get("notas"),
        }
        for it in inventario
    ]
    prompt = (
        f"Consulta del técnico de almacén: '{consulta}'.\n"
        f"Inventario disponible (JSON): {json.dumps(resumen_inv, ensure_ascii=False)}\n"
        "Devuelve los IDs de los componentes que coincidan directa o funcionalmente con la necesidad "
        "y una breve explicación en español."
    )
    resp = client.models.generate_content(
        model="gemini-2.5-flash",
        contents=prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=ResultadoBusquedaIA,
            temperature=0.2,
        ),
    )
    return ResultadoBusquedaIA.model_validate_json(resp.text)


def generar_componentes_con_ia(api_key: str, instruccion: str) -> list[ComponenteGeneradoIA]:
    client = genai.Client(api_key=api_key)
    familias_validas = [c for c in CATEGORIAS_BASE if c != "Todas"]
    prompt = (
        "Eres un asistente experto en almacén industrial y mantenimiento.\n"
        f"Instrucción rápida del usuario: '{instruccion}'.\n"
        f"Familias/Categorías permitidas (DEBES elegir exactamente una de esta lista para cada item): {familias_validas}.\n"
        "Extrae uno o varios componentes mencionados en la instrucción.\n"
        "- codigo: número de parte, modelo o SKU (si no se indica, genera un código corto descriptivo).\n"
        "- nombre: nombre técnico claro del componente.\n"
        "- categoria: una de las familias permitidas según la naturaleza del componente.\n"
        "- ubicacion: ubicación física si se menciona, o cadena vacía ''.\n"
        "- stock: cantidad numérica entera (por defecto 1 si no se indica).\n"
        "- notas: palabras clave técnicas útiles para futuras búsquedas.\n"
    )
    resp = client.models.generate_content(
        model="gemini-2.5-flash",
        contents=prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=ListaComponentesIA,
            temperature=0.1,
        ),
    )
    resultado = ListaComponentesIA.model_validate_json(resp.text)
    return resultado.componentes


def crear_tarjeta_componente(it: dict, on_stock, on_editar, on_borrar) -> ft.Card:
    ruta_img = it.get("imagen", "")
    tiene_img = bool(ruta_img and os.path.exists(ruta_img))
    miniatura = (
        ft.Image(src=ruta_img, width=64, height=64, fit=ft.BoxFit.COVER, border_radius=8)
        if tiene_img
        else ft.Container(
            width=64,
            height=64,
            bgcolor=ft.Colors.BLUE_GREY_50,
            border_radius=8,
            alignment=ft.Alignment.CENTER,
            content=ft.Icon(ft.Icons.MEMORY, color=ft.Colors.BLUE_GREY_300),
        )
    )

    stock_actual = int(it.get("stock", 0))
    color_stock = ft.Colors.GREEN_700 if stock_actual > 0 else ft.Colors.RED_700

    return ft.Card(
        elevation=2,
        content=ft.Container(
            padding=ft.Padding.all(12),
            bgcolor=ft.Colors.WHITE,
            border_radius=12,
            content=ft.Column(
                spacing=8,
                controls=[
                    ft.Row(
                        spacing=12,
                        vertical_alignment=ft.CrossAxisAlignment.START,
                        controls=[
                            miniatura,
                            ft.Column(
                                expand=True,
                                spacing=3,
                                controls=[
                                    ft.Row(
                                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                        controls=[
                                            ft.Container(
                                                bgcolor=ft.Colors.BLUE_50,
                                                padding=ft.Padding.symmetric(horizontal=8, vertical=2),
                                                border_radius=6,
                                                content=ft.Text(
                                                    it.get("codigo", ""),
                                                    size=11,
                                                    weight=ft.FontWeight.BOLD,
                                                    color=ft.Colors.BLUE_800,
                                                ),
                                            ),
                                            ft.Text(
                                                it.get("categoria", ""),
                                                size=11,
                                                color=ft.Colors.GREY_600,
                                            ),
                                        ],
                                    ),
                                    ft.Text(
                                        it.get("nombre", ""),
                                        size=15,
                                        weight=ft.FontWeight.BOLD,
                                        color=ft.Colors.BLACK,
                                    ),
                                    ft.Row(
                                        spacing=4,
                                        controls=[
                                            ft.Icon(ft.Icons.PLACE, size=14, color=ft.Colors.RED_400),
                                            ft.Text(
                                                it.get("ubicacion") or "Sin ubicación",
                                                size=12,
                                                color=ft.Colors.GREY_700,
                                            ),
                                        ],
                                    ),
                                ],
                            ),
                        ],
                    ),
                    ft.Text(
                        it.get("notas", ""),
                        size=12,
                        color=ft.Colors.GREY_600,
                        visible=bool(it.get("notas")),
                    ),
                    ft.Divider(height=1),
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        controls=[
                            ft.Row(
                                spacing=4,
                                controls=[
                                    ft.IconButton(
                                        ft.Icons.REMOVE_CIRCLE_OUTLINE,
                                        icon_size=20,
                                        on_click=lambda e, iid=it["id"]: on_stock(iid, -1),
                                    ),
                                    ft.Text(
                                        f"Stock: {stock_actual}",
                                        weight=ft.FontWeight.BOLD,
                                        color=color_stock,
                                        size=13,
                                    ),
                                    ft.IconButton(
                                        ft.Icons.ADD_CIRCLE_OUTLINE,
                                        icon_size=20,
                                        on_click=lambda e, iid=it["id"]: on_stock(iid, 1),
                                    ),
                                ],
                            ),
                            ft.Row(
                                spacing=0,
                                controls=[
                                    ft.IconButton(
                                        ft.Icons.EDIT,
                                        icon_color=ft.Colors.BLUE_700,
                                        tooltip="Editar",
                                        on_click=lambda e, item=it: on_editar(item),
                                    ),
                                    ft.IconButton(
                                        ft.Icons.DELETE_OUTLINE,
                                        icon_color=ft.Colors.RED_600,
                                        tooltip="Eliminar",
                                        on_click=lambda e, iid=it["id"]: on_borrar(iid),
                                    ),
                                ],
                            ),
                        ],
                    ),
                ],
            ),
        ),
    )
##Parte 3 de 5: Clase AlmacenApp, controles y ventanas emergentes (incluyendo Modal Alta Rápida IA)
class AlmacenApp:
    def __init__(self, page: ft.Page):
        self.page = page
        self.config = cargar_config()
        self.inventario = cargar_inventario()
        self.categoria_actual = "Todas"
        self.texto_busqueda = ""
        self.ids_filtrados_ia = None
        self.ruta_imagen_temporal = ""
        self.id_en_edicion = None
        self.id_a_eliminar = None

        self.configurar_pagina()
        self.crear_controles()
        self.crear_modales()
        self.construir_interfaz()

    def configurar_pagina(self):
        self.page.title = "Almacén Pro IA"
        self.page.theme_mode = ft.ThemeMode.SYSTEM  # <--- Se adapta al sistema Android
        self.page.padding = 0

    def alternar_tema(self, e):
        if self.page.theme_mode == ft.ThemeMode.SYSTEM:
            self.page.theme_mode = ft.ThemeMode.DARK
            self.mostrar_mensaje("Modo Oscuro activado")
        elif self.page.theme_mode == ft.ThemeMode.DARK:
            self.page.theme_mode = ft.ThemeMode.LIGHT
            self.mostrar_mensaje("Modo Claro activado")
        else:
            self.page.theme_mode = ft.ThemeMode.SYSTEM
            self.mostrar_mensaje("Tema automático del sistema")
        self.page.update()

    def mostrar_mensaje(self, texto: str, color: str = ft.Colors.BLUE_GREY_800):
        sb = ft.SnackBar(
            content=ft.Text(texto, color=ft.Colors.WHITE),
            bgcolor=color,
            duration=3500,
        )
        self.page.overlay.append(sb)
        sb.open = True
        self.page.update()

    def crear_controles(self):
        self.file_picker = ft.FilePicker()
        self.drawer = ft.NavigationDrawer(
            controls=[],
            on_dismiss=self.cerrar_drawer,
        )
        self.drawer.open = False
        self.page.drawer = self.drawer

        self.txt_buscar = ft.TextField(
            hint_text="Buscar por código, nombre, ubicación...",
            prefix_icon=ft.Icons.SEARCH,
            border_radius=12,
            bgcolor=ft.Colors.WHITE,
            expand=True,
            dense=True,
            on_change=self.actualizar_busqueda_texto,
        )

        self.btn_ia = ft.IconButton(
            icon=ft.Icons.AUTO_AWESOME,
            tooltip="Buscar con Inteligencia Artificial",
            bgcolor=ft.Colors.INDIGO_600,
            icon_color=ft.Colors.WHITE,
            on_click=self.buscar_con_ia,
        )

        self.banner_ia = ft.Container(
            visible=False,
            bgcolor=ft.Colors.INDIGO_50,
            border=ft.Border.all(1, ft.Colors.INDIGO_200),
            border_radius=10,
            padding=ft.Padding.symmetric(horizontal=12, vertical=8),
            margin=ft.Margin.symmetric(horizontal=12, vertical=4),
        )

        self.lbl_contador = ft.Text(
            "0 componentes",
            size=13,
            weight=ft.FontWeight.W_500,
            color=ft.Colors.GREY_700,
        )

        self.lista_componentes = ft.ListView(
            expand=True,
            spacing=10,
            padding=ft.Padding.all(12),
        )

    def crear_modales(self):
        # 1. Modal API Key
        self.txt_api_key = ft.TextField(
            label="Google Gemini API Key",
            value=self.config.get("api_key", ""),
            password=True,
            can_reveal_password=True,
        )
        self.dlg_api = ft.AlertDialog(
            modal=True,
            title=ft.Text("Configurar Gemini IA"),
            content=ft.Column(
                tight=True,
                controls=[
                    ft.Text("Ingrese su clave de API de Google AI Studio:", size=13),
                    self.txt_api_key,
                ],
            ),
            actions=[
                ft.TextButton("Cancelar", on_click=self.cerrar_modal_api),
                ft.Button("Guardar", on_click=self.guardar_api),
            ],
        )

        # 2. Modal Agregar / Editar Componente (con vigilancia de duplicados)
        self.txt_codigo = ft.TextField(
            label="Código / Número de parte *",
            dense=True,
            on_change=self.verificar_codigo_duplicado,
        )
        self.contenedor_codigo = ft.Container(
            content=self.txt_codigo,
            offset=ft.Offset(0, 0),
            animate_offset=ft.Animation(60, ft.AnimationCurve.EASE_IN_OUT),
        )
        self.txt_nombre = ft.TextField(label="Nombre del componente *", dense=True)
        self.dd_categoria = ft.Dropdown(
            label="Categoría",
            dense=True,
            options=[ft.dropdown.Option(c) for c in CATEGORIAS_BASE if c != "Todas"],
            value=CATEGORIAS_BASE[1],
        )
        self.txt_ubicacion = ft.TextField(label="Ubicación (ej. Pasillo A, Caja 3)", dense=True)
        self.txt_stock = ft.TextField(
            label="Stock actual",
            value="1",
            keyboard_type=ft.KeyboardType.NUMBER,
            dense=True,
        )
        self.txt_notas = ft.TextField(
            label="Palabras clave / Notas técnicas",
            multiline=True,
            min_lines=2,
            max_lines=3,
            dense=True,
        )
        self.lbl_imagen_estado = ft.Text("Sin imagen seleccionada", size=12, color=ft.Colors.GREY_600)
        self.img_preview = ft.Image(
            src="", width=100, height=100, fit=ft.BoxFit.COVER, visible=False, border_radius=8
        )

        self.dlg_edicion = ft.AlertDialog(
            modal=True,
            title=ft.Text("Componente"),
            content=ft.Container(
                width=360,
                content=ft.Column(
                    scroll=ft.ScrollMode.AUTO,
                    tight=True,
                    spacing=10,
                    controls=[
                        self.contenedor_codigo,
                        self.txt_nombre,
                        self.dd_categoria,
                        self.txt_ubicacion,
                        self.txt_stock,
                        self.txt_notas,
                        ft.Row(
                            controls=[
                                ft.Button(
                                    "Foto / Galería",
                                    icon=ft.Icons.IMAGE,
                                    on_click=self.seleccionar_imagen,
                                ),
                                self.lbl_imagen_estado,
                            ],
                            wrap=True,
                        ),
                        self.img_preview,
                    ],
                ),
            ),
            actions=[
                ft.TextButton("Cancelar", on_click=self.cerrar_modal_edicion),
                ft.Button("Guardar", on_click=self.guardar_componente),
            ],
        )

        # 3. Modal Confirmar Eliminación
        self.dlg_borrar = ft.AlertDialog(
            modal=True,
            title=ft.Text("Eliminar componente"),
            content=ft.Text("¿Está seguro de que desea eliminar este componente del inventario?"),
            actions=[
                ft.TextButton("Cancelar", on_click=self.cerrar_modal_borrar),
                ft.Button(
                    "Eliminar",
                    bgcolor=ft.Colors.RED_700,
                    color=ft.Colors.WHITE,
                    on_click=self.confirmar_borrado,
                ),
            ],
        )

        # 4. Modal Alta Rápida con IA
        self.txt_prompt_ia = ft.TextField(
            label="Instrucción rápida",
            hint_text="Ej: Sensor inductivo Omron E2E-X5ME1, 3 pzas en gaveta 4",
            multiline=True,
            min_lines=3,
            max_lines=5,
        )
        self.progreso_creacion_ia = ft.Row(
            visible=False,
            controls=[
                ft.ProgressRing(width=18, height=18, stroke_width=2),
                ft.Text("Generando y clasificando...", size=13),
            ],
        )
        self.btn_generar_ia = ft.Button(
            "Crear y Guardar",
            icon=ft.Icons.AUTO_AWESOME,
            bgcolor=ft.Colors.INDIGO_600,
            color=ft.Colors.WHITE,
            on_click=self.ejecutar_creacion_ia,
        )
        self.dlg_rapido_ia = ft.AlertDialog(
            modal=True,
            title=ft.Text("Alta Rápida con IA"),
            content=ft.Container(
                width=360,
                content=ft.Column(
                    tight=True,
                    spacing=10,
                    controls=[
                        ft.Text(
                            "Describa uno o varios componentes con su número de parte. "
                            "La IA extraerá los datos y asignará su familia automáticamente:",
                            size=12,
                            color=ft.Colors.GREY_700,
                        ),
                        self.txt_prompt_ia,
                        self.progreso_creacion_ia,
                    ],
                ),
            ),
            actions=[
                ft.TextButton("Cancelar", on_click=self.cerrar_modal_rapido_ia),
                self.btn_generar_ia,
            ],
        )
##    
    def construir_drawer(self):
        items = [
            ft.Container(
                padding=ft.Padding.all(16),
                bgcolor=ft.Colors.BLUE_800,
                content=ft.Column(
                    controls=[
                        ft.Icon(ft.Icons.INVENTORY_2, color=ft.Colors.WHITE, size=32),
                        ft.Text("Almacén Pro IA", color=ft.Colors.WHITE, size=18, weight=ft.FontWeight.BOLD),
                        ft.Text("Categorías de inventario", color=ft.Colors.BLUE_100, size=12),
                    ],
                    spacing=4,
                ),
            ),
            ft.Divider(height=1),
        ]
        for cat in CATEGORIAS_BASE:
            seleccionada = cat == self.categoria_actual
            items.append(
                ft.ListTile(
                    leading=ft.Icon(
                        ft.Icons.FOLDER if cat != "Todas" else ft.Icons.ALL_INBOX,
                        color=ft.Colors.BLUE_700 if seleccionada else ft.Colors.GREY_600,
                    ),
                    title=ft.Text(
                        cat,
                        weight=ft.FontWeight.BOLD if seleccionada else ft.FontWeight.NORMAL,
                        color=ft.Colors.BLUE_800 if seleccionada else ft.Colors.BLACK,
                    ),
                    selected=seleccionada,
                    on_click=lambda e, c=cat: self.page.run_task(self.seleccionar_categoria, c),
                )
            )
        items.append(ft.Divider())
        items.append(
            ft.ListTile(
                leading=ft.Icon(ft.Icons.AUTO_AWESOME, color=ft.Colors.INDIGO_700),
                title=ft.Text("Alta rápida con IA"),
                on_click=self.abrir_modal_rapido_ia,
            )
        )
        items.append(
            ft.ListTile(
                leading=ft.Icon(ft.Icons.KEY, color=ft.Colors.AMBER_800),
                title=ft.Text("Configurar API Key Gemini"),
                on_click=self.abrir_modal_api,
            )
        )
        self.drawer.controls = items

    async def abrir_drawer(self, e):
        self.construir_drawer()
        await self.page.show_drawer()

    async def cerrar_drawer(self, e=None):
        await self.page.close_drawer()

    async def seleccionar_categoria(self, cat: str):
        self.categoria_actual = cat
        self.ids_filtrados_ia = None
        self.banner_ia.visible = False
        await self.cerrar_drawer()
        self.construir_drawer()
        self.renderizar_lista()

    # --- Eventos Modal API ---
    async def abrir_modal_api(self, e=None):
        await self.cerrar_drawer()
        self.txt_api_key.value = self.config.get("api_key", "")
        if self.dlg_api not in self.page.overlay:
            self.page.overlay.append(self.dlg_api)
        self.dlg_api.open = True
        self.page.update()

    def cerrar_modal_api(self, e=None):
        self.dlg_api.open = False
        self.page.update()

    def guardar_api(self, e):
        self.config["api_key"] = self.txt_api_key.value.strip()
        guardar_config(self.config)
        self.dlg_api.open = False
        self.page.update()
        self.mostrar_mensaje("API Key guardada correctamente", ft.Colors.GREEN_700)

    # --- Vigilancia de Números de Parte Repetidos ---
    def es_codigo_repetido(self, codigo: str, ignorar_id: str = None) -> dict | None:
        codigo_limpio = codigo.strip().lower()
        if not codigo_limpio:
            return None
        for item in self.inventario:
            if ignorar_id and item.get("id") == ignorar_id:
                continue
            if str(item.get("codigo", "")).strip().lower() == codigo_limpio:
                return item
        return None

    async def vibrar_campo_codigo(self):
        for dx in (-0.04, 0.04, -0.03, 0.03, -0.015, 0.015, 0):
            self.contenedor_codigo.offset = ft.Offset(dx, 0)
            self.page.update()
            await asyncio.sleep(0.05)

    def verificar_codigo_duplicado(self, e=None):
        repetido = self.es_codigo_repetido(self.txt_codigo.value, self.id_en_edicion)
        if repetido:
            self.txt_codigo.error_text = f"¡Número repetido! Ya existe en: {repetido.get('nombre', '')}"
            self.page.run_task(self.vibrar_campo_codigo)
        else:
            self.txt_codigo.error_text = None
        self.page.update()

    # --- Eventos Imagen y Modal Edición ---
    async def seleccionar_imagen(self, e):
        archivos = await self.file_picker.pick_files(
            allow_multiple=False,
            file_type=ft.FilePickerFileType.IMAGE,
        )
        if archivos and len(archivos) > 0 and archivos[0].path:
            origen = archivos[0].path
            ext = os.path.splitext(origen)[1] or ".jpg"
            destino = os.path.join(IMG_DIR, f"img_{uuid.uuid4().hex}{ext}")
            try:
                shutil.copy2(origen, destino)
                self.ruta_imagen_temporal = destino
                self.lbl_imagen_estado.value = f"Imagen cargada: {archivos[0].name}"
                self.lbl_imagen_estado.color = ft.Colors.GREEN_700
                self.img_preview.src = destino
                self.img_preview.visible = True
                self.page.update()
            except Exception as ex:
                self.mostrar_mensaje(f"Error al copiar imagen: {ex}", ft.Colors.RED_700)

    def abrir_modal_edicion(self, item: dict = None):
        self.txt_codigo.error_text = None
        self.contenedor_codigo.offset = ft.Offset(0, 0)

        if item:
            self.id_en_edicion = item.get("id")
            self.dlg_edicion.title = ft.Text("Editar Componente")
            self.txt_codigo.value = item.get("codigo", "")
            self.txt_nombre.value = item.get("nombre", "")
            self.dd_categoria.value = item.get("categoria", CATEGORIAS_BASE[1])
            self.txt_ubicacion.value = item.get("ubicacion", "")
            self.txt_stock.value = str(item.get("stock", 0))
            self.txt_notas.value = item.get("notas", "")
            self.ruta_imagen_temporal = item.get("imagen", "")
            if self.ruta_imagen_temporal and os.path.exists(self.ruta_imagen_temporal):
                self.lbl_imagen_estado.value = "Imagen actual cargada"
                self.lbl_imagen_estado.color = ft.Colors.GREEN_700
                self.img_preview.src = self.ruta_imagen_temporal
                self.img_preview.visible = True
            else:
                self.lbl_imagen_estado.value = "Sin imagen"
                self.lbl_imagen_estado.color = ft.Colors.GREY_600
                self.img_preview.visible = False
        else:
            self.id_en_edicion = None
            self.dlg_edicion.title = ft.Text("Nuevo Componente")
            self.txt_codigo.value = ""
            self.txt_nombre.value = ""
            self.dd_categoria.value = (
                self.categoria_actual if self.categoria_actual != "Todas" else CATEGORIAS_BASE[1]
            )
            self.txt_ubicacion.value = ""
            self.txt_stock.value = "1"
            self.txt_notas.value = ""
            self.ruta_imagen_temporal = ""
            self.lbl_imagen_estado.value = "Sin imagen seleccionada"
            self.lbl_imagen_estado.color = ft.Colors.GREY_600
            self.img_preview.visible = False

        if self.dlg_edicion not in self.page.overlay:
            self.page.overlay.append(self.dlg_edicion)
        self.dlg_edicion.open = True
        self.page.update()

    def cerrar_modal_edicion(self, e=None):
        self.dlg_edicion.open = False
        self.page.update()

    def guardar_componente(self, e):
        codigo = self.txt_codigo.value.strip()
        nombre = self.txt_nombre.value.strip()
        if not codigo or not nombre:
            self.mostrar_mensaje("El código y el nombre son obligatorios", ft.Colors.ORANGE_800)
            return

        repetido = self.es_codigo_repetido(codigo, self.id_en_edicion)
        if repetido:
            self.txt_codigo.error_text = f"¡Duplicado! Ya existe en '{repetido.get('nombre', '')}'"
            self.page.update()
            self.page.run_task(self.vibrar_campo_codigo)
            self.mostrar_mensaje(
                f"El número de parte '{codigo}' ya está registrado",
                ft.Colors.RED_700,
            )
            return

        try:
            stock_val = int(self.txt_stock.value.strip() or "0")
        except ValueError:
            stock_val = 0

        item_data = {
            "id": self.id_en_edicion or uuid.uuid4().hex,
            "codigo": codigo,
            "nombre": nombre,
            "categoria": self.dd_categoria.value or CATEGORIAS_BASE[1],
            "ubicacion": self.txt_ubicacion.value.strip(),
            "stock": stock_val,
            "notas": self.txt_notas.value.strip(),
            "imagen": self.ruta_imagen_temporal,
        }

        if self.id_en_edicion:
            for idx, item in enumerate(self.inventario):
                if item.get("id") == self.id_en_edicion:
                    self.inventario[idx] = item_data
                    break
            msg = "Componente actualizado"
        else:
            self.inventario.insert(0, item_data)
            msg = "Componente agregado"

        guardar_inventario(self.inventario)
        self.dlg_edicion.open = False
        self.renderizar_lista()
        self.mostrar_mensaje(msg, ft.Colors.GREEN_700)
##Parte 5 de 5: Alta Rápida con IA, Borrado, Stock, Búsqueda, Interfaz y Arranque
    # --- Eventos Alta Rápida con IA ---
    async def abrir_modal_rapido_ia(self, e=None):
        await self.cerrar_drawer()
        api_key = self.config.get("api_key", "").strip()
        if not api_key:
            self.mostrar_mensaje("Configure primero su API Key en el menú lateral", ft.Colors.RED_700)
            await self.abrir_modal_api()
            return
        self.txt_prompt_ia.value = ""
        self.progreso_creacion_ia.visible = False
        self.btn_generar_ia.disabled = False
        if self.dlg_rapido_ia not in self.page.overlay:
            self.page.overlay.append(self.dlg_rapido_ia)
        self.dlg_rapido_ia.open = True
        self.page.update()

    def cerrar_modal_rapido_ia(self, e=None):
        self.dlg_rapido_ia.open = False
        self.page.update()

    def ejecutar_creacion_ia(self, e):
        instruccion = self.txt_prompt_ia.value.strip()
        if not instruccion:
            self.mostrar_mensaje("Escriba qué componente desea crear", ft.Colors.ORANGE_800)
            return

        api_key = self.config.get("api_key", "").strip()
        self.btn_generar_ia.disabled = True
        self.progreso_creacion_ia.visible = True
        self.page.update()

        def tarea_generar():
            try:
                nuevos = generar_componentes_con_ia(api_key, instruccion)
                familias_validas = set(CATEGORIAS_BASE) - {"Todas"}
                agregados = 0
                duplicados = []

                for comp in nuevos:
                    cod = comp.codigo.strip()
                    nom = comp.nombre.strip()
                    if not cod or not nom:
                        continue
                    if self.es_codigo_repetido(cod):
                        duplicados.append(cod)
                        continue
                    cat = comp.categoria if comp.categoria in familias_validas else CATEGORIAS_BASE[1]
                    item_data = {
                        "id": uuid.uuid4().hex,
                        "codigo": cod,
                        "nombre": nom,
                        "categoria": cat,
                        "ubicacion": comp.ubicacion.strip(),
                        "stock": max(0, int(comp.stock)),
                        "notas": comp.notas.strip(),
                        "imagen": "",
                    }
                    self.inventario.insert(0, item_data)
                    agregados += 1

                if agregados > 0:
                    guardar_inventario(self.inventario)

                self.dlg_rapido_ia.open = False
                self.renderizar_lista()

                if agregados > 0 and not duplicados:
                    self.mostrar_mensaje(f"¡{agregados} componente(s) creados con IA!", ft.Colors.GREEN_700)
                elif agregados > 0 and duplicados:
                    self.mostrar_mensaje(
                        f"Creados: {agregados}. Omitidos por código repetido: {', '.join(duplicados)}",
                        ft.Colors.ORANGE_800,
                    )
                elif duplicados:
                    self.mostrar_mensaje(
                        f"No se guardó: el código '{', '.join(duplicados)}' ya existe",
                        ft.Colors.RED_700,
                    )
                else:
                    self.mostrar_mensaje("La IA no detectó componentes válidos", ft.Colors.ORANGE_800)
            except Exception as ex:
                self.mostrar_mensaje(f"Error al generar con IA: {ex}", ft.Colors.RED_700)
            finally:
                self.btn_generar_ia.disabled = False
                self.progreso_creacion_ia.visible = False
                self.page.update()

        threading.Thread(target=tarea_generar, daemon=True).start()

    # --- Eventos Borrado y Stock ---
    def solicitar_borrado(self, item_id: str):
        self.id_a_eliminar = item_id
        if self.dlg_borrar not in self.page.overlay:
            self.page.overlay.append(self.dlg_borrar)
        self.dlg_borrar.open = True
        self.page.update()

    def cerrar_modal_borrar(self, e=None):
        self.dlg_borrar.open = False
        self.page.update()

    def confirmar_borrado(self, e):
        if self.id_a_eliminar:
            self.inventario = [x for x in self.inventario if x.get("id") != self.id_a_eliminar]
            guardar_inventario(self.inventario)
            self.renderizar_lista()
            self.mostrar_mensaje("Componente eliminado", ft.Colors.RED_700)
        self.dlg_borrar.open = False
        self.page.update()

    def cambiar_stock(self, item_id: str, delta: int):
        for item in self.inventario:
            if item.get("id") == item_id:
                item["stock"] = max(0, int(item.get("stock", 0)) + delta)
                break
        guardar_inventario(self.inventario)
        self.renderizar_lista()

    # --- Búsqueda Normal e IA ---
    def actualizar_busqueda_texto(self, e):
        self.texto_busqueda = e.control.value.strip().lower()
        if not self.texto_busqueda:
            self.ids_filtrados_ia = None
            self.banner_ia.visible = False
        self.renderizar_lista()

    def limpiar_filtro_ia(self, e=None):
        self.ids_filtrados_ia = None
        self.banner_ia.visible = False
        self.renderizar_lista()

    def buscar_con_ia(self, e):
        consulta = self.txt_buscar.value.strip()
        if not consulta:
            self.mostrar_mensaje("Escriba qué necesita buscar para consultar a la IA", ft.Colors.ORANGE_800)
            return
        api_key = self.config.get("api_key", "").strip()
        if not api_key:
            self.mostrar_mensaje("Configure primero su API Key en el menú lateral", ft.Colors.RED_700)
            self.page.run_task(self.abrir_modal_api)
            return
        if not self.inventario:
            self.mostrar_mensaje("El inventario está vacío", ft.Colors.ORANGE_800)
            return

        self.btn_ia.disabled = True
        self.banner_ia.visible = True
        self.banner_ia.content = ft.Row(
            controls=[
                ft.ProgressRing(width=16, height=16, stroke_width=2),
                ft.Text("Analizando inventario con Gemini IA...", size=13),
            ]
        )
        self.page.update()

        def tarea_ia():
            try:
                resultado = consultar_gemini_ia(api_key, consulta, self.inventario)
                self.ids_filtrados_ia = set(resultado.ids_relevantes)
                self.banner_ia.content = ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    controls=[
                        ft.Text(f"IA: {resultado.explicacion}", size=12, expand=True, color=ft.Colors.INDIGO_900),
                        ft.IconButton(ft.Icons.CLOSE, icon_size=18, on_click=self.limpiar_filtro_ia),
                    ],
                )
            except Exception as ex:
                self.ids_filtrados_ia = None
                self.banner_ia.visible = False
                self.mostrar_mensaje(f"Error IA: {ex}", ft.Colors.RED_700)
            finally:
                self.btn_ia.disabled = False
                self.renderizar_lista()

        threading.Thread(target=tarea_ia, daemon=True).start()
##Parte 6 de 6: Renderizado de lista, Interfaz principal y Arranque
    # --- Renderizado General ---
    def renderizar_lista(self):
        self.lista_componentes.controls.clear()
        filtrados = []

        for item in self.inventario:
            if self.ids_filtrados_ia is not None:
                if item.get("id") not in self.ids_filtrados_ia:
                    continue
            else:
                if self.categoria_actual != "Todas" and item.get("categoria") != self.categoria_actual:
                    continue
                if self.texto_busqueda:
                    blob = " ".join(
                        [
                            str(item.get("codigo", "")),
                            str(item.get("nombre", "")),
                            str(item.get("ubicacion", "")),
                            str(item.get("notas", "")),
                            str(item.get("categoria", "")),
                        ]
                    ).lower()
                    if self.texto_busqueda not in blob:
                        continue
            filtrados.append(item)

        self.lbl_contador.value = f"{len(filtrados)} componente(s) en '{self.categoria_actual}'"

        if not filtrados:
            self.lista_componentes.controls.append(
                ft.Container(
                    padding=ft.Padding.all(32),
                    alignment=ft.Alignment.CENTER,
                    content=ft.Column(
                        horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Icon(ft.Icons.SEARCH_OFF, size=48, color=ft.Colors.GREY_400),
                            ft.Text("No se encontraron componentes", color=ft.Colors.GREY_600),
                        ],
                    ),
                )
            )
        else:
            for it in filtrados:
                tarjeta = crear_tarjeta_componente(
                    it,
                    on_stock=self.cambiar_stock,
                    on_editar=self.abrir_modal_edicion,
                    on_borrar=self.solicitar_borrado,
                )
                self.lista_componentes.controls.append(tarjeta)

        self.page.update()

    def construir_interfaz(self):
        self.page.appbar = ft.AppBar(
            leading=ft.IconButton(ft.Icons.MENU, icon_color=ft.Colors.WHITE, on_click=self.abrir_drawer),
            title=ft.Text("Almacén Pro IA", color=ft.Colors.WHITE, weight=ft.FontWeight.BOLD),
            bgcolor=ft.Colors.BLUE_800,
            actions=[
                ft.IconButton(
                    ft.Icons.AUTO_AWESOME,
                    icon_color=ft.Colors.WHITE,
                    tooltip="Alta rápida con IA",
                    on_click=self.abrir_modal_rapido_ia,
                ),
                    ft.IconButton(ft.Icons.BRIGHTNESS_6, icon_color=ft.Colors.WHITE, tooltip="Cambiar tema", on_click=self.alternar_tema),
            ],
        )

        self.page.floating_action_button = ft.FloatingActionButton(
            icon=ft.Icons.ADD,
            bgcolor=ft.Colors.BLUE_700,
            foreground_color=ft.Colors.WHITE,
            on_click=lambda e: self.abrir_modal_edicion(None),
        )

        self.page.add(
            ft.Column(
                expand=True,
                spacing=0,
                controls=[
                    ft.Container(
                        padding=ft.Padding.all(12),
                        bgcolor=ft.Colors.WHITE,
                        content=ft.Row(controls=[self.txt_buscar, self.btn_ia], spacing=8),
                    ),
                    self.banner_ia,
                    ft.Container(
                        padding=ft.Padding.symmetric(horizontal=16, vertical=6),
                        content=self.lbl_contador,
                    ),
                    self.lista_componentes,
                ],
            )
        )

        self.construir_drawer()
        self.renderizar_lista()


def main(page: ft.Page):
    AlmacenApp(page)


if __name__ == "__main__":
    ft.run(main)
