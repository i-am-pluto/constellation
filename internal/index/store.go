// Package index is the SQLite index over a context repo and the questions answered from it.
package index

import (
	"cmp"
	"database/sql"
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"time"

	"modernc.org/sqlite"

	"constellation/internal/repo"
	"constellation/internal/shared"
)

const (
	schemaVersion = "1"
	busyTimeoutMS = "5000"

	metaSchemaVersion  = "schema_version"
	metaContext        = "context"
	metaFingerprint    = "fingerprint"
	metaGraphIndexedAt = "graph_indexed_at"
)

var tables = []struct{ name, create string }{
	{"meta", "CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT)"},
	{"apps", "CREATE TABLE apps (slug TEXT PRIMARY KEY, repo TEXT, file TEXT, data TEXT)"},
	{"aliases", "CREATE TABLE aliases (alias TEXT, slug TEXT, PRIMARY KEY (alias, slug))"},
	{"links", "CREATE TABLE links (src TEXT, dst TEXT, type TEXT, via TEXT, data TEXT)"},
	{"graph_links", "CREATE TABLE graph_links (src TEXT, dst TEXT, type TEXT, via TEXT, evidence TEXT)"},
	{"problems", "CREATE TABLE problems (file TEXT, message TEXT)"},
	{"docs_fts", "CREATE VIRTUAL TABLE docs_fts USING fts5(ref UNINDEXED, kind UNINDEXED, title, body, tokenize='trigram')"},
}

// Index is a context repo together with its open search index. It uses one connection,
// so transactions are plain statements on it.
type Index struct {
	db         *sql.DB
	ContextDir string
	// beforeQuery lets a test change the files between the reads of one answer.
	beforeQuery func(query string)
}

func (x *Index) Close() error { return x.db.Close() }

func (x *Index) exec(query string, args ...any) error {
	_, err := x.db.Exec(query, args...)
	return err
}

// rows runs a query and reads every row before returning, freeing the connection.
func (x *Index) rows(query string, scan func(*sql.Rows) error, args ...any) error {
	if x.beforeQuery != nil {
		x.beforeQuery(query)
	}
	rows, err := x.db.Query(query, args...)
	if err != nil {
		return err
	}
	defer rows.Close()
	for rows.Next() {
		if err := scan(rows); err != nil {
			return err
		}
	}
	return rows.Err()
}

func (x *Index) inTransaction(begin string, work func() error) (err error) {
	if err := x.exec(begin); err != nil {
		return err
	}
	done := false
	defer func() {
		if !done {
			_ = x.exec("ROLLBACK")
		}
	}()
	if err := work(); err != nil {
		return err
	}
	if err := x.exec("COMMIT"); err != nil {
		return err
	}
	done = true
	return nil
}

// Transaction holds the index's write lock while work runs, so writers on one machine take turns.
func (x *Index) Transaction(work func() error) error { return x.inTransaction("BEGIN IMMEDIATE", work) }

// snapshot runs several reads against one state of the database, so a write in another process cannot split them.
func (x *Index) snapshot(read func() error) error { return x.inTransaction("BEGIN", read) }

func (x *Index) meta(key string) (value string, err error) {
	err = x.db.QueryRow("SELECT value FROM meta WHERE key = ?", key).Scan(&value)
	if errors.Is(err, sql.ErrNoRows) {
		return "", nil
	}
	return value, err
}

func (x *Index) setMeta(key, value string) error {
	return x.exec("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", key, value)
}

func (x *Index) hasCurrentSchema() (bool, error) {
	var found int
	err := x.db.QueryRow("SELECT COUNT(*) FROM sqlite_master WHERE name = 'meta'").Scan(&found)
	if err != nil || found == 0 {
		return false, err
	}
	version, err := x.meta(metaSchemaVersion)
	return version == schemaVersion, err
}

