"""Run each phase with the deployed role's own environment. See docs/runbooks/objects.md."""

import argparse
import os
import re
import sys
from uuid import NAMESPACE_URL, UUID, uuid5
from xml.etree import ElementTree

import httpx
from botocore.exceptions import ClientError

from aw_api import storage


BUCKETS = {
    "observation": "alphaworlds-prod-observations",
    "predictor": "alphaworlds-prod-predictors",
    "private": "alphaworlds-prod-private",
}


class CheckFailed(Exception):
    """A diagnostic suitable for the operator's console."""


def require(condition, reason):
    if not condition:
        raise CheckFailed(reason)


def require_denial(operation):
    try:
        response = operation()
    except ClientError as exc:
        if (exc.response["ResponseMetadata"]["HTTPStatusCode"] == 403
                and exc.response["Error"]["Code"] == "AccessDenied"):
            return
        raise
    if "Body" in response:
        response["Body"].close()
    raise CheckFailed("Unexpected access to a smoke object")


def require_unsigned_denial(response):
    require(response.status_code in (400, 403), "Unsigned GET was not denied")
    try:
        error = ElementTree.fromstring(response.content)
    except ElementTree.ParseError:
        raise CheckFailed("Unsigned GET did not return an S3 error") from None
    code = error.findtext("Code")
    require(error.tag == "Error" and (
        (response.status_code == 403 and code == "AccessDenied")
        or (response.status_code == 400 and code == "InvalidArgument"
            and error.findtext("Message") == "Authorization")
    ), "Unsigned GET did not return an authorization error")


def read_marker(role, key):
    try:
        return storage._read(role, key)
    except ClientError as exc:
        if exc.response["Error"]["Code"] == "NoSuchKey":
            return None
        raise


def verify(phase, smoke_uuid):
    world = uuid5(NAMESPACE_URL, f"urn:alphaworlds:r2-smoke:{smoke_uuid}")
    is_app = phase in ("app", "clean-app")
    roles = ("observation", "predictor") if is_app else tuple(BUCKETS)
    require(os.getenv("AW_ENV") == "production", "Select the production environment")
    require(os.getenv("AW_STORAGE") == "r2", "Select the R2 backend")
    require(re.fullmatch(r"https://[0-9a-f]{32}\.r2\.cloudflarestorage\.com",
                         os.environ["AW_R2_ENDPOINT"]), "Use the default Cloudflare S3 endpoint")
    if is_app:
        require(not any(k.startswith("AW_R2_PRIVATE_") for k in os.environ),
                "The application environment includes private bucket configuration")
    for role in roles:
        require(storage._bucket(role) == BUCKETS[role], "Unexpected production bucket name")
    ids = [os.environ[f"AW_R2_{role.upper()}_ACCESS_KEY_ID"] for role in roles]
    require(len(set(ids)) == len(ids), "Credentials are shared across buckets")

    marker = f"AlphaWorlds disposable storage check {world}".encode()
    predictor = storage.json_bytes({"kind": "python", "source": "# " + marker.decode()})
    checksum = storage.digest(predictor)
    keys = {
        "observation": storage._observation_key(world),
        "private": f"smoke/{world}/private.txt",
        "predictor": f"sha256/{checksum}.json",
    }
    if phase == "seed-worker":
        for role in ("observation", "private"):
            storage._put(role, keys[role], marker, "application/octet-stream")
        return
    if phase.startswith("clean-"):
        for role in (("predictor",) if is_app else ("observation", "private")):
            body = read_marker(role, keys[role])
            if body is None:
                continue
            require(body == (predictor if role == "predictor" else marker),
                    "Cleanup found unexpected content")
            storage._r2_client(role).delete_object(Bucket=BUCKETS[role], Key=keys[role])
            require(read_marker(role, keys[role]) is None, "Deleted marker remains readable")
        return
    if is_app:
        url, _ = storage.sign_observation(world)
        response = httpx.get(url, follow_redirects=False, timeout=15)
        require(response.status_code == 200 and response.content == marker,
                "Signed GET failed content verification")
        require("no-store" in response.headers.get("cache-control", "").lower(),
                "Observation cache policy missing")
        require_unsigned_denial(httpx.get(url.partition("?")[0], follow_redirects=False, timeout=15))
        require(storage.save_predictor(predictor) == checksum, "Predictor digest mismatch")
    else:
        require(storage.json_bytes(storage.load_predictor(checksum)) == predictor,
                "Worker predictor readback failed")
        for role in ("private", "observation"):
            require(storage._read(role, keys[role]) == marker, "Worker marker readback failed")

    for role in roles:
        client = storage._r2_client(role)
        for target in BUCKETS.keys() - {role}:
            require_denial(lambda: client.get_object(Bucket=BUCKETS[target], Key=keys[target]))
            require_denial(lambda: client.put_object(
                Bucket=BUCKETS[target], Key=keys[target], Body=b"", IfNoneMatch="*"))
    readonly = "observation" if is_app else "predictor"
    require_denial(lambda: storage._r2_client(readonly).put_object(
        Bucket=BUCKETS[readonly], Key=keys[readonly], Body=b"", IfNoneMatch="*"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=["seed-worker", "app", "worker", "clean-app", "clean-worker"])
    parser.add_argument("smoke_uuid", type=UUID)
    args = parser.parse_args()
    # Restrict all output, including failures. Provider/HTTP errors may contain a signed URL.
    try:
        verify(args.phase, args.smoke_uuid)
    except Exception as error:
        detail = str(error) if isinstance(error, CheckFailed) else type(error).__name__
        if isinstance(error, ClientError):
            detail = f"S3 HTTP {error.response['ResponseMetadata']['HTTPStatusCode']}"
        sys.exit(f"{args.phase} failed: {detail}")
    print(f"{args.phase} passed")
