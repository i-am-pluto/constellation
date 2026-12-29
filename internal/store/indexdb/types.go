package indexdb

import (
	"database/sql"
)

// DB is one open index database. It uses one connection, so transactions are plain statements on it.
type DB struct {
	db *sql.DB
	// BeforeQuery, when set, runs before each query: it lets a test change the files between the reads of one answer.
	BeforeQuery func(query string)
}
