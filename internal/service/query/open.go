// Package query answers questions about apps from the index of a context repo.
package query

import (
	"constellation/internal/model"
	"constellation/internal/shared"
	"constellation/internal/store/indexdb"
	"constellation/internal/store/repo"
)

// Open opens the index of a context repo, creating it when needed.
func Open(contextDir string) (*Index, error) {
	file, err := repo.DatabasePath(contextDir)
	if err != nil {
		return nil, err
	}
	context, err := shared.RealPath(contextDir)
	if err != nil {
		return nil, err
	}
	db, err := indexdb.Open(file)
	if err != nil {
		return nil, err
	}
	if err := db.Claim(context); err != nil {
		db.Close()
		return nil, err
	}
	return &Index{DB: db, ContextDir: contextDir}, nil
}

// Reindex copies the context repo's files into the index.
func (x *Index) Reindex() (counts model.IndexCounts, err error) {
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
		counts = model.IndexCounts{Apps: len(ctx.Apps), Problems: len(ctx.Problems)}
		for _, app := range ctx.Apps {
			counts.Links += len(app.Links)
		}
		items, err := repo.ItemNotes(x.ContextDir)
		if err != nil {
			return err
		}
		ctx.Notes = append(ctx.Notes, items...)
		return x.Replace(ctx, fingerprint)
	})
	return counts, err
}

func (x *Index) ReindexIfStale() error {
	stored, err := x.Fingerprint()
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
