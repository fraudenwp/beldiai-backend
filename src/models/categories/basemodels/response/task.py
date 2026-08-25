"""Envelope for endpoints that hand work to a background worker."""

from pydantic import BaseModel


class TaskEnqueuedResponse(BaseModel):
    """A task was accepted onto the queue -- it has not run yet.

    `task_id` is what the worker logs when it picks the message up, so it is
    the handle for matching a request to its worker output.
    """

    task_id: str
    message: str
