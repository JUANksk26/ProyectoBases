import asyncio  
from pathlib import Path  
import flet as ft 
import flet_audio as fta  # Componente nativo de Flet para reproducir audio sin necesidad de pygame

# Importamos desde el backend la ruta de descarga, la conexión a PostgreSQL y las funciones de negocio
from PostgreSQL_Connection import (
    CARPETA_MUSICA,
    conn,
    descargarMusica,
    descargarMusicaDefault,
    listar_canciones,
    eliminar_cancion,
)

# 1. PALETA DE COLORES (Midnight Violet)

BG_MAIN = "#100D16"      # Fondo principal oscuro de toda la aplicación
SURFACE = "#1C1626"      # Color para tarjetas, barras y paneles elevados
ACCENT = "#8B5CF6"       # Color principal de acento (botones activos, barra de progreso)
TEXT_MAIN = "#EAE4F4"    # Color del texto principal de alto contraste
DEEP_PURPLE = "#30213F"  # Color secundario para bordes sutiles y fondos de elementos seleccionados
LAVENDER = "#C4A7FF"     # Color para textos secundarios, iconos inactivos y tiempos


# 2. MODELO DE DATOS Y FUNCIONES AUXILIARES

class Song:
    # Representa una canción almacenada localmente en el disco.
    def __init__(self, filepath: Path):
        self.filepath = filepath         # Objeto Path con la ruta completa al archivo .mp3
        self.filename = filepath.name    # Nombre del archivo con extensión (ej: "rolita [id].mp3")
        self.title = filepath.stem       # Nombre limpio sin la extensión ".mp3" (ej: "rolita [id]")


def to_ms(val) -> int:
    # Convierte distintos formatos de tiempo de Flet (Duration, timedelta o int) a milisegundos enteros.
    if val is None:
        return 0
    if hasattr(val, "in_milliseconds"):  # En Flet 1.0+, los eventos de audio devuelven objetos ft.Duration
        return int(val.in_milliseconds)
    if hasattr(val, "total_seconds"):    # Respaldo por si devuelve un objeto datetime.timedelta
        return int(val.total_seconds() * 1000)
    return int(val)                      # Si ya es un número, lo asegura como entero


