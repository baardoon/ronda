import pytest
from helpers import FakeProvider, FakeSteps, make_hosts

from app.config import load_settings
from app.engine import Engine, rollback
from app.errors import UserError
from app.state import STEPS
from app.store import Busy, host_lock, open_run

ANSIBLE_STEPS = [s for s in STEPS if s != "snapshot"]


def statuses(engine):
    return {n: h.status for n, h in engine.run.state.hosts.items()}


def test_one_failure_does_not_affect_the_rest(start):
    steps = FakeSteps(fail=[("b", "check_after")])
    engine = start(["a", "b", "c", "d"], steps)
    assert statuses(engine) == {"a": "changed", "b": "failed", "c": "changed", "d": "changed"}
    assert engine.run.state.status == "failed"


def test_steps_run_in_order(start):
    steps = FakeSteps()
    engine = start(["a"], steps, provider=FakeProvider())
    assert [e["step"] for e in engine.events if e["type"] == "step_started"] == list(STEPS)


def test_nothing_after_the_failed_step(start):
    steps = FakeSteps(fail=[("a", "check_before")])
    provider = FakeProvider()
    engine = start(["a"], steps, provider=provider)
    assert steps.steps("a") == ["check_before"] and provider.calls == []
    assert engine.run.state.hosts["a"].steps["upgrade"].status == "waiting"


@pytest.mark.parametrize("parallel", [1, 3, 8])
def test_parallel_limit(start, parallel):
    steps = FakeSteps(seconds={f"h{n}": 0.01 for n in range(10)})
    start([f"h{n}" for n in range(10)], steps, parallel=parallel)
    assert steps.peak == parallel


def test_a_slow_host_does_not_hold_the_others(start):
    steps = FakeSteps(seconds={"slow": 0.1})
    engine = start(["slow", "a", "b", "c"], steps, parallel=2)
    finished = [e["host"] for e in engine.events if e["type"] == "host_finished"]
    assert finished[-1] == "slow"


def test_critical_hosts_go_last_and_alone(start):
    steps = FakeSteps(seconds={"a": 0.02})
    start(["crit1", "a", "crit2", "b"], steps, parallel=4)
    assert steps.hosts()[2:] == ["crit1", "crit2"]
    assert not steps.critical_overlap


def test_nothing_pending_skips_the_snapshot_too(start):
    steps, provider = FakeSteps(pending={"packages": [], "removals": []}), FakeProvider()
    engine = start(["a"], steps, provider=provider)
    assert steps.steps("a") == ["check_before", "search", "check_after"]
    assert provider.calls == [] and statuses(engine) == {"a": "ok"}


def test_stop_finishes_what_started_and_nothing_else(start):
    steps = FakeSteps()

    def stop_on_search(event, state):
        if event["type"] == "step_started" and event["step"] == "search":
            steps.engine.stop()
    engine = start(["a", "b", "crit"], steps, listener=stop_on_search, parallel=1)
    assert statuses(engine) == {"a": "changed", "b": "not_started", "crit": "not_started"}
    assert steps.steps("a") == ANSIBLE_STEPS
    assert engine.run.state.status == "stopped"


def test_halts_after_consecutive_failures(start):
    names = list("abcde")
    steps = FakeSteps(fail=[(n, "check_before") for n in names])
    engine = start([*names, "crit"], steps, parallel=1, max_consecutive_failures=2)
    assert steps.hosts() == ["a", "b"]
    assert engine.run.state.status == "halted"
    assert statuses(engine)["crit"] == "not_started"


def test_a_success_resets_the_count(start):
    steps = FakeSteps(fail=[(n, "check_before") for n in "abde"])
    engine = start(list("abcdef"), steps, parallel=1, max_consecutive_failures=3)
    assert engine.run.state.status == "failed" and len(steps.hosts()) == 6


def test_failures_count_in_the_order_they_finish(start):
    # Started a, b, c; finished b, c, a. The success of a comes too late to reset.
    steps = FakeSteps(fail=[("b", "check_before"), ("c", "check_before")], seconds={"a": 0.1})
    engine = start(["a", "b", "c", "d"], steps, parallel=2, max_consecutive_failures=2)
    assert statuses(engine) == {"a": "changed", "b": "failed", "c": "failed", "d": "not_started"}


def test_zero_never_halts(start):
    steps = FakeSteps(fail=[(n, "search") for n in "abcde"])
    start(list("abcde"), steps, max_consecutive_failures=0)
    assert len(steps.hosts()) == 5


