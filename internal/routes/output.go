package routes

import (
	"bytes"
	"encoding/json"
	"os"

	"constellation/internal/shared"
)

// printJSON prints one compact JSON value per command: an agent pays for every byte.
// Every answer leaves through here, so this is where secrets are taken out.
func printJSON(value any) error {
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
	_, err = os.Stdout.Write(append(out, '\n'))
	return err
}
