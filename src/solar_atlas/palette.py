"""Colors for orbital classes and the atlas interface."""
import csv
from importlib.resources import files

import numpy as np

BACKGROUND = "#080e15"
TEXT = "#e6dfcf"
ACCENT = "#00ada7"
SUN = "#ffd393"


def load_palette():
    with files("solar_atlas").joinpath("assets/colors.csv").open() as stream:
        return {row["class"]: row["color"] for row in csv.DictReader(stream)}


COLORS = load_palette()


def rgba(hex_color: str, alpha: float = 1.0) -> np.ndarray:
    return np.array([int(hex_color[i:i + 2], 16) / 255 for i in (1, 3, 5)] + [alpha],
                    dtype=np.float32)


# Groups are presentation filters; the original JPL orbit class stays in each record.
GROUPS = {
    "MBA": ("Cinturón principal", "MBA"),
    "TJN": ("Troyanos de Júpiter", "TJN"),
    "OMB": ("Cinturón exterior", "OMB"),
    "IMB": ("Cinturón interior", "IMB"),
    "NEO": ("Cercanos a la Tierra", "APO"),
    "MCA": ("Cruzan Marte", "MCA"),
    "CEN": ("Centauros", "CEN"),
    "TNO": ("Transneptunianos", "TNO"),
    "COM": ("Cometas", "COM"),
    "AST": ("Otros asteroides", "AST"),
}


def group_for(orbit_class: str, kind: str) -> str:
    if kind.startswith("c"):
        return "COM"
    if orbit_class in {"APO", "ATE", "AMO", "IEO"}:
        return "NEO"
    return orbit_class if orbit_class in GROUPS else "AST"
