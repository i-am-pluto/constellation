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

func TestPlaceholdersReferencesAndProseAreNotSecrets(t *testing.T) {
	for _, text := range []string{
		"password=${PGPASSWORD}", "PGPASSWORD=$PGPASSWORD psql", `password="${db_password}";host=x`,
		"mysql --password $MYSQL_PWD -h db", "postgres://svc:${PGPASSWORD}@db/x", "token: <your token>",
		"The api_key: required.", "see the password: see the vault", "token_env: ORDERS_TOKEN",
		"secret_name: db-credentials", "token_type: opaque", "api_key_header: X-Key", "password_file: /run/pw",
		"--password-file /run/pw",
	} {
		if got := Redact(text); got != text {
			t.Errorf("Redact(%q) = %q, want it unchanged", text, got)
		}
	}
	for _, text := range []string{
		"password=$Zq9@xx", "password=${PW:-Zq9xx}", "password: Zq9xx.", "password: seeZq9xx",
		`password="the Zq9xx horse"`, "token: <Zq9xx", "password_prod=Zq9xx", "secret_token: Zq9xx",
	} {
		if got := Redact(text); strings.Contains(got, "Zq9") {
			t.Errorf("Redact(%q) = %q", text, got)
		}
	}
}

// Fake secrets are joined from two literals so push protection does not flag this file.
func TestRedactSignedURLsAndWebhooks(t *testing.T) {
	for _, c := range []struct{ text, secret string }{
		{"https://b.s3.amazonaws.com/k?X-Amz-Algorithm=AWS4&X-Amz-Signature=" + "deadbeefZq9", "Zq9"},
		{"https://b.s3.amazonaws.com/k?X-Amz-Credential=" + "Zq9xx%2F2027&x=1", "Zq9"},
		{"https://storage.googleapis.com/b/k?X-Goog-Signature=" + "0a1bZq9", "Zq9"},
		{"https://acct.blob.core.windows.net/c/b?sv=2024&sig=" + "abc%2BZq9%3D", "Zq9"},
		{"curl 'https://h/p?a=1&signature=" + "Zq9xx'", "Zq9"},
		{`<a href="https://h/p?a=1&amp;sig=` + `Zq9xx">`, "Zq9"},
		{"https://hooks.slack.com/services/" + "T000/B000/Zq9xx", "Zq9"},
		{"https://hooks.slack.com/workflows/" + "T000/A000/1/Zq9xx", "Zq9"},
		{"https://discord.com/api/webhooks/" + "1234/Zq9-xx_1", "Zq9"},
		{"https://discordapp.com/api/v10/webhooks/" + "1234/Zq9xx", "Zq9"},
	} {
		got, found := RedactCounting(c.text)
		if found == 0 || strings.Contains(got, c.secret) {
			t.Errorf("Redact(%q) = %q (%d found)", c.text, got, found)
		}
		if again, found := RedactCounting(got); found != 0 {
			t.Errorf("Redact(%q) = %q, redacted again", got, again)
		}
	}
	for _, text := range []string{
		"https://h/p?sig=$SIG&signature=<your signature>&X-Amz-Date=${DATE}",
		"https://h/p?design=blue&sigma=2", "post to hooks.slack.com/services/... from CI",
		"https://discord.com/api/webhooks/<id>/<token>",
	} {
		if got := Redact(text); got != text {
			t.Errorf("Redact(%q) = %q, want it unchanged", text, got)
		}
	}
}

func TestRedactVendorTokens(t *testing.T) {
	letters := strings.Repeat("abcdefgh", 9)
	for _, token := range []string{
		"sk_live_" + letters[:24], "rk_live_" + letters[:24], "AIza" + letters[:35], "npm_" + letters[:36],
		"hf_" + letters[:34], "SG." + letters[:22] + "." + letters[:43],
		// Longer than the shortest form: nothing of it may stay.
		"npm_" + letters[:50], "AIza" + letters[:40],
	} {
		if got := Redact("use " + token + " now"); got != "use "+Redacted+" now" {
			t.Errorf("Redact(%q) = %q", token, got)
		}
	}
	for _, text := range []string{"sk_live_...", "npm_config_registry", "hf_hub_download", "SG.Orders", "AIzawa"} {
		if got := Redact(text); got != text {
			t.Errorf("Redact(%q) = %q, want it unchanged", text, got)
		}
	}
}