def format_time(ms: int) -> str:
    # Transforma milisegundos a una cadena legible en formato MM:SS (ej: 03:45).
    total_seconds = max(0, int(ms // 1000))      
    minutes, seconds = divmod(total_seconds, 60) # Divide entre 60 obteniendo (minutos, segundos_restantes)
    return f"{minutes:02d}:{seconds:02d}"        # Rellena con ceros a la izquierda para tener siempre 2 dígitos


async def call_audio(method, *args):
    # Ejecuta métodos de flet_audio sin importar si son síncronos o asíncronos según la versión/SO.
    res = method(*args)
    if asyncio.iscoroutine(res):  # Si el método devuelve una corrutina, la espera con await
        await res


# 3. FUNCIÓN PRINCIPAL DE LA INTERFAZ

async def main(page: ft.Page):
    # Configuración general de la ventana
    page.title = "LetItSound"
    page.bgcolor = BG_MAIN
    page.padding = 20   # Margen interno alrededor de toda la ventana
    page.spacing = 16   # Separación vertical entre los bloques principales

    # --- Variables de estado de la aplicación ---
    playlist: list[Song] = []       # Lista de canciones locales disponibles para reproducir
    current_song_index: int = -1    # Índice de la canción actual (-1 significa que ninguna ha empezado)
    is_playing: bool = False        # Indica si el audio está sonando actualmente
    is_seeking: bool = False        # Evita que el reloj interno mueva el slider mientras el usuario lo arrastra
    total_duration_ms: int = 0      # Duración total de la pista actual en milisegundos
    url_focused: bool = False       # Indica si el usuario está escribiendo en el cuadro de URL
    active_tab: int = 0             # Pestaña activa: 0 = Biblioteca Local, 1 = Catálogo BD

    # --- Sistema de notificaciones emergentes (SnackBar) ---
    snack = ft.SnackBar(content=ft.Text("", color=TEXT_MAIN), bgcolor=DEEP_PURPLE)
    page.overlay.append(snack)      

    def notify(msg: str, is_error: bool = False):
        # Muestra un mensaje temporal en la parte inferior de la pantalla.
        snack.content = ft.Text(msg, color=TEXT_MAIN)
        snack.bgcolor = "#4C1D3D" if is_error else DEEP_PURPLE  # Tono rojizo oscuro si es error
        snack.open = True
        page.update()


    # 4. CONTROLES VISUALES DEL REPRODUCTOR INFERIOR

    song_info = ft.Text(
        "Nada por aquí...",
        size=16,
        weight=ft.FontWeight.W_600,
        color=TEXT_MAIN,
        max_lines=1,
        overflow=ft.TextOverflow.ELLIPSIS,  # Si el título es muy largo, lo corta con "..."
        text_align=ft.TextAlign.CENTER,
    )
    current_time_text = ft.Text("00:00", size=12, color=LAVENDER)  # Tiempo transcurrido (izquierda)
    duration_text = ft.Text("00:00", size=12, color=LAVENDER)      # Duración total (derecha)

    async def on_seek_start(e):
        # Se activa cuando el usuario hace clic y empieza a arrastrar la barra de progreso.
        nonlocal is_seeking
        is_seeking = True

    async def on_seek_end(e):
        # Se activa cuando el usuario suelta la barra de progreso en una nueva posición.
        nonlocal is_seeking
        if total_duration_ms > 0:
            # Calcula a qué milisegundo corresponde el porcentaje (0 a 100) donde quedó el slider
            target_ms = int((e.control.value / 100.0) * total_duration_ms)
            # Empaqueta el tiempo en ft.Duration para Flet 1.0+
            seek_pos = ft.Duration(milliseconds=target_ms) if hasattr(ft, "Duration") else target_ms
            await call_audio(audio.seek, seek_pos)  # Salta a ese punto de la canción
            current_time_text.value = format_time(target_ms)
        is_seeking = False
        page.update()

    # Barra deslizante interactiva (reemplaza al ProgressBar estático)
    progress_slider = ft.Slider(
        min=0,
        max=100,
        value=0,
        expand=True,  # Ocupa todo el ancho disponible entre los dos textos de tiempo
        active_color=ACCENT,
        inactive_color=DEEP_PURPLE,
        thumb_color=LAVENDER,
        on_change_start=on_seek_start,
        on_change_end=on_seek_end,
    )

    # Botones de control de reproducción
    play_button = ft.IconButton(
        icon=ft.Icons.PLAY_ARROW,
        icon_color=TEXT_MAIN,
        bgcolor=DEEP_PURPLE,
        icon_size=28,
        tooltip="Reproducir / Pausar (Espacio)",
    )
    prev_button = ft.IconButton(
        icon=ft.Icons.SKIP_PREVIOUS,
        icon_color=DEEP_PURPLE,
        icon_size=26,
        tooltip="Anterior",
    )
    next_button = ft.IconButton(
        icon=ft.Icons.SKIP_NEXT,
        icon_color=DEEP_PURPLE,
        icon_size=26,
        tooltip="Siguiente",
    )


    # 5. MOTOR DE AUDIO Y SUS EVENTOS (flet_audio)

    def handle_duration_change(e):
        # Se dispara automáticamente cuando el audio carga y reporta su duración total.
        nonlocal total_duration_ms
        val = getattr(e, "duration", None) if hasattr(e, "duration") else getattr(e, "data", 0)
        total_duration_ms = to_ms(val)
        duration_text.value = format_time(total_duration_ms)
        page.update()

    def handle_position_change(e):
        # Se dispara continuamente mientras suena la pista para actualizar reloj y slider.
        if is_seeking or total_duration_ms <= 0:
            return
        val = getattr(e, "position", None) if hasattr(e, "position") else getattr(e, "data", 0)
        pos_ms = to_ms(val)
        current_time_text.value = format_time(pos_ms)
        # Calcula el porcentaje de avance sin pasarse de 100.0
        progress_slider.value = min(100.0, (pos_ms / total_duration_ms) * 100.0)
        page.update()

    async def handle_state_change(e):
        # Detecta cuando la canción empieza, se pausa o termina.
        nonlocal is_playing
        val = getattr(e, "state", None) if hasattr(e, "state") else getattr(e, "data", "")
        state = str(val).lower()
        if "completed" in state:
            # Si la canción terminó por completo, pasa automáticamente a la siguiente
            await change_song(1)
        elif "playing" in state:
            is_playing = True
            play_button.icon = ft.Icons.PAUSE
            page.update()
        elif "paused" in state or "stopped" in state:
            is_playing = False
            play_button.icon = ft.Icons.PLAY_ARROW
            page.update()

    # Instancia invisible del reproductor que vive como servicio en la página
    audio = fta.Audio(
        autoplay=False,
        on_duration_change=handle_duration_change,
        on_position_change=handle_position_change,
        on_state_change=handle_state_change,
    )
    if hasattr(page, "services"):
        page.services.append(audio)  # Forma estándar en Flet 1.0+
    else:
        page.overlay.append(audio)   # Compatibilidad con versiones anteriores


    # 6. FUNCIONES DE CONTROL DE REPRODUCCIÓN

    async def play_index(index: int):
        # Carga y reproduce la canción ubicada en la posición 'index' de la playlist.
        nonlocal current_song_index, is_playing, total_duration_ms
        if not playlist:
            return
        # El operador módulo (%) hace que al pasar de la última canción vuelva a la primera (0)
        current_song_index = index % len(playlist)
        song = playlist[current_song_index]

        # Reinicia indicadores visuales antes de cargar la nueva pista
        total_duration_ms = 0
        progress_slider.value = 0
        current_time_text.value = "00:00"
        duration_text.value = "00:00"
        song_info.value = song.title

        # Asigna la ruta del archivo al reproductor y empieza a sonar
        audio.src = str(song.filepath.resolve())
        audio.update()
        await call_audio(audio.play)

        is_playing = True
        play_button.icon = ft.Icons.PAUSE
        render_local_list()  # Redibuja la lista para resaltar la canción que está sonando
        page.update()

    async def toggle_pause(e=None):
        # Alterna entre pausa y reproducción.
        nonlocal is_playing
        if not playlist:
            return
        # Si es la primera vez que se presiona Play al abrir la app, reproduce la primera canción
        if current_song_index == -1:
            await play_index(0)
            return

        if is_playing:
            await call_audio(audio.pause)
            is_playing = False
            play_button.icon = ft.Icons.PLAY_ARROW
        else:
            await call_audio(audio.resume)
            is_playing = True
            play_button.icon = ft.Icons.PAUSE
        page.update()

    async def change_song(step: int):
        # Avanza (+1) o retrocede (-1) en la lista de reproducción.
        if not playlist:
            return
        next_idx = 0 if current_song_index == -1 else (current_song_index + step) % len(playlist)
        await play_index(next_idx)

    # Conectamos los clics de los botones a sus funciones
    play_button.on_click = toggle_pause
    prev_button.on_click = lambda e: page.run_task(change_song, -1)
    next_button.on_click = lambda e: page.run_task(change_song, 1)

    def on_keyboard(e: ft.KeyboardEvent):
        # Permite pausar/reanudar con la barra espaciadora, excepto si se está escribiendo una URL.
        if e.key == " " and not url_focused:
            page.run_task(toggle_pause)

    page.on_keyboard_event = on_keyboard


    # 7. LISTAS DE CANCIONES (BIBLIOTECA LOCAL Y CATÁLOGO DE BASE DE DATOS)

    local_list_view = ft.ListView(expand=True, spacing=8, padding=10)
    db_list_view = ft.ListView(expand=True, spacing=8, padding=10, visible=False)

    def load_local_playlist():
        # Lee todos los .mp3 de ~/dejelaSonar ordenados del más reciente al más antiguo.
        nonlocal playlist
        CARPETA_MUSICA.mkdir(parents=True, exist_ok=True)
        files = sorted(CARPETA_MUSICA.glob("*.mp3"), key=lambda p: p.stat().st_mtime, reverse=True)
        playlist = [Song(f) for f in files]
        if playlist and current_song_index == -1:
            song_info.value = playlist[0].title
        elif not playlist:
            song_info.value = "Nada por aquí..."
        render_local_list()

    def render_local_list():
        # Construye visualmente las tarjetas de canciones locales.
        local_list_view.controls.clear()
        if not playlist:
            local_list_view.controls.append(
                ft.Container(
                    content=ft.Text("No hay canciones descargadas en ~/dejelaSonar.", color=LAVENDER),
                    padding=20,
                    alignment=ft.Alignment.CENTER,
                )
            )
            return

        for idx, song in enumerate(playlist):
            active = idx == current_song_index  # True si esta fila es la que está sonando
            local_list_view.controls.append(
                ft.Container(
                    bgcolor=DEEP_PURPLE if active else SURFACE,
                    border=ft.Border.all(1, ACCENT if active else DEEP_PURPLE),
                    border_radius=10,
                    padding=ft.Padding.symmetric(horizontal=14, vertical=10),
                    ink=True,  # Efecto visual de onda al hacer clic
                    # i=idx captura el índice actual del bucle para que cada tarjeta reproduzca su canción
                    on_click=lambda e, i=idx: page.run_task(play_index, i),
                    content=ft.Row(
                        controls=[
                            ft.Icon(
                                ft.Icons.GRAPHIC_EQ if active else ft.Icons.MUSIC_NOTE,
                                color=ACCENT if active else LAVENDER,
                                size=20,
                            ),
                            ft.Text(
                                song.title,
                                color=TEXT_MAIN,
                                weight=ft.FontWeight.BOLD if active else ft.FontWeight.NORMAL,
                                expand=True,
                                max_lines=1,
                                overflow=ft.TextOverflow.ELLIPSIS,
                            ),
                            ft.IconButton(
                                icon=ft.Icons.DELETE,
                                icon_color="#4C1D3D",  # Rojo para el botón de eliminar
                                tooltip="Eliminar canción",
                                on_click=lambda e, s=song: page.run_task(handle_delete_song, s),
                            ),
                        ],
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    ),
                )
            )

    async def download_from_db(id_cancion: int, titulo: str):
        # Descarga en segundo plano una canción ya registrada en PostgreSQL.
        download_spinner.visible = True
        notify(f"Descargando '{titulo}' desde el catálogo...")
        page.update()
        try:
            # asyncio.to_thread evita que yt-dlp congele la interfaz gráfica mientras descarga
            await asyncio.to_thread(descargarMusicaDefault, id_cancion, True)
            load_local_playlist()  # Refresca la biblioteca local con el nuevo archivo
            notify(f"Descarga completada: {titulo}")
        except Exception as ex:
            notify(f"Error al descargar: {ex}", is_error=True)
        finally:
            download_spinner.visible = False
            page.update()

    def render_db_list():
        # Consulta PostgreSQL y dibuja la lista de canciones disponibles en la nube.
        db_list_view.controls.clear()
        canciones = listar_canciones()
        if not canciones:
            msg = (
                "Sin conexión con PostgreSQL."
                if conn is None
                else "No hay canciones registradas en la base de datos."
            )
            db_list_view.controls.append(
                ft.Container(
                    content=ft.Text(msg, color=LAVENDER),
                    padding=20,
                    alignment=ft.Alignment.CENTER,
                )
            )
            return

        for id_c, titulo_c, _url in canciones:
            db_list_view.controls.append(
                ft.Container(
                    bgcolor=SURFACE,
                    border=ft.Border.all(1, DEEP_PURPLE),
                    border_radius=10,
                    padding=ft.Padding.symmetric(horizontal=14, vertical=8),
                    content=ft.Row(
                        controls=[
                            ft.Icon(ft.Icons.CLOUD_QUEUE, color=LAVENDER, size=20),
                            ft.Text(
                                f"#{id_c}  {titulo_c}",
                                color=TEXT_MAIN,
                                expand=True,
                                max_lines=1,
                                overflow=ft.TextOverflow.ELLIPSIS,
                            ),
                            ft.IconButton(
                                icon=ft.Icons.CLOUD_DOWNLOAD,
                                icon_color=ACCENT,
                                tooltip="Descargar canción",
                                on_click=lambda e, cid=id_c, t=titulo_c: page.run_task(
                                    download_from_db, cid, t
                                ),
                            ),
                        ],
                    ),
                )
            )

    async def handle_delete_song(song: Song):
        """Libera el audio si la pista está en uso, borra el archivo y refresca la lista."""
        nonlocal current_song_index, is_playing, total_duration_ms

        # Guardamos la ruta de la canción que suena ahora mismo (si hay alguna)
        playing_path = (
            playlist[current_song_index].filepath.resolve()
            if 0 <= current_song_index < len(playlist)
            else None
        )

        # Si se va a borrar la canción cargada en el reproductor, primero soltamos el archivo
        if playing_path == song.filepath.resolve():
            await call_audio(audio.pause)
            if hasattr(audio, "release"):
                await call_audio(audio.release)
            audio.src = ""
            audio.update()

            is_playing = False
            current_song_index = -1
            total_duration_ms = 0
            play_button.icon = ft.Icons.PLAY_ARROW
            progress_slider.value = 0
            current_time_text.value = "00:00"
            duration_text.value = "00:00"
            playing_path = None

        try:
            # Borra el .mp3 en un hilo secundario
            eliminado = await asyncio.to_thread(eliminar_cancion, song.filepath)
            if not eliminado:
                notify("No se encontró el archivo para eliminar.", is_error=True)
                return

            # Recarga la carpeta y mantiene marcado el índice correcto si otra canción seguía sonando
            load_local_playlist()
            if playing_path is not None:
                current_song_index = next(
                    (i for i, s in enumerate(playlist) if s.filepath.resolve() == playing_path),
                    -1,
                )
                render_local_list()

            notify(f"Eliminada: {song.title}")
        except Exception as ex:
            notify(f"Error al eliminar: {ex}", is_error=True)
        finally:
            page.update()


    # 8. SISTEMA DE PESTAÑAS PERSONALIZADAS

    tab_local_btn = ft.Container(
        bgcolor=DEEP_PURPLE,
        border=ft.Border.all(1, ACCENT),
        border_radius=10,
        padding=ft.Padding.symmetric(horizontal=16, vertical=10),
        ink=True,
        content=ft.Row(
            controls=[
                ft.Icon(ft.Icons.LIBRARY_MUSIC, color=ACCENT, size=18),
                ft.Text("Biblioteca Local", color=TEXT_MAIN, weight=ft.FontWeight.W_600),
            ],
            spacing=8,
        ),
    )

    tab_db_btn = ft.Container(
        bgcolor=SURFACE,
        border=ft.Border.all(1, DEEP_PURPLE),
        border_radius=10,
        padding=ft.Padding.symmetric(horizontal=16, vertical=10),
        ink=True,
        content=ft.Row(
            controls=[
                ft.Icon(ft.Icons.CLOUD, color=LAVENDER, size=18),
                ft.Text("Catálogo", color=LAVENDER, weight=ft.FontWeight.W_600),
            ],
            spacing=8,
        ),
    )

    def switch_tab(index: int):
        # Alterna la visibilidad entre la lista local (0) y la lista de BD (1) y actualiza estilos.
        nonlocal active_tab
        active_tab = index
        local_list_view.visible = index == 0
        db_list_view.visible = index == 1

        # Actualiza colores del botón "Biblioteca Local"
        tab_local_btn.bgcolor = DEEP_PURPLE if index == 0 else SURFACE
        tab_local_btn.border = ft.Border.all(1, ACCENT if index == 0 else DEEP_PURPLE)
        tab_local_btn.content.controls[0].color = ACCENT if index == 0 else LAVENDER
        tab_local_btn.content.controls[1].color = TEXT_MAIN if index == 0 else LAVENDER

        # Actualiza colores del botón "Catálogo"
        tab_db_btn.bgcolor = DEEP_PURPLE if index == 1 else SURFACE
        tab_db_btn.border = ft.Border.all(1, ACCENT if index == 1 else DEEP_PURPLE)
        tab_db_btn.content.controls[0].color = ACCENT if index == 1 else LAVENDER
        tab_db_btn.content.controls[1].color = TEXT_MAIN if index == 1 else LAVENDER

        if index == 1:
            render_db_list()  # Refresca datos de la BD al entrar a la pestaña
        page.update()

    tab_local_btn.on_click = lambda e: switch_tab(0)
    tab_db_btn.on_click = lambda e: switch_tab(1)

    tabs_section = ft.Column(
        expand=True,  # Esta sección crece para ocupar todo el espacio libre en el centro
        spacing=10,
        controls=[
            ft.Row(controls=[tab_local_btn, tab_db_btn], spacing=10),
            ft.Container(
                expand=True,
                bgcolor=BG_MAIN,
                content=ft.Column(controls=[local_list_view, db_list_view], expand=True),
            ),
        ],
    )


    # 9. BARRA SUPERIOR DE DESCARGA POR URL

    def set_url_focus(val: bool):
        """Guarda si el usuario está escribiendo en el input para desactivar el atajo de Espacio."""
        nonlocal url_focused
        url_focused = val

    url_input = ft.TextField(
        hint_text="Pega aquí la URL de YouTube para descargar...",
        hint_style=ft.TextStyle(color=LAVENDER),
        text_style=ft.TextStyle(color=TEXT_MAIN),
        bgcolor=BG_MAIN,
        border_color=DEEP_PURPLE,
        focused_border_color=ACCENT,
        border_radius=10,
        expand=True,
        height=46,
        content_padding=ft.Padding.symmetric(horizontal=14, vertical=8),
        on_focus=lambda e: set_url_focus(True),
        on_blur=lambda e: set_url_focus(False),
    )

    download_spinner = ft.ProgressRing(width=22, height=22, stroke_width=2.5, color=ACCENT, visible=False)

    async def handle_download_url(e):
        """Descarga una canción nueva desde YouTube, la guarda en disco y la registra en BD."""
        url = (url_input.value or "").strip()
        if not url:
            notify("Ingresa una URL válida primero.", is_error=True)
            return

        download_btn.disabled = True
        download_spinner.visible = True
        notify("Descargando y convirtiendo a MP3...")
        page.update()

        try:
            # Ejecuta la descarga en un hilo aparte para mantener la UI fluida
            await asyncio.to_thread(descargarMusica, url, False)
            url_input.value = ""
            load_local_playlist()
            render_db_list()
            notify("Canción descargada y guardada correctamente.")
        except Exception as ex:
            notify(f"Error en la descarga: {ex}", is_error=True)
        finally:
            download_btn.disabled = False
            download_spinner.visible = False
            page.update()

    download_btn = ft.Button(
        "Descargar",
        icon=ft.Icons.DOWNLOAD,
        bgcolor=DEEP_PURPLE,
        color=TEXT_MAIN,
        height=46,
        style=ft.ButtonStyle(
            shape=ft.RoundedRectangleBorder(radius=10),
        ),
        on_click=handle_download_url,
    )


    # 10. ENSAMBLAJE FINAL DE TODA LA PANTALLA

    # Encabezado 
    header = ft.Row(
        controls=[
            ft.Row(
                controls=[
                    ft.Text("LetItSound", color=TEXT_MAIN, size=32, weight=ft.FontWeight.BOLD),
                ],
                spacing=10,
            ),
        ],
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
    )

    # Contenedor de la barra de descarga
    download_bar = ft.Container(
        bgcolor=DEEP_PURPLE,
        border=ft.Border.all(1, DEEP_PURPLE),
        border_radius=12,
        padding=12,
        content=ft.Row(
            controls=[url_input, download_spinner, download_btn],
            spacing=10,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        ),
    )

    # Filas internas del reproductor inferior
    fila_reproductor = ft.Row(
        controls=[current_time_text, progress_slider, duration_text],
        alignment=ft.MainAxisAlignment.CENTER,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
    )
    controls_row = ft.Row(
        controls=[prev_button, play_button, next_button],
        alignment=ft.MainAxisAlignment.CENTER,
        spacing=18,
    )

    # Tarjeta del reproductor anclada abajo (debido a que tabs_section tiene expand=True)
    bottom_player = ft.Column(
            controls=[
                ft.Divider(height=1, color=DEEP_PURPLE),  # Línea sutil de separación (puedes quitarla si la prefieres totalmente lisa)
                song_info,
                fila_reproductor,
                controls_row,
            ],
            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
            spacing=6,
        )

    # Agregamos los 4 bloques principales a la página en orden vertical
    page.add(
        ft.Column(
            controls=[
                header,
                download_bar,
                tabs_section,
                bottom_player,
            ],
            expand=True,
            spacing=14,
        )
    )

    # Carga inicial de canciones al abrir el programa
    load_local_playlist()
    render_db_list()
    page.update()


# Punto de entrada que arranca el bucle de eventos de Flet
ft.run(main)