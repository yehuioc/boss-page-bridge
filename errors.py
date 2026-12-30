"""Stable cross-component failure codes; human messages remain separate."""
import re


class BridgeError(ValueError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def error_code(error, fallback):
    code = getattr(error, 'code', None)
    return code if isinstance(code, str) and re.fullmatch(r'[A-Z][A-Z0-9_]{2,63}', code) else fallback
