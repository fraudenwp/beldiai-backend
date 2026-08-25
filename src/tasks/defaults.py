"""Shared Taskiq retry configuration.

Retry is **opt-in**. The broker registers ``SmartRetryMiddleware`` with
``default_retry_label=False`` (see ``src/tasks/taskiq_setup.py``), so a task is
retried on failure ONLY if it sets ``retry_on_error=True`` in its decorator.

Apply ``RETRYABLE`` *only* to tasks that are safe to run more than once:
    - genuinely idempotent (upserts, delete/replace operations, re-computations
      that overwrite), or
    - guarded against duplicates with an explicit "already done?" check.

NEVER add it to a task that, without an idempotency guard, sends an SMS or
e-mail, notifies a citizen, or creates a record — a retry there duplicates the
side-effect. Such tasks stay non-retryable by default (omit ``RETRYABLE``);
nothing extra is needed because retry is opt-in.

Delay/backoff is configured globally on the middleware, not per task. Override
the cap per task with ``max_retries=N`` alongside ``**RETRYABLE`` if needed.

Usage:
    from src.tasks.defaults import RETRYABLE

    @broker.task(**RETRYABLE)
    async def my_idempotent_task(...): ...
"""

# retry_on_error=True opts the task into SmartRetryMiddleware; max_retries caps
# the attempts (mirrors the middleware's default_retry_count, kept explicit so
# the per-task limit is visible at the call site).
RETRYABLE = {"retry_on_error": True, "max_retries": 3}
