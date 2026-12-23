"""Réglages de la station enregistrés entre deux lancements."""

import json
import logging
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock


LOG = logging.getLogger(__name__)


class SettingsFile:
    def __init__(self, path):
        self.path = path
        self._lock = Lock()
        self._values = {}
        try:
            values = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(values, dict):
                raise ValueError("un objet JSON est attendu")
            self._values = values
        except FileNotFoundError:
            pass
        except (OSError, ValueError) as exc:
            LOG.warning("Réglages illisibles dans %s : %s", path, exc)

    def load(self, group, defaults, validate, *, optional=()):
        values = self._values.get(group, {})
        try:
            if not isinstance(values, dict):
                raise ValueError("un objet JSON est attendu")
            return validate({key: values.get(key, default) for key, default in defaults.items()
                             if key in values or key not in optional})
        except ValueError as exc:
            LOG.warning("Réglages %s ignorés dans %s : %s", group, self.path, exc)
            return dict(defaults)

    def save(self, group, values):
        with self._lock:
            updated = {**self._values, group: dict(values)}
            self.path.parent.mkdir(parents=True, exist_ok=True)
            output = NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.path.parent, delete=False)
            temporary = Path(output.name)
            try:
                with output:
                    json.dump(updated, output, ensure_ascii=False, indent=2)
                    output.write("\n")
                temporary.replace(self.path)
            finally:
                temporary.unlink(missing_ok=True)
            self._values = updated
