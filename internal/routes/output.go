package routes

import (
	"bytes"
	"encoding/json"
	"io"
	"os"

	"constellation/internal/model"
	"constellation/internal/shared"
)

// printJSON prints one compact JSON value per command: an agent pays for every byte.
func printJSON(value any) error { return writeJSON(os.Stdout, value) }

// PrintError says on stderr why a command failed.
func PrintError(failure model.Error) error {
	return writeJSON(os.Stderr, struct {
		Error model.Error `json:"error"`
	}{failure})
}

// writeJSON is the only way out for JSON, so this is where secrets are taken out of it.
func writeJSON(w io.Writer, value any) error {
	var encoded bytes.Buffer
	encoder := json.NewEncoder(&encoded)
	encoder.SetEscapeHTML(false)
	if err := encoder.Encode(value); err != nil {
		return err
	}
	out, err := shared.RedactJSON(encoded.Bytes())
	if err != nil {
		return err
	}
	_, err = w.Write(append(out, '\n'))
	return err
}
