import asyncio
import os
import flet as ft
import eiscp
from controller import OnkyoController
from constants import Source, ListeningMode

# Default configuration (optional environment override)
DEFAULT_IP = os.environ.get("ONKYO_IP", "").strip()

async def main(page: ft.Page):
    page.title = "AVR Remote"
    page.theme_mode = ft.ThemeMode.DARK
    page.padding = 0  # Zero padding on page to let root container fill window
    
    # Configure desktop window options only on desktop platforms
    if page.platform in (ft.PagePlatform.WINDOWS, ft.PagePlatform.MACOS, ft.PagePlatform.LINUX):
        page.window.width = 480
        page.window.height = 840
        page.window.resizable = False
    
    async def load_saved_ip() -> str:
        try:
            saved = await page.shared_preferences.get("receiver_ip")
            if isinstance(saved, str) and saved.strip():
                return saved.strip()
        except Exception:
            pass
        return DEFAULT_IP

    async def save_ip(ip: str):
        try:
            await page.shared_preferences.set("receiver_ip", ip)
        except Exception:
            pass

    # Load stored IP address from cross-platform shared preferences
    receiver_ip = await load_saved_ip()
    onkyo = OnkyoController(receiver_ip)

    # State tracking
    is_updating = False

    # --- Theme & Colors ---
    BG_COLOR = "#0B0F19"
    CARD_BG = "#151F32"
    TEXT_MUTED = "#94A3B8"
    ACCENT_COLOR = "#00F2FE"  # Neon blue/cyan
    
    active_btn_style = ft.ButtonStyle(
        color=ft.Colors.WHITE,
        bgcolor=ft.Colors.BLUE_700,
        shape=ft.RoundedRectangleBorder(radius=8),
        padding=12,
    )
    
    inactive_btn_style = ft.ButtonStyle(
        color=TEXT_MUTED,
        bgcolor="#1E293B",
        shape=ft.RoundedRectangleBorder(radius=8),
        padding=12,
    )

    # --- UI Elements ---
    
    # Connection Badge
    connection_badge = ft.Container(
        width=10,
        height=10,
        border_radius=5,
        bgcolor=ft.Colors.RED_500,
    )
    
    connection_text = ft.Text("Connecting...", size=12, color=ft.Colors.RED_400, weight=ft.FontWeight.BOLD)
    
    # Status Row
    status_row = ft.Row(
        [connection_badge, connection_text],
        spacing=8,
        alignment=ft.MainAxisAlignment.START,
    )

    # IP Settings Row
    def on_ip_submit(e):
        asyncio.create_task(update_ip_setting(ip_input.value))

    ip_input = ft.TextField(
        value=receiver_ip,
        hint_text="Receiver IP",
        width=140,
        height=36,
        text_size=12,
        content_padding=ft.Padding.symmetric(horizontal=10),
        border_color=ft.Colors.BLUE_GREY_700,
        focused_border_color=ft.Colors.BLUE_400,
        on_submit=on_ip_submit,
    )

    async def update_ip_setting(ip):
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

    # Discover Button
    async def handle_discover(e):
        discover_btn.disabled = True
        discover_btn.content = "Scanning..."
        page.update()
        try:
            show_snack("Scanning network for Onkyo receivers...")
            receivers = await asyncio.to_thread(eiscp.eISCP.discover)
            if receivers:
                found_ip = receivers[0].host
                ip_input.value = found_ip
                await update_ip_setting(found_ip)
                show_snack(f"Receiver found at {found_ip}!")
            else:
                show_snack("No receivers found. Please enter IP manually.")
        except Exception as ex:
            show_snack(f"Scan failed: {ex}")
        finally:
            discover_btn.disabled = False
            discover_btn.content = "Scan"
            page.update()

    discover_btn = ft.Button(
        content="Scan",
        on_click=handle_discover,
        style=ft.ButtonStyle(color=ACCENT_COLOR),
    )

    # Power button
    async def handle_power_click(e):
        if not onkyo.is_online:
            show_snack("Receiver is offline. Cannot send command.")
            return
        
        is_on = "ON" in power_btn.content
        power_btn.disabled = True
        power_btn.content = "..."
        page.update()
        
        if is_on:
            await asyncio.to_thread(onkyo.power_off)
        else:
            await asyncio.to_thread(onkyo.power_on)
            
        await asyncio.sleep(1) # Let the receiver register state change
        await update_ui_status()
        power_btn.disabled = False
        page.update()

    power_btn = ft.Button(
        content="POWER",
        icon=ft.Icons.POWER_SETTINGS_NEW,
        style=ft.ButtonStyle(
            bgcolor=ft.Colors.RED_700,
            color=ft.Colors.WHITE,
            shape=ft.RoundedRectangleBorder(radius=10),
            padding=15,
        ),
        on_click=handle_power_click,
    )

    # Volume Controls
    volume_text = ft.Text("--", size=48, weight=ft.FontWeight.W_900, color=ft.Colors.WHITE)
    volume_slider = ft.Slider(min=0, max=80, divisions=80, active_color=ACCENT_COLOR, inactive_color=ft.Colors.BLUE_GREY_800)
    
    def on_volume_drag(e):
        vol = int(e.control.value)
        volume_text.value = f"{vol}"
        page.update()

    async def on_volume_drag_end(e):
        vol = int(e.control.value)
        await asyncio.to_thread(onkyo.set_volume, vol)

    volume_slider.on_change = on_volume_drag
    volume_slider.on_change_end = on_volume_drag_end

    async def handle_volume_step(delta):
        if not onkyo.is_online:
            return
        current_vol = int(volume_slider.value or 0)
        new_vol = max(0, min(80, current_vol + delta))
        volume_slider.value = new_vol
        volume_text.value = f"{new_vol}"
        page.update()
        await asyncio.to_thread(onkyo.set_volume, new_vol)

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

    # Source Grid Setup
    async def handle_source_click(e):
        if not onkyo.is_online:
            return
        selected_src = e.control.data
        for btn in source_buttons:
            btn.style = active_btn_style if btn.data == selected_src else inactive_btn_style
        page.update()
        await asyncio.to_thread(onkyo.set_source, selected_src)

    source_buttons = []
    for src in Source:
        source_buttons.append(
            ft.Button(
                content=src.value.upper(),
                data=src,
                style=inactive_btn_style,
                on_click=handle_source_click,
            )
        )

    # Listening Mode Grid Setup
    async def handle_mode_click(e):
        if not onkyo.is_online:
            return
        selected_mode = e.control.data
        for btn in mode_buttons:
            btn.style = active_btn_style if btn.data == selected_mode else inactive_btn_style
        page.update()
        await asyncio.to_thread(onkyo.set_listening_mode, selected_mode)

    # Popular modes to display as buttons
    popular_modes = [
        ListeningMode.STEREO,
        ListeningMode.DIRECT,
        ListeningMode.DOLBY_ATMOS,
        ListeningMode.MOVIE,
        ListeningMode.MUSIC,
        ListeningMode.ALL_STEREO,
    ]
    
    mode_buttons = []
    for mode in popular_modes:
        mode_buttons.append(
            ft.Button(
                content=mode.name.replace("_", " "),
                data=mode,
                style=inactive_btn_style,
                on_click=handle_mode_click,
            )
        )

    # Dropdown for additional modes
    async def on_extra_mode_select(e):
        if not onkyo.is_online or not extra_mode_dropdown.value:
            return
        mode_key = extra_mode_dropdown.value
        mode_enum = ListeningMode[mode_key]
        
        # Deselect grid mode buttons
        for btn in mode_buttons:
            btn.style = inactive_btn_style
        page.update()
        
        await asyncio.to_thread(onkyo.set_listening_mode, mode_enum)

    extra_modes = [m for m in ListeningMode if m not in popular_modes]
    extra_mode_dropdown = ft.Dropdown(
        label="Other Audio Modes",
        height=45,
        text_size=12,
        label_style=ft.TextStyle(color=TEXT_MUTED, size=12),
        border_color=ft.Colors.BLUE_GREY_700,
        options=[ft.dropdown.Option(key=m.name, text=m.value.replace("-", " ").capitalize()) for m in extra_modes],
        on_select=on_extra_mode_select,
    )

    # Controls Container (disabled when offline)
    controls_container = ft.Column(
        [
            # Volume Card
            ft.Container(
                content=ft.Column(
                    [
                        ft.Row(
                            [
                                ft.Text("MASTER VOLUME", size=11, color=TEXT_MUTED, weight=ft.FontWeight.BOLD, style=ft.TextStyle(letter_spacing=1.5)),
                            ],
                            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        ),
                        ft.Row(
                            [
                                vol_down_btn,
                                volume_text,
                                vol_up_btn,
                            ],
                            alignment=ft.MainAxisAlignment.SPACE_AROUND,
                        ),
                        volume_slider,
                    ],
                    alignment=ft.MainAxisAlignment.CENTER,
                    spacing=10,
                ),
                padding=20,
                bgcolor=CARD_BG,
                border_radius=12,
            ),
            
            ft.Container(height=10),

            # Sources Card
            ft.Container(
                content=ft.Column(
                    [
                        ft.Text("INPUT SOURCE", size=11, color=TEXT_MUTED, weight=ft.FontWeight.BOLD, style=ft.TextStyle(letter_spacing=1.5)),
                        ft.Container(height=4),
                        ft.GridView(
                            controls=source_buttons,
                            runs_count=3,
                            max_extent=140,
                            child_aspect_ratio=2.2,
                            spacing=8,
                            run_spacing=8,
                        ),
                    ]
                ),
                padding=18,
                bgcolor=CARD_BG,
                border_radius=12,
                expand=True,
            ),
            
            ft.Container(height=10),

            # Modes Card
            ft.Container(
                content=ft.Column(
                    [
                        ft.Text("LISTENING MODE", size=11, color=TEXT_MUTED, weight=ft.FontWeight.BOLD, style=ft.TextStyle(letter_spacing=1.5)),
                        ft.Container(height=4),
                        ft.GridView(
                            controls=mode_buttons,
                            runs_count=3,
                            max_extent=140,
                            child_aspect_ratio=2.2,
                            spacing=8,
                            run_spacing=8,
                        ),
                        ft.Container(height=5),
                        extra_mode_dropdown,
                    ]
                ),
                padding=18,
                bgcolor=CARD_BG,
                border_radius=12,
                expand=True,
            ),
        ],
        disabled=True, # Starts disabled, will enable once confirmed online
    )

    # Toast Notifier
    def show_snack(message):
        snack = ft.SnackBar(
            content=ft.Text(message, color=ft.Colors.WHITE),
            bgcolor=ft.Colors.BLUE_GREY_800,
        )
        page.show_dialog(snack)

    # --- Status Syncing ---
    async def update_ui_status():
        nonlocal is_updating
        if is_updating:
            return
        is_updating = True
        
        try:
            if not onkyo.ip:
                connection_badge.bgcolor = ft.Colors.AMBER_500
                connection_text.value = "NO IP SET"
                connection_text.color = ft.Colors.AMBER_400
                controls_container.disabled = True
                volume_text.value = "--"
                for btn in source_buttons:
                    btn.style = inactive_btn_style
                for btn in mode_buttons:
                    btn.style = inactive_btn_style
                extra_mode_dropdown.value = None
                return

            status = await asyncio.to_thread(onkyo.get_status)
            
            if status["online"]:
                connection_badge.bgcolor = ft.Colors.GREEN_500
                connection_text.value = "CONNECTED"
                connection_text.color = ft.Colors.GREEN_400
                controls_container.disabled = False
                
                # Power state
                power_val = status["power"]
                is_on = False
                if power_val and len(power_val) > 1:
                    is_on = "on" in str(power_val[1]).lower()
                
                if is_on:
                    power_btn.content = "POWER ON"
                    power_btn.icon = ft.Icons.POWER_SETTINGS_NEW
                    power_btn.style = ft.ButtonStyle(bgcolor=ft.Colors.GREEN_600, color=ft.Colors.WHITE)
                else:
                    power_btn.content = "STANDBY"
                    power_btn.icon = ft.Icons.POWER_SETTINGS_NEW
                    power_btn.style = ft.ButtonStyle(bgcolor=ft.Colors.RED_700, color=ft.Colors.WHITE)
                
                # Volume state
                vol_val = status["volume"]
                if vol_val and len(vol_val) > 1:
                    try:
                        vol = int(vol_val[1])
                        volume_slider.value = vol
                        volume_text.value = f"{vol}"
                    except ValueError:
                        pass
                
                # Active Source state
                src_val = status["source"]
                if src_val and len(src_val) > 1:
                    active_src_str = str(src_val[1]).lower()
                    for btn in source_buttons:
                        if btn.data.value.lower() in active_src_str:
                            btn.style = active_btn_style
                        else:
                            btn.style = inactive_btn_style
                
                # Active Listening Mode state
                mode_val = status["listening_mode"]
                if mode_val and len(mode_val) > 1:
                    active_mode_str = str(mode_val[1]).lower()
                    # Check popular modes
                    found_mode = None
                    for btn in mode_buttons:
                        if btn.data.value.lower() in active_mode_str:
                            btn.style = active_btn_style
                            found_mode = btn.data
                        else:
                            btn.style = inactive_btn_style
                    
                    # Update dropdown if it's one of the extra modes
                    if not found_mode:
                        for m in extra_modes:
                            if m.value.lower() in active_mode_str:
                                extra_mode_dropdown.value = m.name
                                break
                    else:
                        extra_mode_dropdown.value = None
            else:
                connection_badge.bgcolor = ft.Colors.RED_500
                connection_text.value = "OFFLINE"
                connection_text.color = ft.Colors.RED_400
                controls_container.disabled = True
                volume_text.value = "--"
                for btn in source_buttons:
                    btn.style = inactive_btn_style
                for btn in mode_buttons:
                    btn.style = inactive_btn_style
                extra_mode_dropdown.value = None
                
        except Exception as e:
            print(f"Status update task error: {e}")
        finally:
            is_updating = False
            page.update()

    # Background update listener loop
    async def listen_for_updates():
        # First query status once to populate the UI at startup
        await update_ui_status()
        
        while True:
            if not onkyo.ip:
                await asyncio.sleep(2)
                continue

            if not onkyo.is_online:
                # If receiver is offline, try to re-query status and wait a bit
                await update_ui_status()
                await asyncio.sleep(5)
                continue
            
            # Read messages from the socket (timeout is 1 second)
            msg = await asyncio.to_thread(onkyo.get_message, 1.0)
            if msg:
                cmd_name, val = msg
                try:
                    if cmd_name == 'system-power':
                        is_on = "on" in str(val).lower()
                        if is_on:
                            power_btn.content = "POWER ON"
                            power_btn.icon = ft.Icons.POWER_SETTINGS_NEW
                            power_btn.style = ft.ButtonStyle(bgcolor=ft.Colors.GREEN_600, color=ft.Colors.WHITE)
                        else:
                            power_btn.content = "STANDBY"
                            power_btn.icon = ft.Icons.POWER_SETTINGS_NEW
                            power_btn.style = ft.ButtonStyle(bgcolor=ft.Colors.RED_700, color=ft.Colors.WHITE)
                    
                    elif cmd_name == 'master-volume':
                        try:
                            vol = int(val)
                            volume_slider.value = vol
                            volume_text.value = f"{vol}"
                        except ValueError:
                            pass
                    
                    elif cmd_name == 'input-selector':
                        active_src_str = str(val).lower()
                        for btn in source_buttons:
                            if btn.data.value.lower() in active_src_str:
                                btn.style = active_btn_style
                            else:
                                btn.style = inactive_btn_style
                    
                    elif cmd_name == 'listening-mode':
                        active_mode_str = str(val).lower()
                        found_mode = None
                        for btn in mode_buttons:
                            if btn.data.value.lower() in active_mode_str:
                                btn.style = active_btn_style
                                found_mode = btn.data
                            else:
                                btn.style = inactive_btn_style
                        
                        if not found_mode:
                            for m in extra_modes:
                                if m.value.lower() in active_mode_str:
                                    extra_mode_dropdown.value = m.name
                                    break
                        else:
                            extra_mode_dropdown.value = None
                    
                    page.update()
                except Exception as e:
                    print(f"Error handling unsolicited message: {e}")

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
                                    ft.Text("AVR REMOTE", size=18, weight=ft.FontWeight.W_800, color=ft.Colors.WHITE, style=ft.TextStyle(letter_spacing=1.5)),
                                    status_row,
                                ],
                                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                            ),
                            ft.Row(
                                [
                                    ip_input,
                                    discover_btn,
                                    power_btn,
                                ],
                                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                            ),
                        ],
                        spacing=10,
                    ),
                    padding=16,
                    bgcolor="#111B2D",
                ),
                
                # Controls Card Container (scrollable)
                ft.Container(
                    content=controls_container,
                    padding=16,
                    expand=True,
                ),
            ],
            spacing=0,
        ),
        bgcolor=BG_COLOR,
        expand=True,
    )

    def handle_close(e):
        onkyo.disconnect()

    page.on_close = handle_close
    page.add(root_container)
    
    # Start background loop
    page.run_task(listen_for_updates)

if __name__ == "__main__":
    ft.run(main)