"""Keep links inside a portable ZIP when possible, otherwise use the tagged tree."""
import os
from pathlib import Path
import posixpath
import re
import subprocess
from urllib.parse import quote

REPO = "https://github.com/Kleinrat/MoonFriction/"


def source_inventory(root):
    """Use the Git index when present. Extracted source archives have no .git."""
    tracked = None
    if (root / ".git").exists():
        try:
            listing = subprocess.run(["git", "ls-files", "--stage", "-z"], cwd=root,
                                     stdout=subprocess.PIPE, check=True).stdout
        except FileNotFoundError as error:
            raise RuntimeError("Git is required to identify tracked files in this checkout") from error
        tracked = {os.fsdecode(row.split(b"\t", 1)[1]) for row in listing.split(b"\0")
                   if row.startswith((b"100644 ", b"100755 "))}
    # Allow an alias for the checkout itself, never links inside the checkout.
    physical_root = root.resolve(strict=True)
    files = {}
    for directory, dirs, names in os.walk(physical_root):
        dirs[:] = [d for d in dirs if not d.startswith(".")
                   and d not in {"_build", "work", "node_modules", "__pycache__"}]
        base = Path(directory)
        for name in names:
            path = base / name
            key = path.relative_to(physical_root).as_posix()
            if tracked is not None and key not in tracked:
                continue
            if (name.startswith(".") or name.endswith((".pyc", ".log", ".tmp", "~"))
                    or key == "examples/csv-monitor/first-six.json"):
                continue
            if path.is_file() and not path.is_symlink() and path.resolve() == path:
                files[key] = root / key
    return dict(sorted(files.items()))


def markdown(root, name, files, version, sources=None):
    source = files[name]
    base = source.relative_to(root).parent.as_posix()

    def link(match):
        path, sep, anchor = match[1].partition("#")
        tag = f"{REPO}blob/v{version}/"
        if path.startswith(tag):
            target = path[len(tag):]
        elif not path or ":" in path or path.startswith("/"):
            return match[0]
        else:
            target = posixpath.normpath(posixpath.join(base, path))
        if target == ".." or target.startswith("../"):
            raise ValueError(f"Link outside source tree in {source}: {path}")
        # The native package stores licenses under notices/ with short names.
        if target not in files:
            target = next((key for key, file in files.items() if file == root / target), target)
        if target == "third_party/NyaCSV-APACHE-2.0.txt":
            native_license = "notices/moonbit-community-NyaCSV-LICENSE"
            if native_license in files:
                target = native_license
        local = target in files
        if not local and any(key.startswith(target + "/") for key in files):
            # A single example in a ZIP does not represent a whole collection.
            inventory = sources if sources is not None else source_inventory(root)
            members = [key for key in inventory if key.startswith(target + "/")]
            local = bool(members) and all(key in files for key in members)
        if local:
            href = posixpath.relpath(target, posixpath.dirname(name) or ".")
        else:
            kind = "tree" if (root / target).is_dir() or path.endswith("/") else "blob"
            href = f"{REPO}{kind}/v{version}/{quote(target, safe='/%')}"
        return "](" + href + sep + anchor + ")"

    return re.sub(r"\]\(([^)\s]+)\)", link, source.read_text(encoding="utf8"))
