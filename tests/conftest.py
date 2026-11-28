"""Let the tests import the integration's pure modules without Home Assistant.

The package's __init__.py imports Home Assistant, so register the package
without running it. Only modules with no Home Assistant imports (const,
layout, discovery) are imported by these tests.
"""
import pathlib
import sys
import types

PACKAGE = "homeassistant_clipsal_cbus"
_path = pathlib.Path(__file__).resolve().parent.parent / "custom_components" / PACKAGE
_package = types.ModuleType(PACKAGE)
_package.__path__ = [str(_path)]
sys.modules.setdefault(PACKAGE, _package)
