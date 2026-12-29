// Package indexdb is the SQLite database of the index: every SQL statement is here.
package indexdb

import (
	"database/sql"
	"errors"
	"os"
	"path/filepath"
	"strings"

	"modernc.org/sqlite"
)

const (
	schemaVersion = "1"
	busyTimeoutMS = "5000"

	metaSchemaVersion  = "schema_version"
	metaContext        = "context"
	metaFingerprint    = "fingerprint"
	metaGraphIndexedAt = "graph_indexed_at"
	metaGraphHeads     = "graph_heads"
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

// SQLite's result codes for a database another connection holds.
const (
	sqliteBusy   = 5
	sqliteLocked = 6
)

// IsBusy says whether the database was only held by someone else.
func IsBusy(err error) bool {
	var e *sqlite.Error
	// The low byte is the primary result code.
	return errors.As(err, &e) && (e.Code()&0xff == sqliteBusy || e.Code()&0xff == sqliteLocked)
}

// Open opens the database in `file`, creating it and its schema when needed.
func Open(file string) (*DB, error) {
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
	d := &DB{db: db}
	if err := d.prepare(); err != nil {
		db.Close()
		return nil, err
	}
	return d, nil
}

// IsSQLiteError says whether the database itself failed.
func IsSQLiteError(err error) bool {
	var e *sqlite.Error
	return errors.As(err, &e)
}

func (d *DB) Close() error { return d.db.Close() }

func (d *DB) exec(query string, args ...any) error {
	_, err := d.db.Exec(query, args...)
	return err
}

// rows runs a query and reads every row before returning, freeing the connection.
func (d *DB) rows(query string, scan func(*sql.Rows) error, args ...any) error {
	if d.BeforeQuery != nil {
		d.BeforeQuery(query)
	}
	rows, err := d.db.Query(query, args...)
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

func (d *DB) inTransaction(begin string, work func() error) (err error) {
	if err := d.exec(begin); err != nil {
		return err
	}
	done := false
	defer func() {
		if !done {
			_ = d.exec("ROLLBACK")
		}
	}()
	if err := work(); err != nil {
		return err
	}
	if err := d.exec("COMMIT"); err != nil {
		return err
	}
	done = true
	return nil
}

// Transaction holds the index's write lock while work runs, so writers on one machine take turns.
func (d *DB) Transaction(work func() error) error { return d.inTransaction("BEGIN IMMEDIATE", work) }

// Snapshot runs several reads against one state of the database, so a write in another process cannot split them.
func (d *DB) Snapshot(read func() error) error { return d.inTransaction("BEGIN", read) }

func (d *DB) meta(key string) (value string, err error) {
	err = d.db.QueryRow("SELECT value FROM meta WHERE key = ?", key).Scan(&value)
	if errors.Is(err, sql.ErrNoRows) {
		return "", nil
	}
	return value, err
}

func (d *DB) setMeta(key, value string) error {
	return d.exec("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", key, value)
}

func (d *DB) hasCurrentSchema() (bool, error) {
	var found int
	err := d.db.QueryRow("SELECT COUNT(*) FROM sqlite_master WHERE name = 'meta'").Scan(&found)
	if err != nil || found == 0 {
		return false, err
	}
	version, err := d.meta(metaSchemaVersion)
	return version == schemaVersion, err
}

// prepare creates the schema, or rebuilds it when another schema version wrote the database.
func (d *DB) prepare() error {
	if err := d.exec("PRAGMA busy_timeout = " + busyTimeoutMS); err != nil {
		return err
	}
	if err := d.exec("PRAGMA journal_mode = WAL"); err != nil {
		return err
	}
	current, err := d.hasCurrentSchema()
	if err != nil || current {
		return err
	}
	return d.Transaction(func() error {
		// Unless another process got here first.
		if current, err := d.hasCurrentSchema(); err != nil || current {
			return err
		}
		for _, t := range tables {
			if err := d.exec("DROP TABLE IF EXISTS " + t.name); err != nil {
				return err
			}
			if err := d.exec(t.create); err != nil {
				return err
			}
		}
		return d.setMeta(metaSchemaVersion, schemaVersion)
	})
}

// Claim: CSTL_DB can be shared by several contexts; graph links belong to the one that indexed them.
func (d *DB) Claim(context string) error {
	owner, err := d.meta(metaContext)
	if err != nil || owner == context {
		return err
	}
	return d.Transaction(func() error {
		// Unless another process got here first: clearing again would drop what it indexed.
		if owner, err := d.meta(metaContext); err != nil || owner == context {
			return err
		}
		if err := d.exec("DELETE FROM graph_links"); err != nil {
			return err
		}
		if err := d.exec("DELETE FROM meta WHERE key IN (?, ?, ?)", metaGraphIndexedAt, metaGraphHeads, metaFingerprint); err != nil {
			return err
		}
		return d.setMeta(metaContext, context)
	})
}
