##Parte 1 de 10: Importaciones, Rutas, Aprendizaje y Persistencia (~90 líneas)
# --- PARTE 1: IMPORTACIONES Y PERSISTENCIA ---
import asyncio
import csv
import importlib
import json
import mimetypes
import os
import shutil
import threading
import time
import uuid
from datetime import datetime
import certifi
import flet as ft
from google import genai
from google.genai import types
from pydantic import BaseModel

try:
    fc = importlib.import_module("flet_camera")
    TIENE_CAMARA_NATIVA = True
except Exception:
    fc = None
    TIENE_CAMARA_NATIVA = False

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
APRENDIZAJE_FILE = os.path.join(DATA_DIR, "aprendizaje_ia.json")

CATEGORIAS_BASE = [
    "Todas",
    "Por resurtir",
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
    stock_minimo: int
    funcionamiento: str
    notas: str

class ListaComponentesIA(BaseModel):
    componentes: list[ComponenteGeneradoIA]

def cargar_json(ruta: str, defecto):
    if os.path.exists(ruta):
        try:
            with open(ruta, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return defecto

def guardar_json(ruta: str, datos):
    try:
        tmp_file = ruta + ".tmp"
        with open(tmp_file, "w", encoding="utf-8") as f:
            json.dump(datos, f, ensure_ascii=False, indent=2)
        os.replace(tmp_file, ruta)
    except Exception as e:
        print(f"Error guardando {ruta}: {e}")

def cargar_config() -> dict:
    return cargar_json(CONFIG_FILE, {"api_key": "", "tema": "system"})

def guardar_config(config: dict):
    guardar_json(CONFIG_FILE, config)

def cargar_inventario() -> list[dict]:
    datos = cargar_json(INVENTARIO_FILE, [])
    return datos if isinstance(datos, list) else []

def guardar_inventario(inventario: list[dict]):
    guardar_json(INVENTARIO_FILE, inventario)

def cargar_aprendizaje() -> dict:
    return cargar_json(APRENDIZAJE_FILE, {"ejemplos": [], "reglas": []})

def registrar_aprendizaje(codigo: str, nombre: str, categoria: str, funcionamiento: str = "", notas: str = ""):
    if not nombre or categoria in ("Todas", "Por resurtir"):
        return
    memoria = cargar_aprendizaje()
    ejemplos = memoria.get("ejemplos", [])
    nuevo = {
        "codigo": codigo.strip(),
        "nombre": nombre.strip(),
        "categoria": categoria,
        "funcionamiento": funcionamiento.strip()[:220],
        "notas": notas.strip()[:120],
    }
    ejemplos = [e for e in ejemplos if e.get("codigo", "").lower() != nuevo["codigo"].lower()]
    ejemplos.insert(0, nuevo)
    memoria["ejemplos"] = ejemplos[:60]
    guardar_json(APRENDIZAJE_FILE, memoria)

def obtener_contexto_aprendido() -> str:
    memoria = cargar_aprendizaje()
    ejemplos = memoria.get("ejemplos", [])[:40]
    if not ejemplos:
        return ""
    lineas = []
    for e in ejemplos:
        uso = f" | Uso en planta: {e['funcionamiento']}" if e.get("funcionamiento") else ""
        lineas.append(f"- '{e['nombre']}' (Cod: {e['codigo']}) -> Familia: {e['categoria']}{uso}")
    return "\nConocimiento aprendido de este almacén, sus líneas y operaciones:\n" + "\n".join(lineas) + "\n"
##Parte 2 de 10: Gemini IA (Búsqueda, Equivalentes y Análisis Multimodal de Fotos + Videos 30s) (~95 líneas)
# --- PARTE 2: GEMINI IA MULTIMODAL (FOTO, VIDEO Y VOZ) ---
def es_archivo_video(ruta: str) -> bool:
    ext = os.path.splitext(ruta)[1].lower()
    return ext in (".mp4", ".mov", ".avi", ".mkv", ".webm", ".3gp")

def consultar_gemini_ia(api_key: str, consulta: str, inventario: list[dict]) -> ResultadoBusquedaIA:
    client = genai.Client(api_key=api_key)
    resumen_inv = [
        {
            "id": it.get("id"),
            "codigo": it.get("codigo"),
            "nombre": it.get("nombre"),
            "categoria": it.get("categoria"),
            "ubicacion": it.get("ubicacion"),
            "stock": it.get("stock", 0),
            "funcionamiento": it.get("funcionamiento", ""),
            "notas": it.get("notas", ""),
        }
        for it in inventario
    ]
    contexto = obtener_contexto_aprendido()
    prompt = (
        f"Eres el ingeniero asistente de este almacén industrial.{contexto}\n"
        f"Consulta o solicitud del usuario: '{consulta}'.\n"
        f"Inventario disponible (JSON): {json.dumps(resumen_inv, ensure_ascii=False)}\n"
        "Instrucciones:\n"
        "1. Si el usuario pide sugerencias para una línea, estación u operación (OP), revisa primero el campo "
        "'funcionamiento' y el conocimiento aprendido.\n"
        "2. Devuelve los IDs de los componentes que apliquen directa o funcionalmente.\n"
        "3. Da una explicación clara y práctica en español."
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

def buscar_equivalente_ia(api_key: str, item_agotado: dict, inventario: list[dict]) -> ResultadoBusquedaIA:
    client = genai.Client(api_key=api_key)
    disponibles = [
        {
            "id": it.get("id"),
            "codigo": it.get("codigo"),
            "nombre": it.get("nombre"),
            "categoria": it.get("categoria"),
            "ubicacion": it.get("ubicacion"),
            "stock": it.get("stock", 0),
            "funcionamiento": it.get("funcionamiento", ""),
            "notas": it.get("notas", ""),
        }
        for it in inventario
        if it.get("id") != item_agotado.get("id") and int(it.get("stock", 0)) > 0
    ]
    prompt = (
        "El siguiente componente se quedó en STOCK 0 y se requiere un reemplazo funcional:\n"
        f"Componente agotado: {json.dumps(item_agotado, ensure_ascii=False)}\n"
        f"Componentes con stock disponible (>0): {json.dumps(disponibles, ensure_ascii=False)}\n"
        "Selecciona los IDs de posibles sustitutos compatibles y explica brevemente qué considerar al instalarlo."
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

def generar_componentes_con_ia(api_key: str, instruccion: str, ruta_media: str = "") -> list[ComponenteGeneradoIA]:
    client = genai.Client(api_key=api_key)
    familias_validas = [c for c in CATEGORIAS_BASE if c not in ("Todas", "Por resurtir")]
    contexto = obtener_contexto_aprendido()

    prompt = (
        "Eres un experto en gestión de almacén industrial y mantenimiento de líneas de producción.\n"
        f"Familias permitidas (DEBES elegir exactamente una): {familias_validas}.\n"
        f"{contexto}"
        f"Instrucción o dictado del usuario: '{instruccion or 'Analiza la imagen o video adjunto y extrae los datos'}'.\n"
        "Si hay una foto o video adjunto (etiqueta, placa de datos, pieza o secuencia con narración de voz), "
        "lee todos los códigos, marcas, modelos, voltajes y escucha lo que el usuario explica.\n"
        "Extrae uno o varios componentes:\n"
        "- codigo: número de parte, modelo o SKU exacto.\n"
        "- nombre: nombre técnico claro del componente.\n"
        "- categoria: una de las familias permitidas respetando el criterio aprendido.\n"
        "- ubicacion: ubicación física si se menciona, o ''.\n"
        "- stock: cantidad entera (por defecto 1).\n"
        "- stock_minimo: punto de reorden sugerido (por defecto 1).\n"
        "- funcionamiento: línea(s) y operación(es) (OP) donde se usa o es compatible.\n"
        "- notas: especificaciones técnicas clave extraídas.\n"
    )

    contenidos = [prompt]
    archivo_subido = None

    try:
        if ruta_media and os.path.exists(ruta_media):
            if es_archivo_video(ruta_media):
                archivo_subido = client.files.upload(file=ruta_media)
                intentos = 0
                while archivo_subido.state.name == "PROCESSING" and intentos < 30:
                    time.sleep(1.5)
                    archivo_subido = client.files.get(name=archivo_subido.name)
                    intentos += 1
                contenidos.append(archivo_subido)
            else:
                mime_type, _ = mimetypes.guess_type(ruta_media)
                mime_type = mime_type or "image/jpeg"
                with open(ruta_media, "rb") as f:
                    img_bytes = f.read()
                contenidos.append(types.Part.from_bytes(data=img_bytes, mime_type=mime_type))

        resp = client.models.generate_content(
            model="gemini-2.5-flash",
            contents=contenidos,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=ListaComponentesIA,
                temperature=0.1,
            ),
        )
        resultado = ListaComponentesIA.model_validate_json(resp.text)
        return resultado.componentes
    finally:
        if archivo_subido:
            try:
                client.files.delete(name=archivo_subido.name)
            except Exception:
                pass
##Parte 3 de 10: Tarjetas Visuales (con soporte para foto o icono de video) (~105 líneas)
# --- PARTE 3: TARJETAS VISUALES ---
def crear_tarjeta_componente(it: dict, on_stock, on_editar, on_borrar, on_equivalente) -> ft.Card:
    ruta_media = it.get("imagen", "")
    tiene_media = bool(ruta_media and os.path.exists(ruta_media))
    es_video = tiene_media and es_archivo_video(ruta_media)

    if tiene_media and not es_video:
        miniatura = ft.Image(src=ruta_media, width=64, height=64, fit=ft.BoxFit.COVER, border_radius=8)
    elif es_video:
        miniatura = ft.Container(
            width=64,
            height=64,
            bgcolor=ft.Colors.INDIGO_900,
            border_radius=8,
            alignment=ft.Alignment.CENTER,
            content=ft.Icon(ft.Icons.VIDEOCAM, color=ft.Colors.WHITE, size=28),
        )
    else:
        miniatura = ft.Container(
            width=64,
            height=64,
            bgcolor=ft.Colors.SURFACE_CONTAINER_HIGHEST,
            border_radius=8,
            alignment=ft.Alignment.CENTER,
            content=ft.Icon(ft.Icons.MEMORY, color=ft.Colors.PRIMARY),
        )

    stock_actual = int(it.get("stock", 0))
    stock_min = int(it.get("stock_minimo", 1))
    es_agotado = stock_actual == 0
    es_bajo = stock_actual <= stock_min
    color_stock = ft.Colors.RED_600 if es_bajo else ft.Colors.GREEN_600

    badges = [
        ft.Container(
            bgcolor=ft.Colors.PRIMARY_CONTAINER,
            padding=ft.Padding.symmetric(horizontal=8, vertical=2),
            border_radius=6,
            content=ft.Text(
                it.get("codigo", ""),
                size=11,
                weight=ft.FontWeight.BOLD,
                color=ft.Colors.ON_PRIMARY_CONTAINER,
            ),
        )
    ]

    if es_bajo:
        badges.append(
            ft.Container(
                bgcolor=ft.Colors.RED_700,
                padding=ft.Padding.symmetric(horizontal=6, vertical=2),
                border_radius=6,
                content=ft.Text(
                    "AGOTADO" if es_agotado else "STOCK BAJO",
                    size=10,
                    weight=ft.FontWeight.BOLD,
                    color=ft.Colors.WHITE,
                ),
            )
        )

    fila_inferior_derecha = []
    if es_agotado:
        fila_inferior_derecha.append(
            ft.IconButton(
                ft.Icons.FIND_REPLACE,
                icon_color=ft.Colors.INDIGO_500,
                tooltip="Buscar equivalente con IA",
                on_click=lambda e, item=it: on_equivalente(item),
            )
        )
    fila_inferior_derecha.extend(
        [
            ft.IconButton(
                ft.Icons.EDIT,
                icon_color=ft.Colors.BLUE_600,
                tooltip="Editar",
                on_click=lambda e, item=it: on_editar(item),
            ),
            ft.IconButton(
                ft.Icons.DELETE_OUTLINE,
                icon_color=ft.Colors.RED_600,
                tooltip="Eliminar",
                on_click=lambda e, iid=it["id"]: on_borrar(iid),
            ),
        ]
    )

    funcionamiento_txt = it.get("funcionamiento", "").strip()
    bloque_funcionamiento = ft.Container(
        visible=bool(funcionamiento_txt),
        bgcolor=ft.Colors.SECONDARY_CONTAINER,
        padding=ft.Padding.symmetric(horizontal=8, vertical=5),
        border_radius=8,
        content=ft.Row(
            spacing=6,
            vertical_alignment=ft.CrossAxisAlignment.START,
            controls=[
                ft.Icon(ft.Icons.PRECISION_MANUFACTURING, size=15, color=ft.Colors.ON_SECONDARY_CONTAINER),
                ft.Text(
                    funcionamiento_txt,
                    size=12,
                    expand=True,
                    weight=ft.FontWeight.W_500,
                    color=ft.Colors.ON_SECONDARY_CONTAINER,
                ),
            ],
        ),
    )

    return ft.Card(
        elevation=2,
        content=ft.Container(
            padding=ft.Padding.all(12),
            bgcolor=ft.Colors.SURFACE,
            border_radius=12,
            border=ft.Border.all(1, ft.Colors.RED_400) if es_bajo else None,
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
                                spacing=4,
                                controls=[
                                    ft.Row(
                                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                        controls=[
                                            ft.Row(spacing=4, controls=badges),
                                            ft.Text(
                                                it.get("categoria", ""),
                                                size=11,
                                                color=ft.Colors.ON_SURFACE_VARIANT,
                                            ),
                                        ],
                                    ),
                                    ft.Text(
                                        it.get("nombre", ""),
                                        size=15,
                                        weight=ft.FontWeight.BOLD,
                                        color=ft.Colors.ON_SURFACE,
                                    ),
                                    ft.Row(
                                        spacing=4,
                                        controls=[
                                            ft.Icon(ft.Icons.PLACE, size=14, color=ft.Colors.RED_400),
                                            ft.Text(
                                                it.get("ubicacion") or "Sin ubicación",
                                                size=12,
                                                color=ft.Colors.ON_SURFACE_VARIANT,
                                            ),
                                        ],
                                    ),
                                ],
                            ),
                        ],
                    ),
                    bloque_funcionamiento,
                    ft.Text(
                        it.get("notas", ""),
                        size=12,
                        color=ft.Colors.ON_SURFACE_VARIANT,
                        visible=bool(it.get("notas")),
                    ),
                    ft.Divider(height=1),
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        controls=[
                            ft.Row(
                                spacing=2,
                                controls=[
                                    ft.IconButton(
                                        ft.Icons.REMOVE_CIRCLE_OUTLINE,
                                        icon_size=20,
                                        on_click=lambda e, iid=it["id"]: on_stock(iid, -1),
                                    ),
                                    ft.Text(
                                        f"Stock: {stock_actual} (Mín: {stock_min})",
                                        weight=ft.FontWeight.BOLD,
                                        color=color_stock,
                                        size=12,
                                    ),
                                    ft.IconButton(
                                        ft.Icons.ADD_CIRCLE_OUTLINE,
                                        icon_size=20,
                                        on_click=lambda e, iid=it["id"]: on_stock(iid, 1),
                                    ),
                                ],
                            ),
                            ft.Row(spacing=0, controls=fila_inferior_derecha),
                        ],
                    ),
                ],
            ),
        ),
    )
