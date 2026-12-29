package legacy

import (
	"slices"
)

// Nodes that become a file or a workspace entry of their own.

func (s *exportState) importApplication(node record, taken slugger) {
	props := node.props()
	name := taken.slug("app", node.str("name"))
	var aliases []string
	if list, ok := props["aliases"].([]any); ok {
		for _, alias := range list {
			if a := text(alias); a != "" {
				aliases = append(aliases, a)
			}
		}
	}
	if old := node.str("name"); old != "" && old != name && !slices.Contains(aliases, old) {
		aliases = append(aliases, old)
	}
	app := &appEntry{name: name, aliases: aliases, legacy: []string{redactID(node)}}
	app.props = without(props, "aliases")
	s.apps.set(node.str("id"), app)
}

func (s *exportState) importRepository(node record, taken slugger) {
	props := node.props()
	path, url := text(props["path"]), text(props["remote_url"])
	var entry object
	var consumed []string
	if path != "" {
		entry.set("path", path)
		consumed = append(consumed, "path")
	}
	if url != "" {
		entry.set("url", url)
		consumed = append(consumed, "remote_url")
	}
	entry.spread(props, consumed...)
	entry.set("legacy", []string{redactID(node)})
	s.repos.set(node.str("id"), section{taken.slug("repo", node.str("name")), entry})
}

// Connectors and parties keep all their properties.
func (s *exportState) importNamedRecord(node record, group string, into *ordered[section], taken slugger) {
	entry := preserveReservedKeys(node.props(), node.str("name"))
	entry.copyFrom(node, "name")
	entry.set("legacy", []string{redactID(node)})
	into.set(node.str("id"), section{taken.slug(group, node.str("name")), entry})
}

func (s *exportState) importNodes(nodes []record) {
	taken := slugger{}
	for _, node := range nodes {
		switch node.str("type") {
		case nodeApplication:
			s.importApplication(node, taken)
		case nodeRepository:
			s.importRepository(node, taken)
		case nodeConnector:
			s.importNamedRecord(node, nodeConnector, &s.connectors, taken)
		case nodeParty:
			s.importNamedRecord(node, nodeParty, &s.parties, taken)
		case nodeTask:
			s.tasks.set(node.str("id"), &taskEntry{slug: taken.slug("task", node.str("name")), node: node, apps: []string{}})
		default:
			// Only reached through an edge.
			continue
		}
		s.markWritten(node)
	}
}

// Which apps a repository and a deployment stand for: known before anything hangs off them.

func (s *exportState) importRepoMembership(edge record, app *appEntry) {
	// An app has one repo; a second `contains` stays unmapped.
	if app.repo != "" {
		return
	}
	src := edge.str("src")
	app.repo = s.repos.byID[src].slug
	app.legacy = append(app.legacy, redactID(edge))
	var details object
	details.legacyDetails(edge.str("connection_info"), edge.props())
	app.addLeftover("edges", redactID(edge), details)
	s.appsOfRepo[src] = append(s.appsOfRepo[src], app)
	s.markWritten(edge)
}

func (s *exportState) importDeployment(edge record, app *appEntry, deployment record) {
	name := deployment.str("name")
	if name == "" {
		name = redactID(deployment)
	}
	entry := preserveReservedKeys(deployment.props(), name)
	entry.set("name", name)
	entry.legacyDetails(edge.str("connection_info"), edge.props())
	entry.set("legacy", []string{redactID(deployment), redactID(edge)})
	app.deployments = append(app.deployments, entry)
	app.recordProvenance(edge, nil)
	dst := edge.str("dst")
	s.appsOfDeployment[dst] = append(s.appsOfDeployment[dst], deploymentOf{app, name})
	s.markWritten(deployment, edge)
}

func (s *exportState) importHosting(edges []record) {
	for _, edge := range edges {
		src, dst := edge.str("src"), edge.str("dst")
		switch edge.str("type") {
		case edgeContains:
			if _, ok := s.repos.byID[src]; ok && s.apps.byID[dst] != nil {
				s.importRepoMembership(edge, s.apps.byID[dst])
			}
		case edgeDeployedAs:
			node := s.nodesByID[dst]
			if s.apps.byID[src] != nil && node.str("type") == nodeDeployment && s.nodesByID[src] != nil {
				s.importDeployment(edge, s.apps.byID[src], node)
			}
		}
	}
}

// Every other edge: tasks, calls, connections, owners and documents.

// A task edge with details of its own cannot be written and stays unmapped.
func (s *exportState) importTaskEdge(edge record, taskIsSource bool) {
	taskID, appID := edge.str("dst"), edge.str("src")
	if taskIsSource {
		taskID, appID = appID, taskID
	}
	task, app := s.tasks.byID[taskID], s.apps.byID[appID]
	if app == nil || edge.str("connection_info") != "" || len(edge.props()) > 0 {
		return
	}
	if !slices.Contains(task.apps, app.name) {
		task.apps = append(task.apps, app.name)
	}
	task.legacy = append(task.legacy, redactID(edge))
	s.markWritten(edge)
}

