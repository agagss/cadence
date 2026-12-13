"""
extensions/ - optional add-ons of Cadence, listed by the GUI's 🧩 Extensions page.

Each extension is a sub-package (extensions/<id>/__init__.py) whose module-level
EXTENSION names its Extension subclass (extensions/base.py). The manager
(extensions/manager.py) finds them, keeps their settings in extensions/settings.json and
starts / stops them with the app. See extensions/README.md for how to write one.
"""
