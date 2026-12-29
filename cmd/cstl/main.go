// Command cstl answers which apps exist, who owns them and who calls whom.
package main

import (
	"os"

	"constellation/internal/cli"
)

func main() { os.Exit(cli.Main(os.Args[1:])) }