func (s *exportState) importDependency(edge record) {
	isCalledBy := edge.str("type") == edgeCalledBy
	from, to := s.apps.byID[edge.str("src")], s.apps.byID[edge.str("dst")]
	linkType, repository := "depends_on", ""
	if isCalledBy {
		from, to = to, from
		// Whose code `called_by` evidence points into was never recorded, so it is carried over, not attributed.
		linkType = "calls"
	} else {
		repository = from.repo
	}
	props := edge.props()
	evidence, rest := splitEvidence(props, repository)
	link := object{{Key: "to", Value: to.name}, {Key: "type", Value: linkType}}
	setOrigin(&link, edge)
	addList(&link, "evidence", evidence)
	addList(&link, "legacy_evidence", rest)
	link.legacyDetails(edge.str("connection_info"), without(props, "evidence"))
	link.set("legacy", []string{redactID(edge)})
	from.links = append(from.links, link)
	s.markWritten(edge)
}

// addList leaves an empty list out, as app files do.
func addList[T any](o *object, key string, list []T) {
	if len(list) > 0 {
		o.set(key, list)
	}
}

func toConnection(edge record, role, use, repository, on string) object {
	props := edge.props()
	evidence, rest := splitEvidence(props, repository)
	other := without(props, "evidence")
	info := edge.str("connection_info")
	if info == "" {
		info = text(other["connection_info"])
	}
	unused := other
	if info == text(other["connection_info"]) {
		unused = without(other, "connection_info")
	}
	connection := object{{Key: "role", Value: role}, {Key: "use", Value: use}}
	setOrigin(&connection, edge)
	addList(&connection, "evidence", evidence)
	if info != "" {
		connection.set("info", info)
	} else if len(other) > 0 {
		connection.set("info", other)
	}
	connection.setText("on", on)
	addList(&connection, "legacy_evidence", rest)
	if info != "" && len(unused) > 0 {
		connection.set("legacy_props", unused)
	}
	connection.set("legacy", []string{redactID(edge)})
	return connection
}

func (s *exportState) importConnection(edge record, categories map[string]string) {
	connector := s.connectors.byID[edge.str("dst")]
	role := categories[edge.str("type")]
	if role == "" {
		role = edge.str("type")
	}
	for _, found := range s.findSubjects(edge.str("src")) {
		found.app.connections = append(found.app.connections,
			toConnection(edge, role, connector.slug, found.app.repo, found.on))
		s.markWritten(edge)
	}
}

func (s *exportState) importOwnership(edge record) {
	party := s.parties.byID[edge.str("dst")].slug
	var details object
	details.legacyDetails(edge.str("connection_info"), edge.props())
	for _, found := range s.findSubjects(edge.str("src")) {
		app := found.app
		if !slices.Contains(app.owners, party) {
			app.owners = append(app.owners, party)
		}
		app.legacy = append(app.legacy, redactID(edge))
		app.recordProvenance(edge, details)
		s.markWritten(edge)
	}
}

func (s *exportState) importDocument(edge, document record) {
	props := document.props()
	title := text(props["title"])
	if title == "" {
		title = document.str("name")
	}
	if title == "" {
		title = redactID(document)
	}
	url, path := text(props["url"]), text(props["path"])
	used := []string{"title"}
	if url != "" {
		used = append(used, "url")
	}
	if path != "" {
		used = append(used, "path")
	}
	unused := without(props, used...)
	for _, found := range s.findSubjects(edge.str("src")) {
		doc := object{{Key: "title", Value: title}}
		doc.setText("url", url)
		doc.setText("path", path)
		doc.legacyDetails(edge.str("connection_info"), edge.props())
		doc.set("legacy", []string{redactID(document), redactID(edge)})
		found.app.docs = append(found.app.docs, doc)
		// Keyed by id: two documents of one app can have the same title.
		if len(unused) > 0 {
			leftover := object{{Key: "title", Value: title}}
			leftover.spread(unused)
			found.app.addLeftover("documents", redactID(document), leftover)
		}
		found.app.recordProvenance(edge, nil)
		s.markWritten(document, edge)
	}
}

// importRelations returns the interface ends it saw, by interface node id: a link needs both,
// so they are joined afterwards.
func (s *exportState) importRelations(edges []record, categories map[string]string) ordered[[]record] {
	var interfaces ordered[[]record]
	for _, edge := range edges {
		dstID := edge.str("dst")
		if s.isWritten(edge) || edge.str("type") == edgeContains && s.apps.byID[dstID] != nil {
			continue
		}
		src, dst := s.nodesByID[edge.str("src")], s.nodesByID[dstID]
		switch {
		case src == nil || dst == nil:
		case s.isInterfaceEnd(edge, dst):
			interfaces.set(dstID, append(interfaces.byID[dstID], edge))
		default:
			s.importRelation(edge, src, dst, categories)
		}
	}
	return interfaces
}

