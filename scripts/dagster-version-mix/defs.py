"""앱 역할의 작은 코드 위치. REV가 바뀌면 재적재로 새 job이 보여야 한다."""

import pathlib
import time

from dagster import (
    AssetExecutionContext,
    Config,
    DefaultScheduleStatus,
    DefaultSensorStatus,
    Definitions,
    Failure,
    MaterializeResult,
    RetryPolicy,
    RunRequest,
    SkipReason,
    asset,
    define_asset_job,
    job,
    op,
    schedule,
    sensor,
)

REV = pathlib.Path("/app/rev").read_text().strip()


@op
def hello(context):
    context.log.info("hello")
    return 1


@op
def add(context, x):
    context.log.info(f"got {x}")
    return x + 1


@job(tags={"kind": "quick"})
def quick():
    add(hello())


class Nap(Config):
    seconds: int = 60


@op
def nap(context, config: Nap):
    for _ in range(config.seconds):
        time.sleep(1)
    context.log.info("nap done")


@job
def slow():
    nap()


@op(retry_policy=RetryPolicy(max_retries=1))
def boom(context):
    if context.retry_number == 0:
        raise Failure("first try fails on purpose")
    return 1


@job
def retried():
    boom()


@op
def bad():
    raise Failure("fails on purpose")


@job
def failing():
    bad()


@op(pool="GEO_HEAVY")
def pooled_op():
    time.sleep(3)


@job
def pooled():
    pooled_op()


@asset
def thing(context: AssetExecutionContext):
    return MaterializeResult(metadata={"rows": 3})


@schedule(job=quick, cron_schedule="* * * * *", default_status=DefaultScheduleStatus.RUNNING)
def every_minute():
    return RunRequest(tags={"from": "schedule"})


@sensor(job=quick, minimum_interval_seconds=30, default_status=DefaultSensorStatus.RUNNING)
def ticker(context):
    n = int(context.cursor or 0) + 1
    context.update_cursor(str(n))
    if n % 2:
        return RunRequest(run_key=f"k{n}", tags={"from": "sensor"})
    return SkipReason("even")


# 화면에서 끄거나 켠 상태가 host를 바꿔도 남는지 보는 것들이다. 코드 기본값과 반대로 둔다.
@schedule(job=quick, cron_schedule="0 0 1 1 *", default_status=DefaultScheduleStatus.RUNNING)
def stopped_by_hand():
    return RunRequest()


@schedule(job=quick, cron_schedule="0 0 1 1 *", default_status=DefaultScheduleStatus.STOPPED)
def started_by_hand():
    return RunRequest()


@sensor(job=quick, default_status=DefaultSensorStatus.RUNNING)
def sensor_stopped_by_hand():
    return SkipReason("off")


@sensor(job=quick, default_status=DefaultSensorStatus.STOPPED)
def sensor_started_by_hand():
    return SkipReason("on")


jobs = [quick, slow, retried, failing, pooled, define_asset_job("things", "thing")]
if REV != "1":

    @job(name=f"added_in_rev_{REV}")
    def extra():
        hello()

    jobs.append(extra)
defs = Definitions(
    assets=[thing],
    jobs=jobs,
    schedules=[every_minute, stopped_by_hand, started_by_hand],
    sensors=[ticker, sensor_stopped_by_hand, sensor_started_by_hand],
)
