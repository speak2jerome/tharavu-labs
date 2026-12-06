"""Tharavu Labs server: the trusted host-side gateway of the local data-analytics agent.

Until 0.5 some internal names kept the spelling of the platform's working name, "Local DA". They are Tharavu's
now; what an older installation still has is honoured or cleaned up: `LOCALDA_*` environment variables are read
when the `THARAVU_*` one is not set (config.env), the old `localda-*` containers and network are removed before
the runtime starts (sandbox.remove_legacy), the old sandbox image is re-tagged instead of rebuilt, and the Studio
moves its browser storage over. The vault keeps its old DPAPI entropy, because existing vaults need it.
"""

__version__ = "0.6.3"
