"""File Organizer: sorts a folder by file type, safely, with undo."""

__version__ = "1.0.0"

from .config import Config, Rule  # noqa: E402
from .history import undo  # noqa: E402
from .organizer import Options, Organizer, Plan  # noqa: E402

__all__ = ["Config", "Rule", "Options", "Organizer", "Plan", "undo", "__version__"]
