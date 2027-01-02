package shared_test

import (
	"strings"
	"testing"

	"constellation/internal/shared"
)

// Answers that list recorded commands withhold one whose flag carries a password.
func TestRecordedCommandWithAPasswordFlagIsWithheld(t *testing.T) {
	out, err := shared.RedactJSON([]byte(`{"read_only_commands":["mysql -uroot -pZq9xx -h db","mysql -h db -p shop"]}`))
	if err != nil {
		t.Fatal(err)
	}
	if got := string(out); strings.Contains(got, "Zq9") || !strings.Contains(got, "mysql -h db -p shop") {
		t.Errorf("redacted = %s", got)
	}
}
