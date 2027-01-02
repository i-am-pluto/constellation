// Package assets holds the agents and loops that ship with cstl. A file of the same name in the
// context repo replaces the bundled one.
package assets

import "embed"

// Files holds `agents/<name>.md` and `loops/<name>.md`.
//
//go:embed agents/*.md loops/*.md
var Files embed.FS
