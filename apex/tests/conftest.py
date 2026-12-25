"""Pytest fixtures."""

import os

# Existing suites exercise every optional feature; the default (retention only) is tested
# explicitly in test_feature_switches.py by overriding settings.
os.environ.setdefault(
    "APEX_FEATURES", "schedules,webhooks,sso,custom_roles,agent_versioning,retention"
)
