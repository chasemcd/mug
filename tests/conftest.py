"""Shared pytest fixtures: the browser launch arguments WebRTC needs."""

from __future__ import annotations

import pytest


@pytest.fixture(scope="session")
def browser_type_launch_args(browser_type_launch_args):
    """
    Override browser launch arguments for WebRTC to work between isolated contexts.

    The key flags are:
    - --disable-features=WebRtcHideLocalIpsWithMdns: Use actual local IPs instead of
      mDNS .local addresses which don't resolve between isolated browser contexts
    - --use-fake-ui-for-media-stream: Auto-approve media permissions
    - --allow-insecure-localhost: Allow WebRTC on localhost

    This properly extends pytest-playwright's browser_type_launch_args fixture.
    See: https://playwright.dev/python/docs/test-runners
    """
    return {
        **browser_type_launch_args,
        "args": [
            # Disable mDNS ICE candidates - use actual local IPs instead
            # Without this, ICE candidates use unresolvable .local addresses
            "--disable-features=WebRtcHideLocalIpsWithMdns",
            # Auto-approve media permissions (avoids permission dialogs)
            "--use-fake-ui-for-media-stream",
            # Allow insecure localhost for WebRTC (useful for testing)
            "--allow-insecure-localhost",
        ],
    }
