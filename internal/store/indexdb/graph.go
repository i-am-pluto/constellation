package indexdb

import (
	"database/sql"
	"encoding/json"
	"time"

	"constellation/internal/model"
)

// SaveGraphLinks replaces the links found in code; heads is the commit each repo was at when indexed.
func (d *DB) SaveGraphLinks(links []model.GraphLink, indexedAt time.Time, heads map[string]string) error {
	return d.Transaction(func() error {
		if err := d.exec("DELETE FROM graph_links"); err != nil {
			return err
		}
		for _, l := range links {
			evidence, err := json.Marshal(l.Evidence)
			if err != nil {
				return err
			}
			if err := d.exec("INSERT INTO graph_links VALUES (?, ?, ?, ?, ?)", l.Src, l.Dst, l.Type, l.Via, string(evidence)); err != nil {
				return err
			}
		}
		encoded, err := json.Marshal(heads)
		if err != nil {
			return err
		}
		if err := d.setMeta(metaGraphHeads, string(encoded)); err != nil {
			return err
		}
		return d.setMeta(metaGraphIndexedAt, indexedAt.UTC().Format("2006-01-02T15:04:05.000Z"))
	})
}

func (d *DB) GraphLinks() (links []model.GraphLink, err error) {
	err = d.rows("SELECT src, dst, type, via, evidence FROM graph_links", func(r *sql.Rows) error {
		var l model.GraphLink
		var evidence string
		if err := r.Scan(&l.Src, &l.Dst, &l.Type, &l.Via, &evidence); err != nil {
			return err
		}
		links = append(links, l)
		return json.Unmarshal([]byte(evidence), &links[len(links)-1].Evidence)
	})
	return links, err
}

func (d *DB) CountGraphLinks() (n int, err error) {
	err = d.db.QueryRow("SELECT COUNT(*) FROM graph_links").Scan(&n)
	return n, err
}

// GraphIndexedAt is "" when the code graph was never indexed.
func (d *DB) GraphIndexedAt() (string, error) { return d.meta(metaGraphIndexedAt) }

// GraphHeads is the commit of each repo when it was last indexed.
func (d *DB) GraphHeads() (map[string]string, error) {
	heads := map[string]string{}
	encoded, err := d.meta(metaGraphHeads)
	if err != nil || encoded == "" {
		return heads, err
	}
	return heads, json.Unmarshal([]byte(encoded), &heads)
}
