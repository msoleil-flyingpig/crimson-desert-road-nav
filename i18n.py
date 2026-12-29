"""Translations. English text is the key; languages/<code>.json holds the rest.

To add a language, copy languages/zh-CN.json, set "_name" and translate the
values. Keep every {placeholder}. Missing or broken entries fall back to English.
"""
import glob
import json
import os
import string

HERE = os.path.dirname(os.path.abspath(__file__))
ENGLISH = "en"


def fields(text):
    return {f for _, f, _, _ in string.Formatter().parse(text) if f is not None}


class Msg:
    """Text plus its values, translated only when shown."""

    def __init__(self, text, **values):
        self.text, self.values = text, values

    def render(self, tr):
        def show(v):
            if isinstance(v, Msg):
                return v.render(tr)
            return "; ".join(map(show, v)) if isinstance(v, list) else v
        return tr(self.text).format(**{k: show(v) for k, v in self.values.items()})

    def __str__(self):
        return self.render(lambda text: text)


class Translator:
    def __init__(self, log, settings, folder=os.path.join(HERE, "languages")):
        self.log, self.settings, self.warned = log, settings, set()
        self.names, self.tables = {ENGLISH: "English"}, {ENGLISH: {}}
        for path in sorted(glob.glob(os.path.join(folder, "*.json"))):
            code = os.path.splitext(os.path.basename(path))[0]
            try:
                with open(path, encoding="utf-8") as f:
                    table = json.load(f)
                self.names[code] = table.pop("_name")
                self.tables[code] = table
            except (OSError, ValueError, KeyError, AttributeError) as e:
                self.log(f"WARN language file skipped: {code}: {e!r}")
        self.code = settings.get("language", ENGLISH, lambda v: v in self.tables)

    def choose(self, code):
        self.code = code
        self.settings.set("language", code)

    def __call__(self, text):
        if self.code == ENGLISH:
            return text
        out = self.tables[self.code].get(text)
        if isinstance(out, str):
            try:
                if fields(out) == fields(text):
                    return out
            except ValueError:
                pass
        if (self.code, text) not in self.warned:
            self.warned.add((self.code, text))
            self.log(f"WARN no usable {self.code} translation: {text!r}")
        return text
