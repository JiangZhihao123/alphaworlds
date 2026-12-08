import runpy
from pathlib import Path

import pytest

warnings = runpy.run_path(str(Path(__file__).resolve().parents[2] / "infra/production/check-origin"))["duplicate_warnings"]
host = "alphaworlds.example"
duplicate = 'conflicting server name "other.example" on 0.0.0.0:443, ignored'


def test_compare_duplicate_messages_including_multiplicity():
    baseline = warnings((f"2026/12/07 13:00:00 [warn] 64#64: {duplicate}\n") * 2, host)
    alternate_prefix = f"nginx: [warn] {duplicate}\n"
    assert warnings(alternate_prefix * 2, host) == baseline
    assert warnings(alternate_prefix, host) != baseline
    assert warnings(alternate_prefix * 3, host) != baseline
    assert warnings(alternate_prefix.replace(":443", ":80") * 2, host) != baseline
    assert not warnings("nginx: configuration file /etc/nginx/nginx.conf test is successful", host)


@pytest.mark.parametrize("diagnostic", [
    f"[warn] {duplicate.replace('other.example', host)}",
    f"[warn] {duplicate.replace('other.example', '*.example')}",
    f"[warn] {duplicate.replace('other.example', 'alphaworlds.*')}",
    "[warn] protocol options redefined",
    "[warn]",
    f"[alert] {duplicate}",
])
def test_target_conflicts_and_other_diagnostics_require_review(diagnostic):
    with pytest.raises(SystemExit, match="requires operator review"):
        warnings(diagnostic, host)