##Parte 4 de 10: Inicio de AlmacenApp, Controles Base y Visor de Cámara en Vivo (~95 líneas)
# --- PARTE 4: INICIO DE APP Y CONTROLES ---
class AlmacenApp:
    def __init__(self, page: ft.Page):
        self.page = page
        self.config = cargar_config()
        self.inventario = cargar_inventario()
        self.categoria_actual = "Todas"
        self.texto_busqueda = ""
        self.ids_filtrados_ia = None
        self.ruta_imagen_temporal = ""
        self.ruta_imagen_ia = ""
        self.id_en_edicion = None
        self.id_a_eliminar = None
        self.destino_camara = "edicion"
        self.grabando_video = False
        self.camara_ctrl = None

        self.configurar_pagina()
        self.crear_controles()
        self.crear_modales()
        self.construir_interfaz()

    def configurar_pagina(self):
        self.page.title = "Almacén Pro IA"
        tema = self.config.get("tema", "system")
        if tema == "dark":
            self.page.theme_mode = ft.ThemeMode.DARK
        elif tema == "light":
            self.page.theme_mode = ft.ThemeMode.LIGHT
        else:
            self.page.theme_mode = ft.ThemeMode.SYSTEM
        self.page.padding = 0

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
            hint_text="Buscar o pedir sugerencia (ej. sensor para OP 20 línea 3)...",
            prefix_icon=ft.Icons.SEARCH,
            border_radius=12,
            expand=True,
            dense=True,
            on_change=self.actualizar_busqueda_texto,
        )

        self.btn_ia = ft.IconButton(
            icon=ft.Icons.AUTO_AWESOME,
            tooltip="Consultar / Pedir sugerencia a la IA",
            bgcolor=ft.Colors.INDIGO_600,
            icon_color=ft.Colors.WHITE,
            on_click=self.buscar_con_ia,
        )

        self.banner_ia = ft.Container(
            visible=False,
            bgcolor=ft.Colors.PRIMARY_CONTAINER,
            border=ft.Border.all(1, ft.Colors.PRIMARY),
            border_radius=10,
            padding=ft.Padding.symmetric(horizontal=12, vertical=8),
            margin=ft.Margin.symmetric(horizontal=12, vertical=4),
        )

        self.lbl_contador = ft.Text(
            "0 componentes",
            size=13,
            weight=ft.FontWeight.W_500,
            color=ft.Colors.ON_SURFACE_VARIANT,
        )

        self.lista_componentes = ft.ListView(
            expand=True,
            spacing=10,
            padding=ft.Padding.all(12),
        )
