"""Recoverable publication of a book and its optional companion glossary."""

import ctypes
import errno
import glob
import hashlib
import json
import os
import re
import shutil
import stat
import sys
import time
from collections.abc import Callable, Iterable
from contextlib import ExitStack, contextmanager, suppress
from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any
from uuid import uuid4

from .errors import describe, os_error
from .paths import PUBLICATION_DIRECTORY, path_too_long, private_artifact

_JOURNAL_NAME = re.compile(r"\.ai-translator-transaction-([0-9a-f]{32})\.json")
_BACKUP_DIGEST = re.compile(r"(?:file|link):[0-9a-f]{64}")
_MAX_METADATA = 4 * 1024 * 1024


# A lock held by another process; EDEADLK is what msvcrt reports after its retries.
BUSY_LOCK_ERRORS = frozenset(code for code in (errno.EWOULDBLOCK, errno.EAGAIN, errno.EACCES,
                                               getattr(errno, "EDEADLK", None), getattr(errno, "EDEADLOCK", None))
                             if code is not None)


@contextmanager
def exclusive_lock(path: Path, message: str, unwritable: str | None = None):
    """Hold an exclusive lock file and remove it afterwards, so that no empty lock files pile up by the book.

    ``unwritable`` replaces the plain access error when the folder takes no new files.
    """
    for _ in range(8):
        try:
            fd = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
        except OSError as exc:
            if unwritable is None or not (isinstance(exc, PermissionError) or exc.errno == errno.EROFS):
                raise
            raise ValueError(unwritable) from exc
        lock = os.fdopen(fd, "r+b")
        try:
            try:
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)  # type: ignore[attr-defined]
                else:
                    import fcntl
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as exc:
                if exc.errno in BUSY_LOCK_ERRORS:
                    raise ValueError(message) from exc
                # ENOLCK and the like: a network folder without a lock service, not another run.
                raise ValueError(f"В папке {path.parent} не работают блокировки файлов, например на сетевом диске. "
                                 "Укажите кеш на локальном диске параметром --state.") from exc
            # A previous holder may have removed the name after this process opened it: lock the current file.
            try:
                current: os.stat_result | None = os.stat(path)
            except FileNotFoundError:
                current = None
            if os.name == "nt" or current is not None and os.path.samestat(current, os.fstat(lock.fileno())):
                break
        except BaseException:
            lock.close()
            raise
        lock.close()
    else:
        raise ValueError(message)
    try:
        yield
    finally:
        if os.name != "nt":
            # Remove the name while the lock is held; a waiting process then sees that its file is gone.
            with suppress(OSError):
                os.unlink(path)
        lock.close()
        if os.name == "nt":
            # Windows refuses to delete a file that another process holds open, which is the lock we need.
            with suppress(OSError):
                os.unlink(path)


def output_path(path: Path) -> Path:
    return path.parent.resolve() / path.name


def _sidecar(path: Path, suffix: str, *, create: bool = False) -> Path:
    legacy = path.with_name(f".{path.name}.ai-translator-publish.{suffix}")
    if not path_too_long(legacy):
        return legacy
    return private_artifact(path.parent / PUBLICATION_DIRECTORY, path.name, f"publish.{suffix}", create=create)


def _marker(path: Path, *, create: bool = False) -> Path:
    return _sidecar(path, "json", create=create)


# Names the publisher writes next to the outputs: staged copies, backups, journals, temporary files and the
# folder probe, whose random part tempfile makes of eight lowercase letters, digits or underscores.
_RESERVED_NAME = re.compile(r"\.ai-translator-(?:(?:tmp|stage|original|transaction)-.*|cache|[a-z0-9_]{8}(?:-probe)?)")
# The folder probe's files are empty and live for a moment. One older than this was left by a killed run.
_PROBE_NAME = re.compile(r"\.ai-translator-[a-z0-9_]{8}(?:-probe)?")
_STALE_PROBE_SECONDS = 3600


def is_publication_sidecar(path: Path) -> bool:
    name = path.name.casefold()
    return any(part.casefold() == PUBLICATION_DIRECTORY for part in path.parts) or bool(
        _RESERVED_NAME.fullmatch(name)) or (
        name.startswith(".") and name.endswith((".ai-translator-publish.json", ".ai-translator-publish.lock"))
    )


