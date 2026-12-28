"""The built-in edge types and the node types each may join; the migrations seed the same rows."""

from __future__ import annotations

from constellation.graph.model.models import EdgeType, EdgeTypeSpec, NodeType

_N = NodeType
_APP, _REPO, _DEP, _CON, _PTY, _TSK, _DOC = (
    _N.APPLICATION, _N.REPOSITORY, _N.DEPLOYMENT, _N.CONNECTOR, _N.PARTY, _N.TASK, _N.DOCUMENT,
)

EDGE_TYPE_REGISTRY: dict[EdgeType, EdgeTypeSpec] = {
    spec.name: spec
    for spec in (
        EdgeTypeSpec(name=EdgeType.DEPENDS_ON, allowed=((_APP, _APP), (_REPO, _REPO), (_DEP, _DEP)),
                     description="src needs dst to function (cross-service)"),
        EdgeTypeSpec(name=EdgeType.CALLED_BY, allowed=((_APP, _APP),),
                     description="src is called by dst"),
        EdgeTypeSpec(name=EdgeType.DEPLOYED_AS, allowed=((_APP, _DEP),),
                     description="application runs as deployment"),
        EdgeTypeSpec(name=EdgeType.CONTAINS, allowed=((_REPO, _APP), (_REPO, _DOC)),
                     description="repository contains application/document (monorepo)"),
        EdgeTypeSpec(name=EdgeType.LOGS_IN, allowed=((_APP, _CON), (_DEP, _CON)),
                     description="logs are searchable in logs connector; scope on edge props"),
        EdgeTypeSpec(name=EdgeType.ALERTS_TO, allowed=((_APP, _CON), (_DEP, _CON)),
                     description="alerts for src come from alerts connector; routing key on edge props"),
        EdgeTypeSpec(name=EdgeType.OWNED_BY, allowed=((_APP, _PTY), (_REPO, _PTY), (_DEP, _PTY), (_DOC, _PTY)),
                     description="ownership"),
        EdgeTypeSpec(name=EdgeType.TRACKED_IN, allowed=((_APP, _CON), (_REPO, _CON), (_TSK, _CON)),
                     description="work is tracked in tracking connector"),
        EdgeTypeSpec(name=EdgeType.COSTS_IN, allowed=((_APP, _CON), (_DEP, _CON)),
                     description="cost data lives in cost connector"),
        EdgeTypeSpec(name=EdgeType.HOSTED_IN, allowed=((_REPO, _CON), (_DEP, _CON)),
                     description="repo hosted in source connector / deployment hosted in cluster connector"),
        EdgeTypeSpec(name=EdgeType.DOCUMENTED_IN, allowed=((_APP, _DOC), (_REPO, _DOC), (_APP, _CON)),
                     description="documentation location"),
        EdgeTypeSpec(name=EdgeType.ROUTES_TO, allowed=((_CON, _CON),),
                     description="alerts connector routes into comms connector"),
        EdgeTypeSpec(name=EdgeType.NOTIFIES_VIA, allowed=((_APP, _CON), (_PTY, _CON)),
                     description="notifications go through comms connector"),
        EdgeTypeSpec(name=EdgeType.OBSERVED_IN, allowed=((_APP, _CON), (_DEP, _CON)),
                     description="runtime state observable in runtime connector"),
        EdgeTypeSpec(name=EdgeType.CONCERNS, allowed=((_TSK, _APP), (_TSK, _REPO)),
                     description="task concerns an application or repository"),
        EdgeTypeSpec(name=EdgeType.STORES_DATA_IN, allowed=((_APP, _CON), (_DEP, _CON)),
                     description="src keeps its data in a database connector"),
        EdgeTypeSpec(name=EdgeType.SENDS_TO, allowed=((_APP, _N.INTERFACE),),
                     description="src calls, publishes to or writes to an interface"),
        EdgeTypeSpec(name=EdgeType.RECEIVES_FROM, allowed=((_APP, _N.INTERFACE),),
                     description="src serves, consumes or reads an interface"),
        EdgeTypeSpec(name=EdgeType.LISTED_IN, allowed=((_APP, _CON),),
                     description="src is described in a context directory"),
    )
}
