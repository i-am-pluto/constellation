package routes

import (
	"encoding/json"
	"os"
)

// printJSON prints one compact JSON value per command: an agent pays for every byte.
func printJSON(value any) error {
	encoder := json.NewEncoder(os.Stdout)
	encoder.SetEscapeHTML(false)
	return encoder.Encode(value)
}