def _same_path(first: Path, second: Path) -> bool:
    return first.resolve() == second.resolve() or (
        first.exists() and second.exists() and first.samefile(second)
    )


def validate_job_paths(reads: list[Path], state: Path | None, outputs: list[Path], force: bool | set[Path]) -> None:
    """Check file identities without opening the cache or modifying recovery files."""
    if state is not None:
        try:
            state.stat()
        except OSError as exc:
            # A symlink loop; Python 3.13 resolves it silently, and SQLite would only say it cannot open the file.
            if exc.errno == errno.ELOOP:
                raise
        if state.exists() and not state.is_file():
            raise ValueError(f"Для кеша нужен путь к файлу SQLite. {state}")
        if any(_same_path(state, path) for path in reads):
            raise ValueError("Кеш должен храниться отдельно от исходных файлов.")
        reads = [*reads, state]
    for path in reads:
        if is_publication_sidecar(path.resolve()):
            raise ValueError(f"Имя зарезервировано для файлов восстановления: {path}")
    for index, path in enumerate(outputs):
        if is_publication_sidecar(output_path(path)):
            raise ValueError(f"Имя зарезервировано для файлов восстановления: {path}")
        if path_too_long(path):
            raise ValueError(f"Слишком длинный путь к выходному файлу. {path}")
        if any(_same_path(path, other) for other in reads + outputs[:index]):
            raise ValueError(f"Пути исходника, кеша и выходных файлов должны различаться: {path}")
        if not path.parent.is_dir() or path.is_dir():
            raise ValueError(f"Нужен путь к файлу в существующей папке: {path}")
        replace = output_path(path) in force if isinstance(force, set) else force
        if not replace and (path.exists() or path.is_symlink()):
            if isinstance(force, set):
                # --force cannot be combined with --replace-existing, so the hint names the file to add instead.
                raise ValueError(f"Файл уже существует: {path}. Чтобы заменить и его, добавьте "
                                 f"--replace-existing {path} или укажите --force вместо --replace-existing.")
            raise ValueError(f"Файл уже существует: {path}. Для замены укажите --force.")


@contextmanager
def _locked(paths: list[Path]):
    with ExitStack() as stack:
        for path in sorted({output_path(path) for path in paths}):
            lock = _sidecar(path, "lock", create=True)
            stack.enter_context(exclusive_lock(lock, f"Другой запуск сохраняет файл: {path}"))
        yield


def _sync_directory(path: Path) -> None:
    if os.name != "posix":
        return
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    except PermissionError:
        # A write-only drop directory can permit publication without a readable directory handle.
        return
    try:
        os.fsync(fd)
    except OSError as exc:
        if exc.errno not in (errno.EINVAL, errno.ENOTSUP, errno.EOPNOTSUPP):
            raise
    finally:
        os.close(fd)


def _sync_directories(paths: Iterable[Path]) -> None:
    for path in dict.fromkeys(paths):
        _sync_directory(path)


# On Windows a virus scanner or the search indexer may hold a file that has just been written, and moving it or
# replacing it is then refused for a moment.
_MOVE_PAUSES = (0.01, 0.02, 0.05, 0.1, 0.2, 0.4, 0.8) if os.name == "nt" else ()


def _patiently(move: Callable[[Path], object], target: Path) -> None:
    for pause in _MOVE_PAUSES:
        try:
            move(target)
            return
        except PermissionError:
            time.sleep(pause)
    move(target)


def replace_file(source: Path, target: Path) -> None:
    """Move source over target, waiting out a program that holds either of them for a moment."""
    _patiently(source.replace, target)


def _prepare(writer: Callable[[Path], None], temporary: Path, path: Path) -> None:
    """Write an output to its temporary file; a failure names the output, which is the file the user knows."""
    try:
        writer(temporary)
        _sync_prepared_file(temporary)
    except OSError as exc:
        # A failed write, for example on a full disk, names no file at all.
        if exc.filename is not None and str(exc.filename) != str(temporary):
            raise
        raise OSError(exc.errno, exc.strerror or str(exc), str(path), getattr(exc, "winerror", None)) from exc


