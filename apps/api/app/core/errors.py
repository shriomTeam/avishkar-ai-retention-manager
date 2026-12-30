"""Errors that several modules share."""


class ProviderError(Exception):
    """A message provider refused a message, or could not be reached. Holds a short code, never patient data."""

    def __init__(self, message: str, permanent: bool, unconfirmed: bool = False):
        super().__init__(message)
        self.permanent = permanent or unconfirmed  # permanent: do not retry (bad number, unsubscribed)
        self.unconfirmed = unconfirmed  # no clear answer: the person may have got the message, so never send it again
