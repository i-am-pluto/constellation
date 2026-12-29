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
		counts, err = x.load(fingerprint)
		return err
	})
	return counts, err
}

// load replaces what is indexed with the files. The caller holds the transaction.
func (x *Index) load(fingerprint string) (counts model.IndexCounts, err error) {
	ctx, err := repo.Load(x.ContextDir)
	if err != nil {
		return counts, err
	}
	counts = model.IndexCounts{Apps: len(ctx.Apps), Problems: len(ctx.Problems)}
	for _, app := range ctx.Apps {
		counts.Links += len(app.Links)
	}
	items, err := repo.ItemNotes(x.ContextDir)
	if err != nil {
		return counts, err
	}
	ctx.Notes = append(ctx.Notes, items...)
	return counts, x.Replace(ctx, fingerprint)
}

// stale is the fingerprint of the files, and whether the index is of other ones.
func (x *Index) stale() (current string, is bool, err error) {
	stored, err := x.Fingerprint()
	if err != nil {
		return "", false, err
	}
	current, err = repo.Fingerprint(x.ContextDir)
	return current, err == nil && stored != current, err
}

func (x *Index) ReindexIfStale() error {
	// Without the write lock first: an up to date index must answer while another process writes.
	if _, is, err := x.stale(); !is {
		return err
	}
	return x.Transaction(func() error {
		// Looked at again: processes that waited here find the work done, and do not queue up to repeat it.
		current, is, err := x.stale()
		if !is {
			return err
		}
		_, err = x.load(current)
		return err
	})
}
