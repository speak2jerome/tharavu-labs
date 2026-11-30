"""Tharavu Labs: a local AI data analyst.

This package is the public face of the project:

* ``tharavu_labs.sdk``      what a plugin or a connector is written against (stable names, re-exported);
* ``tharavu_labs.testing``  contract checks for a connector you wrote;
* ``tharavu_labs.client``   a small client for a running Studio's API, for scripts and notebooks;
* ``tharavu_labs.cli``      the ``tharavu`` command.

The server itself lives in ``da_server`` and the sandbox-side client in ``da_client``; both are implementation and
may change between versions. Import from here.
"""
from da_server import __version__

__all__ = ["__version__"]