def _atomic_text(path: Path, content: str | bytes, owner: Path) -> None:
    """Replace a small recovery file; its temporary name is one the holder of owner's lock may clean up."""
    temporary = None
    try:
        with NamedTemporaryFile(dir=path.parent, prefix=_temporary_prefix(owner), delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(content.encode("utf-8") if isinstance(content, str) else content)
            stream.flush()
            os.fsync(stream.fileno())
        replace_file(temporary, path)
        _sync_directory(path.parent)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _identity(path: Path) -> list[int] | None:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    return [info.st_dev, info.st_ino]


@contextmanager
def _open_regular(path: Path, *, writable: bool = False):
    before = path.lstat()
    if not stat.S_ISREG(before.st_mode):
        raise ValueError("Ожидается обычный файл.")
    flags = os.O_RDWR if writable else os.O_RDONLY
    flags |= getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    with os.fdopen(os.open(path, flags), "r+b" if writable else "rb") as stream:
        if not os.path.samestat(before, os.fstat(stream.fileno())):
            raise ValueError("Файл изменился во время чтения.")
        yield stream


def _sync_prepared_file(path: Path) -> None:
    with _open_regular(path, writable=True) as stream:
        os.fsync(stream.fileno())


def _process_umask() -> int:
    # os.umask can only be read by setting it, so read it once while the module is imported.
    mask = os.umask(0o022)
    os.umask(mask)
    return mask


_UMASK = _process_umask() if os.name == "posix" else 0o022


def _set_output_mode(temporary: Path, target: Path) -> None:
    """Give a staged file the mode of the file it replaces, or the usual mode of a new file.

    Temporary files start owner-only, and a published book should not stay that way.
    """
    if os.name != "posix":
        return
    try:
        # Copy the permission bits only: a translated book should never become setuid or setgid.
        mode = target.stat().st_mode & 0o777
    except (FileNotFoundError, NotADirectoryError):
        mode = 0o666 & ~_UMASK
    try:
        os.chmod(temporary, mode)
    except OSError:
        # Some file systems ignore or refuse modes; the private default is still safe.
        pass


def _snapshot(source: Path, destination: Path) -> None:
    if os.name == "posix":
        try:
            os.link(source, destination, follow_symlinks=False)
        except OSError:
            pass
        else:
            if not destination.is_symlink():
                with _open_regular(destination) as stream:
                    os.fsync(stream.fileno())
            return
    if source.is_symlink():
        shutil.copy2(source, destination, follow_symlinks=False)
    else:
        with _open_regular(source) as original, destination.open("xb") as copy:
            shutil.copyfileobj(original, copy)
            copy.flush()
            os.fsync(copy.fileno())
        shutil.copystat(source, destination, follow_symlinks=False)


def _read_metadata(path: Path, *, file_name: bool = False) -> str:
    try:
        with _open_regular(path) as stream:
            payload = stream.read(_MAX_METADATA + 1)
        if len(payload) > _MAX_METADATA:
            raise ValueError("Файл восстановления слишком велик.")
        # A marker holds a path in the file-system encoding, which keeps names that are not valid UTF-8.
        return os.fsdecode(payload) if file_name else payload.decode("utf-8")
    except (OSError, ValueError) as exc:
        raise ValueError(f"Не удалось прочитать файл восстановления публикации. {path}") from exc


def _backup_digest(path: Path) -> str:
    try:
        if path.is_symlink():
            target = os.fsencode(os.readlink(path))
            return "link:" + hashlib.sha256(target).hexdigest()
        with _open_regular(path) as stream:
            return "file:" + hashlib.file_digest(stream, "sha256").hexdigest()
    except (OSError, ValueError) as exc:
        raise ValueError(f"Не удалось проверить резервную копию публикации. {path}") from exc


def _transaction_artifacts(path: Path, transaction: str, index: int) -> tuple[Path, Path]:
    suffix = f"{transaction}-{index}"
    return path.with_name(f".ai-translator-stage-{suffix}"), path.with_name(f".ai-translator-original-{suffix}")


@dataclass(frozen=True)
class _RecoveryEntry:
    path: Path
    staged: Path
    backup: Path | None
    identity: list[int] | None
    backup_digest: str | None

    @property
    def restoring(self) -> Path:
        return self.staged.with_name(self.staged.name.replace("-stage-", "-restore-", 1))


def _metadata_path(value: object) -> Path:
    if not isinstance(value, str) or "\x00" in value or not Path(value).is_absolute():
        raise ValueError("Ожидается абсолютный путь.")
    return Path(value)


def _read_journal(journal: Path, transaction: str) -> tuple[bool, list[_RecoveryEntry]]:
    def unique_fields(pairs):
        fields = dict(pairs)
        if len(fields) != len(pairs):
            raise ValueError("Повторяющиеся поля.")
        return fields

    try:
        record = json.loads(_read_metadata(journal), object_pairs_hook=unique_fields)
        if not isinstance(record, dict):
            raise ValueError("Ожидается объект журнала.")
        version = record.get("version", 1)
        if type(version) is not int or version not in (1, 2):
            raise ValueError("Неизвестная версия журнала.")
        committed, values = record["committed"], record["entries"]
        if type(committed) is not bool or not isinstance(values, list) or len(values) < 2:
            raise ValueError("Некорректное состояние публикации.")
        entries = []
        fields = {"path", "staged", "backup", "identity"}
        if version == 2:
            fields.add("backup_digest")
        for index, value in enumerate(values):
            if not isinstance(value, dict) or value.keys() != fields:
                raise ValueError("Неполная запись о выходном файле.")
            path = _metadata_path(value["path"])
            backup: Path | None
            staged, backup = _transaction_artifacts(path, transaction, index)
            if _metadata_path(value["staged"]) != staged:
                raise ValueError("Некорректный путь временного файла.")
            if value["backup"] is None:
                backup = None
            elif _metadata_path(value["backup"]) != backup:
                raise ValueError("Некорректный путь резервной копии.")
            identity = value["identity"]
            if identity is not None and (not isinstance(identity, list) or len(identity) != 2
                                         or any(type(number) is not int or number < 0 for number in identity)):
                raise ValueError("Некорректный идентификатор файла.")
            digest = value.get("backup_digest")
            if version == 2 and backup is not None and identity is not None:
                if not isinstance(digest, str) or _BACKUP_DIGEST.fullmatch(digest) is None:
                    raise ValueError("Некорректная контрольная сумма резервной копии.")
            elif digest is not None:
                raise ValueError("Неожиданная контрольная сумма резервной копии.")
            entries.append(_RecoveryEntry(path, staged, backup, identity, digest))
        if len({entry.path for entry in entries}) != len(entries):
            raise ValueError("Повторяющиеся выходные файлы.")
        if len({entry.identity is None for entry in entries}) != 1 or committed and entries[0].identity is None:
            raise ValueError("Неполная запись о подготовленных файлах.")
    except (ValueError, KeyError, TypeError, RecursionError) as exc:
        raise ValueError(f"Повреждён журнал восстановления публикации. {journal}") from exc
    return committed, entries


def _artifact_identity(path: Path, *, allow_symlink: bool = False) -> list[int] | None:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if not (stat.S_ISREG(info.st_mode) or allow_symlink and stat.S_ISLNK(info.st_mode)):
        raise ValueError(f"Некорректный временный файл публикации. {path}")
    return [info.st_dev, info.st_ino]


def _recover(paths: list[Path]) -> None:
    paths = [output_path(path) for path in paths]
    for path in paths:
        _remove_placeholder(path)
    markers = [marker for path in paths if _identity(marker := _marker(path)) is not None]
    if not markers:
        return
    journals = set()
    for marker in markers:
        try:
            journals.add(_metadata_path(_read_metadata(marker, file_name=True)))
        except ValueError as exc:
            raise ValueError(f"Повреждён указатель журнала публикации. {marker}") from exc
    if len(journals) != 1:
        raise ValueError("Обнаружено несколько незавершённых публикаций для выбранных файлов.")
    journal = journals.pop()
    match = _JOURNAL_NAME.fullmatch(journal.name)
    if journal.parent not in {path.parent for path in paths} or match is None:
        raise ValueError(f"Некорректный путь к журналу публикации. {markers[0]}")
    committed, entries = _read_journal(journal, match[1])
    if set(paths) != {entry.path for entry in entries}:
        raise ValueError(f"Есть незавершённая публикация. Повторите исходную команду со всеми выходными файлами. {journal}")
    # A committed publication only has its sidecars left to clean up, and the user may have edited, replaced or
    # moved an output since then. Only a journal that cannot be true is refused: a replaced output whose staged
    # file is still in place, since the replacement moves that file onto the output.
    if committed and any(entry.backup is not None and _identity(entry.path) != entry.identity
                         and _artifact_identity(entry.staged) is not None for entry in entries):
        raise ValueError(f"Выходные файлы не соответствуют завершённой публикации. {journal}")
    rollback = []
    for entry in reversed(entries):
        staged = _artifact_identity(entry.staged)
        _artifact_identity(entry.restoring, allow_symlink=True)
        if staged is not None and entry.identity is not None and staged != entry.identity:
            raise ValueError(f"Временный файл публикации изменился. {entry.staged}")
        backup = _artifact_identity(entry.backup, allow_symlink=True) if entry.backup is not None else None
        if not committed and entry.identity is not None and _identity(entry.path) == entry.identity:
            if entry.backup is not None:
                if backup is None:
                    raise ValueError(f"Для восстановления публикации требуется резервная копия. {entry.backup}")
                if entry.backup_digest is not None and _backup_digest(entry.backup) != entry.backup_digest:
                    raise ValueError(f"Повреждена резервная копия публикации. {entry.backup}")
            rollback.append(entry)
    # A previous journal rename may have been visible even though its directory sync failed.
    _sync_directory(journal.parent)
    for entry in rollback:
        if entry.backup is not None:
            restoring = entry.restoring
            restoring.unlink(missing_ok=True)
            _snapshot(entry.backup, restoring)
            restoring.replace(entry.path)
        else:
            entry.path.unlink()
    # A prior rollback may have restored a name before it could sync that directory.
    _sync_directories(entry.path.parent for entry in entries)

    for entry in entries:
        entry.staged.unlink(missing_ok=True)
        entry.restoring.unlink(missing_ok=True)
        if entry.backup is not None:
            entry.backup.unlink(missing_ok=True)
    _sync_directories(entry.path.parent for entry in entries)
    for marker in markers:
        marker.unlink(missing_ok=True)
    _sync_directories(marker.parent for marker in markers)
    journal.unlink(missing_ok=True)
    _sync_directory(journal.parent)


def recover_outputs(paths: list[Path]) -> None:
    # Avoid creating sidecars when there is nothing to recover.
    if any(_identity(_marker(output_path(path))) is not None or _holds_placeholder(output_path(path))
           for path in paths):
        with _locked(paths):
            _recover(paths)


def _rename_noreplace(source: Path, destination: Path) -> bool:
    """Rename without replacing an existing file; False when the system or file system cannot do that."""
    if sys.platform.startswith("linux"):
        name, flag = "renameat2", 1  # RENAME_NOREPLACE
    elif sys.platform == "darwin":
        name, flag = "renamex_np", 4  # RENAME_EXCL
    else:
        return False
    try:
        function = getattr(ctypes.CDLL(None, use_errno=True), name)
    except (AttributeError, OSError):
        return False
    function.restype = ctypes.c_int
    if name == "renameat2":
        at_cwd = -100
        function.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint)
        result = function(at_cwd, os.fsencode(source), at_cwd, os.fsencode(destination), flag)
    else:
        function.argtypes = (ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint)
        result = function(os.fsencode(source), os.fsencode(destination), flag)
    if result == 0:
        return True
    code = ctypes.get_errno()
    if code in (errno.EINVAL, errno.ENOSYS, errno.ENOTSUP, errno.EOPNOTSUPP):
        return False
    raise OSError(code, os.strerror(code), str(destination))


