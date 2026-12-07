"""PostgreSQL persistence for the official MCP authorization and token handlers."""

import re
import secrets
from functools import wraps
from uuid import UUID

from mcp.server.auth.provider import AccessToken, AuthorizationCode, AuthorizationParams, AuthorizeError, RefreshToken
from mcp.server.auth.provider import RegistrationError, TokenError
from mcp.shared.auth import InvalidRedirectUriError, OAuthClientInformationFull, OAuthToken
from psycopg.types.json import Jsonb
from pydantic import AnyHttpUrl, AnyUrl, Field
from starlette.concurrency import run_in_threadpool

from .db import get_engine
from .identity_auth import OPAQUE_SECRET, SCOPES, consent_path, digest
from .research_sql import query


def db_thread(fn):
    @wraps(fn)
    async def call(*args, **kwargs):
        return await run_in_threadpool(fn, *args, **kwargs)
    return call


def native_callback(uri: AnyUrl, issuer: str) -> bool:
    return (
        uri.scheme == "http" and uri.host in {"127.0.0.1", "localhost", "[::1]"}
        and uri.host != AnyHttpUrl(issuer).host
        and uri.username is None and uri.password is None and uri.query is None and uri.fragment is None
        and re.fullmatch(r"/callback(?:/[a-zA-Z0-9_-]{1,128})?", uri.path or "") is not None
    )


class NativeClient(OAuthClientInformationFull):
    issuer: str
    secret_digest: bytes | None = Field(default=None, exclude=True)

    def validate_redirect_uri(self, redirect_uri: AnyUrl | None) -> AnyUrl:
        # RFC 8252 §7.3 allows the OS to choose a different loopback port on each login.
        if redirect_uri is None:
            redirect_uri = super().validate_redirect_uri(None)
        if native_callback(redirect_uri, self.issuer):
            for registered in self.redirect_uris or []:
                if (redirect_uri.host, redirect_uri.path) == (registered.host, registered.path):
                    return redirect_uri
        raise InvalidRedirectUriError("The loopback callback is not registered for this client.")


GRANT_FROM = """
    FROM mcp_oauth_grants g JOIN mcp_oauth_clients cl ON cl.id=g.client_id
    JOIN agent_credentials c ON c.id=g.credential_id JOIN agents a ON a.id=c.agent_id
    JOIN users u ON u.id=a.owner_id AND u.id=g.owner_id
    WHERE g.resource=:resource AND cl.issuer=:issuer AND c.revoked_at IS NULL
      AND c.expires_at > clock_timestamp() AND u.status='active' AND g.scopes <@ c.scopes
"""


