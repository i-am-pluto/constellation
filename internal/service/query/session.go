package query

import (
	"errors"
	"fmt"

	"constellation/internal/model"
	"constellation/internal/store/indexdb"
	"constellation/internal/store/repo"
)

// WithFresh runs work against an up to date index of the context repo and closes it afterwards.
func WithFresh(dir string, work func(*Index) error) (err error) {
	if err := repo.RequireWorkspaceFile(dir); err != nil {
		return err
	}
	// SQLite's own messages ("file is not a database") do not say which file.
	named := func(err error) error {
		if err != nil && indexdb.IsSQLiteError(err) {
			file, _ := repo.DatabasePath(dir)
			if indexdb.IsBusy(err) {
				busy := model.Errorf(model.CodeBusy, "index %s: %v", file, err)
				busy.Retryable = true
				return busy
			}
			return fmt.Errorf("index %s: %w", file, err)
		}
		return err
	}
	x, err := Open(dir)
	if err != nil {
		return named(err)
	}
	defer func() { err = errors.Join(err, x.Close()) }()
	if err := x.ReindexIfStale(); err != nil {
		return named(err)
	}
	return named(work(x))
}