def _placeholder(path: Path) -> bytes:
    """What a claimed output name holds until its content moves in, so that a later run knows it as unfinished."""
    return b"ai-translator: unfinished output " + _temporary_prefix(path).encode("ascii") + b"\n"


def _holds_placeholder(path: Path) -> bool:
    expected = _placeholder(path)
    try:
        info = path.lstat()
        return stat.S_ISREG(info.st_mode) and info.st_size == len(expected) and path.read_bytes() == expected
    except OSError:
        return False


def _remove_placeholder(path: Path) -> None:
    """Remove a claimed name left by a run killed before the content moved in, which would block the rerun."""
    if _holds_placeholder(path):
        with suppress(OSError):
            path.unlink()


def _reserve_and_replace(source: Path, destination: Path) -> None:
    # Claim the name first, so that an existing file is never replaced, then move the content over the claim.
    # O_BINARY: on Windows a descriptor opened without it writes the placeholder's newline as CRLF.
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    descriptor = os.open(destination, flags, 0o600)
    try:
        os.write(descriptor, _placeholder(destination))
    finally:
        os.close(descriptor)
    try:
        os.replace(source, destination)
    except BaseException:
        destination.unlink(missing_ok=True)
        raise


def _publish_new(source: Path, destination: Path) -> None:
    if os.name == "nt":
        _patiently(source.rename, destination)  # Windows rename fails if the destination exists.
        return
    try:
        os.link(source, destination)
    except FileExistsError:
        raise
    except OSError:
        # exFAT, FAT32 and some network shares have no hard links.
        if not _rename_noreplace(source, destination):
            _reserve_and_replace(source, destination)