##Parte 5 de 10: Modales (API Key, Edición con Botón Cámara/Galería, Borrado, Alta Rápida IA y Modal Cámara) (~115 líneas)
# --- PARTE 5: MODALES Y VISOR DE CÁMARA ---
    def crear_modales(self):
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
            label="Familia / Categoría",
            dense=True,
            options=[
                ft.dropdown.Option(c)
                for c in CATEGORIAS_BASE
                if c not in ("Todas", "Por resurtir")
            ],
            value=CATEGORIAS_BASE[2],
        )
        self.txt_ubicacion = ft.TextField(label="Ubicación (ej. Pasillo A, Caja 3)", dense=True)
        self.txt_stock = ft.TextField(
            label="Stock actual",
            value="1",
            keyboard_type=ft.KeyboardType.NUMBER,
            expand=True,
            dense=True,
        )
        self.txt_stock_min = ft.TextField(
            label="Stock mínimo",
            value="1",
            keyboard_type=ft.KeyboardType.NUMBER,
            expand=True,
            dense=True,
        )
        self.txt_funcionamiento = ft.TextField(
            label="Notas de funcionamiento (Líneas y Operaciones)",
            hint_text="Ej: Se usa en OP 20 Línea 3. Funcional también en OP 40 Línea 1.",
            multiline=True,
            min_lines=2,
            max_lines=3,
            dense=True,
        )
        self.txt_notas = ft.TextField(
            label="Especificaciones técnicas / Palabras clave",
            multiline=True,
            min_lines=2,
            max_lines=3,
            dense=True,
        )
        self.lbl_imagen_estado = ft.Text("Sin foto", size=12, color=ft.Colors.ON_SURFACE_VARIANT)
        self.img_preview = ft.Image(
            src="", width=85, height=85, fit=ft.BoxFit.COVER, visible=False, border_radius=8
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
                        ft.Row(controls=[self.txt_stock, self.txt_stock_min], spacing=8),
                        self.txt_funcionamiento,
                        self.txt_notas,
                        ft.Row(
                            spacing=6,
                            wrap=True,
                            controls=[
                                ft.Button(
                                    "Cámara",
                                    icon=ft.Icons.CAMERA_ALT,
                                    on_click=lambda e: self.page.run_task(self.abrir_camara_en_vivo, "edicion"),
                                ),
                                ft.OutlinedButton(
                                    "Galería",
                                    icon=ft.Icons.PHOTO_LIBRARY,
                                    on_click=self.seleccionar_imagen,
                                ),
                            ],
                        ),
                        ft.Row(controls=[self.img_preview, self.lbl_imagen_estado], spacing=8),
                    ],
                ),
            ),
            actions=[
                ft.TextButton("Cancelar", on_click=self.cerrar_modal_edicion),
                ft.Button("Guardar", on_click=self.guardar_componente),
            ],
        )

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

        self.txt_prompt_ia = ft.TextField(
            label="Dictar por voz o escribir (incluye línea/OP)",
            hint_text="Ej: Sensor Omron E2E-X5ME1, 3 pzas en rack B, OP 10 línea 2",
            multiline=True,
            min_lines=2,
            max_lines=3,
        )
        self.lbl_foto_ia = ft.Text("Sin foto/video", size=12, color=ft.Colors.ON_SURFACE_VARIANT)
        self.img_preview_ia = ft.Image(
            src="", width=85, height=85, fit=ft.BoxFit.COVER, visible=False, border_radius=8
        )
        self.progreso_creacion_ia = ft.Row(
            visible=False,
            controls=[
                ft.ProgressRing(width=18, height=18, stroke_width=2),
                ft.Text("Analizando foto/video con Gemini IA...", size=13),
            ],
        )
        self.btn_generar_ia = ft.Button(
            "Extraer y Guardar",
            icon=ft.Icons.AUTO_AWESOME,
            bgcolor=ft.Colors.INDIGO_600,
            color=ft.Colors.WHITE,
            on_click=self.ejecutar_creacion_ia,
        )
        self.dlg_rapido_ia = ft.AlertDialog(
            modal=True,
            title=ft.Text("Alta Rápida IA (Cámara / Video / Voz)"),
            content=ft.Container(
                width=360,
                content=ft.Column(
                    scroll=ft.ScrollMode.AUTO,
                    tight=True,
                    spacing=10,
                    controls=[
                        ft.Text(
                            "Toma foto o graba un video corto (hasta 30s) explicando el componente, línea y OP:",
                            size=12,
                            color=ft.Colors.ON_SURFACE_VARIANT,
                        ),
                        self.txt_prompt_ia,
                        ft.Row(
                            spacing=6,
                            wrap=True,
                            controls=[
                                ft.Button(
                                    "Cámara / Video 30s",
                                    icon=ft.Icons.VIDEOCAM,
                                    on_click=lambda e: self.page.run_task(self.abrir_camara_en_vivo, "ia"),
                                ),
                                ft.OutlinedButton(
                                    "Galería",
                                    icon=ft.Icons.FOLDER_OPEN,
                                    on_click=self.seleccionar_imagen_ia,
                                ),
                            ],
                        ),
                        ft.Row(controls=[self.img_preview_ia, self.lbl_foto_ia], spacing=8),
                        self.progreso_creacion_ia,
                    ],
                ),
            ),
            actions=[
                ft.TextButton("Cancelar", on_click=self.cerrar_modal_rapido_ia),
                self.btn_generar_ia,
            ],
        )

        # 5. Modal Visor de Cámara en Vivo (Foto y Video max 30s)
        self.lbl_estado_camara = ft.Text("Listo para capturar", size=13, weight=ft.FontWeight.BOLD)
        self.contenedor_visor_camara = ft.Container(
            width=320,
            height=340,
            bgcolor=ft.Colors.BLACK,
            border_radius=12,
            alignment=ft.Alignment.CENTER,
        )
        self.btn_capturar_foto = ft.Button(
            "Foto",
            icon=ft.Icons.CAMERA_ALT,
            bgcolor=ft.Colors.BLUE_700,
            color=ft.Colors.WHITE,
            on_click=self.capturar_foto_camara,
        )
        self.btn_grabar_video = ft.Button(
            "Grabar 30s",
            icon=ft.Icons.FIBER_MANUAL_RECORD,
            bgcolor=ft.Colors.RED_700,
            color=ft.Colors.WHITE,
            on_click=self.alternar_grabacion_video,
        )
        self.dlg_camara = ft.AlertDialog(
            modal=True,
            title=ft.Text("Cámara Almacén IA"),
            content=ft.Column(
                tight=True,
                horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                spacing=8,
                controls=[
                    self.contenedor_visor_camara,
                    self.lbl_estado_camara,
                ],
            ),
            actions=[
                ft.TextButton("Cerrar", on_click=self.cerrar_camara_en_vivo),
                self.btn_capturar_foto,
                self.btn_grabar_video,
            ],
        )
