"""
Tests for the production setup (docs/DEPLOYMENT.md):

1. Cloud database URLs (Neon/Render) can be pasted as they are.
2. Invalid settings never print secrets.
3. The time zone database works without the operating system's copy
   (the Docker image lacks old names like "Asia/Calcutta").

`_env_file=None` = ignore the .env file, so ONLY the values given here count.
"""

from importlib.resources import files

import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.core.months import check_time_zone

LOCAL_URL = "postgresql+psycopg://user:pass@localhost:5432/db"
GOOD_SECRET = "test-jwt-secret-0123456789abcdefghijkl"  # 32+ characters


# ---------------------------------------------------------------------------
# 1. Database URL
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "pasted_url",
    [
        "postgresql://user:pass@ep-cool-name.eu-central-1.aws.neon.tech/neondb?sslmode=require",
        "postgres://user:pass@ep-cool-name.eu-central-1.aws.neon.tech/neondb?sslmode=require",
    ],
)
def test_cloud_database_url_gets_the_psycopg_driver(pasted_url):
    cloud = Settings(_env_file=None, database_url=pasted_url, jwt_secret_key=GOOD_SECRET)

    expected = "postgresql+psycopg://user:pass@ep-cool-name.eu-central-1.aws.neon.tech/neondb?sslmode=require"
    assert cloud.database_url == expected


def test_local_database_url_is_unchanged():
    local = Settings(_env_file=None, database_url=LOCAL_URL, jwt_secret_key=GOOD_SECRET)

    assert local.database_url == LOCAL_URL


def test_test_database_url_is_fixed_too():
    configured = Settings(
        _env_file=None,
        database_url=LOCAL_URL,
        test_database_url="postgresql://user:pass@localhost/test_db",
        jwt_secret_key=GOOD_SECRET,
    )

    assert configured.test_database_url == "postgresql+psycopg://user:pass@localhost/test_db"


# ---------------------------------------------------------------------------
# 2. Secrets stay out of error messages (server logs)
# ---------------------------------------------------------------------------
def test_short_jwt_secret_refuses_to_start_without_printing_it():
    with pytest.raises(ValidationError) as error:
        Settings(_env_file=None, database_url=LOCAL_URL, jwt_secret_key="tiny-secret-value")

    message = str(error.value)
    assert "jwt_secret_key" in message
    assert "tiny-secret-value" not in message  # hide_input_in_errors=True


def test_missing_database_url_refuses_to_start():
    with pytest.raises(ValidationError, match="database_url"):
        Settings(_env_file=None, jwt_secret_key=GOOD_SECRET)


# ---------------------------------------------------------------------------
# 3. Time zones (the `tzdata` package)
# ---------------------------------------------------------------------------
def test_tzdata_package_is_installed_with_old_zone_names():
    # The Docker image's Debian has no "Asia/Calcutta" file; Python's zoneinfo
    # then falls back to the tzdata package. Make sure that package is there
    # and has the old names that Android phones still send.
    zone_files = files("tzdata").joinpath("zoneinfo")

    assert zone_files.joinpath("Asia", "Calcutta").is_file()
    assert zone_files.joinpath("Asia", "Karachi").is_file()


@pytest.mark.parametrize("zone", ["Asia/Calcutta", "Asia/Kolkata", "Asia/Karachi", "US/Eastern", "UTC"])
def test_old_and_new_zone_names_are_accepted(zone):
    assert check_time_zone(zone) == zone
