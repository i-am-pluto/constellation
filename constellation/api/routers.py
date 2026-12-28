"""Every router the app serves, in the order they are matched."""

from __future__ import annotations

from constellation.agents import routes as agent_routes
from constellation.apps import pages as app_pages
from constellation.board import pages as board_pages
from constellation.board import routes as board_routes
from constellation.chat import pages as chat_pages
from constellation.chat import routes as chat_routes
from constellation.directories import routes as directory_routes
from constellation.graph import pages as graph_pages
from constellation.graph import routes as graph_routes
from constellation.loops import pages as loop_pages
from constellation.loops import routes as loop_routes
from constellation.onboarding import routes as onboarding_routes
from constellation.questions import routes as question_routes
from constellation.scanners.backstage import routes as backstage_routes
from constellation.sessions import pages as job_pages
from constellation.sessions import routes as session_routes
from constellation.vendors import oauth_routes
from constellation.vendors import pages as vendor_pages
from constellation.vendors import routes as vendor_routes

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
