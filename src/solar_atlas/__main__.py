import argparse
import json
import sys
from pathlib import Path

from .data import PROFILES, DataError, default_data_dir, fetch_snapshot, load_snapshot


def main():
    parser = argparse.ArgumentParser(description="Solar Atlas · 3D · NASA/JPL")
    parser.add_argument("command", nargs="?", choices=["view", "fetch", "info", "benchmark", "compact", "black-hole", "galaxy"],
                        default="view")
    ready = default_data_dir() / "full" / "satellites.json"
    parser.add_argument("--profile", choices=list(PROFILES), default="full" if ready.exists() else "standard")
    parser.add_argument("--data-dir", type=Path, default=default_data_dir())
    parser.add_argument("--refresh", action="store_true", help="Actualizar la caché desde JPL")
    parser.add_argument("--date", help="Fecha UTC de referencia para fetch: YYYY-MM-DD")
    parser.add_argument("--screenshot", type=Path, help="Guardar la ventana y salir (verificación)")
    parser.add_argument("--smoke", action="store_true", help="Ejercitar la vista y salir")
    args = parser.parse_args()
    try:
        if args.command == "compact":
            from .catalog import compact_catalog
            compact_catalog(args.data_dir)
        elif args.command == "fetch":
            fetch_snapshot(args.data_dir, args.profile, args.refresh, reference_date=args.date)
        elif args.command == "info":
            print(json.dumps(load_snapshot(args.data_dir, args.profile).manifest, indent=2))
        elif args.command == "benchmark":
            from .benchmark import run_benchmark
            run_benchmark(load_snapshot(args.data_dir, args.profile))
        else:
            from vispy import app as vispy_app
            vispy_app.use_app("pyside6")
            from PySide6 import QtCore, QtWidgets

            application = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
            if args.command == "black-hole":
                from .black_hole import BlackHoleWindow
                window = BlackHoleWindow()
            else:
                from .ui import AtlasWindow
                window = AtlasWindow(args.data_dir, args.profile, args.refresh)
            window.show()
            if args.command == "galaxy":
                window.open_galaxy()
            if args.screenshot or args.smoke:
                attempts = [0]

                def capture():
                    attempts[0] += 1
                    black_hole = args.command == "black-hole"
                    ready = window.canvas.table is not None if black_hole else window.atlas is not None
                    if not ready:
                        if attempts[0] < 180 and (black_hole or not window.retry.isVisible()):
                            QtCore.QTimer.singleShot(1000, capture)
                            return
                        print("ERROR: no se pudo cargar la escena", file=sys.stderr)
                        application.exit(1)
                        return
                    try:
                        if args.smoke:
                            if black_hole:
                                from .black_hole_validation import smoke_black_hole
                                smoke_black_hole(window)
                            elif args.command == "galaxy":
                                from .galaxy_validation import smoke_galaxy
                                smoke_galaxy(window)
                            else:
                                from .verification import smoke_scene
                                smoke_scene(window)
                        if args.screenshot:
                            args.screenshot.parent.mkdir(parents=True, exist_ok=True)
                            window.grab().save(str(args.screenshot))
                            print(f"Captura: {args.screenshot}", flush=True)
                        window.close()
                        application.exit(0)
                    except Exception as exc:  # noqa: BLE001 - turn verification failures into exit codes
                        if args.smoke:
                            import traceback
                            traceback.print_exc()
                        print(f"ERROR: {exc}", file=sys.stderr)
                        window.close()
                        application.exit(1)

                QtCore.QTimer.singleShot(2500, capture)
            sys.exit(application.exec())
    except (DataError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
