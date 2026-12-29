package model

// Alias is one other name an app answers to.
type Alias struct{ Alias, Slug string }

// StatedLink is a link as written in the app file of Src.
type StatedLink struct {
	Src, Dst string
	Link     Link
}

// SearchDoc is one indexed document.
type SearchDoc struct{ Ref, Kind, Title, Body string }
