"""kernfold: rebuild a font's GPOS kerning as the smallest exact encoding."""

from .rebuild import FontReport, LookupReport, rebuild_font

__all__ = ["rebuild_font", "FontReport", "LookupReport"]
__version__ = "1.0.0"
