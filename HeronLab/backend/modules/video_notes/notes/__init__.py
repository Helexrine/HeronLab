"""AI notes: chunk a transcript, let a model rewrite it, check the result, keep versions."""
from .contract import NotesError, Template
from .runner import generate_notes
from .store import NotesStore

__all__ = ["NotesError", "NotesStore", "Template", "generate_notes"]