def check_publication(paths: list[Path], force: bool | set[Path]) -> None:
    for path in paths:
        target = output_path(path)
        if _sidecar(target, "lock").parent != target.parent:
            with _locked([target]):
                pass
    replacements = {output_path(path) for path in force} if isinstance(force, set) else set()
    if force is True:
        replacements = {output_path(path) for path in paths}
    # Every output folder is tried before the first request, so a folder that cannot be written to is found
    # now and not after the whole book has been translated.
    for directory in sorted({output_path(path).parent for path in paths}):
        _remove_stale_probes(directory)
        try:
            with NamedTemporaryFile(dir=directory, prefix=".ai-translator-", delete=False) as stream:
                source = Path(stream.name)
        except OSError as exc:
            # The probe's own name means nothing to the user, so only the folder is named.
            raise ValueError(f"Не удалось записать файл в папку вывода {directory}: "
                             f"{os_error(exc, named=False)}.") from exc
        try:
            if all(target in replacements for path in paths
                   if (target := output_path(path)).parent == directory):
                continue
            probe = source.with_name(source.name + "-probe")
            try:
                _publish_new(source, probe)
            except OSError as exc:
                raise ValueError(f"Папка не поддерживает безопасное создание выходных файлов: {directory}. "
                                 f"{describe(exc)}. Чтобы записать файл без этой проверки, повторите команду "
                                 "с --force.") from exc
            else:
                probe.unlink(missing_ok=True)
        finally:
            source.unlink(missing_ok=True)


