package shared_test

import (
	"strings"
	"testing"

	. "constellation/internal/shared"
)

func TestRedactTakesTheWholeSecret(t *testing.T) {
	for _, c := range []struct{ text, secret string }{
		{`password="correct horse battery"`, "horse"},
		{`password="correct horse battery"`, "battery"},
		{`password: 'correct horse'`, "horse"},
		{`password="unterminated9xx`, "unterminated"},
		{`password=ab;Zq9xx`, "Zq9xx"},
		{`password=ab&Zq9xx`, "Zq9xx"},
		{`password=ab,Zq9xx`, "Zq9xx"},
		{`postgres://svc:ab#Zq9xx@db/x`, "Zq9xx"},
		{`postgres://svc:ab/Zq9xx@db/x`, "Zq9xx"},
		{`redis://:ab?Zq9xx@cache:6379`, "Zq9xx"},
		{`Authorization: Basic dXNlcjpwYXNz`, "dXNlcjpwYXNz"},
		{`{"passwd": "Zq9xx"}`, "Zq9xx"},
		{`{"credential": "Zq9xx"}`, "Zq9xx"},
		{`{"access_key": "Zq9xx"}`, "Zq9xx"},
		{`{"private_key": "Zq9xx"}`, "Zq9xx"},
		{`mysqldump --password Zq9xx-hunter`, "Zq9xx"},
		{`eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0In0.c2lnbmF0dXJl`, "eyJ"},
		{`token glpat-abcdefghij0123456789`, "glpat-"},
	} {
		if got := Redact(c.text); strings.Contains(got, c.secret) {
			t.Errorf("Redact(%q) = %q, still has %q", c.text, got, c.secret)
		}
	}
}

func TestRedactLeavesWhatIsNotASecret(t *testing.T) {
	for _, text := range []string{
		"http://orders:8000/users/@me", "see basic authentication", "API_TOKEN=env:ORDERS_TOKEN",
		"Authorization: Bearer env:TOKEN", "git@github.com:team/shop.git",
	} {
		if got := Redact(text); got != text {
			t.Errorf("Redact(%q) = %q, want it unchanged", text, got)
		}
	}
}
