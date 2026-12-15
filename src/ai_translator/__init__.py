"""Литературный перевод китайских книг."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("ai-translator")
except PackageNotFoundError:
    # Running from a source checkout without installing the package.
    __version__ = "0.1.0"
