#!/usr/bin/env python3
"""
run_webapp.py  —  Intelligent Energy Management System
========================================================
Run this from the project root directory:

    python run_webapp.py

Then open:  http://localhost:8000
"""

import os
import sys
import subprocess

# ── Make sure we're in the right directory ────────────────────────────────
SCRIPT_DIR   = os.path.dirname(os.path.abspath(__file__))
BACKEND_PATH = os.path.join(SCRIPT_DIR, "web_app", "backend", "main.py")
FRONTEND_DIR = os.path.join(SCRIPT_DIR, "web_app", "frontend")

# ── Sanity checks ─────────────────────────────────────────────────────────
def check_structure():
    checks = [
        (BACKEND_PATH,  "web_app/backend/main.py"),
        (FRONTEND_DIR,  "web_app/frontend/"),
        (os.path.join(SCRIPT_DIR, "simulation_engine", "economics.py"),
                        "simulation_engine/economics.py"),
        (os.path.join(SCRIPT_DIR, "synthetic_load", "kmeans_model.pkl"),
                        "synthetic_load/kmeans_model.pkl"),
    ]

    missing = [label for path, label in checks if not os.path.exists(path)]

    if missing:
        print("\n⚠️   Some files are missing from this clone:")
        for m in missing:
            print(f"    • {m}")
        print()
        print("    This usually means the original repo owner did not push all files.")
        print("    Ask them to run:  git add -A && git commit -m 'add all' && git push")
        print()

        # Hard-stop only if the backend itself is missing
        if not os.path.exists(BACKEND_PATH):
            print("❌  Cannot start: web_app/backend/main.py is missing.\n")
            sys.exit(1)

        # Frontend missing is survivable — FastAPI will return 404 for /
        if not os.path.exists(FRONTEND_DIR):
            print("⚠️   Frontend folder missing — the API will still work at /docs")
            print("     but the web UI will show a 404. Ask the repo owner to push frontend files.\n")


# ── Check & install dependencies ─────────────────────────────────────────
def install_deps():
    req = os.path.join(SCRIPT_DIR, "requirements.txt")
    if not os.path.exists(req):
        return
    try:
        import fastapi, uvicorn, pandas, numpy, sklearn, requests
        print("✓  All dependencies installed")
    except ImportError as e:
        print(f"⚙️  Installing missing dependency: {e.name} …")
        subprocess.check_call([sys.executable, "-m", "pip", "install", "-r", req, "-q"])
        print("✓  Dependencies installed")

# ── Main ─────────────────────────────────────────────────────────────────
def main():
    print("=" * 58)
    print("  ⚡ Intelligent Energy Management System (IEMS)")
    print("=" * 58)

    check_structure()
    install_deps()

    print("\n🚀  Starting server …")
    print("🌐  Open in browser: http://localhost:8000")
    print("📖  API docs:        http://localhost:8000/docs")
    print("    (Press Ctrl+C to stop)\n")

    # Always run with project root as CWD so all relative paths work
    env = os.environ.copy()
    env["PYTHONPATH"] = SCRIPT_DIR   # ensures `simulation_engine` is importable

    try:
        subprocess.run(
            [sys.executable, BACKEND_PATH],
            cwd=SCRIPT_DIR,   # ← critical: run from project root
            env=env,
        )
    except KeyboardInterrupt:
        print("\n\n👋  Server stopped. Goodbye!\n")

if __name__ == "__main__":
    main()
