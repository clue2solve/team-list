import json
import os


def bound(*keys):
    """The first bound service that has all these values, or None."""
    env = json.loads(os.environ.get("C2A_SYSTEM_ENV") or "{}")
    for values in (env.get("binding") or {}).values():
        if all(values.get(key) for key in keys):
            return values
    return None
