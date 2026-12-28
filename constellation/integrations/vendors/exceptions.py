"""Why a vendor, its bundle or its login cannot be used."""

from __future__ import annotations

from constellation.integrations.vendors.models import KEY_ENV


class BundleError(ValueError):
    """The bundle cannot be used; the message says why in one sentence."""


class LoginExpired(Exception):
    pass


class NeedsLogin(Exception):
    """The server answered 401: someone has to log in to this vendor first."""


class LoginStateUnknown(LookupError):
    pass


class SecretKeyMissing(RuntimeError):
    def __init__(self) -> None:
        super().__init__(f"{KEY_ENV} is not set: vendor logins cannot be stored until it is")


class VendorExists(Exception):
    pass


class VendorNotFound(LookupError):
    pass
