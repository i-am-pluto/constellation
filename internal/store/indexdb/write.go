package indexdb

import (
	"cmp"
	"encoding/json"
	"slices"
	"strings"

	"constellation/internal/model"
	"constellation/internal/shared"
)

// Replace swaps the indexed files for those of ctx; fingerprint tells later whether they changed.
// The caller holds the transaction.
func (d *DB) Replace(ctx model.Context, fingerprint string) error {
	if err := d.insert(ctx); err != nil {
		return err
	}
	return d.setMeta(metaFingerprint, fingerprint)
}

// Fingerprint is that of the files indexed last, "" when none were.
func (d *DB) Fingerprint() (string, error) { return d.meta(metaFingerprint) }

// searchableText is the text of an app that search looks at.
func searchableText(app model.App) string {
	parts := slices.Concat(app.Aliases, []string{app.Description}, app.Owners)
	for _, f := range app.Facts {
		parts = append(parts, f.Fact)
	}
	for _, l := range app.Links {
		parts = append(parts, l.Type+" "+l.To+" "+l.Via+" "+callText(l.Info, l.Auth, l.ReadOnlyCommands))
	}
	for _, c := range app.Connections {
		parts = append(parts, c.Role+" "+c.Connector+" "+callText(c.Info, c.Auth, c.ReadOnlyCommands))
	}
	for _, d := range app.Docs {
		parts = append(parts, d.Title+" "+cmp.Or(d.URL, d.Path))
	}
	for _, d := range app.Deployments {
		parts = append(parts, jsonText(shared.RedactValue(d)))
	}
	if p := app.Placement; p != nil {
		parts = append(parts, p.None)
		// Marshalled to plain maps first, which is what redaction walks.
		var targets any
		if encoded, err := json.Marshal(p.Targets); err == nil && json.Unmarshal(encoded, &targets) == nil {
			parts = append(parts, jsonText(shared.RedactValue(targets)))
		}
		if p.Lookup != nil {
			parts = append(parts, callText(p.Lookup.Info, p.Lookup.Auth, p.Lookup.ReadOnlyCommands))
		}
	}
	parts = append(parts, app.Body)
	return strings.Join(slices.DeleteFunc(parts, func(p string) bool { return p == "" }), "\n")
}

// callText is how something is called, without its secrets.
func callText(info any, auth string, commands []string) string {
	parts := []string{jsonText(shared.RedactValue(info)), shared.Redact(auth)}
	for _, command := range commands {
		parts = append(parts, shared.RedactCommand(command))
	}
	return strings.Join(parts, " ")
}

func jsonText(value any) string {
	if value == nil {
		return ""
	}
	encoded, _ := json.Marshal(value)
	return string(encoded)
}

const insertDoc = "INSERT INTO docs_fts (ref, kind, title, body) VALUES (?, ?, ?, ?)"

func (d *DB) insert(ctx model.Context) error {
	for _, table := range []string{"apps", "aliases", "links", "problems", "docs_fts"} {
		if err := d.exec("DELETE FROM " + table); err != nil {
			return err
		}
	}
	for _, app := range ctx.Apps {
		if err := d.insertApp(app); err != nil {
			return err
		}
	}
	for _, note := range ctx.Notes {
		if err := d.exec(insertDoc, note.File, note.Kind, note.Title, note.Body); err != nil {
			return err
		}
	}
	for _, p := range ctx.Problems {
		if err := d.exec("INSERT INTO problems VALUES (?, ?)", p.File, p.Message); err != nil {
			return err
		}
	}
	return nil
}

func (d *DB) insertApp(app model.LoadedApp) error {
	var repoKey any
	if app.Repo != "" {
		repoKey = app.Repo
	}
	if err := d.exec("INSERT INTO apps VALUES (?, ?, ?, ?)", app.Name, repoKey, app.File, jsonText(app.App)); err != nil {
		return err
	}
	for _, alias := range app.Aliases {
		if err := d.exec("INSERT OR IGNORE INTO aliases VALUES (?, ?)", strings.ToLower(alias), app.Name); err != nil {
			return err
		}
	}
	for _, link := range app.Links {
		if err := d.exec("INSERT INTO links VALUES (?, ?, ?, ?, ?)", app.Name, link.To, link.Type, link.Via, jsonText(link)); err != nil {
			return err
		}
	}
	return d.exec(insertDoc, app.Name, "app", app.Name, searchableText(app.App))
}
