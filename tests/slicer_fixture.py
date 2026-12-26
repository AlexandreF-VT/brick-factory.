"""Faux logiciel de découpe : mêmes arguments et mêmes fichiers que Bambu Studio."""

import json
import sys
from pathlib import Path

MACHINE = "Bambu Lab X2D 0.4 nozzle"
PROCESS = "0.12mm High Quality @BBL X2D"
FILAMENT = "Bambu ABS @BBL X2D 0.4 nozzle"
FINE_MACHINE = "Bambu Lab X2D 0.2 nozzle"
FINE_PROCESS = "0.08mm High Quality @BBL X2D 0.2 nozzle"
FINE_FILAMENT = "Bambu ABS @BBL X2D 0.2 nozzle"

_PROGRAM = """#!{python}
import json, sys, zipfile
from pathlib import Path

arguments = sys.argv[1:]
option = lambda name: arguments[arguments.index(name) + 1]
machine, process = (json.loads(Path(p).read_text()) for p in option("--load-settings").split(";"))
filament = json.loads(Path(option("--load-filaments")).read_text())
if Path({fail!r}).exists():
    sys.exit("error: plate is empty")
seen = {{"arguments": arguments, "process": process, "filament": filament, "machine": machine}}
Path({seen!r}).write_text(json.dumps(seen))
info = '''<config><plate>
<metadata key="prediction" value="3600.4"/><metadata key="weight" value="12.5"/>
<metadata key="outside" value="false"/>
<warning msg="bed_temperature_too_high_than_filament" level="1"/>
<warning msg="not_generate_timelapse" level="1"/>
</plate></config>'''
with zipfile.ZipFile(Path(option("--outputdir")) / option("--export-3mf"), "w") as archive:
    archive.writestr("Metadata/slice_info.config", info)
    archive.writestr("Metadata/plate_1.gcode", "; " + Path(arguments[-1]).name)
"""


def install(folder: Path) -> Path:
    """Crée le programme et ses profils. Il note ce qu'il reçoit dans ``seen.json``."""
    presets = folder / "resources" / "profiles" / "BBL"
    files = {
        "machine/base.json": {"nozzle": ["0.4"], "gcode": "G28", "instantiation": "false"},
        f"machine/{MACHINE}.json": {"inherits": "base", "gcode": "X2D"},
        "process/base.json": {"wall_loops": "2", "layer_height": "0.2"},
        f"process/{PROCESS}.json": {
            "inherits": "base",
            "layer_height": "0.12",
            "brim_type": ["no", "no"],
        },
        "filament/sub/base.json": {"filament_shrink": ["99%", "99%"]},
        "filament/start.json": {"start": "M140"},
        f"filament/{FILAMENT}.json": {"inherits": "base", "include": ["start"]},
        f"machine/{FINE_MACHINE}.json": {"inherits": "base", "nozzle": ["0.2"]},
        f"process/{FINE_PROCESS}.json": {"inherits": "base", "layer_height": "0.08"},
        f"filament/{FINE_FILAMENT}.json": {"inherits": "base", "include": ["start"]},
    }
    for name, content in files.items():
        path = presets / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(content))
    program = folder / "bin" / "bambu-studio"
    program.parent.mkdir()
    program.write_text(
        _PROGRAM.format(
            python=sys.executable, seen=str(folder / "seen.json"), fail=str(folder / "fail")
        )
    )
    program.chmod(0o755)
    return program