def _replace_pair(paths: list[Path], writers: list[Callable[[Path], None]], replacements: set[Path]) -> None:
    transaction = uuid4().hex
    journal = paths[0].parent / f".ai-translator-transaction-{transaction}.json"
    entries: list[dict[str, Any]] = []
    for index, path in enumerate(paths):
        staged, backup = _transaction_artifacts(path, transaction, index)
        entries.append({"path": str(path), "staged": str(staged), "identity": None, "backup_digest": None,
                        "backup": str(backup) if path in replacements and _identity(path) is not None else None})
    record = {"version": 2, "entries": entries, "committed": False}
    durable = False
    try:
        _atomic_text(journal, json.dumps(record), paths[0])
        for path in paths:
            _atomic_text(_marker(path, create=True), os.fsencode(journal), path)
        for path, entry, writer in zip(paths, entries, writers):
            temporary = Path(entry["staged"])
            fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            os.close(fd)
            _prepare(writer, temporary, path)
            _set_output_mode(temporary, path)
            entry["identity"] = _identity(temporary)
            if entry["backup"]:
                backup = Path(entry["backup"])
                _snapshot(path, backup)
                entry["backup_digest"] = _backup_digest(backup)
        _sync_directories(marker.parent.parent for path in paths
                          if (marker := _marker(path)).parent != path.parent)
        _sync_directories(path.parent for path in paths)
        _atomic_text(journal, json.dumps(record), paths[0])
        for entry, path in zip(entries, paths):
            temporary = Path(entry["staged"])
            if path in replacements:
                replace_file(temporary, path)
            else:
                _publish_new(temporary, path)
        _sync_directories(path.parent for path in paths)
        record["committed"] = True
        _atomic_text(journal, json.dumps(record), paths[0])
        durable = True
    finally:
        def clean_up() -> None:
            if any(_identity(_marker(path)) is not None for path in paths):
                _recover(paths)
            else:
                journal.unlink(missing_ok=True)

        if durable:
            _despite_interrupts(clean_up)
        else:
            clean_up()


