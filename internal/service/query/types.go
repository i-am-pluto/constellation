package query

import (
	"constellation/internal/model"
	"constellation/internal/store/indexdb"
)

type source struct {
	name  string
	lists model.Attachments
}

// linkSet collects the links of one app. A link may name its target by alias,
// so both ends are resolved before they are compared.
type linkSet struct {
	names          AppNames
	app, direction string
	rows           []model.LinkRow
	// stated is the rows written in files, by their ends and type.
	stated map[[3]string][]int
}

type AppNames struct {
	slugs []string
	// Every slug with all the names it answers to.
	known   map[string][]string
	aliases map[string][]string
}

// Index is a context repo together with its open search index.
type Index struct {
	*indexdb.DB
	ContextDir string
}
