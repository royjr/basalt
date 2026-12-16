"""A config entry whose "model" is a folder stands for every .basalt file in it.

Hooked from serve/config.py load_config_file(), where the entries are walked."""
from __future__ import annotations

import os
from pathlib import Path


def _no_projector(path) -> bool:
    """True when the file is a model without a vision projector: the engine-wide vision setting can't apply to it."""
    try:
        from serve.engine.modelfile import ModelFile
        return "vision/mmproj" not in ModelFile(str(path)).sections
    except Exception:
        return False                          # unreadable: the usual checks name the problem


def _vision_fits(entry: dict, path) -> dict:
    """A model without a projector runs with vision off, unless its own entry says otherwise (then the server names
    the problem as before): a vision setting for all models must not stop the text-only ones from loading."""
    if any(str(k).strip().lower().removeprefix("--") == "vision" for k in entry) or not _no_projector(path):
        return entry
    return {**entry, "vision": "off"}


def _is_alias(key) -> bool:
    return str(key).strip().lower().replace("_", "-").removeprefix("--") == "alias"


def _files_in(folder: Path) -> list[Path]:
    """The model files of a folder: its own, and those one folder down, in a folder named for who made them (as on
    Hugging Face: models/Shockem/X.basalt)."""
    def files(d):
        try:
            return [p for p in d.iterdir() if p.suffix == ".basalt" and not p.name.startswith(".") and p.is_file()]
        except OSError:
            return []
    subs = [d for d in sorted(folder.iterdir()) if d.is_dir() and not d.name.startswith(".")]
    return sorted(files(folder)) + [f for d in subs for f in sorted(files(d))]


def name_of(f: Path, dirs) -> str:
    """A model's name: its file's, with its maker before it when it sits in a maker's folder (Shockem/X), so two
    makers' files of one name never clash."""
    return f"{f.parent.name}/{f.stem}" if os.path.normpath(f.parent) not in dirs else f.stem


def entries_with_folders(entries: list, here: Path) -> list[tuple[str, dict]]:
    """Each entry with where it is in the file. An entry whose "model" is a folder becomes one entry per .basalt file in
    it, in name order, each with the entry's settings and named after its file (one file's built-in name can be
    another's). A file that another entry names keeps that entry's settings. Anything else, a folder with no model files
    included, is passed on as it is for the usual checks to name. A model file without a vision projector gets vision
    off unless its entry sets vision itself."""
    def file_of(entry):
        model = entry.get("model") if isinstance(entry, dict) else None
        return here / os.path.expanduser(model) if isinstance(model, str) and model.strip() else None

    files_of = {i: f for i, f in enumerate(map(file_of, entries)) if f is not None}
    named = {os.path.normpath(f) for f in files_of.values() if not f.is_dir()}
    dirs = {os.path.normpath(f) for f in files_of.values() if f.is_dir()}
    out: list[tuple[str, dict]] = []
    for i, entry in enumerate(entries):
        where, folder = f"models[{i}]", files_of.get(i)
        models = _files_in(folder) if folder is not None and folder.is_dir() else []
        if not models:
            if folder is not None and folder.is_file() and isinstance(entry, dict):
                entry = _vision_fits(entry, folder)
                # a file in a folder the config names keeps its file's name with settings of its own, as without
                if not any(_is_alias(k) for k in entry) and (os.path.normpath(folder.parent) in dirs
                                                             or os.path.normpath(folder.parent.parent) in dirs):
                    entry = {**entry, "alias": name_of(folder, dirs)}
            out.append((where, entry))
            continue
        if any(_is_alias(k) for k in entry):
            raise ValueError(f'{where}: a folder names each model after its file; give a model its alias in an entry of its own')
        out += [(f"{where} ({f.name})", _vision_fits({**entry, "model": str(f), "alias": name_of(f, dirs)}, f))
                for f in models if os.path.normpath(f) not in named]
    return _default_first(out)


def _default_first(out: list[tuple[str, dict]]) -> list[tuple[str, dict]]:
    """The model marked "default": true (the Models page's star) goes first: the server's first model is the one it
    shows while none is loaded, the one a request without a model gets, and the agent's pick when none is loaded.
    The mark is the fork's, not an engine flag, so it is taken out of every entry here."""
    marked = None
    for i, (where, entry) in enumerate(out):
        if isinstance(entry, dict) and "default" in entry:
            entry = {k: v for k, v in entry.items() if k != "default"}
            if out[i][1].get("default") is True and marked is None:
                marked = i
            out[i] = (where, entry)
    if marked:
        out.insert(0, out.pop(marked))
    return out


def _answer_old_names() -> None:
    """A model moved into its maker's folder (Shockem/X) still answers to the name it had before (X): chats and
    clients saved with the old name keep working. Added to upstream's ServiceCore.served_names from here, so
    serve/service_core.py stays as upstream has it."""
    from serve.service_core import ServiceCore
    up = ServiceCore.served_names
    if getattr(up, "_fork", False):
        return

    def served_names(self) -> list[str]:
        names = up(self)
        if "/" in self.model and len(names) > 1 and names[-1].endswith(".basalt") \
                and names[-1].removesuffix(".basalt") not in names:
            names.append(names[-1].removesuffix(".basalt"))
        return names

    served_names._fork = True
    ServiceCore.served_names = served_names


_answer_old_names()
