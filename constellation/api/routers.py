"""Every router the app serves, in the order they are matched."""

from __future__ import annotations

from constellation.agents.runs import routes as agent_routes
from constellation.ui.apps import pages as app_pages
from constellation.board import pages as board_pages
from constellation.board import routes as board_routes
from constellation.agents.chat import pages as chat_pages
from constellation.agents.chat import routes as chat_routes
from constellation.harness.directories import routes as directory_routes
from constellation.graph.model import pages as graph_pages
from constellation.graph.model import routes as graph_routes
from constellation.agents.loops import pages as loop_pages
from constellation.agents.loops import routes as loop_routes
from constellation.agents.onboarding import routes as onboarding_routes
from constellation.agents.questions import routes as question_routes
from constellation.graph.scanners.backstage import routes as backstage_routes
from constellation.agents.sessions import pages as job_pages
from constellation.agents.sessions import routes as session_routes
from constellation.harness.vendors import oauth_routes
from constellation.harness.vendors import pages as vendor_pages
from constellation.harness.vendors import routes as vendor_routes

ROUTERS = (
    agent_routes.router,
    backstage_routes.router,
    chat_routes.router,
    directory_routes.router,
    graph_routes.router,
    loop_routes.router,
    loop_pages.router,
    oauth_routes.router,
    onboarding_routes.router,
    app_pages.router,
    board_pages.router,
    chat_pages.router,
    graph_pages.router,
    job_pages.router,
    vendor_pages.router,
    question_routes.router,
    session_routes.router,
    board_routes.router,
    vendor_routes.router,
)
