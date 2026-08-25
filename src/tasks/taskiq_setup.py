"""Taskiq brokers, result backend and scheduler.

Two brokers over one Redis instance:

``broker``
    Work dispatched by the API — the worker consumes this stream.
``broker_schedule``
    Everything the scheduler dispatches: cron tasks and retry backoff. Kept on
    its own stream so a backlog of scheduled work cannot starve live requests.

Retry is opt-in; see ``src/tasks/defaults.py``.
"""

from taskiq import TaskiqScheduler
from taskiq.middlewares import SmartRetryMiddleware
from taskiq.schedule_sources import LabelScheduleSource
from taskiq.serializers import ORJSONSerializer
from taskiq_redis import (
    ListRedisScheduleSource,
    RedisAsyncResultBackend,
    RedisStreamBroker,
)

from src.constants.env import (
    REDIS_BROKER_SCHEDULE_URL,
    REDIS_BROKER_URL,
    REDIS_RESULT_BACKEND_URL,
    REDIS_SCHEDULE_SOURCE_URL,
)

# Results are a debugging aid, not storage: a short expiry keeps Redis from
# growing without bound when nobody reads them.
result_backend = RedisAsyncResultBackend(
    redis_url=REDIS_RESULT_BACKEND_URL,
    result_ex_time=60,
)

# Handed to SmartRetryMiddleware below. RedisStreamBroker has no delayed
# delivery of its own, so a retry's backoff is realised by writing the retry
# here and letting the scheduler process dispatch it at the target time.
# Without a schedule source, retries would re-fire immediately and the backoff
# would do nothing.
redis_schedule_source = ListRedisScheduleSource(url=REDIS_SCHEDULE_SOURCE_URL)


def create_broker(url: str) -> RedisStreamBroker:
    """Build a stream broker sharing the result backend and retry policy."""
    # maxlen is a safety net, not a garbage collector: MAXLEN trimming drops the
    # OLDEST entries whether or not they were delivered, so a stream that
    # actually reaches this ceiling is dropping undelivered tasks. Acked history
    # should be reclaimed long before that.
    # approximate=True lets Redis trim on node boundaries instead of exactly,
    # which is much cheaper.
    broker = RedisStreamBroker(
        url=url,
        maxlen=100_000,
        approximate=True,
    ).with_result_backend(result_backend)
    broker.serializer = ORJSONSerializer()

    broker.add_middlewares(
        # default_retry_label=False makes retry opt-in. Most tasks here have
        # non-idempotent side-effects (notifying a citizen, creating a record)
        # where a blind retry duplicates the effect. See src/tasks/defaults.py.
        #
        # Backoff grows with the retry count up to max_delay_exponent seconds,
        # with jitter so a batch of failures does not retry in lockstep.
        SmartRetryMiddleware(
            default_retry_label=False,
            default_retry_count=3,
            default_delay=1,
            use_delay_exponent=True,
            max_delay_exponent=300,
            use_jitter=True,
            schedule_source=redis_schedule_source,
        )
    )
    return broker


broker = create_broker(REDIS_BROKER_URL)
broker_schedule = create_broker(REDIS_BROKER_SCHEDULE_URL)

# Two sources: the Redis list carries one-off dispatches (retry backoff and
# anything added with add_schedule), LabelScheduleSource carries the cron
# labels declared on @broker_schedule.task(schedule=[...]).
scheduler = TaskiqScheduler(
    broker=broker_schedule,
    sources=[redis_schedule_source, LabelScheduleSource(broker_schedule)],
)


def _register_tasks() -> None:
    """Import every task module so the broker can resolve their names.

    Called at the bottom of this module on purpose: a task module imports
    `broker` from here at its own module level, so importing it any earlier
    would find that name undefined.

    Explicit rather than taskiq's --fs-discover, whose default pattern is
    `**/tasks.py` and matches nothing in this layout. It is also the same shape
    src/models/categories/sqlmodels/__init__.py already uses to register models.

    Add a line here for every new task module, or the worker rejects its
    messages with "task ... is not found".
    """
    from src.tasks.categories import request  # noqa: F401


_register_tasks()
