"""Pin the generator, trusted controller, fixture and execution inputs for replay."""

import hashlib
import json
import platform
from pathlib import Path

from filter_diff.behaviors import generate
from filter_diff.cases import CATALOG
from filter_diff.portability import harness_digest
from filter_diff.review import isolation
from filter_diff.runner import _versions
from filter_diff.services import QDRANT


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def manifest():
    lock = isolation.lockfile()
    packages = tuple(line.split("==", 1)[0] for line in lock.read_text().splitlines())
    return {
        "harness": harness_digest(),
        "generator": digest(Path(generate.__file__)),
        "catalog": digest(CATALOG / "generated.yaml"),
        "recipe": digest(isolation.HERE / "Dockerfile"),
        "lock": digest(lock),
        "python": platform.python_version(),
        "platform": [
            platform.system(),
            platform.machine(),
            platform.python_implementation(),
        ],
        "controller": _versions(packages),
        "server": QDRANT.image,
    }


def verify(inputs, required):
    actual = hashlib.sha256(
        json.dumps(inputs, sort_keys=True, allow_nan=False).encode()
    ).hexdigest()
    if required is not None and required != actual:
        raise ValueError(
            "Incompatible replay identity (generator, harness, catalog or runtime)"
        )
    return actual
