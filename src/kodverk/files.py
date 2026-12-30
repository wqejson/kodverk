"""Files the person attaches to a message. Kept with the app's data, never in the project."""

import hashlib
import io
import json
import os
import re
import secrets
import shutil
import time

from .repository import KodverkError

LARGEST = 25_000_000
MOST = 10  # For one message.
SHOWN = 6  # Pictures of one task. Each one costs the reviewer some limit.
IMAGES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp"}
UNSENT = 2 * 86400


def safe_name(name):
    """A plain file name. It ends up in prompts and command lines, so commas and quotes go too."""
    name = re.split(r"[/\\]", str(name))[-1]
    name = re.sub(r"[^\w .()+-]", "-", name).strip(" .-")
    if len(name) > 100:
        name = name[:80] + name[-20:]
    return name or "file"


class Files:
    """One folder per attached file, so equal names never meet."""

    def __init__(self, repo):
        self.folder = repo.state / "files"
        self.folder.mkdir(mode=0o700, exist_ok=True)

    def add(self, name, source, size):
        if size > LARGEST:
            raise KodverkError(f"That file is too large. The limit is {LARGEST // 1_000_000} MB.")
        name = safe_name(name)
        file_id = secrets.token_hex(4)
        folder = self.folder / file_id
        folder.mkdir(mode=0o700)
        try:
            with os.fdopen(os.open(folder / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as file:
                while size:
                    part = source.read(min(size, 1 << 16))
                    if not part:
                        raise KodverkError("The file did not arrive completely. Attach it again.")
                    file.write(part)
                    size -= len(part)
        except BaseException:
            shutil.rmtree(folder)
            raise
        return self.about(file_id)

    def path(self, file_id):
        folder = self.folder / str(file_id)
        found = list(folder.iterdir()) if re.fullmatch(r"[0-9a-f]{8}", str(file_id)) and folder.is_dir() else []
        if not found:
            raise KodverkError("That attached file no longer exists. Attach it again.")
        return found[0]

    def about(self, file_id):
        path = self.path(file_id)
        return {"id": file_id, "name": path.name, "size": path.stat().st_size, "image": path.suffix.lower() in IMAGES}

    def collect(self, folder, kept):
        """Copy the pictures an agent left for the person, because its folder does not last. Ones that did not change keep their copy."""
        found = [] if folder.is_symlink() or not folder.is_dir() else [
            path for path in folder.iterdir() if path.suffix.lower() in IMAGES and not path.is_symlink() and path.is_file()
            and 0 < path.stat().st_size <= LARGEST]
        found = sorted(sorted(found, key=lambda path: path.stat().st_mtime)[-SHOWN:])
        known = {(old["name"], old["mark"]): old for old in kept}
        pictures = []
        for path in found:
            data = path.read_bytes()
            mark = hashlib.sha256(data).hexdigest()[:16]
            pictures.append(known.get((safe_name(path.name), mark)) or {**self.add(path.name, io.BytesIO(data), len(data)), "mark": mark})
        return pictures or list(kept)

    def chosen(self, ids):
        if not isinstance(ids, list) or len(ids) > MOST:
            raise KodverkError(f"Attach up to {MOST} files to one message.")
        return [self.about(file_id) for file_id in dict.fromkeys(ids)]

    def forget_unsent(self, kept):
        """Remove files that were attached but never sent, once they are two days old."""
        kept = json.dumps(kept)
        for folder in self.folder.iterdir():
            if f'"{folder.name}"' not in kept and time.time() - folder.stat().st_mtime > UNSENT:
                shutil.rmtree(folder, ignore_errors=True)
