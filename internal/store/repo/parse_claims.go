package repo

import (
	"regexp"
	"time"

	"constellation/internal/model"
)

func parseEvidence(value any, field string) model.Evidence {
	raw := readMap(value, field)
	evidence := model.Evidence{Repo: readString(raw["repo"], field+".repo"), Path: readString(raw["path"], field+".path")}
	if v := raw["line"]; v != nil {
		line := readInteger(v, field+".line")
		evidence.Line = &line
	}
	optional(raw, "text", field+".", readString, &evidence.Text)
	return evidence
}

func parseOrigin(raw map[string]any, prefix string) model.Origin {
	origin := model.Origin{By: "person", Status: "current"}
	if v := raw["by"]; v != nil {
		origin.By = readOneOf(v, prefix+"by", model.Authors)
	}
	if v := raw["status"]; v != nil {
		origin.Status = readOneOf(v, prefix+"status", model.ClaimStatuses)
	}
	optional(raw, "checked", prefix, readDate, &origin.Checked)
	origin.Evidence = readList(raw["evidence"], prefix+"evidence", parseEvidence)
	if v := raw["confidence"]; v != nil {
		confidence := readNumber(v, prefix+"confidence")
		origin.Confidence = &confidence
	}
	return origin
}

func readDate(value any, field string) string {
	date := readString(value, field)
	if _, err := time.Parse(time.DateOnly, date); err != nil {
		fail(field, "must be a date, as YYYY-MM-DD")
	}
	return date
}

func parseLink(value any, field string) model.Link {
	raw := readMap(value, field)
	link := model.Link{To: readString(raw["to"], field+".to"), Type: model.DefaultLinkType}
	optional(raw, "type", field+".", readString, &link.Type)
	link.Origin = parseOrigin(raw, field+".")
	link.Attachments = readAttachments(raw, field)
	optional(raw, "via", field+".", readString, &link.Via)
	link.Call = parseCall(raw, field+".")
	return link
}

var envReference = regexp.MustCompile(`^env:[A-Z0-9_]+$`)

// parseCall reads how to reach the other end of a link or connection.
func parseCall(raw map[string]any, prefix string) (call model.Call) {
	if v := raw["info"]; v != nil {
		if _, isText := v.(string); !isText {
			readMap(v, prefix+"info")
		}
		call.Info = v
	}
	if v := raw["auth"]; v != nil {
		auth, ok := v.(string)
		if !ok || !envReference.MatchString(auth) {
			fail(prefix+"auth", "must name an environment variable, as env:NAME")
		}
		call.Auth = auth
	}
	if read := readList(raw["read_only_commands"], prefix+"read_only_commands", readString); len(read) > 0 {
		call.ReadOnlyCommands = read
	}
	return call
}

func parseConnection(value any, field string) model.Connection {
	raw := readMap(value, field)
	prefix := field + "."
	connection := model.Connection{Role: readString(raw["role"], prefix+"role"), Connector: readString(raw["connector"], prefix+"connector")}
	connection.Origin = parseOrigin(raw, prefix)
	connection.Attachments = readAttachments(raw, field)
	optional(raw, "kind", prefix, func(v any, f string) string { return readOneOf(v, f, model.ConnectionKinds) }, &connection.Kind)
	call := parseCall(raw, prefix)
	connection.Info, connection.Auth, connection.ReadOnlyCommands = call.Info, call.Auth, call.ReadOnlyCommands
	optional(raw, "on", prefix, readString, &connection.On)
	// A blank `where:` must not mean every target.
	if v, present := raw["where"]; present {
		connection.Where = parseWhere(v, field+".where")
	}
	return connection
}

func parseFact(value any, field string) model.Fact {
	raw := readMap(value, field)
	return model.Fact{Fact: readString(raw["fact"], field+".fact"), Origin: parseOrigin(raw, field+".")}
}
