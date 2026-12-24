"""Shared compiler diagnostic formatting."""

import re


class TerseDiagnostic(SyntaxError):
    """A source-level compiler diagnostic with an optional location."""

    def __init__(self, message, line=0, col=0, category="syntax error"):
        super().__init__(message)
        self.message = message
        self.line = line or 0
        self.col = col or 0
        self.category = category

    def format(self, source_path=None):
        if self.line:
            location = f"{source_path}:{self.line}"
            if self.col:
                location += f":{self.col}"
            return f"{location}: {self.category}: {self.message}"
        if source_path:
            return f"{source_path}: {self.category}: {self.message}"
        return f"{self.category}: {self.message}"


def format_exception(source_path, exc):
    """Format parser/codegen failures consistently and avoid traceback noise."""
    if isinstance(exc, TerseDiagnostic):
        return exc.format(source_path)
    if isinstance(exc, SyntaxError):
        message = str(exc)
        match = re.search(r"\bat\s+(\d+):(\d+)\s*$", message)
        if match:
            line, col = match.groups()
            message = re.sub(r"\s+at\s+\d+:\d+\s*$", "", message)
            return f"{source_path}:{line}:{col}: syntax error: {message}"
        return f"{source_path}: syntax error: {message}"
    if isinstance(exc, OSError):
        return f"{source_path}: I/O error: {exc}"
    return f"{source_path}: compiler error: {exc}"
