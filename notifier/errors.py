"""Errors of the Notifier. Messages never contain phone numbers or email addresses."""


class ChannelError(Exception):
    """One channel (SMS, email) could not send. The Notifier then tries the next channel."""


class NotVerified(ChannelError):
    """Twilio trial accounts can only text numbers verified in the Twilio console."""


class NotifyFailed(Exception):
    """No channel reached the person (or the alert was held). The Orchestrator tells the user."""