// prepare creates the schema, or rebuilds it when another schema version wrote the database.
func (x *Index) prepare() error {
	if err := x.exec("PRAGMA busy_timeout = " + busyTimeoutMS); err != nil {
		return err
	}
	if err := x.exec("PRAGMA journal_mode = WAL"); err != nil {
		return err
	}
	current, err := x.hasCurrentSchema()
	if err != nil || current {
		return err
	}
	return x.Transaction(func() error {
		// Unless another process got here first.
		if current, err := x.hasCurrentSchema(); err != nil || current {
			return err
		}
		for _, t := range tables {
			if err := x.exec("DROP TABLE IF EXISTS " + t.name); err != nil {
				return err
			}
			if err := x.exec(t.create); err != nil {
				return err
			}
		}
		return x.setMeta(metaSchemaVersion, schemaVersion)
	})
}

// claim: CSTL_DB can be shared by several contexts; graph links belong to the one that indexed them.
func (x *Index) claim() error {
	context, err := shared.RealPath(x.ContextDir)
	if err != nil {
		return err
	}
	owner, err := x.meta(metaContext)
	if err != nil || owner == context {
		return err
	}
	return x.Transaction(func() error {
		if err := x.exec("DELETE FROM graph_links"); err != nil {
			return err
		}
		if err := x.exec("DELETE FROM meta WHERE key IN (?, ?)", metaGraphIndexedAt, metaFingerprint); err != nil {
			return err
		}
		return x.setMeta(metaContext, context)
	})
}

// Open opens the index of a context repo, creating it when needed.
func Open(contextDir string) (*Index, error) {
	file, err := repo.DatabasePath(contextDir)
	if err != nil {
		return nil, err
	}
	if err := os.MkdirAll(filepath.Dir(file), 0o777); err != nil {
		return nil, err
	}
	// As a URI, so that `?` or `#` in the path is not read as an option.
	uri := "file:" + strings.NewReplacer("%", "%25", "?", "%3f", "#", "%23").Replace(file)
	db, err := sql.Open("sqlite", uri)
	if err != nil {
		return nil, err
	}
	db.SetMaxOpenConns(1)
	x := &Index{db: db, ContextDir: contextDir}
	if err = x.prepare(); err == nil {
		err = x.claim()
	}
	if err != nil {
		db.Close()
		return nil, err
	}
	return x, nil
}

// GraphLink is who-calls-whom as found in the code.
type GraphLink struct {
	Src, Dst, Type, Via string
	Evidence            []repo.Evidence
}

func (x *Index) SaveGraphLinks(links []GraphLink, indexedAt time.Time) error {
	return x.Transaction(func() error {
		if err := x.exec("DELETE FROM graph_links"); err != nil {
			return err
		}
		for _, l := range links {
			evidence, err := json.Marshal(l.Evidence)
			if err != nil {
				return err
			}
			if err := x.exec("INSERT INTO graph_links VALUES (?, ?, ?, ?, ?)", l.Src, l.Dst, l.Type, l.Via, string(evidence)); err != nil {
				return err
			}
		}
		return x.setMeta(metaGraphIndexedAt, indexedAt.UTC().Format("2006-01-02T15:04:05.000Z"))
	})
}

func (x *Index) graphLinks() (links []GraphLink, err error) {
	err = x.rows("SELECT src, dst, type, via, evidence FROM graph_links", func(r *sql.Rows) error {
		var l GraphLink
		var evidence string
		if err := r.Scan(&l.Src, &l.Dst, &l.Type, &l.Via, &evidence); err != nil {
			return err
		}
		links = append(links, l)
		return json.Unmarshal([]byte(evidence), &links[len(links)-1].Evidence)
	})
	return links, err
}

func (x *Index) CountGraphLinks() (n int, err error) {
	err = x.db.QueryRow("SELECT COUNT(*) FROM graph_links").Scan(&n)
	return n, err
}

// GraphIndexedAt is "" when the code graph was never indexed.
func (x *Index) GraphIndexedAt() (string, error) { return x.meta(metaGraphIndexedAt) }

