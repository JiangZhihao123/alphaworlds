"""Browser-only identity routes and shared authentication entry points."""

from fastapi import APIRouter

from aw_api.identity_agents import router as agents_router
from aw_api.identity_auth import (
    AgentPrincipal, User, authenticate_agent, authenticate_agent_credential, finish_github, get_me, logout,
    require_admin, require_admin_csrf, require_csrf, require_user, start_github,
)
from aw_api.identity_community import emit_activity, router as community_router
from aw_api.identity_common import BrowserRoute

__all__ = [
    "AgentPrincipal", "User", "authenticate_agent", "authenticate_agent_credential", "emit_activity", "require_admin",
    "require_admin_csrf", "require_csrf", "require_user", "router",
]

router = APIRouter(prefix="/internal", route_class=BrowserRoute, include_in_schema=False)
router.add_api_route("/me", get_me, methods=["GET"])
router.add_api_route("/auth/github", start_github, methods=["GET"])
router.add_api_route("/auth/github/callback", finish_github, methods=["GET"])
router.add_api_route("/auth/logout", logout, methods=["POST"], status_code=204)
router.include_router(agents_router)
router.include_router(community_router)