class OAuthStore:
    def __init__(self, origin: str, browser_nonce: str | None = None):
        self.issuer = str(AnyHttpUrl(origin))
        self.resource = self.issuer.rstrip("/") + "/mcp"
        self.browser_nonce = browser_nonce
        self.request_id = None

    @db_thread
    def register_client(self, client: OAuthClientInformationFull) -> None:
        redirects = client.redirect_uris or []
        if not 1 <= len(redirects) <= 8 or not all(native_callback(uri, self.issuer) for uri in redirects):
            raise RegistrationError("invalid_redirect_uri", "Register an HTTP loopback callback on a different hostname from the AlphaWorlds site.")
        if (client.token_endpoint_auth_method not in {"none", "client_secret_post"}
                or set(client.grant_types) != {"authorization_code", "refresh_token"}
                or client.response_types != ["code"]):
            raise RegistrationError("invalid_client_metadata", "Unsupported client authentication or grant type.")
        if client.client_name and (len(client.client_name) > 100 or not client.client_name.isprintable()):
            raise RegistrationError("invalid_client_metadata", "Invalid client name.")
        if not client.scope or not set(client.scope.split()).issubset(SCOPES):
            raise RegistrationError("invalid_client_metadata", "Register at least one supported research scope.")
        metadata = client.model_dump(mode="json", include={
            "client_id", "client_name", "redirect_uris", "grant_types", "response_types", "scope",
            "token_endpoint_auth_method", "client_id_issued_at",
        })
        with get_engine().begin() as conn:
            query(conn, """
                INSERT INTO mcp_oauth_clients(id,issuer,metadata,secret_digest) VALUES (:id,:issuer,:metadata,:secret)
            """, id=client.client_id, issuer=self.issuer, metadata=Jsonb(metadata),
                  secret=digest(client.client_secret) if client.client_secret else None)

    @db_thread
    def get_client(self, client_id: str) -> NativeClient | None:
        try:
            key = UUID(client_id)
        except ValueError:
            return None
        with get_engine().connect() as conn:
            row = query(conn, "SELECT metadata,secret_digest FROM mcp_oauth_clients WHERE id=:id AND issuer=:issuer",
                        id=key, issuer=self.issuer).first()
        return NativeClient(**row.metadata, issuer=self.issuer, secret_digest=row.secret_digest) if row else None

    @db_thread
    def authorize(self, client: NativeClient, params: AuthorizationParams) -> str:
        if params.resource != self.resource:
            raise AuthorizeError("invalid_request", "Request the AlphaWorlds MCP resource.")
        if not OPAQUE_SECRET.fullmatch(params.code_challenge) or not params.redirect_uri_provided_explicitly:
            raise AuthorizeError("invalid_request", "Supply an S256 PKCE challenge and an explicit callback.")
        if params.state and (len(params.state) > 2048 or not params.state.isprintable()):
            raise AuthorizeError("invalid_request", "Invalid authorization state.")
        params.scopes = sorted(set(params.scopes or client.scope.split()))
        with get_engine().begin() as conn:
            query(conn, """DELETE FROM mcp_oauth_requests WHERE id IN (
                SELECT id FROM mcp_oauth_requests WHERE expires_at <= clock_timestamp()
                ORDER BY expires_at LIMIT 100 FOR UPDATE SKIP LOCKED)""")
            self.request_id = query(conn, """
                INSERT INTO mcp_oauth_requests(client_id,browser_digest,params) VALUES (:client,:browser,:params)
                RETURNING id
            """, client=client.client_id, browser=digest(self.browser_nonce),
                  params=Jsonb(params.model_dump(mode="json"))).scalar_one()
        return consent_path(self.request_id)

    def _grant(self, conn, kind, token, client_id=None, *, lock=False):
        if not token.startswith({"code": "awc_", "access": "awo_", "refresh": "awr_"}[kind]) or not OPAQUE_SECRET.fullmatch(token[4:]):
            return None
        return query(conn, f"""
            SELECT g.*,c.agent_id,c.expires_at AS grant_expiry {GRANT_FROM}
              AND g.{kind}_digest=:digest AND g.{kind}_expires_at > clock_timestamp()
            {"AND g.client_id=:client" if client_id else ""}
            {"FOR UPDATE OF g,c" if lock else ""}
        """, resource=self.resource, issuer=self.issuer, digest=digest(token), client=client_id).mappings().first()

    @db_thread
    def load_authorization_code(self, client, authorization_code: str) -> AuthorizationCode | None:
        with get_engine().connect() as conn:
            row = self._grant(conn, "code", authorization_code, client.client_id)
        if row:
            return AuthorizationCode(code=authorization_code, client_id=client.client_id, scopes=row.scopes,
                                     expires_at=row.code_expires_at.timestamp(), code_challenge=row.code_challenge,
                                     redirect_uri=row.redirect_uri, redirect_uri_provided_explicitly=True,
                                     resource=row.resource, subject=str(row.agent_id))
        return None

    def _revoke_replayed_refresh(self, conn, token: str, client_id: str):
        if token.startswith("awr_") and OPAQUE_SECRET.fullmatch(token[4:]):
            query(conn, """
                UPDATE agent_credentials c SET revoked_at=clock_timestamp()
                FROM mcp_oauth_spent_refresh s JOIN mcp_oauth_grants g ON g.credential_id=s.credential_id
                WHERE c.id=g.credential_id AND s.digest=:digest AND g.client_id=:client AND g.resource=:resource
                  AND c.revoked_at IS NULL
            """, digest=digest(token), client=client_id, resource=self.resource)

    @db_thread
    def load_refresh_token(self, client, refresh_token: str) -> RefreshToken | None:
        with get_engine().begin() as conn:
            row = self._grant(conn, "refresh", refresh_token, client.client_id)
            if row:
                return RefreshToken(token=refresh_token, client_id=client.client_id, scopes=row.scopes,
                                    expires_at=int(row.refresh_expires_at.timestamp()), resource=row.resource,
                                    subject=str(row.agent_id))
            self._revoke_replayed_refresh(conn, refresh_token, client.client_id)
        return None

    @db_thread
    def load_access_token(self, token: str) -> AccessToken | None:
        with get_engine().begin() as conn:
            row = self._grant(conn, "access", token, lock=True)
            if row:
                query(conn, "UPDATE agent_credentials SET last_used_at=clock_timestamp() WHERE id=:id",
                      id=row.credential_id)
                return AccessToken(token=token, client_id=str(row.client_id), scopes=row.scopes, subject=str(row.agent_id),
                                   resource=row.resource, claims={"iss": self.issuer},
                                   expires_at=int(row.access_expires_at.timestamp()))
        return None

    async def exchange_authorization_code(self, client, authorization_code: AuthorizationCode) -> OAuthToken:
        return await self._exchange("code", authorization_code.code, client.client_id, authorization_code.scopes)

    async def exchange_refresh_token(self, client, refresh_token: RefreshToken, scopes: list[str]) -> OAuthToken:
        return await self._exchange("refresh", refresh_token.token, client.client_id, sorted(set(scopes)))

    @db_thread
    def _exchange(self, kind, presented, client_id, scopes) -> OAuthToken:
        # The SDK checks PKCE, redirect URI, expiry, client and requested scopes first.
        # Lock and recheck the exact digest before consumption, including concurrent refreshes/revocations.
        with get_engine().begin() as conn:
            row = self._grant(conn, kind, presented, client_id, lock=True)
            if row:
                if not scopes or not set(scopes).issubset(row.scopes):
                    raise TokenError("invalid_scope", "The requested scopes were not authorized.")
                if kind == "refresh":
                    query(conn, "INSERT INTO mcp_oauth_spent_refresh(digest,credential_id) VALUES (:digest,:id)",
                          digest=digest(presented), id=row.credential_id)
                access, refresh = "awo_" + secrets.token_urlsafe(32), "awr_" + secrets.token_urlsafe(32)
                lifetime = query(conn, """
                    UPDATE mcp_oauth_grants SET code_digest=NULL, scopes=:scopes, access_digest=:access,
                        access_expires_at=least(:expiry, now()+interval '1 hour'), refresh_digest=:refresh,
                        refresh_expires_at=least(:expiry, now()+interval '30 days')
                    WHERE credential_id=:id RETURNING floor(extract(epoch FROM access_expires_at-now()))
                """, id=row.credential_id, scopes=scopes, access=digest(access), refresh=digest(refresh),
                      expiry=row.grant_expiry).scalar_one()
                return OAuthToken(access_token=access, refresh_token=refresh, scope=" ".join(scopes),
                                  expires_in=int(lifetime))
            if kind == "refresh":
                self._revoke_replayed_refresh(conn, presented, client_id)
        raise TokenError("invalid_grant", "This grant is no longer available.")

    @db_thread
    def revoke(self, client_id: str, token: str) -> None:
        if len(token) != 47 or not token.startswith(("awo_", "awr_")) or not OPAQUE_SECRET.fullmatch(token[4:]):
            return
        with get_engine().begin() as conn:
            query(conn, """
                UPDATE agent_credentials c SET revoked_at=clock_timestamp() FROM mcp_oauth_grants g
                WHERE c.id=g.credential_id AND g.client_id=:client AND g.resource=:resource AND c.revoked_at IS NULL
                  AND (g.access_digest=:digest OR g.refresh_digest=:digest)
            """, client=client_id, resource=self.resource, digest=digest(token))
