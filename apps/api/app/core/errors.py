"""Errors that several modules share."""


class ProviderError(Exception):
    """A message provider refused a message, or could not be reached. Holds a short code, never patient data."""

    def __init__(self, message: str, permanent: bool):
        super().__init__(message)
        self.permanent = permanent  # permanent: do not retry (bad number, unsubscribed)
