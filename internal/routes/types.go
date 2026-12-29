package routes

type option struct{ text bool }

// flags is what was given on the command line; a boolean flag is present with an empty value.
type Flags struct {
	Values map[string][]string
	order  []string
}

type Command struct {
	Name, Group string
	// synopsis is the arguments and flags after the command name, as shown in help.
	synopsis, Summary string
	// How many positional arguments it takes; max -1 is any number.
	min, max int
	// The flags it reads; any other is an error, so none is silently ignored.
	flags []string
	Run   func(args []string, f Flags) error
}
