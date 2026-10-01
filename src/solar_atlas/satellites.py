"""Official natural-satellite catalogues, preserved without invented positions."""
import hashlib
import json
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path

import httpx

from .data import HORIZONS_URL, JPLClient, atomic_bytes

TABLES = {
    "satellite-elements.html": "https://ssd.jpl.nasa.gov/sats/elem/",
    "satellite-physical.html": "https://ssd.jpl.nasa.gov/sats/phys_par/",
    "satellite-discovery.html": "https://ssd.jpl.nasa.gov/sats/discovery.html",
}


class TableParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.rows = []
        self.row = []
        self.cell = None

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self.row = []
        elif tag in {"td", "th"}:
            self.cell = ""

    def handle_data(self, data):
        if self.cell is not None:
            self.cell += data

    def handle_endtag(self, tag):
        if tag in {"td", "th"} and self.cell is not None:
            self.row.append(" ".join(self.cell.split()))
            self.cell = None
        elif tag == "tr" and self.row:
            self.rows.append(self.row)


def parse_elements(html):
    parser = TableParser()
    parser.feed(html)
    header = next(row for row in parser.rows if row[:4] == ["ID", "Planet", "Satellite", "Code"])
    return [dict(zip(header, row)) for row in parser.rows
            if len(row) == len(header) and row[0].isdigit() and row[3].isdigit()]


def parse_major_satellites(result):
    satellites = []
    for line in result.splitlines():
        try:
            code = int(line[:9])
        except ValueError:
            continue
        if 301 <= code <= 998 and code % 100 != 99:
            parent = (code//100)*100+99
        elif 50000 <= code < 90000:
            parent = (code//10000)*100+99
        elif len(str(code)) == 9 and str(code)[0] in {"1", "2"}:
            parent = int(str(code)[1:])
        else:
            continue
        name, designation = line[10:45].strip(), line[45:57].strip()
        satellites.append({"command": str(code), "name": name or designation,
                           "label": "Luna" if code == 301 else name or designation,
                           "designation": designation, "parent_command": str(parent),
                           "aliases": line[57:].strip(), "source": HORIZONS_URL})
    return satellites


def satellite_label(entry):
    sat = entry["sat"]
    if sat.get("sat_fullname") or sat.get("iau_name"):
        return sat.get("sat_fullname") or sat["iau_name"]
    if sat.get("prov_year") and sat.get("prov_num"):
        return f"S/{sat['prov_year']} ({sat['pdes']}) {sat['prov_num']}"
    return "Satélite sin designación de "+str(sat.get("fullname") or sat["pdes"])


def download_satellites(directory, progress=print, refresh=False):
    directory = Path(directory)
    target = directory / "full" / "satellites.json"
    if target.exists() and not refresh:
        return json.loads(target.read_text())
    sources = []
    with httpx.Client(timeout=120, follow_redirects=True) as client:
        for name, url in TABLES.items():
            path = directory / name
            if refresh or not path.exists():
                atomic_bytes(path, client.get(url).raise_for_status().content)
            sources.append({"url": url, "file": name,
                            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                            "saved_utc": datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat()})
    client = JPLClient(directory / "full", refresh)
    try:
        progress("JPL · inventario de satélites naturales y datos orbitales publicados")
        major = client.get(HORIZONS_URL, {"format": "json", "COMMAND": "'*'"})
        satellites = parse_major_satellites(major["result"])
        elements = parse_elements((directory / "satellite-elements.html").read_text())
        by_code = {row["Code"]: row for row in elements}
        for satellite in satellites:
            satellite["mean_elements"] = by_code.get(satellite["command"])
        minor = client.get("https://ssd-api.jpl.nasa.gov/sb_sat.api", {
            "orb": "true", "phys-par": "true", "fullname": "true",
            "class": "true", "confirmed": "all"})
        result = {"created_utc": datetime.now(timezone.utc).isoformat(),
                  "horizons_satellites": satellites, "mean_elements": elements,
                  "small_body_satellites": minor.get("data", []),
                  "small_body_satellites_count": int(minor["count"]),
                  "sources": sources+[{**source, "raw_file": "full/"+source["raw_file"]}
                                       for source in client.sources],
                  "position_policy": "Mean elements describe orbit geometry only; not used as ephemerides. "
                  "Entries without positional ephemerides remain in catalogue, without invented positions."}
        atomic_bytes(target, json.dumps(result, indent=2).encode())
        progress(f"Satélites: {len(satellites)} en Horizons · {len(elements)} órbitas medias · "
                 f"{int(minor['count'])} satélites de cuerpos menores")
        return result
    finally:
        client.close()
