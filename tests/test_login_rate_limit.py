from app.core.login_rate_limit import SlidingWindowLoginLimiter


def test_account_bucket_limits_attempts_across_source_ips():
    limiter = SlidingWindowLoginLimiter(
        ip_limit=20, ip_window_seconds=60,
        account_limit=2, account_window_seconds=300,
    )
    assert limiter.allow("192.0.2.1", "Admin@example.com", now=1)
    assert limiter.allow("192.0.2.2", "admin@example.com", now=2)
    assert not limiter.allow("192.0.2.3", "ADMIN@example.com", now=3)


def test_ip_bucket_limits_attempts_across_accounts():
    limiter = SlidingWindowLoginLimiter(
        ip_limit=2, ip_window_seconds=60,
        account_limit=20, account_window_seconds=300,
    )
    assert limiter.allow("192.0.2.10", "one@example.com", now=1)
    assert limiter.allow("192.0.2.10", "two@example.com", now=2)
    assert not limiter.allow("192.0.2.10", "three@example.com", now=3)


def test_sliding_window_expires_old_attempts():
    limiter = SlidingWindowLoginLimiter(
        ip_limit=1, ip_window_seconds=10,
        account_limit=1, account_window_seconds=10,
    )
    assert limiter.allow("192.0.2.20", "user@example.com", now=1)
    assert not limiter.allow("192.0.2.20", "user@example.com", now=5)
    assert limiter.allow("192.0.2.20", "user@example.com", now=11)


def test_denied_attempt_does_not_consume_other_bucket():
    limiter = SlidingWindowLoginLimiter(
        ip_limit=1, ip_window_seconds=60,
        account_limit=2, account_window_seconds=300,
    )
    assert limiter.allow("192.0.2.30", "first@example.com", now=1)
    assert not limiter.allow("192.0.2.30", "second@example.com", now=2)
    assert limiter.allow("192.0.2.31", "second@example.com", now=3)
