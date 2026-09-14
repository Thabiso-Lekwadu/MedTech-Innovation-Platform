"""Kedro project settings."""
from coldproof_sa.hooks import (
    CredentialsToEnvHook,
    DataLineageHook,
    StageBannerHook,
)

# CredentialsToEnvHook exposes the weather key to the engine without logging it;
# StageBannerHook emits the readable [STAGE] lines an operator reads in a log;
# DataLineageHook records every dataset save so raw-to-report provenance is
# traceable without a separate lineage system.
HOOKS = (CredentialsToEnvHook(), StageBannerHook(), DataLineageHook())

CONF_SOURCE = "conf"

from kedro.config import OmegaConfigLoader  # noqa: E402

CONFIG_LOADER_CLASS = OmegaConfigLoader
CONFIG_LOADER_ARGS = {
    "base_env": "base",
    "default_run_env": "local",
    "config_patterns": {
        "parameters": ["parameters*", "parameters*/**", "**/parameters*"],
        "catalog": ["catalog*", "catalog*/**", "**/catalog*"],
        "credentials": ["credentials*", "credentials*/**", "**/credentials*"],
    },
}
