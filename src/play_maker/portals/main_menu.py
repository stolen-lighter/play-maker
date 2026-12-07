from play_maker.state import AppContext
from play_maker.ui.menu import Menu, MenuItem


def build_main_menu(ctx: AppContext, settings_menu: Menu) -> Menu:
    """Build the root interactive menu backed by the shared AppContext."""
    return Menu(
        title="Play-Maker",
        items=[
            MenuItem("1. Export MP3s → CSV", task=ctx.run_export),
            MenuItem("2. Upload CSVs → Spotify", task=ctx.run_upload),
            MenuItem("3. Diagnose Playlists", task=ctx.run_diagnose),
            MenuItem("4. Run Full Pipeline (All)", task=ctx.run_all),
            MenuItem("Settings", submenu=settings_menu),
            MenuItem("Exit", nav="EXIT"),
        ],
    )
