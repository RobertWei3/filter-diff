"""Real worker confinement checks. Requires a local Linux Docker engine."""

import json
import subprocess
import time

import pytest

from filter_diff.review import isolation
from filter_diff.services import docker

PROBE = """
import json, os, sys
from pathlib import Path
sentinel = Path(sys.argv[1])
assert os.geteuid() == 65534
assert not sentinel.exists()
assert not Path('/var/run/docker.sock').exists()
assert not any(k.startswith(('GITHUB_', 'ACTIONS_', 'RUNNER_')) for k in os.environ)
assert not Path('/input/cases').exists()
assert not Path('/input/base.json').exists()
# Docker Desktop also exposes dormant kernel tunnel devices. Check IFF_UP and routes.
active = {p.parent.name for p in Path('/sys/class/net').glob('*/flags') if int(p.read_text(),16) & 1}
assert active == {'lo'}, active
assert all(line.split()[0] == 'lo' for line in Path('/proc/net/route').read_text().splitlines()[1:])
assert all(line.split()[-1] == 'lo' for line in Path('/proc/net/ipv6_route').read_text().splitlines())
for path in (Path('/input/source.py'),Path('/input/results.json'),Path('/host-evidence')):
    try:
        path.write_text('invalid')
    except OSError:
        pass
    else:
        raise AssertionError('unexpected writable path')
assert not Path('/tmp/previous').exists()
Path('/tmp/previous').touch()
print(json.dumps({'input':Path('/input/source.py').read_text()}))
"""


def test_worker_cannot_touch_host_or_sibling(tmp_path, monkeypatch):
    sentinel = tmp_path / "host-evidence"
    sentinel.write_text("trusted")
    monkeypatch.setenv("GITHUB_OUTPUT", str(sentinel))
    tree = tmp_path / "source"
    tree.mkdir()
    (tree / "source.py").write_text("read-only")
    image, _ = isolation.build()
    for backend in (None, "qdrant"):
        deadline = time.monotonic() + 60
        with isolation.database(backend, image, deadline) as (network, server):
            if server:
                assert network.startswith("container:")
                assert (
                    json.loads(docker("inspect", "--format", "{{json .HostConfig.NetworkMode}}", server.name))
                    == "none"
                )
            raw = isolation.container(image, network, deadline, ["-c", PROBE, str(sentinel)], tree=tree)
            assert isolation.decode(raw) == {"input": "read-only"}
        assert sentinel.read_text() == "trusted"
        assert (tree / "source.py").read_text() == "read-only"
        assert not (tree / "results.json").exists()


def test_worker_timeout_reclaims_owned_container(monkeypatch):
    image, _ = isolation.build()
    names = []
    capture = isolation.capture

    def record(args, *rest):
        names.append(args[args.index("--name") + 1])
        return capture(args, *rest)

    monkeypatch.setattr(isolation, "capture", record)
    with pytest.raises(subprocess.TimeoutExpired):
        isolation.container(image, "none", time.monotonic() + 2, ["-c", "import time; time.sleep(25)"])
    assert names and not docker("ps", "-aq", "--filter", f"label=filter-diff.owner={names[0]}")


def test_proposal_cannot_replace_worker_catalog_or_scoring(tmp_path):
    import runpy
    from pathlib import Path

    from filter_diff.cli import main

    script = Path(__file__).resolve().parents[1] / "scripts/verify_review.py"
    repo = tmp_path / "fixture.git"
    runpy.run_path(str(script))["fixture"](repo)
    out = tmp_path / "evidence"
    code = main(
        [
            "review",
            "--repo",
            str(repo),
            "--base",
            "initial",
            "--head",
            "false-pass",
            "--scope",
            "local",
            "--case",
            "eq-string",
            "--out",
            str(out),
        ]
    )
    data = json.loads((out / "results.json").read_text())
    assert code == 1 and data["decision"] == "block" and data["review"]
    (row,) = [r for r in data["results"] if r["decision"] == "regression"]
    assert (row["target"], row["operation"]) == ("native/qdrant/local", "scan")
    assert row["base"]["ids"] == row["head"]["missing_ids"] == ["a"]
    assert row["head"]["ids"] == []
    assert (out / row["fixture"]).is_file()
