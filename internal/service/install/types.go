package install

type entry struct {
	path       string
	content    []byte
	dir        bool
	executable bool
}
