"""Tests for the scheduler's RoutingBroker (src/tasks/taskiq_setup.py).

The scheduler dispatches both cron runs and delayed retries. Before
RoutingBroker it sent everything through broker_schedule, so a retry of a
task registered on `broker` reached a consumer that could not run it and was
dropped -- RETRYABLE silently never retried.
"""

from unittest.mock import AsyncMock

import pytest
from taskiq import BrokerMessage, InMemoryBroker

from src.tasks.categories.request import (
    cron_open_request_summary,
    notify_request_created_task,
)
from src.tasks.taskiq_setup import RoutingBroker, broker, broker_schedule, scheduler


def test_scheduler_dispatches_through_the_routing_broker():
    assert isinstance(scheduler.broker, RoutingBroker)


def test_a_retried_api_task_goes_back_to_the_broker_that_runs_it():
    assert scheduler.broker.target_for(notify_request_created_task.task_name) is broker


def test_a_cron_task_goes_to_the_schedule_broker():
    assert (
        scheduler.broker.target_for(cron_open_request_summary.task_name)
        is broker_schedule
    )


@pytest.mark.asyncio
async def test_kick_forwards_each_message_to_the_broker_owning_its_task():
    default, schedule = InMemoryBroker(), InMemoryBroker()

    @default.task(task_name="tests:api_task")
    async def api_task() -> None: ...

    @schedule.task(task_name="tests:cron_task")
    async def cron_task() -> None: ...

    default.kick = AsyncMock()
    schedule.kick = AsyncMock()
    routing = RoutingBroker(default=default, schedule=schedule)

    for task_name in ("tests:api_task", "tests:cron_task", "tests:unregistered"):
        await routing.kick(
            BrokerMessage(task_id="t", task_name=task_name, message=b"{}", labels={})
        )

    assert [call.args[0].task_name for call in default.kick.await_args_list] == [
        "tests:api_task",
        "tests:unregistered",
    ]
    assert [call.args[0].task_name for call in schedule.kick.await_args_list] == [
        "tests:cron_task"
    ]
