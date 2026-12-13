"""Local appearance preferences for the interactive terminal only."""

from dataclasses import replace
from pathlib import Path
from tempfile import NamedTemporaryFile

from rich.text import Text
from textual.app import ComposeResult
from textual.color import Color
from textual.containers import Vertical
from textual.theme import Theme
from textual.widgets import Label, OptionList

from ..core import account
from .dialogs import Dialog


def palette(name, primary, accent, background, surface, panel, foreground, *, dark=True):
    return Theme(
        name=name, primary=primary, accent=accent, secondary=accent,
        background=background, surface=surface, panel=panel, foreground=foreground,
        error="#fa8986" if dark else "#aa3444", dark=dark,
    )


THEMES = (
    palette("ember", "#ef9775", "#efb877", "#191817", "#242220", "#302c29", "#eee9e2"),
    palette("tide", "#65d6e3", "#92baff", "#0e1722", "#142334", "#20334a", "#e2edf9"),
    palette("grove", "#9bd6a4", "#dbce89", "#101c19", "#192923", "#243b32", "#e3eee4"),
    palette("iris", "#beabff", "#f0a6c7", "#181622", "#242032", "#332c46", "#f0ebff"),
    palette("linen", "#a74528", "#81541e", "#faf6ed", "#f3ecdf", "#e8dfd1", "#352f29", dark=False),
    palette("high-contrast", "#ffff00", "#00ffff", "#000000", "#000000", "#242424", "#ffffff"),
)
DEFAULT = THEMES[0].name


def _luminance(color: Color) -> float:
    def linear(value):
        v = value / 255
        return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4

    return 0.2126 * linear(color.r) + 0.7152 * linear(color.g) + 0.0722 * linear(color.b)


def _readable(ink: Color, backgrounds: list[Color]) -> str:
    """Keep the theme hue and adjust only as far as needed for text contrast."""
    levels = [_luminance(bg) + 0.05 for bg in backgrounds]
    target = Color.parse("white" if min(levels) < 0.23 else "black")
    for step in range(21):
        candidate = ink.blend(target, step / 20)
        level = _luminance(candidate) + 0.05
        if all(max(level, bg) / min(level, bg) >= 4.5 for bg in levels):
            return candidate.hex
    return target.hex


def text_colors(variables: dict[str, str], ansi: bool, monochrome: bool = False, *,
                high_contrast: bool = False) -> dict[str, str]:
    # ANSI palettes belong to the terminal. Opacity cannot distinguish two
    # uses of the same indexed color, so use an explicit selection pair.
    if ansi:
        return {
            "ui-text": "ansi_default", "ui-muted": "ansi_default",
            "ui-primary": "ansi_default", "ui-accent": "ansi_default",
            "ui-error": "ansi_default", "ui-selected": "ansi_bright_white",
            "ui-highlight": "ansi_blue", "ui-on-primary": "ansi_default",
            "ui-on-error": "ansi_default",
        }
    def color(key):
        value = Color.parse(variables[key])
        return value.monochrome if monochrome else value

    backgrounds = [color("background"), color("surface")]
    primary = color("primary")
    selected = backgrounds[0].blend(primary, 0.18)
    if high_contrast:
        selected = primary
    foreground = color("foreground")
    return {
        "ui-text": _readable(foreground, backgrounds + [color("panel")]),
        "ui-muted": _readable(backgrounds[0].blend(foreground, 0.72), backgrounds),
        "ui-primary": _readable(primary, backgrounds),
        "ui-on-primary": "black" if _luminance(primary) >= 0.18 else "white",
        "ui-on-error": "black" if _luminance(color("error")) >= 0.18 else "white",
        "ui-accent": _readable(color("accent"), backgrounds),
        "ui-error": _readable(color("error"), backgrounds),
        "ui-highlight": selected.hex,
        "ui-selected": "black" if high_contrast else _readable(primary, [selected]),
    }


def install_themes(app):
    if app.no_color:
        # Textual's monochrome filter converts indexed ANSI colors (including
        # the terminal defaults) to black. Supply RGB shades for that filter.
        for mode in ("dark", "light"):
            base = app.available_themes[f"textual-{mode}"]
            app.register_theme(replace(base, name=f"ansi-{mode}"))
    for theme in THEMES:
        app.register_theme(theme)
    try:
        saved = (account.DATA_DIR / "theme").read_text(encoding="utf-8").strip()
    except (OSError, UnicodeError):
        saved = DEFAULT
    app.theme = saved if saved in app.available_themes else DEFAULT


def save_theme(name: str):
    account.DATA_DIR.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=account.DATA_DIR, mode="w", delete_on_close=False) as tmp:
        tmp.write(name + "\n")
        tmp.close()
        Path(tmp.name).replace(account.DATA_DIR / "theme")


class ThemeList(OptionList):
    def __init__(self, rows: list[Text], modes: list[str]):
        self.rows = rows
        self.modes = modes
        self.show_modes = False
        super().__init__(*rows, id="themes")

    def on_resize(self):
        # The longest theme name occupies 20 cells. Drop the mode column
        # before it wraps and doubles the height of each option.
        show_modes = self.scrollable_content_region.width >= 33
        if show_modes != self.show_modes:
            self.show_modes = show_modes
            for index, row in enumerate(self.rows):
                label = row.copy()
                if show_modes:
                    label.pad_right(28 - label.cell_len)
                    label.append(self.modes[index])
                self.replace_option_prompt_at_index(index, label)
        self.call_after_refresh(self.scroll_to_highlight)


class ThemePicker(Dialog):
    def compose(self) -> ComposeResult:
        self.original = self.app.theme
        names = [theme.name for theme in THEMES]
        names.extend(sorted(set(self.app.available_themes) - set(names)))
        self.names = names
        options = []
        modes = []
        for name in names:
            theme = self.app.available_themes[name]
            row = Text("✓ " if name == self.original else "  ", no_wrap=True, overflow="crop")
            for color in (theme.primary, theme.accent, theme.panel):
                row.append("█", style=color if color and color.startswith("#") else "dim")
            row.append(f"  {name.title()}")
            modes.append("Dark" if theme.dark else "Light")
            options.append(row)
        with Vertical(classes="dialog", id="theme-picker"):
            yield Label("Choose a theme", classes="heading")
            yield ThemeList(options, modes)
            yield Label("↑↓ Preview  Enter Save  Esc ↩", id="theme-hint")

    def on_mount(self):
        choices = self.query_one(OptionList)
        choices.highlighted = self.names.index(self.original)
        choices.focus()

    def on_option_list_option_highlighted(self, event: OptionList.OptionHighlighted):
        event.stop()
        self.app.theme = self.names[event.option_index]

    def on_option_list_option_selected(self, event: OptionList.OptionSelected):
        event.stop()
        self.dismiss(self.names[event.option_index])
