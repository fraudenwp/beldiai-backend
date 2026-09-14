"""Taskiq brokers, result backend and scheduler.

Two brokers over one Redis instance:

``broker``
    Work dispatched by the API — the worker consumes this stream.
``broker_schedule``
    Cron tasks. Kept on its own stream so a backlog of scheduled work cannot
    starve live requests.

The scheduler dispatches both cron runs and SmartRetryMiddleware's delayed
retries, and each has to land on the broker whose worker actually has that
task registered -- see RoutingBroker. Retry is opt-in; see
``src/tasks/defaults.py``.
"""

from taskiq import AsyncBroker, BrokerMessage, TaskiqScheduler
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


class RoutingBroker(AsyncBroker):
    """What the scheduler dispatches through: each message goes to the broker
    its task is registered on.

    The scheduler sends two kinds of message -- cron runs of `broker_schedule`
    tasks, and delayed retries of tasks on either broker. Sending all of them
    through `broker_schedule` delivered retries of `broker` tasks to a
    consumer that has no such task registered: it logged "task ... is not
    found" and dropped them, so RETRYABLE never retried anything. Mirrors the
    RoutingBroker in the Caresept stack.

    Only ever kicks; workers listen on `broker` and `broker_schedule` directly.
    """

    def __init__(self, default: AsyncBroker, schedule: AsyncBroker) -> None:
        super().__init__()
        self._default = default
        self._schedule = schedule
        # The consuming worker decodes with its own broker's serializer.
        self.serializer = default.serializer

    def target_for(self, task_name: str) -> AsyncBroker:
        """`schedule` for tasks registered on it, `default` for everything
        else -- including a name registered nowhere, which then shows up as
        "task not found" on the worker that runs most tasks instead of
        disappearing."""
        if task_name in self._schedule.get_all_tasks():
            return self._schedule
        return self._default

    async def startup(self) -> None:
        await self._default.startup()
        await self._schedule.startup()

    async def shutdown(self) -> None:
        await self._default.shutdown()
        await self._schedule.shutdown()

    async def kick(self, message: BrokerMessage) -> None:
        await self.target_for(message.task_name).kick(message)

    async def listen(self):
        raise NotImplementedError(
            "RoutingBroker only dispatches; workers listen on broker and broker_schedule"
        )


# Two sources: the Redis list carries one-off dispatches (retry backoff and
# anything added with add_schedule), LabelScheduleSource carries the cron
# labels declared on @broker_schedule.task(schedule=[...]). Whatever either
# yields is sent through RoutingBroker, so it lands where it can run.
scheduler = TaskiqScheduler(
    broker=RoutingBroker(default=broker, schedule=broker_schedule),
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
