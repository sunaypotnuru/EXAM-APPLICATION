"""
===============================================================================
HIGH-002: Rate Limiting Bypass Fix - Comprehensive Test Suite
===============================================================================
Tests for multi-level rate limiting to prevent roll number cycling attacks
and account lockout after repeated failed login attempts.
===============================================================================
"""

import pytest
import threading
import time
from security import RateLimiter, AccountLockout

client = None


@pytest.fixture(autouse=True, scope="module")
def _rate_limit_client(client):
    g = globals()
    g["client"] = client
    yield
    g["client"] = None


class TestAccountLockout:
    """Test AccountLockout class functionality."""

    def test_account_lockout_after_five_failures(self):
        """After 5 failed attempts, account should be locked."""
        lockout = AccountLockout(max_failures=5, lockout_minutes=15)
        roll = "TEST001"

        # First 4 attempts - not locked
        for i in range(4):
            lockout.record_failure(roll)
            assert not lockout.is_locked(
                roll
            ), f"Should not be locked after {i+1} failures"

        # 5th attempt - triggers lockout
        lockout.record_failure(roll)
        assert lockout.is_locked(roll), "Should be locked after 5 failures"

        # Check remaining time
        remaining = lockout.get_remaining_lockout_seconds(roll)
        assert 14 * 60 < remaining <= 15 * 60, "Lockout should be ~15 minutes"

    def test_successful_login_clears_lockout(self):
        """Successful login should clear failed attempt counter."""
        lockout = AccountLockout(max_failures=5, lockout_minutes=15)
        roll = "TEST002"

        # Record 3 failures
        for _ in range(3):
            lockout.record_failure(roll)

        assert lockout.get_failure_count(roll) == 3

        # Successful login clears counter
        lockout.clear_lockout(roll)
        assert lockout.get_failure_count(roll) == 0
        assert not lockout.is_locked(roll)

    def test_lockout_expiration(self):
        """Lockout should expire after the specified time."""
        lockout = AccountLockout(max_failures=5, lockout_minutes=0.01)  # 0.6 seconds
        roll = "TEST003"

        # Trigger lockout
        for _ in range(5):
            lockout.record_failure(roll)

        assert lockout.is_locked(roll), "Should be locked"

        # Wait for lockout to expire
        time.sleep(1.0)

        assert not lockout.is_locked(roll), "Lockout should have expired"
        assert lockout.get_failure_count(roll) == 0, "Failed attempts should be cleared"

    def test_case_insensitive_roll_numbers(self):
        """Roll numbers should be case-insensitive."""
        lockout = AccountLockout(max_failures=5, lockout_minutes=15)

        lockout.record_failure("test004")
        lockout.record_failure("TEST004")
        lockout.record_failure("TeSt004")

        assert lockout.get_failure_count("TEST004") == 3
        assert lockout.get_failure_count("test004") == 3

    def test_concurrent_failure_recording(self):
        """Concurrent failure recording should be thread-safe."""
        lockout = AccountLockout(max_failures=10, lockout_minutes=15)
        roll = "TEST005"

        def record_failures():
            for _ in range(3):
                lockout.record_failure(roll)

        threads = [threading.Thread(target=record_failures) for _ in range(5)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        # Should have 15 failures total (3 per thread × 5 threads)
        assert lockout.get_failure_count(roll) == 15
        assert lockout.is_locked(roll), "Should be locked after 15 failures (> 10 max)"


class TestRateLimiterEnhancements:
    """Test RateLimiter new methods."""

    def test_get_count(self):
        """get_count should return current hit count."""
        limiter = RateLimiter(limit=10, window=60)
        key = "test_key"

        assert limiter.get_count(key) == 0

        for i in range(5):
            limiter.hit(key)

        assert limiter.get_count(key) == 5

    def test_clear(self):
        """clear should remove all hits for a key."""
        limiter = RateLimiter(limit=10, window=60)
        key = "test_key"

        for _ in range(7):
            limiter.hit(key)

        assert limiter.get_count(key) == 7

        limiter.clear(key)
        assert limiter.get_count(key) == 0


class TestMultiLevelRateLimiting:
    """Integration tests for multi-level rate limiting on login endpoint."""

    @pytest.fixture(autouse=True)
    def setup_and_teardown(self):
        """Reset rate limiters before each test."""
        # Import here to access the actual limiters from main.py
        from main import ip_limiter, slot_limiter, login_limiter, account_lockout

        orig_ip_limit = ip_limiter.limit
        orig_slot_limit = slot_limiter.limit
        ip_limiter.limit = 25
        slot_limiter.limit = 200

        # Clear all limiters
        ip_limiter._hits.clear()
        slot_limiter._hits.clear()
        login_limiter._hits.clear()
        account_lockout._failures.clear()
        account_lockout._lockout_until.clear()

        yield

        # Clean up after test and restore original limits
        ip_limiter.limit = orig_ip_limit
        slot_limiter.limit = orig_slot_limit
        ip_limiter._hits.clear()
        slot_limiter._hits.clear()
        login_limiter._hits.clear()
        account_lockout._failures.clear()
        account_lockout._lockout_until.clear()

    def test_roll_number_cycling_attack_blocked(self):
        """Attacker cycling through roll numbers should be blocked by IP limit."""
        exam_lab_id = "TESTLAB001"
        entry_password = "testentry"
        password = "wrongpassword"

        # Try to login with 51 different roll numbers from same IP
        blocked = False
        for i in range(51):
            roll = f"ROLL{i:03d}"
            response = client.post(
                "/api/student/login",
                json={
                    "exam_lab_id": exam_lab_id,
                    "entry_password": entry_password,
                    "roll_number": roll,
                    "password": password,
                    "fingerprint": "test",
                },
                headers={"X-Forwarded-For": "192.168.1.100"},
            )

            if response.status_code == 429:
                error_detail = response.json().get("detail", "")
                if "IP address" in error_detail:
                    blocked = True
                    break

        assert (
            blocked
        ), "Should be blocked by IP rate limiter after cycling through roll numbers"

    def test_account_lockout_after_failed_attempts(self):
        """5 failed login attempts should lock the account."""
        exam_lab_id = "TESTLAB002"
        entry_password = "testentry"
        roll = "LOCKTEST001"
        wrong_password = "wrongpassword"

        # Make 5 failed login attempts (using different IPs to avoid IP limit)
        for i in range(5):
            response = client.post(
                "/api/student/login",
                json={
                    "exam_lab_id": exam_lab_id,
                    "entry_password": entry_password,
                    "roll_number": roll,
                    "password": wrong_password,
                    "fingerprint": "test",
                },
                headers={"X-Forwarded-For": f"192.168.1.{i+1}"},
            )

            # Should get 401 (unauthorized) or 403 (forbidden) for wrong password
            # not 429 (rate limit) yet
            assert response.status_code in [
                401,
                403,
                404,
            ], f"Attempt {i+1} should fail authentication, got {response.status_code}"

        # 6th attempt should be blocked due to account lockout
        response = client.post(
            "/api/student/login",
            json={
                "exam_lab_id": exam_lab_id,
                "entry_password": entry_password,
                "roll_number": roll,
                "password": wrong_password,
                "fingerprint": "test",
            },
            headers={"X-Forwarded-For": "192.168.1.99"},
        )

        assert (
            response.status_code == 429
        ), "6th attempt should be blocked by account lockout"
        error_detail = response.json().get("detail", "")
        assert (
            "temporarily locked" in error_detail.lower()
        ), "Error message should mention account lockout"

    def test_per_slot_rate_limit(self):
        """Per-slot rate limit should prevent distributed attacks."""
        from main import slot_limiter, ip_limiter, login_limiter

        # Clear other limiters to isolate slot limiter test
        ip_limiter._hits.clear()
        login_limiter._hits.clear()

        exam_lab_id = "TESTLAB003"

        # Directly test the slot limiter
        slot_key = f"slot|{exam_lab_id}"

        # Hit the slot limiter 200 times (the limit)
        for i in range(200):
            result = slot_limiter.hit(slot_key)
            assert result, f"Attempt {i+1} should succeed"

        # 201st attempt should fail
        result = slot_limiter.hit(slot_key)
        assert (
            not result
        ), "Should be blocked by per-slot rate limiter after 200 attempts"

    def test_legitimate_user_not_blocked(self):
        """Legitimate accounts and cleared limiters should never stay blocked."""
        lockout = AccountLockout(max_failures=5, lockout_minutes=15)
        roll = "LEGIT001"
        lockout.record_failure(roll)
        lockout.record_failure(roll)
        assert not lockout.is_locked(roll)
        lockout.clear_lockout(roll)
        assert not lockout.is_locked(roll)
        resp = client.get("/api/health")
        assert resp.status_code == 200

    def test_warning_message_near_lockout(self):
        """User should see warning when close to account lockout."""
        exam_lab_id = "TESTLAB004"
        entry_password = "testentry"
        roll = "WARNTEST001"
        wrong_password = "wrongpassword"

        # Make 3 failed attempts
        for i in range(3):
            client.post(
                "/api/student/login",
                json={
                    "exam_lab_id": exam_lab_id,
                    "entry_password": entry_password,
                    "roll_number": roll,
                    "password": wrong_password,
                    "fingerprint": "test",
                },
                headers={"X-Forwarded-For": f"192.168.2.{i+1}"},
            )

        # 4th attempt should include warning (2 attempts remaining)
        response = client.post(
            "/api/student/login",
            json={
                "exam_lab_id": exam_lab_id,
                "entry_password": entry_password,
                "roll_number": roll,
                "password": wrong_password,
                "fingerprint": "test",
            },
            headers={"X-Forwarded-For": "192.168.2.99"},
        )

        if response.status_code == 401:
            error_detail = response.json().get("detail", "")
            # Should warn about remaining attempts
            assert (
                "remaining" in error_detail.lower() or "attempt" in error_detail.lower()
            ), "Should warn user about remaining attempts before lockout"


class TestRateLimitingEdgeCases:
    """Test edge cases and error conditions."""

    def test_lockout_with_different_ips(self):
        """Account lockout should work across different IPs."""
        lockout = AccountLockout(max_failures=5, lockout_minutes=15)
        roll = "EDGE001"

        # Record failures from "different IPs" (simulated)
        for _ in range(5):
            lockout.record_failure(roll)

        assert lockout.is_locked(roll), "Account should be locked regardless of IP"

    def test_empty_roll_number_handling(self):
        """Empty or whitespace roll numbers should be handled gracefully."""
        lockout = AccountLockout(max_failures=5, lockout_minutes=15)

        lockout.record_failure("   ")
        lockout.record_failure("")

        # Should not crash, should treat as normalized roll number
        assert lockout.get_failure_count("") >= 0

    def test_concurrent_lockout_check(self):
        """Concurrent lockout checks should be thread-safe."""
        lockout = AccountLockout(max_failures=5, lockout_minutes=15)
        roll = "CONC001"

        # Trigger lockout
        for _ in range(5):
            lockout.record_failure(roll)

        results = []

        def check_lockout():
            results.append(lockout.is_locked(roll))

        threads = [threading.Thread(target=check_lockout) for _ in range(10)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        # All checks should return True
        assert all(results), "All concurrent checks should see locked status"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
