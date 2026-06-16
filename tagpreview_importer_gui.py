from __future__ import annotations

import json
import re
import shutil
import sys
import time
import uuid
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from tkinter import (
    BOTH,
    BOTTOM,
    DISABLED,
    END,
    LEFT,
    NORMAL,
    RIGHT,
    X,
    BooleanVar,
    Button,
    Checkbutton,
    Entry,
    Frame,
    Label,
    LabelFrame,
    Listbox,
    messagebox,
    filedialog,
)
import tkinter as tk
from tkinter import ttk


def app_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def default_tpm_root() -> Path:
    base = app_dir()
    for folder in [base, *base.parents]:
        candidate = folder / "tagpreview"
        if candidate.exists():
            return candidate
    legacy = Path(r"D:\NAI-Tag-Preview-Manager-Portable\TagPreviewManager")
    if legacy.exists():
        return legacy
    return base.parent / "tagpreview"


TPM_ROOT_DEFAULT = default_tpm_root()
DATASET_PRIMARY = "整理01"
DATASET_NEW = "整理新增"
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"}
DEFAULT_BATCH_FOLDER = "画师"
DEFAULT_NEW_CATEGORY = "画师"
DEFAULT_LIBRARY_NAME = "默认库"
CURRENT_FOLDER_OPTION = "当前文件夹"
ALL_CATEGORIES_OPTION = "全部一级分类"
SKIP_NAMES = {
    "blue_archive official_art",
    "carpet",
    "chair",
    "indoors",
    "isometric",
    "light rays",
    "multiple view",
    "neon palette",
    "pixel art",
    "pixel_art",
    "plant",
    "senren banka",
    "unfinished",
    "white background",
    "yuzusoft",
}


@dataclass
class ImagePlan:
    source_file: Path
    dataset_name: str
    tag_name: str
    tag_content: str
    category: str
    item_type: str
    target_filename: str
    is_new_tag: bool


@dataclass
class DatasetInfo:
    name: str
    library_path: Path
    images_dir: Path


@dataclass
class ScanResult:
    plans: list[ImagePlan]
    skipped_dirs: list[tuple[str, int]]
    new_tags: set[str]
    new_groups: set[str]
    existing_counts: Counter
    warnings: list[str]
    blocking_errors: list[str]


def standard_name(name: str) -> str:
    text = name.strip()
    text = re.sub(r"\s+", "_", text)
    text = re.sub(r"_+", "_", text)
    text = re.sub(r"(?<!_)\(", "_(", text)
    return text


def match_key(name: str, normalize: bool) -> str:
    return standard_name(name) if normalize else name.strip()


def compact_group_key(text: str, normalize: bool) -> str | None:
    if infer_item_type(text) != "group":
        return None
    raw = text.strip()
    if "|||" in raw or "\n" in raw or "\r" in raw:
        return None
    parts = [part.strip() for part in raw.split(",") if part.strip()]
    if len(parts) <= 1:
        return None
    return "group:" + ",".join(match_key(part, normalize) for part in parts)


def lookup_keys(text: str, normalize: bool) -> list[str]:
    value = text.strip()
    if not value:
        return []
    keys = [match_key(value, normalize)]
    group_key = compact_group_key(value, normalize)
    if group_key:
        keys.append(group_key)
    return keys


def read_tag_content(tag_dir: Path) -> str:
    tag_file = tag_dir / "tag.txt"
    if tag_file.exists() and tag_file.is_file():
        text = tag_file.read_text(encoding="utf-8-sig").strip()
        if text:
            return text
    return tag_dir.name.strip()


def infer_item_type(tag_content: str) -> str:
    text = tag_content.strip()
    if not text:
        return "single"
    if "|||" in text:
        parts = [part.strip() for part in text.split("|||") if part.strip()]
        return "group" if len(parts) > 1 else "single"
    if "\n" in text or "\r" in text:
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        return "group" if len(lines) > 1 else "single"
    if "," in text:
        parts = [part.strip() for part in text.split(",") if part.strip()]
        return "group" if len(parts) > 1 else "single"
    return "single"


def display_name_from_content(tag_content: str, fallback: str, normalize: bool) -> str:
    text = tag_content.strip() or fallback.strip()
    if infer_item_type(text) == "single":
        return match_key(text, normalize)
    return sanitize_download_dirname(fallback.strip() or text) or "tag_group"


def sanitize_download_dirname(text: str, max_len: int = 60) -> str:
    invalid_chars = r'\\/:*?"<>|'
    result = text.strip()
    result = result.replace("{", "").replace("}", "")
    result = result.replace("[", "").replace("]", "")
    result = re.sub(r"\d+(?:\.\d+)?::", "", result)
    result = result.replace("::", "")
    result = result.replace(":", "_")
    for ch in invalid_chars:
        if ch != ":":
            result = result.replace(ch, " ")
    result = re.sub(r"\s+", " ", result).strip().strip(".")
    if not result:
        result = "unnamed"
    if len(result) > max_len:
        result = result[: max_len - 3].rstrip().strip(".") + "___"
    return result


