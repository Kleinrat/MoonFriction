"""Keep links inside a portable ZIP when possible, otherwise use the tagged tree."""
import posixpath
import re
from urllib.parse import quote

REPO = "https://github.com/Kleinrat/MoonFriction/"


def markdown(root, name, files, version):
    source = files[name]
    base = source.relative_to(root).parent.as_posix()

    def link(match):
        path, sep, anchor = match[1].partition("#")
        tag = f"{REPO}blob/v{version}/"
        if path.startswith(tag):
            target = path[len(tag):]
            if target not in files:
                return match[0]
        elif not path or ":" in path or path.startswith("/"):
            return match[0]
        else:
            target = posixpath.normpath(posixpath.join(base, path))
        if target == ".." or target.startswith("../"):
            raise ValueError(f"Link outside source tree in {source}: {path}")
        # The native package stores licenses under notices/ with short names.
        if target not in files:
            target = next((key for key, file in files.items() if file == root / target), target)
        if target in files or any(key.startswith(target + "/") for key in files):
            href = posixpath.relpath(target, posixpath.dirname(name) or ".")
        else:
            kind = "tree" if (root / target).is_dir() or path.endswith("/") else "blob"
            href = f"{REPO}{kind}/v{version}/{quote(target, safe='/%')}"
        return "](" + href + sep + anchor + ")"

    return re.sub(r"\]\(([^)\s]+)\)", link, source.read_text(encoding="utf8"))
