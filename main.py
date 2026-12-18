import asyncio
import os
import flet as ft
from controller import OnkyoController, discover_receivers
from constants import (
    APP_VERSION,
    AUDYSSEY_MODES,
    DEFAULT_MAX_VOLUME,
    DIMMER_LEVELS,
    DYNAMIC_VOLUME_LEVELS,
    LATE_NIGHT_MODES,
    SLEEP_OPTIONS,
    SOURCE_ALIASES,
    SOURCE_LABELS,
    ListeningMode,
    Source,
)

# Default configuration (optional environment override)
DEFAULT_IP = os.environ.get("ONKYO_IP", "").strip()


def build_button_grid(buttons: list[ft.Control], columns: int = 3) -> ft.Column:
    """Arrange controls into equal-width rows of `columns` items."""
    rows = []
    for i in range(0, len(buttons), columns):
        chunk = list(buttons[i : i + columns])
        while len(chunk) < columns:
            chunk.append(ft.Container(expand=True))
        rows.append(ft.Row(controls=chunk, spacing=8))
    return ft.Column(controls=rows, spacing=8)


def format_db(val: int | None) -> str:
    if val is None:
        return "--"
    if val == 0:
        return "0 dB"
    return f"{val:+d} dB"


async def main(page: ft.Page):
    page.title = "AVR Remote"
    page.theme_mode = ft.ThemeMode.DARK
    page.padding = 0
    is_closed = False

    def safe_update():
        if is_closed:
            return
        try:
            page.update()
        except RuntimeError:
            pass

    # Configure desktop window options
    if not page.web and page.platform not in (
        ft.PagePlatform.ANDROID,
        ft.PagePlatform.IOS,
        ft.PagePlatform.ANDROID_TV,
    ):
        page.window.width = 480
        page.window.height = 880
        page.window.min_width = 400
        page.window.min_height = 660
        page.window.resizable = True
        safe_update()

    prefs = ft.SharedPreferences()

    async def load_saved_ip() -> str:
        try:
            saved = await asyncio.wait_for(prefs.get("receiver_ip"), timeout=2.0)
            if isinstance(saved, str) and saved.strip():
                return saved.strip()
        except Exception:
            pass
        return DEFAULT_IP

    async def save_ip(ip: str):
        try:
            await prefs.set("receiver_ip", ip)
        except Exception:
            pass

    async def load_max_volume() -> int:
        try:
            saved = await asyncio.wait_for(prefs.get("max_volume"), timeout=2.0)
            if isinstance(saved, (int, float)):
                return max(20, min(80, int(saved)))
        except Exception:
            pass
        return DEFAULT_MAX_VOLUME

    async def save_max_volume(limit: int):
        try:
            await prefs.set("max_volume", int(limit))
        except Exception:
            pass

    receiver_ip = await load_saved_ip()
    max_volume = await load_max_volume()
    onkyo = OnkyoController(receiver_ip)

    # State tracking
    is_updating = False
    is_muted = False
    ip_focused = False
    current_dimmer = "00"
    current_sleep = 0
    current_center: int | None = None
    current_subwoofer: int | None = None
    current_bass: int | None = None
    current_treble: int | None = None

    # --- Theme & Colors ---
    BG_COLOR = "#0B0F19"
    CARD_BG = "#151F32"
    HEADER_BG = "#111B2D"
    TEXT_MUTED = "#94A3B8"
    ACCENT_COLOR = "#00F2FE"

    active_btn_style = ft.ButtonStyle(
        color=ft.Colors.WHITE,
        bgcolor=ft.Colors.BLUE_700,
        shape=ft.RoundedRectangleBorder(radius=8),
        padding=10,
    )

    inactive_btn_style = ft.ButtonStyle(
        color=TEXT_MUTED,
        bgcolor="#1E293B",
        shape=ft.RoundedRectangleBorder(radius=8),
        padding=10,
    )

    scene_btn_style = ft.ButtonStyle(
        color=ft.Colors.WHITE,
        bgcolor="#1E293B",
        shape=ft.RoundedRectangleBorder(radius=10),
        padding=ft.Padding.symmetric(horizontal=10, vertical=10),
    )

    # --- Toast Helper ---
    def show_snack(message: str):
        if is_closed:
            return
        snack = ft.SnackBar(
            content=ft.Text(message, color=ft.Colors.WHITE),
            bgcolor=ft.Colors.BLUE_GREY_800,
        )
        try:
            page.show_dialog(snack)
        except RuntimeError:
            pass

    # --- Header Controls ---
    connection_badge = ft.Container(
        width=10,
        height=10,
        border_radius=5,
        bgcolor=ft.Colors.RED_500,
    )
    connection_text = ft.Text(
        "Connecting...",
        size=12,
        color=ft.Colors.RED_400,
        weight=ft.FontWeight.BOLD,
    )
    status_row = ft.Row(
        [connection_badge, connection_text],
        spacing=8,
        alignment=ft.MainAxisAlignment.START,
    )

    signal_badge_text = ft.Text(
        "Waiting for signal...",
        size=11,
        color=TEXT_MUTED,
        max_lines=1,
        overflow=ft.TextOverflow.ELLIPSIS,
        expand=True,
    )
    signal_row = ft.Row(
        [
            ft.Icon(ft.Icons.GRAPHIC_EQ, size=14, color=ACCENT_COLOR),
            signal_badge_text,
        ],
        spacing=6,
        visible=False,
    )

    def on_ip_submit(e):
        asyncio.create_task(update_ip_setting(ip_input.value))

    def on_ip_focus(e):
        nonlocal ip_focused
        ip_focused = True

    def on_ip_blur(e):
        nonlocal ip_focused
        ip_focused = False

    ip_input = ft.TextField(
        value=receiver_ip,
        hint_text="Receiver IP",
        expand=True,
        height=38,
        text_size=12,
        content_padding=ft.Padding.symmetric(horizontal=10),
        border_color=ft.Colors.BLUE_GREY_700,
        focused_border_color=ft.Colors.BLUE_400,
        on_submit=on_ip_submit,
        on_focus=on_ip_focus,
        on_blur=on_ip_blur,
    )

    async def update_ip_setting(ip: str):
        nonlocal onkyo
        ip = (ip or "").strip()
        await save_ip(ip)
        onkyo.disconnect()
        onkyo = OnkyoController(ip)
        if ip:
            show_snack(f"IP updated to {ip}. Reconnecting...")
        else:
            show_snack("IP cleared. Enter an IP or click Scan.")
        await update_ui_status()

    async def run_discovery(auto: bool = False):
        discover_btn.disabled = True
        discover_btn.content = "Scanning..."
        safe_update()
        try:
            if not auto:
                show_snack("Scanning network for receivers...")
            receivers = await asyncio.to_thread(discover_receivers, 2.5)
            if len(receivers) == 1:
                selected = receivers[0]
                ip_input.value = selected["host"]
                await update_ip_setting(selected["host"])
                show_snack(f"Found {selected['model']} at {selected['host']}")
            elif len(receivers) > 1:
                async def select_receiver(r: dict):
                    try:
                        page.pop_dialog()
                    except Exception:
                        pass
                    ip_input.value = r["host"]
                    await update_ip_setting(r["host"])
                    show_snack(f"Selected {r['model']} ({r['host']})")

                dlg = ft.AlertDialog(
                    title=ft.Text("Select Receiver"),
                    content=ft.Column(
                        [
                            ft.Button(
                                content=f"{r['model']} ({r['host']})",
                                on_click=lambda _, r=r: asyncio.create_task(select_receiver(r)),
                            )
                            for r in receivers
                        ],
                        tight=True,
                        spacing=8,
                    ),
                    actions=[
                        ft.TextButton("Cancel", on_click=lambda _: page.pop_dialog()),
                    ],
                )
                if not is_closed:
                    try:
                        page.show_dialog(dlg)
                    except RuntimeError:
                        pass
            else:
                if auto:
                    await update_ui_status()
                    show_snack("No receiver auto-detected. Enter IP or click Scan.")
                else:
                    show_snack("No receivers found. Please enter IP manually.")
        except Exception as ex:
            show_snack(f"Scan failed: {ex}")
        finally:
            discover_btn.disabled = False
            discover_btn.content = "Scan"
            safe_update()

    async def handle_discover(e):
        await run_discovery(auto=False)

    discover_btn = ft.Button(
        content="Scan",
        on_click=handle_discover,
        style=ft.ButtonStyle(color=ACCENT_COLOR),
    )

    async def handle_power_click(e):
        if not onkyo.is_online:
            show_snack("Receiver is offline. Cannot send command.")
            return

        is_on = "ON" in str(power_btn.content)
        power_btn.disabled = True
        power_btn.content = "..."
        safe_update()

        if is_on:
            await asyncio.to_thread(onkyo.power_off)
        else:
            await asyncio.to_thread(onkyo.power_on)

        await asyncio.sleep(1.0)
        await update_ui_status()
        power_btn.disabled = False
        safe_update()

    power_btn = ft.Button(
        content="POWER",
        icon=ft.Icons.POWER_SETTINGS_NEW,
        style=ft.ButtonStyle(
            bgcolor=ft.Colors.RED_700,
            color=ft.Colors.WHITE,
            shape=ft.RoundedRectangleBorder(radius=10),
            padding=14,
        ),
        on_click=handle_power_click,
    )

    # --- Helper State Updaters ---
    def apply_power_button(is_on: bool):
        power_btn.icon = ft.Icons.POWER_SETTINGS_NEW
        if is_on:
            power_btn.content = "POWER ON"
            power_btn.style = ft.ButtonStyle(
                bgcolor=ft.Colors.GREEN_600,
                color=ft.Colors.WHITE,
                shape=ft.RoundedRectangleBorder(radius=10),
                padding=14,
            )
        else:
            power_btn.content = "STANDBY"
            power_btn.style = ft.ButtonStyle(
                bgcolor=ft.Colors.RED_700,
                color=ft.Colors.WHITE,
                shape=ft.RoundedRectangleBorder(radius=10),
                padding=14,
            )

    def apply_mute_ui(muted: bool):
        nonlocal is_muted
        is_muted = muted
        if muted:
            mute_btn.icon = ft.Icons.VOLUME_OFF_ROUNDED
            mute_btn.bgcolor = ft.Colors.RED_700
            mute_btn.tooltip = "Unmute"
            volume_text.color = ft.Colors.RED_300
        else:
            mute_btn.icon = ft.Icons.VOLUME_UP_ROUNDED
            mute_btn.bgcolor = "#1E293B"
            mute_btn.tooltip = "Mute"
            volume_text.color = ft.Colors.WHITE

    def apply_volume_ui(vol: int):
        clamped = max(0, min(max_volume, int(vol)))
        volume_slider.value = clamped
        volume_text.value = f"{vol}"

    def apply_source_highlight(raw_src: str):
        tokens = [t.strip().lower() for t in str(raw_src).split(",") if t.strip()]
        for btn in source_buttons:
            aliases = SOURCE_ALIASES.get(btn.data, (btn.data.value.lower(),))
            matched = any(t in aliases for t in tokens)
            btn.style = active_btn_style if matched else inactive_btn_style

    def apply_mode_highlight(raw_mode: str):
        tokens = [t.strip().lower() for t in str(raw_mode).split(",") if t.strip()]
        found_mode = None
        for btn in mode_buttons:
            if btn.data == ListeningMode.THX:
                matched = any("thx" in t for t in tokens)
            else:
                target = btn.data.value.lower()
                matched = target in tokens or any(target in t for t in tokens)
            if matched:
                btn.style = active_btn_style
                found_mode = btn.data
            else:
                btn.style = inactive_btn_style

        if not found_mode:
            extra_mode_dropdown.value = None
            for m in extra_modes:
                target = m.value.lower()
                if target in tokens or any(target in t for t in tokens):
                    extra_mode_dropdown.value = m.name
                    break
        else:
            extra_mode_dropdown.value = None

    def set_choice_buttons(buttons: list[ft.Button], active_code: str | None):
        for btn in buttons:
            btn.style = active_btn_style if btn.data == active_code else inactive_btn_style

    def apply_dimmer_ui(code: str | None):
        nonlocal current_dimmer
        if code in [c for c, _ in DIMMER_LEVELS]:
            current_dimmer = code
        label = dict(DIMMER_LEVELS).get(current_dimmer, "Bright")
        dimmer_quick_btn.content = f"Dim: {label}"
        set_choice_buttons(dimmer_buttons, current_dimmer if code else None)

    def apply_sleep_ui(minutes: int):
        nonlocal current_sleep
        current_sleep = max(0, int(minutes))
        sleep_quick_btn.content = f"Sleep: {current_sleep}m" if current_sleep > 0 else "Sleep: Off"
        for btn in sleep_buttons:
            btn.style = active_btn_style if btn.data == current_sleep else inactive_btn_style

    # --- Tab Navigation ---
    def switch_tab(index: int):
        nav_bar.selected_index = index
        remote_view.visible = index == 0
        sound_view.visible = index == 1
        safe_update()

    # --- Remote Tab Controls ---
    max_vol_chip = ft.Container(
        content=ft.Text(f"MAX {max_volume}", size=10, color=ACCENT_COLOR, weight=ft.FontWeight.BOLD),
        bgcolor="#1E293B",
        padding=ft.Padding.symmetric(horizontal=8, vertical=3),
        border_radius=8,
        on_click=lambda _: switch_tab(1),
        tooltip="Adjust max volume safety limit in Sound tab",
    )

    volume_text = ft.Text("--", size=46, weight=ft.FontWeight.W_900, color=ft.Colors.WHITE)
    volume_slider = ft.Slider(
        min=0,
        max=max_volume,
        divisions=max_volume,
        active_color=ACCENT_COLOR,
        inactive_color=ft.Colors.BLUE_GREY_800,
    )

    def on_volume_drag(e):
        vol = int(e.control.value)
        volume_text.value = f"{vol}"
        safe_update()

    async def on_volume_drag_end(e):
        vol = min(max_volume, int(e.control.value))
        await asyncio.to_thread(onkyo.set_volume, vol)

    volume_slider.on_change = on_volume_drag
    volume_slider.on_change_end = on_volume_drag_end

    async def handle_volume_step(delta: int):
        if not onkyo.is_online:
            return
        try:
            current_vol = int(volume_text.value)
        except (ValueError, TypeError):
            current_vol = int(volume_slider.value or 0)
        new_vol = max(0, min(max_volume, current_vol + delta))
        apply_volume_ui(new_vol)
        safe_update()
        await asyncio.to_thread(onkyo.set_volume, new_vol)

    async def handle_mute_toggle(e=None):
        if not onkyo.is_online:
            return
        next_muted = not is_muted
        apply_mute_ui(next_muted)
        safe_update()
        await asyncio.to_thread(onkyo.set_mute, next_muted)

    vol_down_btn = ft.IconButton(
        icon=ft.Icons.REMOVE_ROUNDED,
        icon_size=20,
        bgcolor="#1E293B",
        icon_color=ft.Colors.WHITE,
        on_click=lambda _: asyncio.create_task(handle_volume_step(-1)),
    )
    vol_up_btn = ft.IconButton(
        icon=ft.Icons.ADD_ROUNDED,
        icon_size=20,
        bgcolor="#1E293B",
        icon_color=ft.Colors.WHITE,
        on_click=lambda _: asyncio.create_task(handle_volume_step(1)),
    )
    mute_btn = ft.IconButton(
        icon=ft.Icons.VOLUME_UP_ROUNDED,
        icon_size=20,
        bgcolor="#1E293B",
        icon_color=ft.Colors.WHITE,
        tooltip="Mute",
        on_click=lambda _: asyncio.create_task(handle_mute_toggle()),
    )

    # Quick Bar (Dimmer & Sleep cycle buttons)
    async def cycle_dimmer(e):
        if not onkyo.is_online:
            return
        codes = [c for c, _ in DIMMER_LEVELS]
        idx = codes.index(current_dimmer) if current_dimmer in codes else 0
        next_code = codes[(idx + 1) % len(codes)]
        apply_dimmer_ui(next_code)
        safe_update()
        await asyncio.to_thread(onkyo.set_dimmer, next_code)

    async def cycle_sleep(e):
        if not onkyo.is_online:
            return
        next_min = next((m for m in SLEEP_OPTIONS if m > current_sleep), 0)
        apply_sleep_ui(next_min)
        safe_update()
        await asyncio.to_thread(onkyo.set_sleep, next_min)

    dimmer_quick_btn = ft.Button(
        content="Dim: Bright",
        icon=ft.Icons.BRIGHTNESS_6_OUTLINED,
        expand=True,
        height=40,
        style=inactive_btn_style,
        on_click=cycle_dimmer,
    )
    sleep_quick_btn = ft.Button(
        content="Sleep: Off",
        icon=ft.Icons.BEDTIME_OUTLINED,
        expand=True,
        height=40,
        style=inactive_btn_style,
        on_click=cycle_sleep,
    )

    # Quick Scenes
    async def handle_scene_click(scene_name: str, label: str):
        if not onkyo.is_online:
            return
        show_snack(f"Applying {label} scene...")
        await asyncio.to_thread(onkyo.apply_scene, scene_name)
        await asyncio.sleep(0.4)
        await update_ui_status()

    scene_buttons = ft.Row(
        [
            ft.Button(
                content="Movie",
                icon=ft.Icons.MOVIE_OUTLINED,
                expand=True,
                height=42,
                style=scene_btn_style,
                on_click=lambda _: asyncio.create_task(handle_scene_click("movie", "Movie")),
            ),
            ft.Button(
                content="Night",
                icon=ft.Icons.NIGHTLIGHT_ROUND,
                expand=True,
                height=42,
                style=scene_btn_style,
                on_click=lambda _: asyncio.create_task(handle_scene_click("night", "Night")),
            ),
            ft.Button(
                content="Music",
                icon=ft.Icons.MUSIC_NOTE,
                expand=True,
                height=42,
                style=scene_btn_style,
                on_click=lambda _: asyncio.create_task(handle_scene_click("music", "Music")),
            ),
        ],
        spacing=8,
    )

    # Source Grid Setup
    async def handle_source_click(e):
        if not onkyo.is_online:
            return
        selected_src = e.control.data
        for btn in source_buttons:
            btn.style = active_btn_style if btn.data == selected_src else inactive_btn_style
        safe_update()
        await asyncio.to_thread(onkyo.set_source, selected_src)

    source_buttons = [
        ft.Button(
            content=SOURCE_LABELS[src],
            data=src,
            expand=True,
            height=42,
            style=inactive_btn_style,
            on_click=handle_source_click,
        )
        for src in Source
    ]

    # Listening Mode Grid Setup
    async def handle_mode_click(e):
        if not onkyo.is_online:
            return
        selected_mode = e.control.data
        for btn in mode_buttons:
            btn.style = active_btn_style if btn.data == selected_mode else inactive_btn_style
        extra_mode_dropdown.value = None
        safe_update()
        await asyncio.to_thread(onkyo.set_listening_mode, selected_mode)

    popular_modes = [
        ListeningMode.STEREO,
        ListeningMode.DIRECT,
        ListeningMode.THX,
        ListeningMode.MOVIE,
        ListeningMode.MUSIC,
        ListeningMode.ALL_STEREO,
    ]
    mode_buttons = [
        ft.Button(
            content=mode.name.replace("_", " "),
            data=mode,
            expand=True,
            height=42,
            style=inactive_btn_style,
            on_click=handle_mode_click,
        )
        for mode in popular_modes
    ]

    async def on_extra_mode_select(e):
        if not onkyo.is_online or not extra_mode_dropdown.value:
            return
        mode_enum = ListeningMode[extra_mode_dropdown.value]
        for btn in mode_buttons:
            btn.style = inactive_btn_style
        safe_update()
        await asyncio.to_thread(onkyo.set_listening_mode, mode_enum)

    extra_modes = [m for m in ListeningMode if m not in popular_modes]
    extra_mode_dropdown = ft.Dropdown(
        label="Other Audio Modes",
        expand=True,
        height=45,
        text_size=12,
        label_style=ft.TextStyle(color=TEXT_MUTED, size=12),
        border_color=ft.Colors.BLUE_GREY_700,
        options=[
            ft.dropdown.Option(key=m.name, text=m.value.replace("-", " ").capitalize())
            for m in extra_modes
        ],
        on_select=on_extra_mode_select,
    )

    remote_view = ft.Column(
        [
            # Master Volume Card
            ft.Container(
                content=ft.Column(
                    [
                        ft.Row(
                            [
                                ft.Text(
                                    "MASTER VOLUME",
                                    size=11,
                                    color=TEXT_MUTED,
                                    weight=ft.FontWeight.BOLD,
                                    style=ft.TextStyle(letter_spacing=1.5),
                                ),
                                max_vol_chip,
                            ],
                            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        ),
                        ft.Row(
                            [
                                vol_down_btn,
                                volume_text,
                                vol_up_btn,
                                mute_btn,
                            ],
                            alignment=ft.MainAxisAlignment.SPACE_AROUND,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        ),
                        volume_slider,
                    ],
                    alignment=ft.MainAxisAlignment.CENTER,
                    spacing=8,
                ),
                padding=18,
                bgcolor=CARD_BG,
                border_radius=12,
            ),

            # Quick Dimmer & Sleep Row
            ft.Row([dimmer_quick_btn, sleep_quick_btn], spacing=8),

            # Scenes Card
            ft.Container(
                content=ft.Column(
                    [
                        ft.Text(
                            "QUICK SCENES",
                            size=11,
                            color=TEXT_MUTED,
                            weight=ft.FontWeight.BOLD,
                            style=ft.TextStyle(letter_spacing=1.5),
                        ),
                        scene_buttons,
                    ],
                    spacing=8,
                ),
                padding=16,
                bgcolor=CARD_BG,
                border_radius=12,
            ),

            # Sources Card
            ft.Container(
                content=ft.Column(
                    [
                        ft.Text(
                            "INPUT SOURCE",
                            size=11,
                            color=TEXT_MUTED,
                            weight=ft.FontWeight.BOLD,
                            style=ft.TextStyle(letter_spacing=1.5),
                        ),
                        build_button_grid(source_buttons, columns=3),
                    ],
                    spacing=8,
                ),
                padding=16,
                bgcolor=CARD_BG,
                border_radius=12,
            ),

            # Modes Card
            ft.Container(
                content=ft.Column(
                    [
                        ft.Text(
                            "LISTENING MODE",
                            size=11,
                            color=TEXT_MUTED,
                            weight=ft.FontWeight.BOLD,
                            style=ft.TextStyle(letter_spacing=1.5),
                        ),
                        build_button_grid(mode_buttons, columns=3),
                        ft.Row([extra_mode_dropdown]),
                    ],
                    spacing=8,
                ),
                padding=16,
                bgcolor=CARD_BG,
                border_radius=12,
            ),
        ],
        spacing=12,
        scroll=ft.ScrollMode.AUTO,
        expand=True,
        visible=True,
    )

    # --- Sound Tab Controls ---
    center_val_text = ft.Text("--", size=14, weight=ft.FontWeight.BOLD, color=ft.Colors.WHITE, width=60, text_align=ft.TextAlign.CENTER)
    subwoofer_val_text = ft.Text("--", size=14, weight=ft.FontWeight.BOLD, color=ft.Colors.WHITE, width=60, text_align=ft.TextAlign.CENTER)
    bass_val_text = ft.Text("--", size=14, weight=ft.FontWeight.BOLD, color=ft.Colors.WHITE, width=60, text_align=ft.TextAlign.CENTER)
    treble_val_text = ft.Text("--", size=14, weight=ft.FontWeight.BOLD, color=ft.Colors.WHITE, width=60, text_align=ft.TextAlign.CENTER)

    async def step_center(delta: int):
        nonlocal current_center
        if not onkyo.is_online:
            return
        if current_center is not None:
            current_center = max(-12, min(12, current_center + delta))
            center_val_text.value = format_db(current_center)
            safe_update()
        await asyncio.to_thread(onkyo.step_center_level, delta)

    async def reset_center(e):
        nonlocal current_center
        if not onkyo.is_online:
            return
        current_center = 0
        center_val_text.value = format_db(0)
        safe_update()
        await asyncio.to_thread(onkyo.set_center_level, 0)

    async def step_subwoofer(delta: int):
        nonlocal current_subwoofer
        if not onkyo.is_online:
            return
        if current_subwoofer is not None:
            current_subwoofer = max(-15, min(12, current_subwoofer + delta))
            subwoofer_val_text.value = format_db(current_subwoofer)
            safe_update()
        await asyncio.to_thread(onkyo.step_subwoofer_level, delta)

    async def reset_subwoofer(e):
        nonlocal current_subwoofer
        if not onkyo.is_online:
            return
        current_subwoofer = 0
        subwoofer_val_text.value = format_db(0)
        safe_update()
        await asyncio.to_thread(onkyo.set_subwoofer_level, 0)

    async def step_bass_val(delta: int):
        nonlocal current_bass
        if not onkyo.is_online:
            return
        if current_bass is not None:
            current_bass = max(-10, min(10, current_bass + delta))
            bass_val_text.value = format_db(current_bass)
            safe_update()
        await asyncio.to_thread(onkyo.step_bass, delta)

    async def step_treble_val(delta: int):
        nonlocal current_treble
        if not onkyo.is_online:
            return
        if current_treble is not None:
            current_treble = max(-10, min(10, current_treble + delta))
            treble_val_text.value = format_db(current_treble)
            safe_update()
        await asyncio.to_thread(onkyo.step_treble, delta)

    def build_stepper_row(label: str, val_text: ft.Text, on_step, on_reset=None) -> ft.Row:
        controls = [
            ft.Text(label, size=13, color=ft.Colors.WHITE, expand=True),
            ft.IconButton(
                icon=ft.Icons.REMOVE_ROUNDED,
                icon_size=18,
                bgcolor="#1E293B",
                icon_color=ft.Colors.WHITE,
                on_click=lambda _: asyncio.create_task(on_step(-1)),
            ),
            val_text,
            ft.IconButton(
                icon=ft.Icons.ADD_ROUNDED,
                icon_size=18,
                bgcolor="#1E293B",
                icon_color=ft.Colors.WHITE,
                on_click=lambda _: asyncio.create_task(on_step(1)),
            ),
        ]
        if on_reset is not None:
            controls.append(
                ft.TextButton("0", on_click=lambda e: asyncio.create_task(on_reset(e)), tooltip="Reset to 0 dB")
            )
        return ft.Row(controls, spacing=4, vertical_alignment=ft.CrossAxisAlignment.CENTER)

    # Audyssey / Night choice rows
    def make_choice_buttons(options: list[tuple[str, str]], handler) -> list[ft.Button]:
        return [
            ft.Button(
                content=label,
                data=code,
                expand=True,
                height=38,
                style=inactive_btn_style,
                on_click=handler,
            )
            for code, label in options
        ]

    async def handle_dyn_vol(e):
        if not onkyo.is_online:
            return
        code = e.control.data
        set_choice_buttons(dyn_vol_buttons, code)
        safe_update()
        await asyncio.to_thread(onkyo.set_dynamic_volume, code)

    async def handle_audyssey(e):
        if not onkyo.is_online:
            return
        code = e.control.data
        set_choice_buttons(audyssey_buttons, code)
        safe_update()
        await asyncio.to_thread(onkyo.set_audyssey, code)

    async def handle_late_night(e):
        if not onkyo.is_online:
            return
        code = e.control.data
        set_choice_buttons(late_night_buttons, code)
        safe_update()
        await asyncio.to_thread(onkyo.set_late_night, code)

    dyn_vol_buttons = make_choice_buttons(DYNAMIC_VOLUME_LEVELS, handle_dyn_vol)
    audyssey_buttons = make_choice_buttons(AUDYSSEY_MODES, handle_audyssey)
    late_night_buttons = make_choice_buttons(LATE_NIGHT_MODES, handle_late_night)

    # Toggles
    async def on_dyn_eq_change(e):
        if not onkyo.is_online:
            return
        await asyncio.to_thread(onkyo.set_dynamic_eq, bool(e.control.value))

    async def on_music_opt_change(e):
        if not onkyo.is_online:
            return
        await asyncio.to_thread(onkyo.set_music_optimizer, bool(e.control.value))

    async def on_cinema_filter_change(e):
        if not onkyo.is_online:
            return
        await asyncio.to_thread(onkyo.set_cinema_filter, bool(e.control.value))

    dyn_eq_switch = ft.Switch(label="Audyssey Dynamic EQ", value=False, active_color=ACCENT_COLOR, on_change=on_dyn_eq_change)
    music_opt_switch = ft.Switch(label="Music Optimizer", value=False, active_color=ACCENT_COLOR, on_change=on_music_opt_change)
    cinema_filter_switch = ft.Switch(label="Cinema Filter (Re-EQ)", value=False, active_color=ACCENT_COLOR, on_change=on_cinema_filter_change)

    # Display Dimmer & Sleep Timer rows in Sound tab
    async def handle_dimmer_select(e):
        if not onkyo.is_online:
            return
        code = e.control.data
        apply_dimmer_ui(code)
        safe_update()
        await asyncio.to_thread(onkyo.set_dimmer, code)

    async def handle_sleep_select(e):
        if not onkyo.is_online:
            return
        minutes = int(e.control.data)
        apply_sleep_ui(minutes)
        safe_update()
        await asyncio.to_thread(onkyo.set_sleep, minutes)

    dimmer_buttons = make_choice_buttons(DIMMER_LEVELS, handle_dimmer_select)
    sleep_buttons = [
        ft.Button(
            content="Off" if m == 0 else f"{m}m",
            data=m,
            expand=True,
            height=38,
            style=inactive_btn_style,
            on_click=handle_sleep_select,
        )
        for m in SLEEP_OPTIONS
    ]

    # Max Volume Limit
    max_vol_label = ft.Text(f"Max Volume Limit: {max_volume}", size=13, color=ft.Colors.WHITE)

    def on_max_vol_change(e):
        nonlocal max_volume
        max_volume = int(e.control.value)
        max_vol_label.value = f"Max Volume Limit: {max_volume}"
        max_vol_chip.content.value = f"MAX {max_volume}"
        volume_slider.max = max_volume
        volume_slider.divisions = max_volume
        if (volume_slider.value or 0) > max_volume:
            volume_slider.value = max_volume
        safe_update()

    async def on_max_vol_change_end(e):
        await save_max_volume(max_volume)

    max_vol_slider = ft.Slider(
        min=20,
        max=80,
        divisions=60,
        value=max_volume,
        active_color=ACCENT_COLOR,
        inactive_color=ft.Colors.BLUE_GREY_800,
        on_change=on_max_vol_change,
        on_change_end=on_max_vol_change_end,
    )

    audio_detail_text = ft.Text("--", size=12, color=TEXT_MUTED)
    video_detail_text = ft.Text("--", size=12, color=TEXT_MUTED)

    sound_view = ft.Column(
        [
            # Channel & Tone Tuning
            ft.Container(
                content=ft.Column(
                    [
                        ft.Text(
                            "CHANNEL & TONE TUNING",
                            size=11,
                            color=TEXT_MUTED,
                            weight=ft.FontWeight.BOLD,
                            style=ft.TextStyle(letter_spacing=1.5),
                        ),
                        build_stepper_row("Center", center_val_text, step_center, reset_center),
                        build_stepper_row("Subwoofer", subwoofer_val_text, step_subwoofer, reset_subwoofer),
                        build_stepper_row("Bass", bass_val_text, step_bass_val),
                        build_stepper_row("Treble", treble_val_text, step_treble_val),
                    ],
                    spacing=8,
                ),
                padding=16,
                bgcolor=CARD_BG,
                border_radius=12,
            ),

            # Audyssey & Night
            ft.Container(
                content=ft.Column(
                    [
                        ft.Text(
                            "AUDYSSEY & NIGHT",
                            size=11,
                            color=TEXT_MUTED,
                            weight=ft.FontWeight.BOLD,
                            style=ft.TextStyle(letter_spacing=1.5),
                        ),
                        ft.Text("Dynamic Volume", size=12, color=TEXT_MUTED),
                        ft.Row(dyn_vol_buttons, spacing=6),
                        ft.Text("Audyssey 2EQ", size=12, color=TEXT_MUTED),
                        ft.Row(audyssey_buttons, spacing=6),
                        ft.Text("Late Night", size=12, color=TEXT_MUTED),
                        ft.Row(late_night_buttons, spacing=6),
                        ft.Divider(height=10, color=ft.Colors.BLUE_GREY_800),
                        dyn_eq_switch,
                        music_opt_switch,
                        cinema_filter_switch,
                    ],
                    spacing=8,
                ),
                padding=16,
                bgcolor=CARD_BG,
                border_radius=12,
            ),

            # Display, Sleep & Safety
            ft.Container(
                content=ft.Column(
                    [
                        ft.Text(
                            "DISPLAY, SLEEP & SAFETY",
                            size=11,
                            color=TEXT_MUTED,
                            weight=ft.FontWeight.BOLD,
                            style=ft.TextStyle(letter_spacing=1.5),
                        ),
                        ft.Text("Display Dimmer", size=12, color=TEXT_MUTED),
                        ft.Row(dimmer_buttons, spacing=6),
                        ft.Text("Sleep Timer", size=12, color=TEXT_MUTED),
                        ft.Row(sleep_buttons, spacing=6),
                        ft.Divider(height=10, color=ft.Colors.BLUE_GREY_800),
                        max_vol_label,
                        max_vol_slider,
                        ft.Divider(height=10, color=ft.Colors.BLUE_GREY_800),
                        ft.Text("Audio Signal", size=11, color=TEXT_MUTED, weight=ft.FontWeight.BOLD),
                        audio_detail_text,
                        ft.Text("Video Signal", size=11, color=TEXT_MUTED, weight=ft.FontWeight.BOLD),
                        video_detail_text,
                    ],
                    spacing=6,
                ),
                padding=16,
                bgcolor=CARD_BG,
                border_radius=12,
            ),
        ],
        spacing=12,
        scroll=ft.ScrollMode.AUTO,
        expand=True,
        visible=False,
    )

    tabs_stack = ft.Container(
        content=ft.Column([remote_view, sound_view], expand=True),
        padding=16,
        expand=True,
        disabled=True,
    )

    nav_bar = ft.NavigationBar(
        bgcolor=HEADER_BG,
        indicator_color=ft.Colors.BLUE_700,
        selected_index=0,
        on_change=lambda e: switch_tab(e.control.selected_index),
        destinations=[
            ft.NavigationBarDestination(
                icon=ft.Icons.SETTINGS_REMOTE_OUTLINED,
                selected_icon=ft.Icons.SETTINGS_REMOTE,
                label="Remote",
            ),
            ft.NavigationBarDestination(
                icon=ft.Icons.TUNE_OUTLINED,
                selected_icon=ft.Icons.TUNE,
                label="Sound",
            ),
        ],
    )

    # --- Status Syncing ---
    def reset_offline_ui(label: str, color: str, badge_color: str):
        nonlocal current_center, current_subwoofer, current_bass, current_treble
        connection_badge.bgcolor = badge_color
        connection_text.value = label
        connection_text.color = color
        tabs_stack.disabled = True
        signal_row.visible = False
        volume_text.value = "--"
        apply_mute_ui(False)
        for btn in source_buttons:
            btn.style = inactive_btn_style
        for btn in mode_buttons:
            btn.style = inactive_btn_style
        extra_mode_dropdown.value = None
        current_center = None
        current_subwoofer = None
        current_bass = None
        current_treble = None
        center_val_text.value = "--"
        subwoofer_val_text.value = "--"
        bass_val_text.value = "--"
        treble_val_text.value = "--"
        audio_detail_text.value = "--"
        video_detail_text.value = "--"

    async def update_ui_status():
        nonlocal is_updating, current_center, current_subwoofer, current_bass, current_treble
        if is_updating or is_closed:
            return
        is_updating = True

        try:
            if not onkyo.ip:
                reset_offline_ui("NO IP SET", ft.Colors.AMBER_400, ft.Colors.AMBER_500)
                return

            status = await asyncio.to_thread(onkyo.get_status)

            if status["online"]:
                connection_badge.bgcolor = ft.Colors.GREEN_500
                connection_text.value = "CONNECTED"
                connection_text.color = ft.Colors.GREEN_400
                tabs_stack.disabled = False

                is_on = bool(status["power"])
                apply_power_button(is_on)

                if status["dimmer"] is not None:
                    apply_dimmer_ui(status["dimmer"])

                if not is_on:
                    signal_row.visible = False
                    volume_text.value = "--"
                    apply_mute_ui(False)
                    return

                if status["volume"] is not None:
                    apply_volume_ui(status["volume"])

                if status["muted"] is not None:
                    apply_mute_ui(bool(status["muted"]))

                if status["source"] is not None:
                    apply_source_highlight(status["source"])

                if status["listening_mode"] is not None:
                    apply_mode_highlight(status["listening_mode"])

                audio_info = status.get("audio_info") or ""
                video_info = status.get("video_info") or ""
                signal_badge_text.value = audio_info or "Active (no signal details)"
                signal_row.visible = True
                audio_detail_text.value = audio_info or "--"
                video_detail_text.value = video_info or "--"

                apply_sleep_ui(status.get("sleep") or 0)

                current_center = status.get("center_level")
                center_val_text.value = format_db(current_center)

                current_subwoofer = status.get("subwoofer_level")
                subwoofer_val_text.value = format_db(current_subwoofer)

                current_bass = status.get("bass")
                bass_val_text.value = format_db(current_bass)

                current_treble = status.get("treble")
                treble_val_text.value = format_db(current_treble)

                set_choice_buttons(dyn_vol_buttons, status.get("dynamic_volume"))
                set_choice_buttons(audyssey_buttons, status.get("audyssey"))
                set_choice_buttons(late_night_buttons, status.get("late_night"))

                if status.get("dynamic_eq") is not None:
                    dyn_eq_switch.value = bool(status["dynamic_eq"])
                if status.get("music_optimizer") is not None:
                    music_opt_switch.value = bool(status["music_optimizer"])
                if status.get("cinema_filter") is not None:
                    cinema_filter_switch.value = bool(status["cinema_filter"])
            else:
                reset_offline_ui("OFFLINE", ft.Colors.RED_400, ft.Colors.RED_500)

        except asyncio.CancelledError:
            raise
        except Exception as e:
            print(f"Status update task error: {e}")
        finally:
            is_updating = False
            safe_update()

    # Background update listener loop
    async def listen_for_updates():
        nonlocal current_center, current_subwoofer, current_bass, current_treble
        try:
            if not onkyo.ip:
                await run_discovery(auto=True)
            else:
                await update_ui_status()

            while not is_closed:
                if not onkyo.ip:
                    await asyncio.sleep(2)
                    continue

                if not onkyo.is_online:
                    await update_ui_status()
                    await asyncio.sleep(5)
                    continue

                msg = await asyncio.to_thread(onkyo.get_message, 1.0)
                if msg:
                    cmd_name, val = msg
                    try:
                        if cmd_name == "system-power":
                            apply_power_button(bool(val))
                            if bool(val):
                                asyncio.create_task(update_ui_status())
                            else:
                                signal_row.visible = False
                        elif cmd_name == "master-volume" and isinstance(val, int):
                            apply_volume_ui(val)
                        elif cmd_name == "audio-muting":
                            apply_mute_ui(bool(val))
                        elif cmd_name == "input-selector":
                            apply_source_highlight(str(val))
                        elif cmd_name == "listening-mode":
                            apply_mode_highlight(str(val))
                        elif cmd_name == "audio-info":
                            info = str(val)
                            signal_badge_text.value = info or "Active"
                            signal_row.visible = True
                            audio_detail_text.value = info or "--"
                        elif cmd_name == "video-info":
                            video_detail_text.value = str(val) or "--"
                        elif cmd_name == "dimmer":
                            apply_dimmer_ui(str(val))
                        elif cmd_name == "sleep" and isinstance(val, int):
                            apply_sleep_ui(val)
                        elif cmd_name == "center-level":
                            current_center = val
                            center_val_text.value = format_db(val)
                        elif cmd_name == "subwoofer-level":
                            current_subwoofer = val
                            subwoofer_val_text.value = format_db(val)
                        elif cmd_name == "tone" and isinstance(val, tuple):
                            current_bass, current_treble = val
                            bass_val_text.value = format_db(current_bass)
                            treble_val_text.value = format_db(current_treble)
                        elif cmd_name == "dynamic-volume":
                            set_choice_buttons(dyn_vol_buttons, str(val))
                        elif cmd_name == "audyssey":
                            set_choice_buttons(audyssey_buttons, str(val))
                        elif cmd_name == "late-night":
                            set_choice_buttons(late_night_buttons, str(val))
                        elif cmd_name == "dynamic-eq":
                            dyn_eq_switch.value = bool(val)
                        elif cmd_name == "music-optimizer":
                            music_opt_switch.value = bool(val)
                        elif cmd_name == "cinema-filter":
                            cinema_filter_switch.value = bool(val)

                        safe_update()
                    except Exception as e:
                        print(f"Error handling unsolicited message: {e}")
        except asyncio.CancelledError:
            pass

    # --- Keyboard Shortcuts (Desktop) ---
    def handle_keyboard(e: ft.KeyboardEvent):
        if ip_focused or not onkyo.is_online:
            return
        key = (e.key or "").lower()
        if key == "arrow up":
            asyncio.create_task(handle_volume_step(1))
        elif key == "arrow down":
            asyncio.create_task(handle_volume_step(-1))
        elif key == "m":
            asyncio.create_task(handle_mute_toggle())

    page.on_keyboard_event = handle_keyboard

    # --- Root Layout ---
    root_container = ft.Container(
        content=ft.Column(
            [
                # Header Card
                ft.Container(
                    content=ft.Column(
                        [
                            ft.Row(
                                [
                                    ft.Row(
                                        [
                                            ft.Text(
                                                "AVR REMOTE",
                                                size=18,
                                                weight=ft.FontWeight.W_800,
                                                color=ft.Colors.WHITE,
                                                style=ft.TextStyle(letter_spacing=1.5),
                                            ),
                                            ft.Container(
                                                content=ft.Text(
                                                    f"v{APP_VERSION}",
                                                    size=10,
                                                    color=TEXT_MUTED,
                                                    weight=ft.FontWeight.W_600,
                                                ),
                                                bgcolor="#1E293B",
                                                padding=ft.Padding.symmetric(horizontal=6, vertical=2),
                                                border_radius=6,
                                            ),
                                        ],
                                        spacing=8,
                                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                    ),
                                    status_row,
                                ],
                                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                            ),
                            signal_row,
                            ft.Row(
                                [
                                    ip_input,
                                    discover_btn,
                                    power_btn,
                                ],
                                spacing=8,
                                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                            ),
                        ],
                        spacing=8,
                    ),
                    padding=16,
                    bgcolor=HEADER_BG,
                ),

                # Active Tab Content
                tabs_stack,

                # Bottom Navigation Bar
                nav_bar,
            ],
            spacing=0,
        ),
        bgcolor=BG_COLOR,
        expand=True,
    )

    def handle_close(e):
        nonlocal is_closed
        is_closed = True
        onkyo.disconnect()

    page.on_close = handle_close
    page.add(root_container)
    page.run_task(listen_for_updates)


if __name__ == "__main__":
    ft.run(main)
