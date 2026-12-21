"""Validated preferences and atomic persistence of the existing app_settings.json format."""

from __future__ import annotations

import json
import logging
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path
from tempfile import NamedTemporaryFile

from .ingestion.epub_chunking import BookChunkingOverrides, ChunkingConfig
from .ingestion.pdf_parser import DEFAULT_MARGINS, Crop, Margins
from .paths import get_app_root
from .selection_manager import PageSelectionManager

logger = logging.getLogger(__name__)
SETTINGS_PATH = get_app_root() / ".settings" / "app_settings.json"
THREADS = os.cpu_count() or 4
PRIORITIES = ("Low", "Below Normal", "Normal")
DEVICES = ("CPU", "GPU")


def _mapping(value) -> dict:
    return value if isinstance(value, dict) else {}


def _margins(value) -> Margins | None:
    if not isinstance(value, (tuple, list)) or len(value) not in (2, 4):
        return None
    if any(type(n) not in (float, int) or not 0 <= n <= 0.95 for n in value):
        return None
    top, bottom, left, right = (*value, 0.0, 0.0) if len(value) == 2 else value
    if top + bottom > 0.9500001 or left + right > 0.9500001:
        return None
    return top, bottom, left, right


def _parts(value) -> list[dict]:
    if not isinstance(value, list):
        return []
    parts = []
    for entry in value:
        entry = _mapping(entry)
        raw = entry.get("raw_text")
        pages = entry.get("pages")
        valid = {p for p in pages if type(p) is int and p > 0} if isinstance(pages, list) else set()
        if not isinstance(raw, str) or not raw.strip():
            raw = PageSelectionManager.pages_to_text(valid)
        parts.append({"raw_text": raw, "pages": sorted(valid)})
    return parts


@dataclass
class CPUSettings:
    max_threads: int = THREADS
    priority: str = "Normal"

    def __post_init__(self) -> None:
        if type(self.max_threads) is not int or not 1 <= self.max_threads <= THREADS:
            self.max_threads = THREADS
        if self.priority not in PRIORITIES:
            self.priority = "Normal"

    def apply(self) -> None:
        for key in (
            "OMP_NUM_THREADS",
            "OPENBLAS_NUM_THREADS",
            "MKL_NUM_THREADS",
            "NUMEXPR_MAX_THREADS",
        ):
            os.environ[key] = str(self.max_threads)
        try:
            import psutil
        except ImportError:
            logger.warning("Process priority and affinity require psutil", exc_info=True)
            return
        process = psutil.Process()
        if hasattr(process, "cpu_affinity"):
            process.cpu_affinity(list(range(self.max_threads)))
        if os.name == "nt":
            priorities = {
                "Low": psutil.IDLE_PRIORITY_CLASS,
                "Below Normal": psutil.BELOW_NORMAL_PRIORITY_CLASS,
                "Normal": psutil.NORMAL_PRIORITY_CLASS,
            }
            process.nice(priorities[self.priority])


@dataclass
class ExportSettings:
    per_page: bool = False
    auto_hf: bool = False
    use_manual_output_dir: bool = False
    output_dir_manual: str = ""

    def set_folder(self, folder: str) -> None:
        self.output_dir_manual = folder.strip()
        self.use_manual_output_dir = bool(self.output_dir_manual)

    def folder_for(self, document: Path) -> Path:
        return Path(self.output_dir_manual) if self.use_manual_output_dir else document.parent


@dataclass
class AppSettings:
    cpu: CPUSettings = field(default_factory=CPUSettings)
    export: ExportSettings = field(default_factory=ExportSettings)
    device: str = DEVICES[0]
    crop_global: Margins = DEFAULT_MARGINS
    selections: dict[str, list[dict]] = field(default_factory=dict)
    crops: dict[str, Crop] = field(default_factory=dict)
    epub_chunking: dict[str, BookChunkingOverrides] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict) -> AppSettings:
        if not isinstance(data, dict):
            raise ValueError("Settings must be a JSON object")
        settings = cls()
        cpu = _mapping(data.get("cpu"))
        settings.cpu = CPUSettings(
            cpu.get("max_threads", THREADS), cpu.get("priority", settings.cpu.priority)
        )
        device = _mapping(data.get("compute")).get("device")
        if isinstance(device, str) and device.upper() in DEVICES:
            settings.device = device.upper()
        export = _mapping(data.get("export"))
        settings.export.per_page = export.get("per_page") is True
        settings.export.auto_hf = export.get("auto_hf") is True
        folder = export.get("output_dir_manual")
        if (
            export.get("use_manual_output_dir") is True
            and isinstance(folder, str)
            and "\0" not in folder
        ):
            settings.export.set_folder(folder)
        settings.crop_global = _margins(data.get("crop_global")) or DEFAULT_MARGINS
        for key, value in _mapping(data.get("selections")).items():
            settings.selections[key] = _parts(_mapping(value).get("parts"))
        for key, value in _mapping(data.get("crop")).items():
            if not isinstance(value, dict):
                continue
            crop = Crop(_margins(value.get("global")) or settings.crop_global)
            for index, margins in _mapping(value.get("per_page")).items():
                valid = _margins(margins)
                if valid and str(index).isdecimal() and len(str(index)) <= 10:
                    crop.per_page[int(index)] = valid
            settings.crops[key] = crop
        for key, value in _mapping(data.get("epub_chunking")).items():
            overrides = BookChunkingOverrides.from_dict(_mapping(value))
            if overrides and overrides.file_hash == key:
                settings.epub_chunking[key] = overrides
        return settings

    def to_dict(self) -> dict:
        return {
            "cpu": asdict(self.cpu),
            "compute": {"device": self.device},
            "export": asdict(self.export),
            "crop_global": self.crop_global,
            "selections": {k: {"parts": v} for k, v in self.selections.items()},
            "crop": {
                k: {"global": v.margins, "per_page": v.per_page} for k, v in self.crops.items()
            },
            "epub_chunking": {k: v.to_dict() for k, v in self.epub_chunking.items()},
        }

    def remember_epub(self, overrides: BookChunkingOverrides) -> None:
        defaults = ChunkingConfig()
        if not overrides.file_hash:
            return
        if (
            overrides.chapter_overrides
            or overrides.target_words_per_chunk not in (None, defaults.target_words_per_chunk)
            or overrides.words_per_minute not in (None, defaults.words_per_minute)
        ):
            self.epub_chunking[overrides.file_hash] = overrides
        else:
            self.epub_chunking.pop(overrides.file_hash, None)


class SettingsStore:
    def __init__(self, path: Path = SETTINGS_PATH) -> None:
        self.path = path
        self.warning = ""

    def load(self) -> AppSettings:
        self.warning = ""
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            settings = AppSettings.from_dict(data)
        except FileNotFoundError:
            return AppSettings()
        except (OSError, ValueError, RecursionError) as exc:
            logger.exception("Could not read settings from %s", self.path)
            self.warning = f"Could not read settings. Using defaults. {exc}"
            return AppSettings()
        return settings

    def save(self, settings: AppSettings) -> None:
        # Validate through the same schema on disk and in memory.
        validated = AppSettings.from_dict(settings.to_dict())
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = None
        try:
            with NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=self.path.parent, delete=False
            ) as stream:
                temp = Path(stream.name)
                json.dump(validated.to_dict(), stream, indent=2, allow_nan=False)
            temp.replace(self.path)
        finally:
            if temp is not None:
                temp.unlink(missing_ok=True)
