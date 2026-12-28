"""A tool's failure, as the model sees it."""

from __future__ import annotations


class ToolFailure(Exception):
    """A tool could not do what was asked; the message goes back to the model as the tool's error."""
