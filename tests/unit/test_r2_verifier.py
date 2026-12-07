import runpy
from pathlib import Path

import httpx
import pytest


verifier = runpy.run_path(str(Path(__file__).resolve().parents[2] / "scripts" / "verify_r2.py"))
missing_auth = b"<Error><Code>InvalidArgument</Code><Message>Authorization</Message></Error>"
access_denied = b"<Error><Code>AccessDenied</Code></Error>"


@pytest.mark.parametrize(("status", "body"), [(400, missing_auth), (403, access_denied)])
def test_accepts_s3_unsigned_authorization_denials(status, body):
    verifier["require_unsigned_denial"](httpx.Response(status, content=body))


@pytest.mark.parametrize(("status", "body"), [
    (200, missing_auth), (404, access_denied), (403, missing_auth), (400, access_denied),
    (400, missing_auth.replace(b"Authorization", b"BucketName")),
    (400, missing_auth.replace(b"InvalidArgument", b"InvalidRequest")),
    (400, missing_auth.replace(b"Error>", b"Response>")),
    (403, b"<html>Forbidden</html>"), (400, b"unparseable"),
])
def test_rejects_other_errors_and_successes(status, body):
    with pytest.raises(verifier["CheckFailed"]):
        verifier["require_unsigned_denial"](httpx.Response(status, content=body))
