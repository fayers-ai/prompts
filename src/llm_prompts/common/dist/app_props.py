"""App properties that PostHog error tracking groups `$exception` events by."""

from importlib.metadata import PackageNotFoundError, distribution
import json

from .release import installed_release

OWN = "llm-prompts"


def installed_commit(package: str) -> str | None:
    """Return the git commit `package` was installed from, or None."""
    try:
        text = distribution(package).read_text("direct_url.json")
        commit: str | None = (
            json.loads(text or "{}").get("vcs_info", {}).get("commit_id")
        )
    except (PackageNotFoundError, ValueError, AttributeError):
        return None
    return commit


def app_properties() -> dict[str, str]:
    """Return `$app_namespace`, `$app_version` and `$app_build` for llm-prompts."""
    props = {
        "$app_namespace": OWN,
        "$app_version": installed_release(OWN),
    }
    commit = installed_commit(OWN)
    return {**props, "$app_build": commit} if commit else props
