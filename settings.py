"""One small settings.json shared by the whole tool."""
import json
import os
import sys



def data_folder():
    """Beside the source files; for the packaged program a folder that is always writable."""
    if not getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(__file__))
    folder = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "CrimsonDesertNav")
    os.makedirs(folder, exist_ok=True)
    return folder


FOLDER = data_folder()
PATH = os.path.join(FOLDER, "settings.json")


class Settings:
    def __init__(self, log, path=PATH):
        self.log, self.path, self.data = log, path, {}
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            if not isinstance(data, dict):
                raise ValueError("not an object")
            self.data = data
        except FileNotFoundError:
            pass                                    # first start
        except (OSError, ValueError) as e:
            log(f"WARN settings not readable, using defaults: {e!r}")

    def get(self, key, default, ok):
        """Saved value, or the default when it is missing or fails the ok() test."""
        if key not in self.data:
            return default
        value = self.data[key]
        try:
            if ok(value):
                return value
        except (TypeError, ValueError):
            pass
        self.log(f"WARN setting {key}={value!r} is not usable, using {default!r}")
        return default

    def set(self, key, value):
        if self.data.get(key) == value:
            return
        self.data[key] = value
        try:
            with open(self.path, "w", encoding="utf-8") as f:
                json.dump(self.data, f, indent=2)
        except OSError as e:
            self.log(f"WARN settings not saved: {e!r}")