##Parte 6 de 10: Lógica de Cámara en Vivo (Foto y Grabación automática de máximo 30s) (~105 líneas)
# --- PARTE 6: CONTROL DE CÁMARA EN VIVO Y VIDEO 30S ---
    async def abrir_camara_en_vivo(self, destino: str):
        self.destino_camara = destino
        if not TIENE_CAMARA_NATIVA:
            self.mostrar_mensaje("Cámara nativa solo en Android; abriendo selector de archivos...", ft.Colors.BLUE_700)
            if destino == "ia":
                await self.seleccionar_imagen_ia(None)
            else:
                await self.seleccionar_imagen(None)
            return

        try:
            self.grabando_video = False
            self.lbl_estado_camara.value = "Iniciando cámara..."
            self.lbl_estado_camara.color = ft.Colors.ON_SURFACE
            self.btn_grabar_video.text = "Grabar 30s"
            self.btn_grabar_video.bgcolor = ft.Colors.RED_700
            self.btn_capturar_foto.disabled = False

            self.camara_ctrl = fc.Camera(
                preview_enabled=True,
                expand=True,
            )
            self.contenedor_visor_camara.content = self.camara_ctrl

            if self.dlg_camara not in self.page.overlay:
                self.page.overlay.append(self.dlg_camara)
            self.dlg_camara.open = True
            self.page.update()

            camaras = await self.camara_ctrl.get_available_cameras()
            if camaras:
                trasera = next((c for c in camaras if "back" in str(c.lens_direction).lower()), camaras[0])
                await self.camara_ctrl.initialize(
                    description=trasera,
                    resolution_preset=fc.ResolutionPreset.MEDIUM,
                    enable_audio=True,
                )
                self.lbl_estado_camara.value = "Cámara lista (Foto o Video máx. 30s)"
                self.page.update()
            else:
                self.lbl_estado_camara.value = "No se detectó cámara en el dispositivo"
                self.page.update()
        except Exception as ex:
            self.dlg_camara.open = False
            self.page.update()
            self.mostrar_mensaje(f"No se pudo abrir cámara ({ex}), usando galería...", ft.Colors.ORANGE_800)
            if destino == "ia":
                await self.seleccionar_imagen_ia(None)
            else:
                await self.seleccionar_imagen(None)

    async def cerrar_camara_en_vivo(self, e=None):
        if self.grabando_video and self.camara_ctrl:
            try:
                await self.camara_ctrl.stop_video_recording()
            except Exception:
                pass
        self.grabando_video = False
        self.dlg_camara.open = False
        self.page.update()

    def asignar_archivo_capturado(self, ruta_guardada: str, es_vid: bool = False):
        nombre_corto = os.path.basename(ruta_guardada)
        if self.destino_camara == "ia":
            self.ruta_imagen_ia = ruta_guardada
            self.lbl_foto_ia.value = f"{'Video 30s' if es_vid else 'Foto'} listo: {nombre_corto}"
            self.lbl_foto_ia.color = ft.Colors.GREEN_600
            self.img_preview_ia.src = ruta_guardada
            self.img_preview_ia.visible = not es_vid
        else:
            self.ruta_imagen_temporal = ruta_guardada
            self.lbl_imagen_estado.value = f"{'Video' if es_vid else 'Foto'} capturado: {nombre_corto}"
            self.lbl_imagen_estado.color = ft.Colors.GREEN_600
            self.img_preview.src = ruta_guardada
            self.img_preview.visible = not es_vid

    async def capturar_foto_camara(self, e):
        if not self.camara_ctrl or self.grabando_video:
            return
        try:
            self.lbl_estado_camara.value = "Capturando foto..."
            self.page.update()
            archivo = await self.camara_ctrl.take_picture()
            ruta_origen = archivo.path if hasattr(archivo, "path") else str(archivo)
            destino = os.path.join(IMG_DIR, f"foto_{uuid.uuid4().hex}.jpg")
            shutil.copy2(ruta_origen, destino)
            self.asignar_archivo_capturado(destino, es_vid=False)
            await self.cerrar_camara_en_vivo()
            self.mostrar_mensaje("Foto capturada correctamente", ft.Colors.GREEN_700)
        except Exception as ex:
            self.mostrar_mensaje(f"Error al tomar foto: {ex}", ft.Colors.RED_700)

    async def alternar_grabacion_video(self, e):
        if not self.camara_ctrl:
            return
        if not self.grabando_video:
            try:
                await self.camara_ctrl.start_video_recording()
                self.grabando_video = True
                self.btn_capturar_foto.disabled = True
                self.btn_grabar_video.text = "Detener"
                self.btn_grabar_video.bgcolor = ft.Colors.AMBER_800
                self.page.update()
                self.page.run_task(self.temporizador_video_30s)
            except Exception as ex:
                self.mostrar_mensaje(f"Error iniciando video: {ex}", ft.Colors.RED_700)
        else:
            await self.finalizar_grabacion_video()

    async def temporizador_video_30s(self):
        for seg in range(1, 31):
            if not self.grabando_video:
                return
            self.lbl_estado_camara.value = f"Grabando video... {seg}s / 30s"
            self.lbl_estado_camara.color = ft.Colors.RED_600
            self.page.update()
            await asyncio.sleep(1)
        if self.grabando_video:
            await self.finalizar_grabacion_video()

    async def finalizar_grabacion_video(self):
        if not self.grabando_video or not self.camara_ctrl:
            return
        self.grabando_video = False
        try:
            archivo = await self.camara_ctrl.stop_video_recording()
            ruta_origen = archivo.path if hasattr(archivo, "path") else str(archivo)
            destino = os.path.join(IMG_DIR, f"vid_{uuid.uuid4().hex}.mp4")
            shutil.copy2(ruta_origen, destino)
            self.asignar_archivo_capturado(destino, es_vid=True)
            await self.cerrar_camara_en_vivo()
            self.mostrar_mensaje("Video corto guardado listo para IA", ft.Colors.GREEN_700)
        except Exception as ex:
            await self.cerrar_camara_en_vivo()
            self.mostrar_mensaje(f"Error al guardar video: {ex}", ft.Colors.RED_700)
