"""AI notes: chunk a transcript, let a model rewrite it, check the result, keep versions."""
from .contract import NotesError, Template
from .runner import generate_notes
from .store import NotesStore, view
from .templates import TEMPLATES

__all__ = ["TEMPLATES", "NotesError", "NotesStore", "Template", "generate_notes", "view"]