def create_id(existing_ids: set[str]) -> str:
    while True:
        value = f"m{int(time.time() * 1000):x}-{uuid.uuid4().hex[:7]}"
        if value not in existing_ids:
            existing_ids.add(value)
            return value


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


class TagPreviewImporter:
    def __init__(self, tpm_root: Path) -> None:
        self.tpm_root = tpm_root
        self.datasets_root = tpm_root / "data" / "datasets"
        self.dataset_infos: dict[str, DatasetInfo] = {}
        self.libraries: dict[str, dict] = {}
        self.key_to_items: dict[str, list[tuple[str, dict]]] = {}
        self.existing_ids: set[str] = set()
        self.existing_filenames: dict[str, set[str]] = {}

    def discover_datasets(self) -> list[DatasetInfo]:
        infos: list[DatasetInfo] = []
        default_library = self.tpm_root / "data" / "library.json"
        default_images = self.tpm_root / "data" / "images"
        if default_library.exists():
            infos.append(DatasetInfo(DEFAULT_LIBRARY_NAME, default_library, default_images))
        if self.datasets_root.exists():
            for dataset_dir in sorted(self.datasets_root.iterdir(), key=lambda path: path.name.lower()):
                if not dataset_dir.is_dir():
                    continue
                library_path = dataset_dir / "library.json"
                if library_path.exists():
                    infos.append(DatasetInfo(dataset_dir.name, library_path, dataset_dir / "images"))
        return infos

    def load(self, normalize_names: bool) -> None:
        self.libraries.clear()
        self.key_to_items.clear()
        self.existing_ids.clear()
        self.dataset_infos = {info.name: info for info in self.discover_datasets()}
        self.existing_filenames = {name: set() for name in self.dataset_infos}
        if not self.dataset_infos:
            raise FileNotFoundError(f"没有找到可用数据集: {self.tpm_root}")

        for dataset_name, info in self.dataset_infos.items():
            lib_path = info.library_path
            if not lib_path.exists():
                raise FileNotFoundError(f"找不到数据集: {lib_path}")
            library = read_json(lib_path)
            self.libraries[dataset_name] = library
            images_dir = info.images_dir
            images_dir.mkdir(parents=True, exist_ok=True)
            self.existing_filenames[dataset_name].update(
                path.name for path in images_dir.iterdir() if path.is_file()
            )

            for item in library.get("items", []):
                item_id = item.get("id")
                if isinstance(item_id, str):
                    self.existing_ids.add(item_id)
                self._index_item(dataset_name, item, normalize_names)
                for image in item.get("images") or []:
                    image_id = image.get("id")
                    if isinstance(image_id, str):
                        self.existing_ids.add(image_id)
                    filename = image.get("filename")
                    if isinstance(filename, str):
                        self.existing_filenames[dataset_name].add(filename)

    def _index_item(self, dataset_name: str, item: dict, normalize_names: bool) -> None:
        keys: list[str] = []
        name = item.get("name")
        prompt = item.get("prompt")
        if isinstance(name, str) and name.strip():
            keys.extend(lookup_keys(name, normalize_names))
        if isinstance(prompt, str) and prompt.strip():
            keys.extend(lookup_keys(prompt, normalize_names))
        for key in dict.fromkeys(keys):
            self.key_to_items.setdefault(key, []).append((dataset_name, item))

    @staticmethod
    def _item_has_category(item: dict, category: str) -> bool:
        wanted = category.strip()
        return any(
            isinstance(value, str) and value.strip() == wanted
            for value in item.get("categories") or []
        )

    def _find_existing_item(
        self,
        tag_content: str,
        tag_name: str,
        category: str,
        target_dataset: str,
        normalize_names: bool,
    ) -> tuple[tuple[str, dict] | None, list[str]]:
        matches: list[tuple[str, dict]] = []
        for key in dict.fromkeys(lookup_keys(tag_content, normalize_names) + lookup_keys(tag_name, normalize_names)):
            matches.extend(self.key_to_items.get(key, []))

        unique_matches: list[tuple[str, dict]] = []
        seen: set[tuple[str, str]] = set()
        for dataset_name, item in matches:
            item_id = item.get("id")
            identity = (dataset_name, item_id if isinstance(item_id, str) else str(id(item)))
            if identity in seen:
                continue
            seen.add(identity)
            unique_matches.append((dataset_name, item))

        category_matches = [
            (dataset_name, item)
            for dataset_name, item in unique_matches
            if dataset_name == target_dataset and self._item_has_category(item, category)
        ]
        if not category_matches:
            return None, []

        category_matches.sort(key=lambda entry: len(entry[1].get("images") or []), reverse=True)
        warnings: list[str] = []
        if len(category_matches) > 1:
            detail = " / ".join(
                f"{dataset_name}:{item.get('name')}"
                for dataset_name, item in category_matches[:6]
            )
            warnings.append(
                f"本次 tag 在分类“{category}”里命中多个已有条目，已优先使用图片更多的条目: {detail}"
            )
        return category_matches[0], warnings

    def scan_source(
        self,
        source_root: Path,
        batch_folder_name: str,
        skip_non_artist: bool,
        normalize_names: bool,
        new_dataset_name: str,
    ) -> ScanResult:
        self.load(normalize_names)
        if new_dataset_name not in self.dataset_infos:
            raise ValueError(f"新建目标数据集不存在: {new_dataset_name}")
        if not source_root.exists():
            raise FileNotFoundError(f"源文件夹不存在: {source_root}")
        if not source_root.is_dir():
            raise NotADirectoryError(f"源路径不是文件夹: {source_root}")

        category_roots: list[tuple[str, Path]] = []
        selected = batch_folder_name.strip()
        if selected and selected not in {CURRENT_FOLDER_OPTION, ALL_CATEGORIES_OPTION}:
            nested = source_root / selected
            if nested.exists() and nested.is_dir():
                category_roots.append((selected, nested))
        if not category_roots:
            direct_tag_dirs = [
                path for path in source_root.iterdir()
                if path.is_dir() and self._dir_has_importable_images(path)
            ]
            if selected == CURRENT_FOLDER_OPTION or (direct_tag_dirs and selected != ALL_CATEGORIES_OPTION):
                category_roots.append((source_root.name, source_root))
            else:
                for category_dir in sorted([path for path in source_root.iterdir() if path.is_dir()], key=lambda p: p.name.lower()):
                    category_roots.append((category_dir.name, category_dir))

        plans: list[ImagePlan] = []
        skipped_dirs: list[tuple[str, int]] = []
        new_tags: set[str] = set()
        new_groups: set[str] = set()
        existing_counts: Counter = Counter()
        warnings: list[str] = []
        blocking_errors: list[str] = []
        target_counter: Counter = Counter()

        for category_name, category_root in category_roots:
            if not category_root.exists() or not category_root.is_dir():
                continue
            for tag_dir in sorted([path for path in category_root.iterdir() if path.is_dir()], key=lambda path: path.name.lower()):
                images = sorted(
                    [
                        path
                        for path in tag_dir.iterdir()
                        if path.is_file() and path.suffix.lower() in IMAGE_EXTENSIONS
                    ],
                    key=lambda path: path.name.lower(),
                )
                if not images:
                    continue

                tag_content = read_tag_content(tag_dir)
                item_type = infer_item_type(tag_content)
                tag_name = display_name_from_content(tag_content, tag_dir.name, normalize_names)
                found_item, match_warnings = self._find_existing_item(
                    tag_content,
                    tag_name,
                    category_name,
                    new_dataset_name,
                    normalize_names,
                )
                warnings.extend(match_warnings)
                fallback_key = match_key(tag_name, normalize_names)
                lower_raw = tag_dir.name.lower()
                lower_key = fallback_key.lower()
                if (
                    skip_non_artist
                    and category_name == DEFAULT_NEW_CATEGORY
                    and (lower_raw in SKIP_NAMES or lower_key in SKIP_NAMES)
                ):
                    skipped_dirs.append((f"{category_name}/{tag_dir.name}", len(images)))
                    continue

                if found_item is not None:
                    dataset_name, item = found_item
                    tag_name = item["name"]
                    item_type = item.get("type") if item.get("type") in {"single", "group"} else item_type
                    is_new_tag = False
                    existing_counts[dataset_name] += len(images)
                else:
                    dataset_name = new_dataset_name
                    is_new_tag = True
                    if item_type == "group":
                        new_groups.add(tag_name)
                    else:
                        new_tags.add(tag_name)

                for source_file in images:
                    target_filename = f"{tag_name}__{source_file.stem}{source_file.suffix.lower()}"
                    plans.append(
                        ImagePlan(
                            source_file=source_file,
                            dataset_name=dataset_name,
                            tag_name=tag_name,
                            tag_content=tag_content,
                            category=category_name,
                            item_type=item_type,
                            target_filename=target_filename,
                            is_new_tag=is_new_tag,
                        )
                    )
                    target_counter[(dataset_name, target_filename)] += 1

        duplicate_targets = [
            f"{dataset}:{filename}"
            for (dataset, filename), count in target_counter.items()
            if count > 1
        ]
        if duplicate_targets:
            blocking_errors.append("本次移动内部目标文件名重复，不能执行。")
            blocking_errors.extend(duplicate_targets[:20])

        existing_collisions = [
            f"{dataset}:{filename}"
            for dataset, filename in target_counter
            if filename in self.existing_filenames[dataset]
        ]
        if existing_collisions:
            blocking_errors.append("目标数据集已存在同名文件，不能执行。")
            blocking_errors.extend(existing_collisions[:20])

        return ScanResult(
            plans=plans,
            skipped_dirs=skipped_dirs,
            new_tags=new_tags,
            new_groups=new_groups,
            existing_counts=existing_counts,
            warnings=warnings,
            blocking_errors=blocking_errors,
        )

    @staticmethod
    def _dir_has_importable_images(path: Path) -> bool:
        try:
            return any(file.is_file() and file.suffix.lower() in IMAGE_EXTENSIONS for file in path.iterdir())
        except OSError:
            return False

    def apply(
        self,
        result: ScanResult,
        cleanup_empty_dirs: bool,
        normalize_names: bool,
        new_dataset_name: str,
    ) -> tuple[int, list[Path], Path]:
        if result.blocking_errors:
            raise RuntimeError("扫描存在阻断错误，已拒绝执行。")
        self.load(normalize_names)
        if new_dataset_name not in self.dataset_infos:
            raise ValueError(f"新建目标数据集不存在: {new_dataset_name}")
        self._preflight_apply(result, normalize_names)

        stamp = time.strftime("%Y%m%d_%H%M%S")
        backups: list[Path] = []
        touched_dataset_names = sorted(set(plan.dataset_name for plan in result.plans) | {new_dataset_name})
        for dataset_name in touched_dataset_names:
            lib_path = self.dataset_infos[dataset_name].library_path
            backup = lib_path.with_name(f"library.json.bak_before_oneclick_import_{stamp}")
            shutil.copy2(lib_path, backup)
            backups.append(backup)

        now_ms = int(time.time() * 1000)
        moved = 0
        touched_dirs: set[Path] = set()
        log_rows: list[dict] = []

        for plan in result.plans:
            found_item, _warnings = self._find_existing_item(
                plan.tag_content,
                plan.tag_name,
                plan.category,
                new_dataset_name,
                normalize_names,
            )
            if found_item is not None:
                dataset_name, item = found_item
                created_item = False
            else:
                dataset_name = plan.dataset_name
                item_type = plan.item_type
                category = plan.category
                item = self._make_item(plan.tag_name, plan.tag_content, now_ms, item_type, category)
                self.libraries[dataset_name]["items"].append(item)
                self._index_item(dataset_name, item, normalize_names)
                created_item = True

            target_dir = self.dataset_infos[dataset_name].images_dir
            target_file = target_dir / plan.target_filename
            if target_file.exists():
                raise RuntimeError(f"目标文件已存在，停止: {target_file}")
            target_dir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(str(plan.source_file), str(target_file))

            image_id = create_id(self.existing_ids)
            item.setdefault("images", []).append(
                {
                    "id": image_id,
                    "filename": plan.target_filename,
                    "url": f"/api/image/{plan.target_filename}",
                    "title": plan.source_file.stem,
                    "createdAt": int(time.time() * 1000),
                }
            )
            if not item.get("coverImageId"):
                item["coverImageId"] = image_id
            item["updatedAt"] = int(time.time() * 1000)
            log_rows.append(
                {
                    "source": str(plan.source_file),
                    "target": str(target_file),
                    "dataset": dataset_name,
                    "category": plan.category,
                    "type": item.get("type"),
                    "name": item.get("name"),
                    "prompt": item.get("prompt"),
                    "createdItem": created_item,
                    "imageId": image_id,
                    "filename": plan.target_filename,
                }
            )
            moved += 1

        for dataset_name in touched_dataset_names:
            write_json(self.dataset_infos[dataset_name].library_path, self.libraries[dataset_name])

        self._verify_apply_outputs(log_rows, self.dataset_infos)

        for row in log_rows:
            source = Path(row["source"])
            if source.exists():
                source.unlink()
                touched_dirs.add(source.parent)

        if cleanup_empty_dirs:
            self._cleanup_source_dirs(touched_dirs)

        log_path = self._write_import_log(stamp, result, moved, backups, log_rows)
        return moved, backups, log_path

    @staticmethod
    def _verify_apply_outputs(rows: list[dict], dataset_infos: dict[str, DatasetInfo]) -> None:
        missing = [
            row["target"]
            for row in rows
            if not Path(row["target"]).exists()
        ]
        if missing:
            raise RuntimeError("复制后验证失败，以下目标文件不存在，源文件已保留:\n" + "\n".join(missing[:30]))
        filenames_by_dataset: dict[str, set[str]] = {}
        for row in rows:
            filenames_by_dataset.setdefault(row["dataset"], set()).add(row["filename"])
        missing_json: list[str] = []
        for dataset_name, filenames in filenames_by_dataset.items():
            info = dataset_infos[dataset_name]
            library = read_json(info.library_path)
            existing = {
                image.get("filename")
                for item in library.get("items", [])
                for image in item.get("images") or []
                if isinstance(image.get("filename"), str)
            }
            for filename in filenames:
                if filename not in existing:
                    missing_json.append(f"{dataset_name}:{filename}")
        if missing_json:
            raise RuntimeError("写库后验证失败，以下图片没有写入 library.json，源文件已保留:\n" + "\n".join(missing_json[:30]))

    def _preflight_apply(self, result: ScanResult, normalize_names: bool) -> None:
        errors: list[str] = []
        for plan in result.plans:
            if not plan.source_file.exists():
                errors.append(f"源文件不存在: {plan.source_file}")
            elif not plan.source_file.is_file():
                errors.append(f"源路径不是文件: {plan.source_file}")
            found_item, _warnings = self._find_existing_item(
                plan.tag_content,
                plan.tag_name,
                plan.category,
                plan.dataset_name,
                normalize_names,
            )
            dataset_name = found_item[0] if found_item is not None else plan.dataset_name
            dataset_info = self.dataset_infos.get(dataset_name)
            if dataset_info is None:
                errors.append(f"目标数据集不存在: {dataset_name}")
                continue
            target_file = dataset_info.images_dir / plan.target_filename
            if target_file.exists():
                errors.append(f"目标文件已存在: {target_file}")
        if errors:
            raise RuntimeError("执行前检查失败:\n" + "\n".join(errors[:30]))

    def _write_import_log(
        self,
        stamp: str,
        result: ScanResult,
        moved: int,
        backups: list[Path],
        rows: list[dict],
    ) -> Path:
        log_dir = app_dir() / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        log_path = log_dir / f"import_log_{stamp}.json"
        data = {
            "createdAt": stamp,
            "tpmRoot": str(self.tpm_root),
            "moved": moved,
            "newSingleTags": sorted(result.new_tags),
            "newGroups": sorted(result.new_groups),
            "backups": [str(path) for path in backups],
            "items": rows,
        }
        write_json(log_path, data)
        return log_path

    @staticmethod
    def _cleanup_source_dirs(touched_dirs: set[Path]) -> None:
        metadata_names = {"tag.txt"}
        candidates = set(touched_dirs)
        candidates.update(directory.parent for directory in touched_dirs)
        for directory in sorted(candidates, key=lambda p: len(str(p)), reverse=True):
            try:
                if not directory.exists() or not directory.is_dir():
                    continue
                entries = list(directory.iterdir())
                if any(
                    entry.is_file()
                    and entry.suffix.lower() in IMAGE_EXTENSIONS
                    for entry in entries
                ):
                    continue
                if all(entry.is_file() and entry.name.lower() in metadata_names for entry in entries):
                    for entry in entries:
                        entry.unlink()
                    directory.rmdir()
                elif not entries:
                    directory.rmdir()
            except OSError:
                pass

    def _make_item(self, name: str, prompt: str, now_ms: int, item_type: str, category: str) -> dict:
        clean_type = item_type if item_type in {"single", "group"} else "single"
        clean_category = category.strip() or ("组合" if clean_type == "group" else DEFAULT_NEW_CATEGORY)
        return {
            "id": create_id(self.existing_ids),
            "type": clean_type,
            "name": name,
            "prompt": prompt.strip() or name,
            "note": "",
            "favorite": False,
            "categories": [clean_category],
            "rating": 0,
            "coverImageId": "",
            "previewSettings": {
                "thumbWidth": 168,
                "thumbHeight": 198,
            },
            "images": [],
            "createdAt": now_ms,
            "updatedAt": now_ms,
        }


