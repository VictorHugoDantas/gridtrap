from gridtrap_sensor.ratelimit import TokenBucketLimiter


class SteppedClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def test_burst_then_block_then_refill():
    clock = SteppedClock()
    limiter = TokenBucketLimiter(rate=2, burst=3, clock=clock)
    assert [limiter.allow("1.2.3.4") for _ in range(4)] == [True, True, True, False]
    clock.now = 0.5
    assert limiter.allow("1.2.3.4") is True
    assert limiter.allow("1.2.3.4") is False


def test_ips_are_independent():
    limiter = TokenBucketLimiter(rate=1, burst=1, clock=SteppedClock())
    assert limiter.allow("a") is True
    assert limiter.allow("a") is False
    assert limiter.allow("b") is True


def test_memory_is_bounded():
    limiter = TokenBucketLimiter(rate=1, burst=1, max_keys=100, clock=SteppedClock())
    for i in range(1_000):
        limiter.allow(f"10.0.{i // 256}.{i % 256}")
    assert len(limiter) == 100
