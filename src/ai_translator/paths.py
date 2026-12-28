import errno
import hashlib
import os
import stat
from pathlib import Path

CACHE_DIRECTORY = ".ai-translator-cache"
CACHE_FILENAME = "state.sqlite3"
PUBLICATION_DIRECTORY = ".ai-translator-publication"


def path_too_long(path: Path) -> bool:
    if os.name == "nt" and len(path.name.encode("utf-16-le", errors="surrogatepass")) > 510:
        return True
    try:
        path.lstat()
    except OSError as exc:
        return exc.errno == errno.ENAMETOOLONG or getattr(exc, "winerror", None) == 206
    except ValueError:
        # The caller reports invalid path syntax separately.
        return False
    return False


def book_suffix(path: Path) -> str:
    """The extension that names a book's format: .fb2.zip for a zipped FB2, otherwise the last suffix."""
    return ".fb2.zip" if path.name.lower().endswith(".fb2.zip") else path.suffix.lower()


# What a finished book can be saved as; the first four are translated as well.
BOOK_FORMATS = (".txt", ".epub", ".fb2", ".fb2.zip", ".docx", ".html", ".pdf", ".zip")


def output_suffixes(source: Path) -> tuple[str, ...]:
    """The formats a translation of the book can be saved in, the book's own first."""
    own = book_suffix(source)
    formats = BOOK_FORMATS
    if own not in formats[:4]:
        return (own,)
    # Whoever asks for a .zip of a zipped FB2 means the same kind of file.
    return (own, *(suffix for suffix in formats if suffix != own and (own, suffix) != (".fb2.zip", ".zip")))


def default_output(source: Path, operation: str, *, chapter: int | tuple[int, ...] | None = None,
                   book_format: str | None = None, bilingual: bool = False, until: int | None = None,
                   first: int = 1) -> Path:
    """The file beside the book; ``book_format`` is an extension from ``output_suffixes`` for a translation.

    ``until`` is the last chapter of a translation that takes only some of them, ``first`` the one it begins with.
    """
    selection = ""
    if isinstance(chapter, tuple):
        numbers = ",".join(map(str, chapter))
        digest = hashlib.sha256(numbers.encode("ascii")).hexdigest()[:16]
        selection = f".chapters-{len(chapter)}-{digest}"
    elif chapter is not None:
        selection = f".chapter-{chapter}"
    # A zipped FB2 keeps both extensions after the language: book.ru.fb2.zip.
    compound = source.name.lower().endswith(".fb2.zip")
    stem = source.name[:-len(".fb2.zip")] if compound else source.stem
    extension = book_format or book_suffix(source)
    part = ("" if first == 1 else f".{first}-end") if until is None else f".{first}" if until == first else f".{first}-{until}"
    suffix = {
        "translate": f"{part}.{'zh-ru' if bilingual else 'ru'}{extension}",
        "partial": f"{part}.part.{'zh-ru' if bilingual else 'ru'}{extension}",
        "sample": f"{selection}.sample.ru.txt",
        "glossary": f"{part}.glossary.json",
    }[operation]
    destination = source.with_name(stem + suffix)
    if not path_too_long(destination):
        return destination
    digest = hashlib.sha256(os.fsencode(os.path.normcase(source.name))).hexdigest()[:16]
    shortened = source.with_name(f"{stem[:40]}.{digest}{suffix}")
    return source.with_name(f"translated-{digest}{suffix}") if path_too_long(shortened) else shortened


def private_artifact(root: Path, name: str, filename: str, *, create: bool = False) -> Path:
    if name in ("", ".", "..") or Path(name).name != name:
        raise ValueError("Некорректное имя служебной папки.")
    leaf = root / name
    for directory in (root, leaf):
        if create:
            try:
                directory.mkdir(mode=0o700)
            except FileExistsError:
                pass
        try:
            info = directory.lstat()
        except FileNotFoundError:
            if create:
                raise
            break
        attributes = getattr(info, "st_file_attributes", 0)
        # stat defines the Windows attribute constants on every platform; typeshed marks them Windows-only.
        if not stat.S_ISDIR(info.st_mode) or attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:  # type: ignore[attr-defined]
            raise ValueError(f"Для служебных файлов требуется обычная папка. {directory}")
    return leaf / filename
