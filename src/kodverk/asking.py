"""What an agent may do outside its sandbox: how a request reads, and what "always allow" covers."""

import os
import re
import shlex
import shutil
import unicodedata
from pathlib import Path
from urllib.parse import unquote, urlparse

APPS = ("Google Chrome", "Brave Browser", "Chromium", "Microsoft Edge")
COMMANDS = ("google-chrome", "google-chrome-stable", "brave-browser", "chromium", "chromium-browser")
# Everything else asks again: some options start other programs, load extensions or open the person's own profile.
PLAIN = {"--headless", "--hide-scrollbars", "--disable-gpu", "--no-first-run", "--no-default-browser-check", "--dump-dom",
         "--disable-extensions", "--disable-background-networking", "--disable-sync", "--mute-audio", "--incognito",
         "--force-prefers-reduced-motion", "--force-dark-mode", "--enable-unsafe-swiftshader", "--enable-logging",
         "--run-all-compositor-stages-before-draw", "--use-mock-keychain", "--enable-webgl", "--ignore-gpu-blocklist"}
VALUED = re.compile(r"--(headless=(new|old)|enable-logging=stderr|window-size=\d+,\d+|virtual-time-budget=\d+|timeout=\d+|v=\d"
                    r"|force-device-scale-factor=[\d.]+|use-(gl|angle)=[a-z-]+|password-store=basic)")
WRITES = re.compile(r"--(user-data-dir|screenshot|print-to-pdf)=(.+)", re.S)
# "Allow all this session" still stops at these. It reads words, so a script can hide them. It catches accidents, not intent.
GRAVE = re.compile(r"\b(sudo|doas|diskutil|mkfs\w*|osascript|shutdown|reboot)\b|\bgit\b[^\n;|&]*\bpush\b|\b(npm|yarn|pnpm|cargo)\s+publish\b"
                   r"|\bgh\s+(pr|release|repo|api)\b|\bterraform\s+(apply|destroy)\b|\bkubectl\s+(apply|delete)\b")
REMOVES = re.compile(r"\brm\s+([^\n;|&]*)")
FILTERS = {"head", "tail", "wc"}  # They only shorten what the browser prints.


def browser():
    """The browser an agent can open. Empty when there is none."""
    for name in APPS:
        for folder in (Path("/Applications"), Path.home() / "Applications"):
            path = folder / f"{name}.app/Contents/MacOS/{name}"
            if path.is_file():
                return str(path)
    return next(filter(None, map(shutil.which, COMMANDS)), "")


def opens_only_a_browser(command, folder):
    """True for one browser without a window that shows the task's own page and writes only temporary files."""
    if re.search(r"[`\n\r\\]|\$|<", command):
        return False
    command = re.sub(r"\s(2>&1|2?>\s?/dev/null)(?=\s|$)", " ", command)
    try:
        parts = shlex.shlex(command, posix=True, punctuation_chars=True)
        parts.whitespace_split = True
        parts.commenters = ""
        words = list(parts)
    except ValueError:
        return False
    main, *rest = split(words, "|")
    for part in rest:
        if not part or part[0] not in FILTERS or any(not re.fullmatch(r"-?[nclw]?\d*", word) for word in part[1:]):
            return False
    if not main or any(set(word) <= set("();<>|&") for word in main):
        return False
    program, *options = main
    if not known(program) or not any(o.split("=")[0] == "--headless" for o in options):
        return False
    profile = pages = 0
    for option in options:
        writes = WRITES.fullmatch(option)
        if writes:
            if not temporary(writes[2]):
                return False
            profile += writes[1] == "user-data-dir"
        elif option.startswith("-"):
            if option not in PLAIN and not VALUED.fullmatch(option):
                return False
        elif own_page(option, folder):
            pages += 1
        else:
            return False
    return profile == 1 and pages == 1


def grave(what, text):
    """True for a request the person answers themselves, whatever they allowed for the session."""
    if what == "notion" or text.endswith(" more characters"):  # The rest of a very long request is not visible.
        return True
    if what != "command":
        return False
    return bool(GRAVE.search(text)) or any(deletes_a_folder(found.split()) for found in REMOVES.findall(text))


def deletes_a_folder(words):
    """Deleting folders is fine under /tmp, where agents keep their pictures and profiles."""
    options = [w for w in words if w.startswith("-")]
    names = [w.strip("'\"") for w in words if not w.startswith("-")]
    return any(o == "--recursive" or re.fullmatch(r"-\w*[rR]\w*", o) for o in options) \
        and not all(n.startswith("/tmp/") and len(n) > 5 and not re.search(r"\.\.|[$`*]", n) for n in names)


def split(words, mark):
    parts = [[]]
    for word in words:
        if word == mark:
            parts.append([])
        else:
            parts[-1].append(word)
    return parts


def known(program):
    return program in COMMANDS or any(
        program == str(folder / f"{name}.app/Contents/MacOS/{name}")
        for name in APPS for folder in (Path("/Applications"), Path.home() / "Applications"))


def temporary(name):
    """A new place under /tmp. Never a link that leads somewhere else."""
    path = Path(os.path.realpath(name))
    return name.startswith("/tmp/") and ".." not in Path(name).parts and path != Path(os.path.realpath("/tmp")) \
        and path.is_relative_to(os.path.realpath("/tmp"))


def own_page(address, folder):
    url = urlparse(address)
    if url.scheme != "file" or url.netloc not in ("", "localhost"):
        return False
    return Path(os.path.realpath(unquote(url.path))).is_relative_to(os.path.realpath(folder))


def visible(text, limit=4000):
    """A request as it really is. Characters that hide or reorder text are spelled out."""
    text = "".join(c if c in "\n\t" or unicodedata.category(c) not in ("Cc", "Cf", "Zl", "Zp") else f"\\u{ord(c):04x}"
                   for c in str(text))
    return text if len(text) <= limit else f"{text[:limit]}\n… and {len(text) - limit} more characters"
