"""Colours and fonts shared by every window: deep navy with Tin's icon blue."""
C = {
    "bg": "#0C1229",       # deep navy (the dark end of the app icon's blue)
    "card": "#131B38",
    "card2": "#1B2549",
    "border": "#2A3763",
    "text": "#EEF2FF",
    "muted": "#8F9BC6",
    "accent": "#3B76FF",   # Tin blue (same as the app icon)
    "accent2": "#8DB1FF",  # light blue (hover, highlights)
    "green": "#4C8DFF",    # "ready / listening" - kept blue on purpose
    "purple": "#8FA9FF",   # "thinking"
    "blue": "#5B8CFF",
    "yellow": "#E3B341",
    "red": "#E5484D",
    "ink": "#FFFFFF",      # text on blue buttons
}

FONT = ("Segoe UI", 10)
FONT_B = ("Segoe UI Semibold", 10)
FONT_S = ("Segoe UI", 9)
FONT_H1 = ("Segoe UI Semibold", 20)
FONT_H2 = ("Segoe UI Semibold", 12)
ICON_FONTS = ("Segoe Fluent Icons", "Segoe MDL2 Assets")

ACCENTS = {
    "blue": ("#3B76FF", "#8DB1FF"),
    "teal": ("#0FA3A3", "#6FD6D0"),
    "purple": ("#7C4DFF", "#B39DFF"),
    "orange": ("#F07A1A", "#FFB070"),
    "red": ("#E5484D", "#F59A9D"),
    "green": ("#1F9D55", "#7ED3A4"),
}
LIGHT = {"bg": "#F4F5F7", "card": "#FFFFFF", "card2": "#ECEEF2", "border": "#D9DCE2", "text": "#16181D",
         "muted": "#646A75"}


# a wide palette for the colour picker
SWATCHES = [
    "#2F6BFF", "#4C8DFF", "#00B3FF", "#0FA3A3", "#17B890", "#1F9D55", "#5DBB2E", "#A3C523",
    "#E3B341", "#F28C28", "#F07A1A", "#E5484D", "#E53170", "#D6409F", "#A24BFF", "#7C4DFF",
    "#5A63FF", "#8B5A2B", "#5B6472", "#111318",
]


def _lighten(hexcol, f=0.45):
    r, g, b = int(hexcol[1:3], 16), int(hexcol[3:5], 16), int(hexcol[5:7], 16)
    return "#%02x%02x%02x" % (int(r + (255 - r) * f), int(g + (255 - g) * f), int(b + (255 - b) * f))


def resolve(accent):
    """Return (accent_hex, light_hex) for a preset name or a #rrggbb value."""
    if isinstance(accent, str) and accent.lower() in ("#2f6bff", "blue"):
        return ACCENTS["blue"]  # the old Tin blue -> the new icon blue
    if isinstance(accent, str) and accent.startswith("#") and len(accent) == 7:
        try:
            int(accent[1:], 16)
            return accent, _lighten(accent)
        except ValueError:
            pass
    return ACCENTS.get(accent, ACCENTS["blue"])


def apply(accent="blue", light=False):
    """Change the colours in place (call before any window is built)."""
    a, a2 = resolve(accent)
    C["accent"], C["accent2"], C["green"], C["blue"] = a, a2, a, a
    if light:
        C.update(LIGHT)


# ---------------- themes (Settings › Theme; applied when Tin starts) ----------------
THEMES = {
    "onyx": {"bg": "#0B0B0C", "card": "#151517", "card2": "#1D1D20", "border": "#29292D", "text": "#F5F5F7",
             "muted": "#8E8E93"},  # clean black, like a phone's notch: no glow, no gradients
    "navy": {},  # the older blue look
    "midnight": {"bg": "#0B0B0F", "card": "#14141B", "card2": "#1C1C26", "border": "#2C2C3A", "text": "#F2F2F7",
                 "muted": "#9A9AAE"},
    "ocean": {"bg": "#061B24", "card": "#0B2833", "card2": "#113745", "border": "#1D4D5E", "text": "#E8FAFF",
              "muted": "#86AEBB"},
    "graphite": {"bg": "#16181D", "card": "#1E2128", "card2": "#272B34", "border": "#363B47", "text": "#F1F3F7",
                 "muted": "#99A0AE"},
    "plum": {"bg": "#170F24", "card": "#211634", "card2": "#2B1E44", "border": "#3E2D5E", "text": "#F5EEFF",
             "muted": "#A895C6"},
}
# the bar's panel colours for each theme (top of gradient, bottom, thin edge)
PANELS = {
    "onyx": ((0, 0, 0), (0, 0, 0), (34, 34, 38)),
    "navy": ((24, 33, 70), (12, 18, 41), (58, 74, 128)),
    "midnight": ((26, 26, 34), (10, 10, 14), (60, 60, 76)),
    "ocean": ((14, 48, 60), (6, 27, 36), (40, 96, 114)),
    "graphite": ((40, 43, 52), (22, 24, 29), (70, 76, 90)),
    "plum": ((44, 30, 68), (23, 15, 36), (86, 64, 124)),
}
CURRENT = "onyx"
# the bar's status colours per theme (others keep the blue ones)
QUIET_STATUS = {"onyx"}


def apply_theme(name):
    """Switch every window's colours (call before windows are made)."""
    global CURRENT
    if name not in THEMES:
        name = "onyx"
    CURRENT = name
    C.update(THEMES[name])
