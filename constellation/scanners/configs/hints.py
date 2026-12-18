"""Dependency-name -> connector hints. Data only; edit this table to add or drop hints."""

from __future__ import annotations

import re

from constellation.graph.models import EdgeType

# (name regex on normalized dependency name, category, subtype, edge type from application)
CONNECTOR_HINTS: list[tuple[re.Pattern[str], str, str, EdgeType]] = [
    (re.compile(p), cat, sub, edge) for p, cat, sub, edge in [
        (r"^(opensearch(-py|-java)?|elasticsearch(-py)?|@opensearch-project/.+|@elastic/elasticsearch"
         r"|org\.opensearch\..+|co\.elastic\..+)$", "logs_search", "opensearch", EdgeType.LOGS_IN),
        (r"^(slack-sdk|slack-bolt|slackclient|@slack/.+|com\.slack\.api(:.+)?)$",
         "communication", "slack", EdgeType.NOTIFIES_VIA),
        (r"^(pdpyras|pagerduty|python-pagerduty|@pagerduty/.+)$", "alerting", "pagerduty", EdgeType.ALERTS_TO),
        (r"^(jira|atlassian-python-api|jira-client|com\.atlassian\..+)$",
         "task_tracking", "jira", EdgeType.TRACKED_IN),
        (r"^(pg|postgres|pg-promise|psycopg2?(-binary|-pool)?|asyncpg|org\.postgresql:postgresql)$",
         "database", "postgres", EdgeType.STORES_DATA_IN),
    ]
]


def hints_for(dep_name: str) -> list[tuple[str, str, EdgeType]]:
    norm = dep_name.lower().replace("_", "-")
    return [(c, s, e) for rx, c, s, e in CONNECTOR_HINTS if rx.match(norm)]
