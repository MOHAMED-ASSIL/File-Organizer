"""File Organizer: sorts a folder by file type, safely, with undo."""

from .config import Config, Rule
from .history import undo
from .organizer import Options, Organizer, Plan

__version__ = "1.0.2"
__all__ = ["Config", "Rule", "Options", "Organizer", "Plan", "undo", "__version__"]