// searchableText is the text of an app that search looks at.
func searchableText(app repo.App) string {
	parts := slices.Concat(app.Aliases, []string{app.Description}, app.Owners)
	for _, f := range app.Facts {
		parts = append(parts, f.Fact)
	}
	for _, l := range app.Links {
		parts = append(parts, l.Type+" "+l.To+" "+l.Via)
	}
	for _, c := range app.Connections {
		parts = append(parts, c.Role+" "+c.Use+" "+jsonText(c.Info))
	}
	for _, d := range app.Docs {
		parts = append(parts, d.Title+" "+cmp.Or(d.URL, d.Path))
	}
	for _, d := range app.Deployments {
		name, _ := d["name"].(string)
		parts = append(parts, name)
	}
	parts = append(parts, app.Body)
	return strings.Join(slices.DeleteFunc(parts, func(p string) bool { return p == "" }), "\n")
}

func jsonText(value any) string {
	if value == nil {
		return ""
	}
	encoded, _ := json.Marshal(value)
	return string(encoded)
}

type Counts struct {
	Apps     int `json:"apps"`
	Links    int `json:"links"`
	Problems int `json:"problems"`
}

const insertDoc = "INSERT INTO docs_fts (ref, kind, title, body) VALUES (?, ?, ?, ?)"

func (x *Index) insert(ctx repo.Context) error {
	for _, table := range []string{"apps", "aliases", "links", "problems", "docs_fts"} {
		if err := x.exec("DELETE FROM " + table); err != nil {
			return err
		}
	}
	for _, app := range ctx.Apps {
		if err := x.insertApp(app); err != nil {
			return err
		}
	}
	for _, note := range ctx.Notes {
		if err := x.exec(insertDoc, note.File, note.Kind, note.Title, note.Body); err != nil {
			return err
		}
	}
	for _, p := range ctx.Problems {
		if err := x.exec("INSERT INTO problems VALUES (?, ?)", p.File, p.Message); err != nil {
			return err
		}
	}
	return nil
}

func (x *Index) insertApp(app repo.LoadedApp) error {
	var repoKey any
	if app.Repo != "" {
		repoKey = app.Repo
	}
	if err := x.exec("INSERT INTO apps VALUES (?, ?, ?, ?)", app.Name, repoKey, app.File, jsonText(app.App)); err != nil {
		return err
	}
	for _, alias := range app.Aliases {
		if err := x.exec("INSERT OR IGNORE INTO aliases VALUES (?, ?)", strings.ToLower(alias), app.Name); err != nil {
			return err
		}
	}
	for _, link := range app.Links {
		if err := x.exec("INSERT INTO links VALUES (?, ?, ?, ?, ?)", app.Name, link.To, link.Type, link.Via, jsonText(link)); err != nil {
			return err
		}
	}
	return x.exec(insertDoc, app.Name, "app", app.Name, searchableText(app.App))
}

// Reindex copies the context repo's files into the index.
func (x *Index) Reindex() (counts Counts, err error) {
	err = x.Transaction(func() error {
		// Taken before reading, so a file edited meanwhile is picked up next time.
		fingerprint, err := repo.Fingerprint(x.ContextDir)
		if err != nil {
			return err
		}
		ctx, err := repo.Load(x.ContextDir)
		if err != nil {
			return err
		}
		if err := x.insert(ctx); err != nil {
			return err
		}
		counts = Counts{Apps: len(ctx.Apps), Problems: len(ctx.Problems)}
		for _, app := range ctx.Apps {
			counts.Links += len(app.Links)
		}
		return x.setMeta(metaFingerprint, fingerprint)
	})
	return counts, err
}

func (x *Index) ReindexIfStale() error {
	stored, err := x.meta(metaFingerprint)
	if err != nil {
		return err
	}
	current, err := repo.Fingerprint(x.ContextDir)
	if err != nil || stored == current {
		return err
	}
	_, err = x.Reindex()
	return err
}

// IsSQLiteError says whether the database itself failed.
func IsSQLiteError(err error) bool {
	var e *sqlite.Error
	return errors.As(err, &e)
}