func (s *exportState) isInterfaceEnd(edge, dst record) bool {
	kind := edge.str("type")
	return (kind == edgeSendsTo || kind == edgeReceivesFrom) &&
		s.apps.byID[edge.str("src")] != nil && dst.str("type") == nodeInterface
}

func (s *exportState) importRelation(edge, src, dst record, categories map[string]string) {
	kind := edge.str("type")
	bothApps := s.apps.byID[edge.str("src")] != nil && s.apps.byID[edge.str("dst")] != nil
	_, dstIsParty := s.parties.byID[edge.str("dst")]
	switch {
	case src.str("type") == nodeTask || dst.str("type") == nodeTask:
		s.importTaskEdge(edge, src.str("type") == nodeTask)
	case (kind == edgeDependsOn || kind == edgeCalledBy) && bothApps:
		s.importDependency(edge)
	case dst.str("type") == nodeConnector:
		s.importConnection(edge, categories)
	case kind == edgeOwnedBy && dstIsParty:
		s.importOwnership(edge)
	case (kind == edgeDocumentedIn || kind == edgeContains) && dst.str("type") == nodeDocument:
		s.importDocument(edge, dst)
	}
}

// An app that sends to an interface and one that receives from it become a direct link.

// A joined link is only as trustworthy as its weaker end.
var trustRank = map[string]int{"agent": 0, "scanner": 1, "person": 2}

// joinedOrigin is the author and confidence of the weaker of the two ends.
func joinedOrigin(send, receive record) (by string, confidence float64) {
	by = author(send)
	if other := author(receive); trustRank[other] < trustRank[by] {
		by = other
	}
	sent, _ := send["confidence"].(float64)
	received, _ := receive["confidence"].(float64)
	return by, min(sent, received)
}

// joinedInfo is what either end says, each once.
func joinedInfo(send, receive record) string {
	sent, received := send.str("connection_info"), receive.str("connection_info")
	switch {
	case sent == "":
		return received
	case received == "" || received == sent:
		return sent
	}
	return sent + "\n" + received
}

// endProps is what each end had besides its evidence.
func endProps(send, receive record) object {
	var ends object
	if sender := without(send.props(), "evidence"); len(sender) > 0 {
		ends.set("sender", sender)
	}
	if receiver := without(receive.props(), "evidence"); len(receiver) > 0 {
		ends.set("receiver", receiver)
	}
	return ends
}

func joinedLink(from, to *appEntry, via, send, receive record) object {
	sent, sentRest := splitEvidence(send.props(), from.repo)
	received, receivedRest := splitEvidence(receive.props(), to.repo)
	by, confidence := joinedOrigin(send, receive)
	link := object{{Key: "to", Value: to.name}, {Key: "type", Value: "sends"}}
	link.setText("via", via.str("name"))
	link.set("by", by)
	link.set("status", "current")
	link.set("confidence", confidence)
	addList(&link, "evidence", append(sent, received...))
	addList(&link, "legacy_evidence", append(sentRest, receivedRest...))
	link.setText("legacy_info", joinedInfo(send, receive))
	if ends := endProps(send, receive); len(ends) > 0 {
		link.set("legacy_props", ends)
	}
	link.set("legacy", []string{redactID(via), redactID(send), redactID(receive)})
	return link
}

func (e *appEntry) addInterfaceLeftover(via record) {
	if len(via.props()) == 0 {
		return
	}
	var details object
	if name, ok := via["name"]; ok {
		details.set("title", name)
	}
	details.spread(via.props())
	e.addLeftover("interfaces", redactID(via), details)
}

func (s *exportState) joinEnds(via, send, receive record) {
	from, to := s.apps.byID[send.str("src")], s.apps.byID[receive.str("src")]
	from.links = append(from.links, joinedLink(from, to, via, send, receive))
	from.addInterfaceLeftover(via)
	s.markWritten(via, send, receive)
}

func (s *exportState) joinInterfaces(interfaces ordered[[]record]) {
	for _, id := range interfaces.keys {
		var sends, receives []record
		for _, edge := range interfaces.byID[id] {
			switch edge.str("type") {
			case edgeSendsTo:
				sends = append(sends, edge)
			case edgeReceivesFrom:
				receives = append(receives, edge)
			}
		}
		for _, send := range sends {
			for _, receive := range receives {
				if send.str("src") != receive.str("src") {
					s.joinEnds(s.nodesByID[id], send, receive)
				}
			}
		}
	}
}
