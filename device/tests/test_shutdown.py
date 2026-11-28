import threading
from collections.abc import Iterator

import pytest

from pivr180_device.shutdown import ShutdownRequest


class BlockingTriggers:
    def __init__(self, *triggers: object) -> None:
        self._triggers = triggers
        self.release = threading.Event()

    def __iter__(self) -> Iterator[object]:
        yield from self._triggers
        self.release.wait()


@pytest.fixture
def blocking() -> Iterator[BlockingTriggers]:
    triggers = BlockingTriggers("first", "second")
    yield triggers
    triggers.release.set()


def test_passes_triggers_through_until_they_end():
    request = ShutdownRequest()

    assert list(request.until_requested(["a", "b", "c"])) == ["a", "b", "c"]
    assert not request.requested


def test_request_ends_triggers_that_are_still_waiting(blocking: BlockingTriggers):
    request = ShutdownRequest()
    received: list[object] = []

    for trigger in request.until_requested(blocking):
        received.append(trigger)
        if trigger == "second":
            threading.Timer(0.01, request.request).start()

    assert received == ["first", "second"]
    assert request.requested


def test_triggers_queued_before_a_request_are_dropped(blocking: BlockingTriggers):
    request = ShutdownRequest()
    triggers = request.until_requested(blocking)

    assert next(triggers) == "first"
    request.request()

    assert list(triggers) == []


def test_request_made_before_iterating_yields_nothing(blocking: BlockingTriggers):
    request = ShutdownRequest()
    request.request()

    assert list(request.until_requested(blocking)) == []


def test_request_can_be_repeated(blocking: BlockingTriggers):
    request = ShutdownRequest()
    request.request()
    request.request()

    assert list(request.until_requested(blocking)) == []
    assert request.requested


def test_triggers_from_elsewhere_join_the_triggers(blocking: BlockingTriggers):
    request = ShutdownRequest()
    triggers = request.until_requested(blocking)

    assert next(triggers) == "first"
    assert next(triggers) == "second"
    request.trigger("app")

    assert next(triggers) == "app"


def test_triggers_from_elsewhere_after_a_request_are_dropped(
    blocking: BlockingTriggers,
):
    request = ShutdownRequest()
    triggers = request.until_requested(blocking)

    assert next(triggers) == "first"
    request.request()
    request.trigger("app")

    assert list(triggers) == []


def test_errors_from_the_triggers_are_raised_to_the_consumer():
    def failing() -> Iterator[object]:
        yield "first"
        raise OSError("button link lost")

    request = ShutdownRequest()
    triggers = request.until_requested(failing())

    assert next(triggers) == "first"
    with pytest.raises(OSError, match="button link lost"):
        next(triggers)


def test_ctrl_c_while_reading_triggers_is_raised_to_the_consumer():
    def interrupted() -> Iterator[object]:
        raise KeyboardInterrupt
        yield

    request = ShutdownRequest()

    with pytest.raises(KeyboardInterrupt):
        list(request.until_requested(interrupted()))
