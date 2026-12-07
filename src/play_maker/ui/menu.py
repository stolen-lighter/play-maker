from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from rich.panel import Panel
from rich.table import Table
from rich.text import Text

NavAction = Literal["EXIT", "BACK"]


@dataclass
class MenuItem:
    """Represents a single selectable row in a terminal Menu."""

    label: str | Callable[[], str]
    submenu: "Menu | None" = None
    task: Callable[[], None] | None = None
    nav: NavAction | None = None
    interactive_prompt: bool = False

    @property
    def display_label(self) -> str:
        return self.label() if callable(self.label) else self.label


class Menu:
    """Navigable list of MenuItems rendered as a Rich Panel."""

    def __init__(self, title: str, items: list[MenuItem]) -> None:
        self.title: str = title
        self.items: list[MenuItem] = items
        self.selected_index: int = 0

    def move_up(self) -> None:
        self.selected_index = (self.selected_index - 1) % len(self.items)

    def move_down(self) -> None:
        self.selected_index = (self.selected_index + 1) % len(self.items)

    @property
    def selected_item(self) -> MenuItem:
        return self.items[self.selected_index]

    def render(self, can_go_back: bool = False) -> Panel:
        table = Table.grid(padding=(0, 2))
        table.add_column(width=3)
        table.add_column()

        for idx, item in enumerate(self.items):
            suffix = " →" if item.submenu else ""
            if idx == self.selected_index:
                pointer = Text("❯", style="bold cyan")
                label = Text(f"{item.display_label}{suffix}", style="bold white on blue")
            else:
                pointer = Text(" ")
                label = Text(f"{item.display_label}{suffix}", style="dim white")
            table.add_row(pointer, label)

        hint = "↑/↓ Move • Enter Select" + (" • Esc Back" if can_go_back else "") + " • q Quit"
        return Panel(
            table,
            title=f"[bold cyan]{self.title}[/bold cyan]",
            subtitle=f"[dim]{hint}[/dim]",
            border_style="cyan",
            expand=False,
        )
