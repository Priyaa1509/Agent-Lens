"""Compatibility shim: format detection now lives in `agentlens.adapters`."""

from agentlens.adapters import ADAPTERS, FORMAT_NAMES, Detection, detect_format

__all__ = ["ADAPTERS", "FORMAT_NAMES", "Detection", "detect_format"]
