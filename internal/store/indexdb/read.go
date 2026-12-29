package indexdb

import (
	"cmp"
	"database/sql"
	"encoding/json"

	"constellation/internal/model"
)

// Apps is every indexed app, by slug.
func (d *DB) Apps() ([]model.App, error) { return d.selectApps("SELECT data FROM apps ORDER BY slug") }

// App reads one app by its slug.
func (d *DB) App(slug string) (model.App, error) {
	apps, err := d.selectApps("SELECT data FROM apps WHERE slug = ?", slug)
	if err != nil || len(apps) == 0 {
		return model.App{}, cmp.Or(err, sql.ErrNoRows)
	}
	return apps[0], nil
}

// selectApps reads the apps a query over `data` selects.
func (d *DB) selectApps(query string, args ...any) (apps []model.App, err error) {
	err = d.rows(query, func(r *sql.Rows) error {
		var data string
		if err := r.Scan(&data); err != nil {
			return err
		}
		var app model.App
		err := json.Unmarshal([]byte(data), &app)
		apps = append(apps, app)
		return err
	}, args...)
	return apps, err
}

func (d *DB) Slugs() (slugs []string, err error) {
	err = d.rows("SELECT slug FROM apps ORDER BY slug", func(r *sql.Rows) error {
		var slug string
		err := r.Scan(&slug)
		slugs = append(slugs, slug)
		return err
	})
	return slugs, err
}

func (d *DB) Aliases() (aliases []model.Alias, err error) {
	err = d.rows("SELECT alias, slug FROM aliases", func(r *sql.Rows) error {
		var a model.Alias
		err := r.Scan(&a.Alias, &a.Slug)
		aliases = append(aliases, a)
		return err
	})
	return aliases, err
}

// StatedLinks is the links written in app files.
func (d *DB) StatedLinks() (links []model.StatedLink, err error) {
	err = d.rows("SELECT src, dst, data FROM links", func(r *sql.Rows) error {
		var l model.StatedLink
		var data string
		if err := r.Scan(&l.Src, &l.Dst, &data); err != nil {
			return err
		}
		err := json.Unmarshal([]byte(data), &l.Link)
		links = append(links, l)
		return err
	})
	return links, err
}

// SharesRepo says whether another app lives in the same repo.
func (d *DB) SharesRepo(slug string) (bool, error) {
	var shares int
	err := d.db.QueryRow("SELECT COUNT(*) FROM apps a JOIN apps b ON a.repo = b.repo AND a.slug <> b.slug WHERE a.slug = ?", slug).Scan(&shares)
	return shares > 0, err
}

// BrokenFiles counts the files that had problems when indexed.
func (d *DB) BrokenFiles() (n int, err error) {
	err = d.db.QueryRow("SELECT COUNT(DISTINCT file) FROM problems").Scan(&n)
	return n, err
}

// HasProblem says whether the file had a problem when indexed.
func (d *DB) HasProblem(file string) (bool, error) {
	var found bool
	err := d.db.QueryRow("SELECT EXISTS (SELECT 1 FROM problems WHERE file = ?)", file).Scan(&found)
	return found, err
}