def test_retry_continues_and_keeps_the_snapshot(start, tmp_path):
    steps, provider = FakeSteps(fail=[("a", "check_after")]), FakeProvider()
    first = start(["a", "b"], steps, provider=provider)
    snapshot = first.run.state.hosts["a"].snapshot
    again, run = FakeSteps(), open_run(tmp_path, first.run.id)
    engine = Engine.retry(load_settings(data_dir=str(tmp_path)), make_hosts("a", "b"), run,
                          run_step=again, provider=provider)
    start(None, again, engine=engine)
    assert again.calls == [("a", "check_after")]
    assert [c for c in provider.calls if c == ("create", "a")] == [("create", "a")]
    assert engine.run.state.hosts["a"].snapshot == snapshot
    assert engine.run.state.status == "ok"
    # What was saved says the same as what was in memory.
    assert open_run(tmp_path).state == engine.run.state


def test_retry_rejects_hosts_that_did_not_fail(start, tmp_path):
    first = start(["a"], FakeSteps())
    settings = load_settings(data_dir=str(tmp_path))
    for names in (["a"], ["zzz"], None):
        with pytest.raises(UserError):
            Engine.retry(settings, make_hosts("a"), first.run, names)


def test_required_snapshot(start):
    steps = FakeSteps()
    engine = start(["a"], steps, provider=FakeProvider(RuntimeError("storage full")))
    assert statuses(engine) == {"a": "failed"} and "upgrade" not in steps.steps("a")
    assert "storage full" in engine.run.state.hosts["a"].message


def test_optional_snapshot(start):
    engine = start(["a"], FakeSteps(), provider=FakeProvider(RuntimeError("storage full")),
                   snapshot_required=False)
    assert statuses(engine) == {"a": "changed"}
    assert "storage full" in engine.run.state.hosts["a"].steps["snapshot"].message


def test_an_exception_in_a_step_only_fails_its_host(start):
    steps = FakeSteps()

    def explode(host, step):
        if host == "a":
            steps.active.discard("a")
            raise OSError("no space left")
    steps.on_call = explode
    assert statuses(start(["a", "b"], steps)) == {"a": "failed", "b": "changed"}


def test_rollback(start, tmp_path):
    provider = FakeProvider()
    engine = start(["a", "b"], FakeSteps(), provider=provider)
    snapshot = engine.run.state.hosts["a"].snapshot
    rollback(engine.settings, make_hosts("a")[0], engine.run, provider)
    assert provider.calls[-1] == ("rollback", "a", snapshot["id"])
    assert open_run(tmp_path).state.hosts["a"].status == "reverted"


def test_failed_rollback_is_not_reported_as_done(start, tmp_path):
    provider = FakeProvider()
    engine = start(["a"], FakeSteps(), provider=provider)
    provider.error = RuntimeError("gone")
    with pytest.raises(UserError, match="gone"):
        rollback(engine.settings, make_hosts("a")[0], engine.run, provider)
    assert open_run(tmp_path).state.hosts["a"].status == "changed"


def test_rollback_without_snapshot(start):
    engine = start(["a"], FakeSteps())
    with pytest.raises(UserError):
        rollback(engine.settings, make_hosts("a")[0], engine.run)


def test_never_twice_on_the_same_machine(start, tmp_path):
    # Same address under two names, and busy because of another process.
    steps, hosts = FakeSteps(), make_hosts("a", "b")
    hosts[1].address = hosts[0].address
    with host_lock(tmp_path, hosts[0]):
        engine = start(hosts, steps)
    assert statuses(engine) == {"a": "failed", "b": "failed"} and steps.calls == []


def test_a_run_in_progress_cannot_be_retried(start, tmp_path):
    engine = start(["a"], FakeSteps(fail=[("a", "search")]))
    with engine.run.lock():
        retry = Engine.retry(engine.settings, make_hosts("a"), engine.run, run_step=FakeSteps())
        with pytest.raises(Busy):
            start(None, FakeSteps(), engine=retry)


def test_the_machine_running_the_app_is_skipped(start, tmp_path):
    hosts = make_hosts("a", "b")
    hosts[0].is_self = True
    steps = FakeSteps()
    assert statuses(start(hosts, steps)) == {"a": "skipped", "b": "changed"}
    assert steps.hosts() == ["b"]
    looking = FakeSteps()
    engine = Engine.start(load_settings(data_dir=str(tmp_path / "other")), hosts, steps=("check_before", "search"), run_step=looking)
    assert statuses(start(hosts, looking, engine=engine))["a"] == "ok" and set(looking.hosts()) == {"a", "b"}
