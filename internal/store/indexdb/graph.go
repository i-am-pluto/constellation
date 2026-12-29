package indexdb

import (
	"database/sql"
	"encoding/json"
	"time"

	"constellation/internal/model"
)

func (d *DB) SaveGraphLinks(links []model.GraphLink, indexedAt time.Time) error {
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