##Parte 7 de 10: Menú Lateral, Tema y Exportación a CSV (~105 líneas)
# --- PARTE 7: MENÚ LATERAL, TEMA Y EXPORTACIÓN CSV ---
    def construir_drawer(self):
        items = [
            ft.Container(
                padding=ft.Padding.all(16),
                bgcolor=ft.Colors.BLUE_800,
                content=ft.Column(
                    controls=[
                        ft.Icon(ft.Icons.INVENTORY_2, color=ft.Colors.WHITE, size=32),
                        ft.Text("Almacén Pro IA", color=ft.Colors.WHITE, size=18, weight=ft.FontWeight.BOLD),
                        ft.Text("Gestión inteligente por línea y OP", color=ft.Colors.BLUE_100, size=12),
                    ],
                    spacing=4,
                ),
            ),
            ft.Divider(height=1),
        ]
        for cat in CATEGORIAS_BASE:
            seleccionada = cat == self.categoria_actual
            icono = ft.Icons.FOLDER
            color_ico = ft.Colors.PRIMARY if seleccionada else ft.Colors.ON_SURFACE_VARIANT
            if cat == "Todas":
                icono = ft.Icons.ALL_INBOX
            elif cat == "Por resurtir":
                icono = ft.Icons.WARNING_AMBER_ROUNDED
                color_ico = ft.Colors.RED_600

            items.append(
                ft.ListTile(
                    leading=ft.Icon(icono, color=color_ico),
                    title=ft.Text(
                        cat,
                        weight=ft.FontWeight.BOLD if seleccionada else ft.FontWeight.NORMAL,
                        color=ft.Colors.PRIMARY if seleccionada else ft.Colors.ON_SURFACE,
                    ),
                    selected=seleccionada,
                    on_click=lambda e, c=cat: self.page.run_task(self.seleccionar_categoria, c),
                )
            )
        items.append(ft.Divider())
        items.append(
            ft.ListTile(
                leading=ft.Icon(ft.Icons.AUTO_AWESOME, color=ft.Colors.INDIGO_500),
                title=ft.Text("Alta rápida IA (Cámara / Video / Voz)"),
                on_click=self.abrir_modal_rapido_ia,
            )
        )
        items.append(
            ft.ListTile(
                leading=ft.Icon(ft.Icons.TABLE_VIEW, color=ft.Colors.GREEN_600),
                title=ft.Text("Exportar inventario a CSV (Excel)"),
                on_click=self.exportar_csv,
            )
        )
        items.append(
            ft.ListTile(
                leading=ft.Icon(ft.Icons.KEY, color=ft.Colors.AMBER_700),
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

    def alternar_tema(self, e):
        if self.page.theme_mode == ft.ThemeMode.SYSTEM:
            self.page.theme_mode = ft.ThemeMode.DARK
            self.config["tema"] = "dark"
            msg = "Modo Oscuro activado"
        elif self.page.theme_mode == ft.ThemeMode.DARK:
            self.page.theme_mode = ft.ThemeMode.LIGHT
            self.config["tema"] = "light"
            msg = "Modo Claro activado"
        else:
            self.page.theme_mode = ft.ThemeMode.SYSTEM
            self.config["tema"] = "system"
            msg = "Tema automático del sistema"
        guardar_config(self.config)
        self.page.update()
        self.mostrar_mensaje(msg)

    async def exportar_csv(self, e=None):
        await self.cerrar_drawer()
        if not self.inventario:
            self.mostrar_mensaje("No hay datos para exportar", ft.Colors.ORANGE_800)
            return
        fecha = datetime.now().strftime("%Y%m%d_%H%M")
        ruta_csv = os.path.join(DATA_DIR, f"inventario_{fecha}.csv")
        try:
            with open(ruta_csv, "w", newline="", encoding="utf-8-sig") as f:
                writer = csv.writer(f)
                writer.writerow([
                    "Código", "Nombre", "Familia", "Ubicación",
                    "Stock", "Stock Mínimo", "Funcionamiento (Líneas/OP)", "Notas",
                ])
                for it in self.inventario:
                    writer.writerow([
                        it.get("codigo", ""), it.get("nombre", ""),
                        it.get("categoria", ""), it.get("ubicacion", ""),
                        it.get("stock", 0), it.get("stock_minimo", 1),
                        it.get("funcionamiento", ""), it.get("notas", ""),
                    ])
            self.mostrar_mensaje(f"CSV guardado en: {ruta_csv}", ft.Colors.GREEN_700)
        except Exception as ex:
            self.mostrar_mensaje(f"Error exportando CSV: {ex}", ft.Colors.RED_700)
##Parte 8 de 10: Modal API Key, Vigilancia de Duplicados y Edición Manual (~120 líneas)
# --- PARTE 8: API KEY, DUPLICADOS Y EDICIÓN MANUAL ---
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

    async def seleccionar_imagen(self, e):
        archivos = await self.file_picker.pick_files(
            allow_multiple=False,
            file_type=ft.FilePickerFileType.CUSTOM,
            allowed_extensions=["jpg", "jpeg", "png", "webp", "mp4", "mov"],
        )
        if archivos and len(archivos) > 0 and archivos[0].path:
            origen = archivos[0].path
            ext = os.path.splitext(origen)[1] or ".jpg"
            destino = os.path.join(IMG_DIR, f"media_{uuid.uuid4().hex}{ext}")
            try:
                shutil.copy2(origen, destino)
                self.ruta_imagen_temporal = destino
                es_vid = es_archivo_video(destino)
                self.lbl_imagen_estado.value = f"Cargado: {archivos[0].name}"
                self.lbl_imagen_estado.color = ft.Colors.GREEN_600
                self.img_preview.src = destino
                self.img_preview.visible = not es_vid
                self.page.update()
            except Exception as ex:
                self.mostrar_mensaje(f"Error al copiar archivo: {ex}", ft.Colors.RED_700)

    def abrir_modal_edicion(self, item: dict = None):
        self.txt_codigo.error_text = None
        self.contenedor_codigo.offset = ft.Offset(0, 0)
        familias = [c for c in CATEGORIAS_BASE if c not in ("Todas", "Por resurtir")]

        if item:
            self.id_en_edicion = item.get("id")
            self.dlg_edicion.title = ft.Text("Editar Componente")
            self.txt_codigo.value = item.get("codigo", "")
            self.txt_nombre.value = item.get("nombre", "")
            self.dd_categoria.value = item.get("categoria") if item.get("categoria") in familias else familias[0]
            self.txt_ubicacion.value = item.get("ubicacion", "")
            self.txt_stock.value = str(item.get("stock", 0))
            self.txt_stock_min.value = str(item.get("stock_minimo", 1))
            self.txt_funcionamiento.value = item.get("funcionamiento", "")
            self.txt_notas.value = item.get("notas", "")
            self.ruta_imagen_temporal = item.get("imagen", "")
            if self.ruta_imagen_temporal and os.path.exists(self.ruta_imagen_temporal):
                es_vid = es_archivo_video(self.ruta_imagen_temporal)
                self.lbl_imagen_estado.value = "Video adjunto" if es_vid else "Imagen cargada"
                self.lbl_imagen_estado.color = ft.Colors.GREEN_600
                self.img_preview.src = self.ruta_imagen_temporal
                self.img_preview.visible = not es_vid
            else:
                self.lbl_imagen_estado.value = "Sin foto"
                self.lbl_imagen_estado.color = ft.Colors.ON_SURFACE_VARIANT
                self.img_preview.visible = False
        else:
            self.id_en_edicion = None
            self.dlg_edicion.title = ft.Text("Nuevo Componente")
            self.txt_codigo.value = ""
            self.txt_nombre.value = ""
            self.dd_categoria.value = self.categoria_actual if self.categoria_actual in familias else familias[0]
            self.txt_ubicacion.value = ""
            self.txt_stock.value = "1"
            self.txt_stock_min.value = "1"
            self.txt_funcionamiento.value = ""
            self.txt_notas.value = ""
            self.ruta_imagen_temporal = ""
            self.lbl_imagen_estado.value = "Sin foto"
            self.lbl_imagen_estado.color = ft.Colors.ON_SURFACE_VARIANT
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
            self.mostrar_mensaje(f"El número de parte '{codigo}' ya está registrado", ft.Colors.RED_700)
            return

        try:
            stock_val = max(0, int(self.txt_stock.value.strip() or "0"))
            stock_min_val = max(0, int(self.txt_stock_min.value.strip() or "1"))
        except ValueError:
            stock_val, stock_min_val = 0, 1

        categoria_elegida = self.dd_categoria.value or CATEGORIAS_BASE[2]
        func_val = self.txt_funcionamiento.value.strip()
        notas_val = self.txt_notas.value.strip()

        item_data = {
            "id": self.id_en_edicion or uuid.uuid4().hex,
            "codigo": codigo,
            "nombre": nombre,
            "categoria": categoria_elegida,
            "ubicacion": self.txt_ubicacion.value.strip(),
            "stock": stock_val,
            "stock_minimo": stock_min_val,
            "funcionamiento": func_val,
            "notas": notas_val,
            "imagen": self.ruta_imagen_temporal,
        }

        if self.id_en_edicion:
            for idx, item in enumerate(self.inventario):
                if item.get("id") == self.id_en_edicion:
                    self.inventario[idx] = item_data
                    break
            msg = "Componente actualizado (IA aprendió su uso en línea/OP)"
        else:
            self.inventario.insert(0, item_data)
            msg = "Componente agregado y aprendido por la IA"

        registrar_aprendizaje(codigo, nombre, categoria_elegida, func_val, notas_val)
        guardar_inventario(self.inventario)
        self.dlg_edicion.open = False
        self.renderizar_lista()
        self.mostrar_mensaje(msg, ft.Colors.GREEN_700)
##Parte 9 de 10: Alta Rápida IA (Foto/Video/Voz), Borrado, Stock y Equivalentes (~130 líneas)
# --- PARTE 9: ALTA RÁPIDA IA, BORRADO Y EQUIVALENTES ---
    async def abrir_modal_rapido_ia(self, e=None):
        await self.cerrar_drawer()
        api_key = self.config.get("api_key", "").strip()
        if not api_key:
            self.mostrar_mensaje("Configure primero su API Key en el menú lateral", ft.Colors.RED_700)
            await self.abrir_modal_api()
            return
        self.txt_prompt_ia.value = ""
        self.ruta_imagen_ia = ""
        self.lbl_foto_ia.value = "Sin foto/video"
        self.lbl_foto_ia.color = ft.Colors.ON_SURFACE_VARIANT
        self.img_preview_ia.visible = False
        self.progreso_creacion_ia.visible = False
        self.btn_generar_ia.disabled = False
        if self.dlg_rapido_ia not in self.page.overlay:
            self.page.overlay.append(self.dlg_rapido_ia)
        self.dlg_rapido_ia.open = True
        self.page.update()

    def cerrar_modal_rapido_ia(self, e=None):
        self.dlg_rapido_ia.open = False
        self.page.update()

    async def seleccionar_imagen_ia(self, e):
        archivos = await self.file_picker.pick_files(
            allow_multiple=False,
            file_type=ft.FilePickerFileType.CUSTOM,
            allowed_extensions=["jpg", "jpeg", "png", "webp", "mp4", "mov"],
        )
        if archivos and len(archivos) > 0 and archivos[0].path:
            origen = archivos[0].path
            ext = os.path.splitext(origen)[1] or ".jpg"
            destino = os.path.join(IMG_DIR, f"ia_{uuid.uuid4().hex}{ext}")
            try:
                shutil.copy2(origen, destino)
                self.ruta_imagen_ia = destino
                es_vid = es_archivo_video(destino)
                self.lbl_foto_ia.value = f"{'Video' if es_vid else 'Foto'} listo: {archivos[0].name}"
                self.lbl_foto_ia.color = ft.Colors.GREEN_600
                self.img_preview_ia.src = destino
                self.img_preview_ia.visible = not es_vid
                self.page.update()
            except Exception as ex:
                self.mostrar_mensaje(f"Error al cargar archivo: {ex}", ft.Colors.RED_700)

    def ejecutar_creacion_ia(self, e):
        instruccion = self.txt_prompt_ia.value.strip()
        media = self.ruta_imagen_ia
        if not instruccion and not media:
            self.mostrar_mensaje("Dicta/escribe un componente o captura foto/video", ft.Colors.ORANGE_800)
            return

        api_key = self.config.get("api_key", "").strip()
        self.btn_generar_ia.disabled = True
        self.progreso_creacion_ia.visible = True
        self.page.update()

        def tarea_generar():
            try:
                nuevos = generar_componentes_con_ia(api_key, instruccion, media)
                familias_validas = set(CATEGORIAS_BASE) - {"Todas", "Por resurtir"}
                agregados = 0
                duplicados = []

                for idx, comp in enumerate(nuevos):
                    cod = comp.codigo.strip()
                    nom = comp.nombre.strip()
                    if not cod or not nom:
                        continue
                    if self.es_codigo_repetido(cod):
                        duplicados.append(cod)
                        continue
                    cat = comp.categoria if comp.categoria in familias_validas else CATEGORIAS_BASE[2]
                    media_asignada = media if idx == 0 else ""
                    func_txt = comp.funcionamiento.strip()
                    notas_txt = comp.notas.strip()
                    item_data = {
                        "id": uuid.uuid4().hex,
                        "codigo": cod,
                        "nombre": nom,
                        "categoria": cat,
                        "ubicacion": comp.ubicacion.strip(),
                        "stock": max(0, int(comp.stock)),
                        "stock_minimo": max(0, int(comp.stock_minimo)),
                        "funcionamiento": func_txt,
                        "notas": notas_txt,
                        "imagen": media_asignada,
                    }
                    self.inventario.insert(0, item_data)
                    registrar_aprendizaje(cod, nom, cat, func_txt, notas_txt)
                    agregados += 1

                if agregados > 0:
                    guardar_inventario(self.inventario)

                self.dlg_rapido_ia.open = False
                self.renderizar_lista()

                if agregados > 0 and not duplicados:
                    self.mostrar_mensaje(f"¡{agregados} componente(s) creados con IA!", ft.Colors.GREEN_700)
                elif agregados > 0 and duplicados:
                    self.mostrar_mensaje(
                        f"Creados: {agregados}. Omitidos por duplicados: {', '.join(duplicados)}",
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
                self.mostrar_mensaje(f"Error IA: {ex}", ft.Colors.RED_700)
            finally:
                self.btn_generar_ia.disabled = False
                self.progreso_creacion_ia.visible = False
                self.page.update()

        threading.Thread(target=tarea_generar, daemon=True).start()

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

    def ejecutar_busqueda_equivalente(self, item_agotado: dict):
        api_key = self.config.get("api_key", "").strip()
        if not api_key:
            self.mostrar_mensaje("Configure su API Key para buscar equivalentes", ft.Colors.RED_700)
            return
        self.banner_ia.visible = True
        self.banner_ia.content = ft.Row(
            controls=[
                ft.ProgressRing(width=16, height=16, stroke_width=2),
                ft.Text(f"Buscando equivalente para {item_agotado.get('codigo', '')}...", size=13),
            ]
        )
        self.page.update()

        def tarea_eq():
            try:
                res = buscar_equivalente_ia(api_key, item_agotado, self.inventario)
                self.ids_filtrados_ia = set(res.ids_relevantes)
                self.banner_ia.content = ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    controls=[
                        ft.Text(
                            f"Equivalente IA: {res.explicacion}",
                            size=12,
                            expand=True,
                            color=ft.Colors.ON_PRIMARY_CONTAINER,
                        ),
                        ft.IconButton(ft.Icons.CLOSE, icon_size=18, on_click=self.limpiar_filtro_ia),
                    ],
                )
            except Exception as ex:
                self.banner_ia.visible = False
                self.mostrar_mensaje(f"Error buscando equivalente: {ex}", ft.Colors.RED_700)
            finally:
                self.renderizar_lista()

        threading.Thread(target=tarea_eq, daemon=True).start()
##Parte 10 de 10: Búsquedas IA, Renderizado de Lista, Interfaz y Arranque (~125 líneas)
# --- PARTE 10: BÚSQUEDAS IA, RENDERIZADO Y ARRANQUE ---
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
            self.mostrar_mensaje("Escriba o dicte qué necesita buscar", ft.Colors.ORANGE_800)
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
                ft.Text("Analizando líneas, operaciones e inventario...", size=13),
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
                        ft.Text(
                            f"IA: {resultado.explicacion}",
                            size=12,
                            expand=True,
                            color=ft.Colors.ON_PRIMARY_CONTAINER,
                        ),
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

    def renderizar_lista(self):
        self.lista_componentes.controls.clear()
        filtrados = []

        for item in self.inventario:
            if self.ids_filtrados_ia is not None:
                if item.get("id") not in self.ids_filtrados_ia:
                    continue
            else:
                if self.categoria_actual == "Por resurtir":
                    if int(item.get("stock", 0)) > int(item.get("stock_minimo", 1)):
                        continue
                elif self.categoria_actual != "Todas" and item.get("categoria") != self.categoria_actual:
                    continue

                if self.texto_busqueda:
                    blob = " ".join(
                        [
                            str(item.get("codigo", "")),
                            str(item.get("nombre", "")),
                            str(item.get("ubicacion", "")),
                            str(item.get("funcionamiento", "")),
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
                            ft.Icon(ft.Icons.SEARCH_OFF, size=48, color=ft.Colors.ON_SURFACE_VARIANT),
                            ft.Text("No se encontraron componentes", color=ft.Colors.ON_SURFACE_VARIANT),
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
                    on_equivalente=self.ejecutar_busqueda_equivalente,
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
                    ft.Icons.BRIGHTNESS_6,
                    icon_color=ft.Colors.WHITE,
                    tooltip="Tema Claro / Oscuro / Sistema",
                    on_click=self.alternar_tema,
                ),
                ft.IconButton(ft.Icons.SETTINGS, icon_color=ft.Colors.WHITE, on_click=self.abrir_modal_api),
            ],
        )

        self.page.floating_action_button = ft.Column(
            tight=True,
            horizontal_alignment=ft.CrossAxisAlignment.END,
            spacing=12,
            controls=[
                ft.FloatingActionButton(
                    icon=ft.Icons.AUTO_AWESOME,
                    bgcolor=ft.Colors.INDIGO_600,
                    foreground_color=ft.Colors.WHITE,
                    tooltip="Alta rápida IA (Cámara / Video / Voz)",
                    on_click=self.abrir_modal_rapido_ia,
                ),
                ft.FloatingActionButton(
                    icon=ft.Icons.ADD,
                    bgcolor=ft.Colors.BLUE_700,
                    foreground_color=ft.Colors.WHITE,
                    tooltip="Agregar manual",
                    on_click=lambda e: self.abrir_modal_edicion(None),
                ),
            ],
        )

        self.page.add(
            ft.Column(
                expand=True,
                spacing=0,
                controls=[
                    ft.Container(
                        padding=ft.Padding.all(12),
                        bgcolor=ft.Colors.SURFACE,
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
