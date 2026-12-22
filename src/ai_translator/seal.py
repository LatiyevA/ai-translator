"""Mark cached answers made on this computer, so a cache copied from someone else is not trusted.

Each user gets a random key in their own settings folder. Every answer and correction the translator stores is
saved together with an HMAC of its cache key and text made with that key. A row without a matching mark came
from another computer or an older version, and is requested again instead of being reused.
"""

import hashlib
import hmac
import os
import sys
import time
from functools import lru_cache
from pathlib import Path

KEY_BYTES = 32
KEY_FILE_ENV = "AI_TRANSLATOR_CACHE_KEY_FILE"


def key_path() -> Path:
    explicit = os.environ.get(KEY_FILE_ENV)
    if explicit:
        path = Path(explicit).expanduser()
        if not path.is_absolute():
            # A relative path would make a new key in every folder the translator is started from, and every
            # cached answer would be requested again.
            raise ValueError(f"В переменной {KEY_FILE_ENV} укажите полный путь к файлу ключа кеша, а не {explicit!r}.")
        return path
    if os.name == "nt":
        appdata = os.environ.get("APPDATA")
        base = Path(appdata) if appdata else Path.home() / "AppData" / "Roaming"
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        configured = os.environ.get("XDG_CONFIG_HOME")
        # The XDG specification ignores a relative value.
        base = Path(configured) if configured and Path(configured).is_absolute() else Path.home() / ".config"
    return base / "ai-translator" / "cache-key"


def _damaged(path: Path) -> OSError:
    return OSError(0, "файл ключа кеша повреждён. Удалите его, и сохранённые ответы будут запрошены заново", str(path))


# A shorter key file older than this was left by a run that died while writing it.
STALE_PARTIAL_KEY = 60.0


def _create(path: Path) -> None:
    """Write a new key so that the name appears only with the whole key behind it."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.{os.urandom(4).hex()}.tmp")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(os.urandom(KEY_BYTES))
            stream.flush()
            os.fsync(stream.fileno())
        try:
            os.link(temporary, path)
        except FileExistsError:
            pass  # Another run created the key at the same moment.
        except OSError:
            # A file system without hard links: create the name itself, as before.
            try:
                descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
            except FileExistsError:
                return
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(temporary.read_bytes())
                stream.flush()
                os.fsync(stream.fileno())
    finally:
        temporary.unlink(missing_ok=True)


@lru_cache(maxsize=8)
def _load(path: Path) -> bytes:
    for _ in range(50):
        try:
            data = path.read_bytes()
        except FileNotFoundError:
            _create(path)
            continue
        if len(data) == KEY_BYTES:
            return data
        if len(data) > KEY_BYTES:
            raise _damaged(path)
        # A shorter key never marked an answer, since only a whole key is used. One that is not being written
        # right now was left by a run stopped by a full disk or a crash, and is made again.
        try:
            if time.time() - path.stat().st_mtime > STALE_PARTIAL_KEY:
                path.unlink(missing_ok=True)
                continue
        except FileNotFoundError:
            continue
        time.sleep(0.02)
    raise _damaged(path)


def key() -> bytes:
    return _load(key_path())


def seal(kind: str, cache_key: str, text: str) -> str:
    message = "\0".join((kind, cache_key, text)).encode("utf-8", errors="surrogatepass")
    return hmac.new(key(), message, hashlib.sha256).hexdigest()


def sealed(kind: str, cache_key: str, text: object, mark: object) -> bool:
    # A damaged or foreign cache can hold any text as a mark; such a row is asked again, like any other mismatch.
    return (isinstance(text, str) and isinstance(mark, str) and mark.isascii()
            and hmac.compare_digest(seal(kind, cache_key, text), mark))
