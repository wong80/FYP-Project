import json
from pathlib import Path
from typing import Any

from chiller_forecast.adapters.trainers import UnusableModelError, model_kind
from chiller_forecast.domain.features import feature_names
from chiller_forecast.domain.training import Bundle, Regressor

__all__ = ["BUNDLE_FORMAT", "UnusableModelError", "load_bundle", "save_bundle"]

BUNDLE_FORMAT = "1"
MANIFEST = "manifest.json"


def save_bundle(bundle: Bundle, trainer: str, directory: Path) -> None:
    kind = model_kind(trainer)
    directory.mkdir(parents=True)
    for delay, model in bundle.models.items():
        folder = directory / _folder(delay)
        folder.mkdir()
        kind.save(model, folder)
    manifest = {
        "format": BUNDLE_FORMAT,
        "trainer": trainer,
        "features": {str(delay): feature_names(delay) for delay in bundle.delays},
    }
    text = json.dumps(manifest, indent=2) + "\n"
    (directory / MANIFEST).write_text(text, encoding="utf-8", newline="\n")


def load_bundle(directory: Path) -> Bundle:
    manifest = _manifest(directory)
    if manifest.get("format") != BUNDLE_FORMAT:
        raise UnusableModelError(
            f"model has format {manifest.get('format')}, this release reads {BUNDLE_FORMAT}"
        )
    kind = model_kind(manifest["trainer"])
    models: dict[int, Regressor] = {}
    for text, names in manifest["features"].items():
        delay = int(text)
        if names != feature_names(delay):
            raise UnusableModelError("model was trained on other features than this release builds")
        folder = directory / _folder(delay)
        try:
            models[delay] = kind.load(folder)
        except UnusableModelError:
            raise
        except Exception as error:
            raise UnusableModelError(f"cannot read {folder.name}: {error}") from error
    return Bundle(models)


def _manifest(directory: Path) -> dict[str, Any]:
    try:
        manifest: dict[str, Any] = json.loads((directory / MANIFEST).read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise UnusableModelError(f"cannot read the model's {MANIFEST}: {error}") from error
    return manifest


def _folder(delay: int) -> str:
    return f"delay-{delay}"