class App(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("TagPreview 一键导入器")
        self.geometry("980x660")
        self.minsize(860, 560)

        self.source_var = tk.StringVar(value="")
        self.tpm_var = tk.StringVar(value=str(TPM_ROOT_DEFAULT))
        self.batch_folder_var = tk.StringVar(value=ALL_CATEGORIES_OPTION)
        self.new_dataset_var = tk.StringVar(value=DATASET_NEW)
        self.skip_var = BooleanVar(value=False)
        self.cleanup_var = BooleanVar(value=True)
        self.normalize_var = BooleanVar(value=True)
        self.realtime_var = BooleanVar(value=True)
        self.result: ScanResult | None = None
        self._last_source_signature: tuple | None = None
        self._scan_after_id: str | None = None

        self._build_ui()
        self.refresh_batch_folders()
        self.refresh_datasets()
        self.show_idle_state()
        self._schedule_realtime_scan()

    def _build_ui(self) -> None:
        root = Frame(self, padx=12, pady=12)
        root.pack(fill=BOTH, expand=True)

        source_frame = LabelFrame(root, text="源文件夹")
        source_frame.pack(fill=X)
        Entry(source_frame, textvariable=self.source_var).pack(side=LEFT, fill=X, expand=True, padx=8, pady=8)
        Button(source_frame, text="选择", command=self.choose_source).pack(side=RIGHT, padx=8, pady=8)

        tpm_frame = LabelFrame(root, text="TagPreviewManager")
        tpm_frame.pack(fill=X, pady=(8, 0))
        Entry(tpm_frame, textvariable=self.tpm_var).pack(side=LEFT, fill=X, expand=True, padx=8, pady=8)
        Button(tpm_frame, text="选择", command=self.choose_tpm).pack(side=RIGHT, padx=8, pady=8)
        Button(tpm_frame, text="刷新数据集", command=self.refresh_datasets).pack(side=RIGHT, padx=(0, 8), pady=8)

        config_frame = LabelFrame(root, text="导入规则")
        config_frame.pack(fill=X, pady=(8, 0))
        Label(config_frame, text="扫描范围").pack(side=LEFT, padx=(8, 4))
        self.batch_folder_combo = ttk.Combobox(
            config_frame,
            textvariable=self.batch_folder_var,
            width=12,
            state="readonly",
        )
        self.batch_folder_combo.pack(side=LEFT, pady=8)
        self.batch_folder_combo.bind("<<ComboboxSelected>>", lambda _event: self.scan(silent=True))
        Label(config_frame, text="本次目标数据集").pack(side=LEFT, padx=(16, 4))
        self.dataset_combo = ttk.Combobox(
            config_frame,
            textvariable=self.new_dataset_var,
            width=14,
            state="readonly",
        )
        self.dataset_combo.pack(side=LEFT, pady=8)
        self.dataset_combo.bind("<<ComboboxSelected>>", lambda _event: self.scan(silent=True))
        Label(config_frame, text="新建分类/类型自动按一级目录和 tag.txt 判断").pack(side=LEFT, padx=(16, 4))

        options = Frame(root)
        options.pack(fill=X, pady=8)
        Checkbutton(options, text="跳过明显非画师目录", variable=self.skip_var).pack(side=LEFT)
        Checkbutton(options, text="移动后删除空目录", variable=self.cleanup_var).pack(side=LEFT, padx=(18, 0))
        Checkbutton(options, text="空格/括号/下划线规范化匹配", variable=self.normalize_var).pack(side=LEFT, padx=(18, 0))
        Checkbutton(options, text="实时扫描", variable=self.realtime_var).pack(side=LEFT, padx=(18, 0))
        Button(options, text="扫描预演", command=self.scan).pack(side=RIGHT)
        self.apply_btn = Button(options, text="一键移动", command=self.apply, state=DISABLED)
        self.apply_btn.pack(side=RIGHT, padx=(0, 8))

        body = Frame(root)
        body.pack(fill=BOTH, expand=True)

        left = LabelFrame(body, text="扫描摘要")
        left.pack(side=LEFT, fill=BOTH, expand=True, padx=(0, 8))
        self.summary = Listbox(left)
        self.summary.pack(fill=BOTH, expand=True, padx=8, pady=8)

        right = LabelFrame(body, text="明细")
        right.pack(side=RIGHT, fill=BOTH, expand=True)
        self.details = Listbox(right)
        self.details.pack(fill=BOTH, expand=True, padx=8, pady=8)

        self.status = Label(root, text="请选择源文件夹后扫描。", anchor="w")
        self.status.pack(side=BOTTOM, fill=X, pady=(8, 0))

    def show_idle_state(self) -> None:
        self.summary.delete(0, END)
        self.details.delete(0, END)
        self.summary.insert(END, "未选择源文件夹")
        self.summary.insert(END, f"TagPreviewManager: {self.tpm_var.get()}")
        self.summary.insert(END, f"本次目标数据集: {self.new_dataset_var.get() or '未检测到'}")
        self.details.insert(END, "先点“选择”选择下载器输出目录。")
        self.details.insert(END, "例如选择包含“画师 / 动作 / 场景”等一级分类目录的上级目录。")
        self.details.insert(END, "默认扫描“全部一级分类”；也可以只选某个分类或“当前文件夹”。")

    def choose_source(self) -> None:
        path = filedialog.askdirectory(title="选择要检测的图片文件夹")
        if path:
            self.source_var.set(path)
            self.result = None
            self._last_source_signature = None
            self.apply_btn.configure(state=DISABLED)
            self.refresh_batch_folders()
            self.scan(silent=True)

    def choose_tpm(self) -> None:
        path = filedialog.askdirectory(title="选择 TagPreviewManager 文件夹")
        if path:
            self.tpm_var.set(path)
            self.result = None
            self._last_source_signature = None
            self.apply_btn.configure(state=DISABLED)
            self.refresh_datasets()
            self.scan(silent=True)

    def refresh_batch_folders(self) -> None:
        source_text = self.source_var.get().strip()
        values: list[str] = [ALL_CATEGORIES_OPTION, CURRENT_FOLDER_OPTION, DEFAULT_BATCH_FOLDER]
        if source_text:
            source = Path(source_text)
            if source.exists() and source.is_dir():
                has_direct_image_dirs = False
                for child in source.iterdir():
                    if not child.is_dir():
                        continue
                    try:
                        if any(file.is_file() and file.suffix.lower() in IMAGE_EXTENSIONS for file in child.iterdir()):
                            has_direct_image_dirs = True
                            break
                    except OSError:
                        pass
                values = [path.name for path in sorted(source.iterdir(), key=lambda p: p.name.lower()) if path.is_dir()]
                values = [ALL_CATEGORIES_OPTION] + values
                if has_direct_image_dirs:
                    values = [CURRENT_FOLDER_OPTION] + values
                if not values:
                    values = [CURRENT_FOLDER_OPTION]
        self.batch_folder_combo.configure(values=values)
        current = self.batch_folder_var.get()
        if values:
            if current not in values:
                if ALL_CATEGORIES_OPTION in values:
                    self.batch_folder_var.set(ALL_CATEGORIES_OPTION)
                elif CURRENT_FOLDER_OPTION in values:
                    self.batch_folder_var.set(CURRENT_FOLDER_OPTION)
                elif DEFAULT_BATCH_FOLDER in values:
                    self.batch_folder_var.set(DEFAULT_BATCH_FOLDER)
                else:
                    self.batch_folder_var.set(values[0])
        else:
            self.batch_folder_var.set("")

    def _source_signature(self) -> tuple | None:
        source_text = self.source_var.get().strip()
        if not source_text:
            return None
        source = Path(source_text)
        batch_folder = self.batch_folder_var.get().strip()
        scan_all = batch_folder == ALL_CATEGORIES_OPTION
        if batch_folder in {CURRENT_FOLDER_OPTION, ALL_CATEGORIES_OPTION}:
            batch_folder = ""
        if batch_folder and (source / batch_folder).exists() and (source / batch_folder).is_dir():
            source = source / batch_folder
        if not source.exists() or not source.is_dir():
            return None
        rows = []
        try:
            dirs_to_check = []
            if scan_all:
                for category_dir in sorted([p for p in source.iterdir() if p.is_dir()], key=lambda p: p.name.lower()):
                    for tag_dir in sorted([p for p in category_dir.iterdir() if p.is_dir()], key=lambda p: p.name.lower()):
                        dirs_to_check.append(tag_dir)
            else:
                dirs_to_check = sorted([p for p in source.iterdir() if p.is_dir()], key=lambda p: p.name.lower())
            for directory in dirs_to_check:
                count = 0
                latest = 0
                tag_signature: tuple[int, int] | None = None
                for file in directory.iterdir():
                    if file.is_file() and file.suffix.lower() in IMAGE_EXTENSIONS:
                        count += 1
                        try:
                            latest = max(latest, file.stat().st_mtime_ns)
                        except OSError:
                            pass
                    elif file.is_file() and file.name.lower() == "tag.txt":
                        try:
                            stat = file.stat()
                            tag_signature = (stat.st_size, stat.st_mtime_ns)
                        except OSError:
                            tag_signature = None
                if count:
                    rows.append((str(directory), count, latest, tag_signature))
        except OSError:
            return None
        return tuple(rows)

    def _schedule_realtime_scan(self) -> None:
        self.after(1800, self._realtime_tick)

    def _realtime_tick(self) -> None:
        try:
            if self.realtime_var.get():
                self.refresh_batch_folders()
                signature = self._source_signature()
                if signature is not None and signature != self._last_source_signature:
                    self._last_source_signature = signature
                    self.scan(silent=True)
        finally:
            self._schedule_realtime_scan()

    def refresh_datasets(self) -> None:
        try:
            importer = TagPreviewImporter(Path(self.tpm_var.get().strip()))
            infos = importer.discover_datasets()
        except Exception as exc:
            self.dataset_combo.configure(values=[])
            self.status.configure(text=f"读取数据集失败: {exc}")
            return
        names = [info.name for info in infos]
        self.dataset_combo.configure(values=names)
        current = self.new_dataset_var.get()
        if current not in names:
            if DATASET_NEW in names:
                self.new_dataset_var.set(DATASET_NEW)
            elif names:
                self.new_dataset_var.set(names[0])
            else:
                self.new_dataset_var.set("")
        self.status.configure(text=f"已检测到数据集: {', '.join(names) if names else '无'}")

    def scan(self, silent: bool = False) -> None:
        self.refresh_batch_folders()
        self.summary.delete(0, END)
        self.details.delete(0, END)
        self.apply_btn.configure(state=DISABLED)
        source = Path(self.source_var.get().strip())
        tpm = Path(self.tpm_var.get().strip())
        try:
            importer = TagPreviewImporter(tpm)
            result = importer.scan_source(
                source,
                self.batch_folder_var.get(),
                self.skip_var.get(),
                self.normalize_var.get(),
                self.new_dataset_var.get(),
            )
        except Exception as exc:
            if not silent:
                messagebox.showerror("扫描失败", str(exc))
            self.status.configure(text="扫描失败。")
            return

        self.result = result
        self._last_source_signature = self._source_signature()
        counts = Counter(plan.dataset_name for plan in result.plans)
        self.summary.insert(END, f"待移动图片: {len(result.plans)}")
        for dataset_name, count in sorted(counts.items(), key=lambda entry: entry[0].lower()):
            self.summary.insert(END, f"移入 {dataset_name}: {count}")
        self.summary.insert(END, f"新建单 tag: {len(result.new_tags)}")
        self.summary.insert(END, f"新建 tag组: {len(result.new_groups)}")
        self.summary.insert(END, f"跳过目录: {len(result.skipped_dirs)}")
        self.summary.insert(END, f"警告: {len(result.warnings)}")
        self.summary.insert(END, f"阻断错误: {len(result.blocking_errors)}")

        if result.new_tags:
            self.details.insert(END, "新建单 tag:")
            for name in sorted(result.new_tags, key=str.lower):
                self.details.insert(END, f"  {name}")
        if result.new_groups:
            self.details.insert(END, "")
            self.details.insert(END, "新建 tag组:")
            for name in sorted(result.new_groups, key=str.lower):
                self.details.insert(END, f"  {name}")
        if result.skipped_dirs:
            self.details.insert(END, "")
            self.details.insert(END, "跳过目录:")
            for name, count in result.skipped_dirs:
                self.details.insert(END, f"  {name} ({count})")
        if result.warnings:
            self.details.insert(END, "")
            self.details.insert(END, "警告:")
            for warning in result.warnings:
                self.details.insert(END, f"  {warning}")
        if result.blocking_errors:
            self.details.insert(END, "")
            self.details.insert(END, "阻断错误:")
            for error in result.blocking_errors:
                self.details.insert(END, f"  {error}")

        for plan in result.plans[:300]:
            prefix = "新建" if plan.is_new_tag else "已有"
            self.details.insert(
                END,
                f"{prefix} | {plan.dataset_name} | {plan.category} | {plan.item_type} | {plan.tag_name} | {plan.source_file.name}",
            )
        if len(result.plans) > 300:
            self.details.insert(END, f"... 还有 {len(result.plans) - 300} 张未显示")
        if not result.plans:
            self.details.insert(END, "")
            self.details.insert(END, "没有待移动图片。")
            if result.skipped_dirs:
                self.details.insert(END, "当前图片都在跳过目录里，或关闭“跳过明显非画师目录”后再扫。")
            else:
                self.details.insert(END, "请确认批量段下拉是否选对，以及子目录里是否有图片文件。")

        if result.plans and not result.blocking_errors:
            self.apply_btn.configure(state=NORMAL)
            self.status.configure(text="扫描完成，可以一键移动。")
        else:
            self.status.configure(text="扫描完成，但没有可执行的移动任务，或存在阻断错误。")

    def apply(self) -> None:
        self.scan(silent=True)
        if self.result is None:
            messagebox.showerror("移动失败", "当前没有有效扫描结果。")
            return
        counts = Counter(plan.dataset_name for plan in self.result.plans)
        new_image_count = sum(1 for plan in self.result.plans if plan.is_new_tag)
        existing_image_count = len(self.result.plans) - new_image_count
        target_text = "\n".join(
            f"{dataset_name}: {count} 张"
            for dataset_name, count in sorted(counts.items(), key=lambda entry: entry[0].lower())
        )
        if not messagebox.askyesno(
            "确认移动",
            f"确认移动 {len(self.result.plans)} 张图片吗？\n\n"
            f"已有条目图片: {existing_image_count}\n"
            f"新建条目图片: {new_image_count}\n"
            f"新建单 tag: {len(self.result.new_tags)}\n"
            f"新建 tag组: {len(self.result.new_groups)}\n\n"
            f"实际写入数据集:\n{target_text}",
        ):
            return
        try:
            importer = TagPreviewImporter(Path(self.tpm_var.get().strip()))
            moved, backups, log_path = importer.apply(
                self.result,
                self.cleanup_var.get(),
                self.normalize_var.get(),
                self.new_dataset_var.get(),
            )
        except Exception as exc:
            messagebox.showerror("移动失败", str(exc))
            self.status.configure(text="移动失败。")
            return

        self.apply_btn.configure(state=DISABLED)
        self.status.configure(text=f"完成，已移动 {moved} 张图片。")
        messagebox.showinfo(
            "完成",
            "移动完成。\n\n"
            f"已移动: {moved}\n"
            "实际写入数据集:\n"
            + target_text
            + "\n\n"
            "备份:\n"
            + "\n".join(str(path) for path in backups)
            + "\n\n"
            f"导入日志:\n{log_path}",
        )


if __name__ == "__main__":
    App().mainloop()
