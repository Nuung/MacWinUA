"""Library that builds User-Agent and request header values identical to the ones real Chrome sends.

The public names are the three in `__all__`.
"""

from macwinua import _adapters
from macwinua._chrome import UAError
from macwinua._generator import HeaderGenerator

__all__ = ["HeaderGenerator", "UAError", "ua"]
# The version is written only in `pyproject.toml`. Here it is read from the installed package metadata.
__version__ = _adapters.package_version()
# Default instance, ready to use. Creating it touches no network, no files, and no environment variables.
ua = HeaderGenerator()