def _despite_interrupts(clean_up: Callable[[], None]) -> None:
    """Finish the cleanup of outputs that are already published, even if Ctrl+C or a stop arrives meanwhile.

    The new files are in place, so the run succeeded; reporting it as cancelled would leave the next identical run
    refusing to replace them. Cleanup can run again, and after a few interrupts the next run finishes it instead.
    """
    for _ in range(3):
        try:
            clean_up()
            return
        except KeyboardInterrupt:
            continue


def _remove_stale_probes(directory: Path) -> None:
    now = time.time()
    with suppress(OSError):
        for candidate in directory.glob(".ai-translator-*"):
            if not _PROBE_NAME.fullmatch(candidate.name):
                continue
            with suppress(OSError):
                info = candidate.lstat()
                if stat.S_ISREG(info.st_mode) and info.st_size == 0 and now - info.st_mtime > _STALE_PROBE_SECONDS:
                    candidate.unlink()


def _temporary_prefix(path: Path) -> str:
    return f".ai-translator-tmp-{hashlib.sha256(os.fsencode(path.name)).hexdigest()[:16]}-"


def _remove_leftovers(paths: list[Path]) -> None:
    """Remove what a killed run left beside these outputs once recovery has nothing more to do with it."""
    for path in paths:
        prefix = glob.escape(_temporary_prefix(path)) + "*"
        # Only the holder of this lock writes files with this prefix, so any that exist were left by a killed run.
        for directory in {path.parent, _marker(path).parent}:
            for stale in directory.glob(prefix):
                with suppress(OSError):
                    if stat.S_ISREG(stale.lstat().st_mode):
                        stale.unlink()
    # A journal with no marker pointing at it was written just before its markers or after they were removed:
    # either way no output was touched, so it and anything it lists can go.
    owned = set(paths)
    for journal in {path.parent for path in paths}:
        for candidate in journal.glob(".ai-translator-transaction-*.json"):
            match = _JOURNAL_NAME.fullmatch(candidate.name)
            if match is None or not stat.S_ISREG(candidate.lstat().st_mode):
                continue
            try:
                _, entries = _read_journal(candidate, match[1])
            except (OSError, ValueError):
                continue
            if not entries or {entry.path for entry in entries} != owned:
                continue
            for entry in entries:
                for artifact in (entry.staged, entry.restoring, entry.backup):
                    if artifact is not None:
                        with suppress(OSError):
                            artifact.unlink()
            with suppress(OSError):
                candidate.unlink()


def write_outputs(outputs: list[tuple[Path, Callable[[Path], None]]], force: bool | set[Path]) -> None:
    paths = [output_path(path) for path, _ in outputs]
    for path in paths:
        if is_publication_sidecar(path):
            raise ValueError(f"Имя зарезервировано для файлов восстановления: {path}")
    replacements = {output_path(path) for path in force} if isinstance(force, set) else set(paths) if force else set()
    with _locked(paths):
        _recover(paths)
        _remove_leftovers(paths)
        if len(paths) > 1:
            _replace_pair(paths, [writer for _, writer in outputs], replacements)
            return
        path = paths[0]
        writer = outputs[0][1]
        prefix = _temporary_prefix(path)
        with NamedTemporaryFile(dir=path.parent, prefix=prefix, delete=False) as stream:
            temporary = Path(stream.name)
        published = False
        try:
            _prepare(writer, temporary, path)
            _set_output_mode(temporary, path)
            if path in replacements:
                replace_file(temporary, path)
            else:
                _publish_new(temporary, path)
            published = True
        finally:
            if not published:
                temporary.unlink(missing_ok=True)

        def clean_up() -> None:
            temporary.unlink(missing_ok=True)
            _sync_directory(path.parent)

        _despite_interrupts(clean_up)
