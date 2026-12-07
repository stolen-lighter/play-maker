from collections.abc import Callable
from pathlib import Path
import threading

import readchar
from rich.console import Console, Group, RenderableType
from rich.live import Live
from rich.panel import Panel
from rich.text import Text

from play_maker.ui.menu import Menu, MenuItem


class MenuNavigator:
    """Manages menu navigation stack, keyboard events, task logs, and status banners."""

    def __init__(
        self,
        root_menu: Menu,
        console: Console | None = None,
        log_file_path: Path | None = None,
        key_reader: Callable[[], str] = readchar.readkey,
    ) -> None:
        self._stack: list[Menu] = [root_menu]
        self._console: Console = console or Console()
        self._log_file_path: Path | None = log_file_path
        self._key_reader: Callable[[], str] = key_reader
        self._status: tuple[str, str] | None = None
        self._lock: threading.Lock = threading.Lock()
        self._log_lines: list[str] = []
        self._scroll_offset: int = 0
        self._follow_tail: bool = True
        self._task_running: bool = False
        self._viewing_logs: bool = False
        self._active_task_title: str = ""
        self._live: Live | None = None

    @property
    def current(self) -> Menu:
        return self._stack[-1]

    def push(self, menu: Menu) -> None:
        menu.selected_index = 0
        self._status = None
        self._stack.append(menu)

    def pop(self) -> None:
        if len(self._stack) > 1:
            self._status = None
            _ = self._stack.pop()

    def _viewport_height(self) -> int:
        return max(6, self._console.size.height - 10)

    def log(self, message: str) -> None:
        """Append a message to the task log buffer and refresh the active Live view."""
        incoming = message.splitlines() or [""]
        with self._lock:
            self._log_lines.extend(incoming)
            if self._follow_tail:
                max_offset = max(0, len(self._log_lines) - self._viewport_height())
                self._scroll_offset = max_offset
            live = self._live if self._task_running else None

        if live is not None:
            live.update(self._render_view(), refresh=True)

    def _scroll_logs(self, delta: int) -> None:
        viewport = self._viewport_height()
        with self._lock:
            max_offset = max(0, len(self._log_lines) - viewport)
            next_offset = max(0, min(max_offset, self._scroll_offset + delta))
            self._scroll_offset = next_offset
            self._follow_tail = next_offset >= max_offset

    def _jump_logs(self, to_end: bool) -> None:
        viewport = self._viewport_height()
        with self._lock:
            max_offset = max(0, len(self._log_lines) - viewport)
            self._scroll_offset = max_offset if to_end else 0
            self._follow_tail = to_end

    def _render_log_view(self) -> Panel:
        viewport = self._viewport_height()
        with self._lock:
            total = len(self._log_lines)
            max_offset = max(0, total - viewport)
            if self._follow_tail:
                self._scroll_offset = max_offset
            else:
                self._scroll_offset = min(self._scroll_offset, max_offset)
            start = self._scroll_offset
            visible = self._log_lines[start : start + viewport]

        if visible:
            body = Text("\n".join(visible), no_wrap=False)
        elif self._task_running:
            body = Text("Waiting for output...", style="dim")
        else:
            body = Text("(No output)", style="dim")

        end = start + len(visible)
        range_label = f"Lines {start + 1}-{end} of {total}" if total else "0 lines"
        if self._task_running:
            title = f"[bold yellow]Running: {self._active_task_title}[/bold yellow]"
            subtitle = f"[dim]{range_label}[/dim]"
            border_style = "yellow"
        else:
            title = f"[bold cyan]{self._active_task_title}[/bold cyan]"
            subtitle = (
                f"[dim]{range_label} • ↑/↓/PgUp/PgDn Scroll • Home/End • Enter/Esc Menu[/dim]"
            )
            border_style = "cyan"

        return Panel(
            body,
            title=title,
            subtitle=subtitle,
            border_style=border_style,
            expand=True,
        )

    def _render_view(self) -> RenderableType:
        primary: RenderableType = (
            self._render_log_view()
            if self._viewing_logs
            else self.current.render(can_go_back=len(self._stack) > 1)
        )
        if not self._status:
            return primary

        style, message = self._status
        status_subtitle = (
            f"[dim]Log: {self._log_file_path}[/dim]"
            if self._viewing_logs and not self._task_running and self._log_file_path is not None
            else ("[dim]Press any key to dismiss[/dim]" if not self._viewing_logs else None)
        )
        status_panel = Panel(
            Text(message),
            border_style=style,
            title="[bold]Status[/bold]",
            subtitle=status_subtitle,
            expand=self._viewing_logs,
        )
        return Group(primary, status_panel)

    def _handle_log_key(self, key: str) -> bool:
        """Process a keypress while viewing task output. Returns False to quit the app."""
        viewport = self._viewport_height()
        if key in (readchar.key.UP, "k"):
            self._scroll_logs(-1)
        elif key in (readchar.key.DOWN, "j"):
            self._scroll_logs(1)
        elif key == readchar.key.PAGE_UP:
            self._scroll_logs(-viewport)
        elif key == readchar.key.PAGE_DOWN:
            self._scroll_logs(viewport)
        elif key in (readchar.key.HOME, "g"):
            self._jump_logs(to_end=False)
        elif key in (readchar.key.END, "G"):
            self._jump_logs(to_end=True)
        elif key in (readchar.key.ENTER, "\r", "\n", readchar.key.ESC, "q", "Q"):
            self._viewing_logs = False
            self._status = None
        elif key == readchar.key.CTRL_C:
            return False
        return True

    def _handle_selection(
        self,
        chosen: MenuItem,
        live: Live,
    ) -> tuple[bool, Callable[[], None] | None]:
        """Process an Enter press on the selected MenuItem.

        Returns (keep_running, pending_prompt_task).
        """
        if chosen.submenu is not None:
            self.push(chosen.submenu)
            return True, None
        if chosen.nav == "EXIT":
            return False, None
        if chosen.nav == "BACK":
            self.pop()
            return True, None
        if chosen.task is not None:
            if chosen.interactive_prompt:
                return True, chosen.task
            self._run_task(live, chosen.display_label, chosen.task)
        return True, None

    def run(self) -> None:
        """Start the interactive key-handling loop until the user exits."""
        running = True
        while running and self._stack:
            pending_prompt_task: Callable[[], None] | None = None

            with Live(
                self._render_view(),
                console=self._console,
                auto_refresh=False,
                transient=True,
            ) as live:
                while self._stack:
                    key = self._key_reader()

                    if self._viewing_logs:
                        if not self._handle_log_key(key):
                            running = False
                            break
                        live.update(self._render_view(), refresh=True)
                        continue

                    # Dismiss any active status/error banner on the very next keypress
                    had_status = self._status is not None
                    self._status = None

                    if key == readchar.key.UP:
                        self.current.move_up()
                    elif key == readchar.key.DOWN:
                        self.current.move_down()
                    elif key == readchar.key.ESC:
                        if not had_status:
                            self.pop()
                    elif key in (readchar.key.ENTER, "\r", "\n"):
                        # If an error banner was visible, Enter dismisses it first instead of re-running
                        if had_status:
                            live.update(self._render_view(), refresh=True)
                            continue

                        keep_running, pending_prompt_task = self._handle_selection(
                            self.current.selected_item,
                            live,
                        )
                        if not keep_running:
                            running = False
                            break
                        if pending_prompt_task is not None:
                            break
                    elif key in ("q", "Q", readchar.key.CTRL_C):
                        running = False
                        break

                    live.update(self._render_view(), refresh=True)

            if pending_prompt_task is not None:
                try:
                    pending_prompt_task()
                    self._status = ("green", "✓ Setting saved.")
                except (Exception, SystemExit) as exc:
                    self._status = ("red", f"Error: {exc}")

    def _run_task(
            self,
            live: Live,
            title: str,
            task: Callable[[], None],
        ) -> None:
            """Run a menu task in a background thread while keeping the Live log view responsive."""
            with self._lock:
                self._log_lines.clear()
                self._scroll_offset = 0
                self._follow_tail = True
                self._active_task_title = title
                self._task_running = True
                self._viewing_logs = True
                self._live = live

            self._status = ("yellow", "Running task...")
            live.update(self._render_view(), refresh=True)

            def worker() -> None:
                try:
                    task()
                    self._status = ("green", "✓ Completed successfully.")
                except (Exception, SystemExit) as exc:
                    error_msg = f"Error: {exc}"
                    self.log(error_msg)
                    self._status = ("red", error_msg)
                finally:
                    with self._lock:
                        self._task_running = False
                        self._live = None

            thread = threading.Thread(target=worker, daemon=True)
            thread.start()

            while thread.is_alive():
                live.update(self._render_view(), refresh=True)
                thread.join(timeout=0.1)

            live.update(self._render_view(), refresh=True)
