package legacy

import (
	"encoding/json"
	"io/fs"
	"maps"
	"os"
	"path"
	"path/filepath"
	"regexp"
	"slices"
	"strings"
	"testing"

	"constellation/internal/repo"
	"constellation/internal/shared"
)

const fixture = "testdata/dump.json"

func load(t *testing.T) dump {
	t.Helper()
	d, err := readInput(fixture)
	if err != nil {
		t.Fatal(err)
	}
	return d
}

func exported(t *testing.T, d dump) (fileSet, counts) {
	t.Helper()
	files, c, err := exportDump(d)
	if err != nil {
		t.Fatal(err)
	}
	return files, c
}

func write(t *testing.T, out string, files fileSet, overwrite bool) []string {
	t.Helper()
	leftover, err := writeExport(out, files, overwrite)
	if err != nil {
		t.Fatal(err)
	}
	return leftover
}

func written(t *testing.T) (string, fileSet) {
	t.Helper()
	out := t.TempDir()
	files, _ := exported(t, load(t))
	write(t, out, files, false)
	return out, files
}

func loadContext(t *testing.T, dir string) repo.Context {
	t.Helper()
	ctx, err := repo.Load(dir)
	if err != nil {
		t.Fatal(err)
	}
	return ctx
}

func findApp(t *testing.T, out, name string) repo.LoadedApp {
	t.Helper()
	for _, a := range loadContext(t, out).Apps {
		if a.Name == name {
			return a
		}
	}
	t.Fatalf("no app %s", name)
	return repo.LoadedApp{}
}

func linkOfType(t *testing.T, app repo.LoadedApp, kind string) repo.Link {
	t.Helper()
	for _, l := range app.Links {
		if l.Type == kind {
			return l
		}
	}
	t.Fatalf("no %s link", kind)
	return repo.Link{}
}

func asJSON(t *testing.T, v any) string {
	t.Helper()
	out, err := json.Marshal(v)
	if err != nil {
		t.Fatal(err)
	}
	return string(out)
}

func expect(t *testing.T, got any, want string) {
	t.Helper()
	if actual := asJSON(t, got); actual != want {
		t.Errorf("got %s, want %s", actual, want)
	}
}

func all(files fileSet) string { return strings.Join(slices.Collect(maps.Values(files.content)), "\n") }

func byID(records []map[string]any, id string) map[string]any {
	for _, r := range records {
		if r["id"] == id {
			return r
		}
	}
	panic("no record " + id)
}

func readText(t *testing.T, file string) string {
	t.Helper()
	out, err := os.ReadFile(file)
	if err != nil {
		t.Fatal(err)
	}
	return string(out)
}

func TestEveryRecordAccounted(t *testing.T) {
	d := load(t)
	files, c := exported(t, d)
	everything := all(files)
	live := 0
	for _, r := range append(slices.Clone(d.nodes), d.edges...) {
		if r["tombstoned"] != true {
			live++
			if !strings.Contains(everything, r["id"].(string)) {
				t.Errorf("%s is nowhere", r["id"])
			}
		}
	}
	value, err := repo.ParseYAML(files.content["unmapped.yml"], "unmapped")
	if err != nil {
		t.Fatal(err)
	}
	ids := func(key string) (out []any) {
		for _, r := range value.(map[string]any)[key].([]any) {
			out = append(out, r.(map[string]any)["id"])
		}
		return out
	}
	expect(t, ids("nodes"), `["mystery:1"]`)
	expect(t, ids("edges"), `["e14","e15"]`)
	if c.Written+c.Unmapped != live || c.Tombstoned != 2 {
		t.Errorf("counts %+v, live %d", c, live)
	}
	if strings.Contains(everything, "gone-app") || strings.Contains(everything, "e16") {
		t.Error("tombstoned records are present")
	}
}

func TestAppsCarryRepoAndDeployment(t *testing.T) {
	out, _ := written(t)
	orders := findApp(t, out, "orders")
	expect(t, []any{orders.Repo, orders.Aliases, orders.Owners}, `["shop",["order-service"],["checkout-team"]]`)
	if len(orders.Deployments) != 1 || orders.Deployments[0]["name"] != "orders" {
		t.Errorf("deployments %v", orders.Deployments)
	}
	expect(t, orders.Docs, `[{"title":"Runbook","path":"docs/runbook.md"},{"title":"README"}]`)
	var connections [][]string
	for _, c := range orders.Connections {
		connections = append(connections, []string{c.Role, c.Use, c.On, c.By})
	}
	expect(t, connections, `[["logs","loki","","agent"],["logs","loki","repository","scanner"],["alerts","pager","deployment:orders","person"]]`)
	expect(t, orders.Connections[2].Info, `"page the on-call"`)
	if !regexp.MustCompile(`(?s)language: python.*How to restart`).MatchString(orders.Body) {
		t.Errorf("body %s", orders.Body)
	}
	expect(t, loadContext(t, out).Workspace.Repos["shop"].Path, `"/src/shop"`)
	expect(t, linkOfType(t, orders, "depends_on").Evidence, `[{"repo":"shop","path":"app.py","line":11}]`)
}

// The edge's `connection_info` property is kept only when something else became the connection's info.
func TestConnectionInfoIsNotRepeated(t *testing.T) {
	files, _ := exported(t, load(t))
	if strings.Contains(files.content["apps/orders.md"], "legacy_props") {
		t.Error("info repeated in legacy_props")
	}
	d := load(t)
	byID(d.edges, "e08")["connection_info"] = "ring the bell"
	files, _ = exported(t, d)
	if !regexp.MustCompile(`legacy_props:\s*\n\s*connection_info: page the on-call`).MatchString(files.content["apps/orders.md"]) {
		t.Error(files.content["apps/orders.md"])
	}
}

func TestCalledByReverses(t *testing.T) {
	out, _ := written(t)
	links := findApp(t, out, "x").Links
	if len(links) != 1 || links[0].To != "orders" || links[0].Type != "calls" {
		t.Errorf("links %+v", links)
	}
}

func TestInterfaceJoinsSenderToReceiver(t *testing.T) {
	out, _ := written(t)
	link := linkOfType(t, findApp(t, out, "orders"), "sends")
	expect(t, []any{link.To, link.Via, link.By, link.Confidence}, `["payments","POST /v1/charges","agent",0.7]`)
	expect(t, link.Evidence, `[{"repo":"shop","path":"pay.py","line":4}]`)
}

func TestTaskNodeBecomesTaskFile(t *testing.T) {
	out, files := written(t)
	if !regexp.MustCompile(`(?s)id: task:T-1.*- payments`).MatchString(files.content["tasks/add-idempotency-keys.md"]) {
		t.Error(files.content["tasks/add-idempotency-keys.md"])
	}
	expect(t, loadContext(t, out).Notes[0].Title, `"Add idempotency keys"`)
}

func TestHostileNameStaysInside(t *testing.T) {
	d := load(t)
	for i, n := range d.nodes {
		n["name"] = []string{"../x", "/etc/passwd", "..", "a/../../b"}[i%4]
	}
	files, _ := exported(t, d)
	for _, name := range files.names {
		if path.Clean(name) != name || !filepath.IsLocal(name) {
			t.Error(name)
		}
	}
}

func TestSlugCollision(t *testing.T) {
	files, _ := exported(t, load(t))
	for _, name := range []string{"apps/web-app.md", "apps/web-app-2.md"} {
		if _, ok := files.content[name]; !ok {
			t.Error("no", name)
		}
	}
}

func TestSecretRedacted(t *testing.T) {
	files, c := exported(t, load(t))
	secrets := regexp.MustCompile(`ghp_|hunter22|s3cretpw|pa55word`)
	for name, content := range files.content {
		if secrets.MatchString(content) {
			t.Error(name, content)
		}
	}
	if c.Redacted < 5 || !strings.Contains(files.content["apps/orders.md"], "env:ORDERS_TOKEN") {
		t.Errorf("redacted %d", c.Redacted)
	}
}

func TestOutputLoadsCleanAndIsStable(t *testing.T) {
	out, files := written(t)
	expect(t, loadContext(t, out).Problems, `[]`)
	shuffled := load(t)
	slices.Reverse(shuffled.nodes)
	slices.Reverse(shuffled.edges)
	again, _ := exported(t, shuffled)
	if !maps.Equal(again.content, files.content) {
		t.Error("a second export differs")
	}
}

func TestRefusesOverwrite(t *testing.T) {
	out, files := written(t)
	orders := filepath.Join(out, "apps/orders.md")
	if err := os.WriteFile(orders, []byte("mine"), 0o600); err != nil {
		t.Fatal(err)
	}
	if _, err := writeExport(out, files, false); err == nil || !strings.Contains(err.Error(), "--force") {
		t.Errorf("error %v", err)
	}
	if readText(t, orders) != "mine" {
		t.Error("overwritten")
	}
	write(t, out, files, true)
	if readText(t, orders) == "mine" {
		t.Error("not overwritten with --force")
	}
}

func TestBrokenDumpRefusedWithoutQuoting(t *testing.T) {
	out := t.TempDir()
	input := filepath.Join(out, "dump.json")
	if err := os.WriteFile(input, []byte(`{"token": hunter22`), 0o600); err != nil {
		t.Fatal(err)
	}
	_, err := Run(filepath.Join(out, "ctx"), input, "", false)
	if err == nil || strings.Contains(err.Error(), "hunter22") {
		t.Errorf("error %v", err)
	}
	if _, err := os.Stat(filepath.Join(out, "ctx")); !os.IsNotExist(err) {
		t.Error("output directory created")
	}
}

const plantedSecret, goneMarker = "ghp_PLANTED0123456789abcdefghij", "tombstoned-marker-value"

// plant puts a secret in every field of the live records, and a marker in the deleted ones.
func plant(records []map[string]any) {
	for _, r := range records {
		if r["tombstoned"] == true {
			r["props"] = map[string]any{"note": goneMarker}
			continue
		}
		props := r["props"].(map[string]any)
		props["note"] = "see " + plantedSecret
		props["nested"] = []any{map[string]any{"client_secret": "pa55word-plain"}}
		props["url"] = "postgres://svc:pa55word@db.example.com/x"
		r["source"] = r["source"].(string) + " " + plantedSecret
		if name, ok := r["name"].(string); ok {
			r["name"] = name + " " + plantedSecret
		}
		if _, ok := r["connection_info"]; ok {
			r["connection_info"] = "API_KEY=pa55word " + plantedSecret
		}
	}
}

func writePlantedDump(t *testing.T, file string) {
	t.Helper()
	d := load(t)
	plant(d.nodes)
	plant(d.edges)
	text := asJSON(t, map[string]any{"nodes": d.nodes, "edges": d.edges, "edge_types": d.edgeTypes})
	if err := os.WriteFile(file, []byte(text), 0o600); err != nil {
		t.Fatal(err)
	}
}

func readTree(t *testing.T, dir string) map[string]string {
	t.Helper()
	files := map[string]string{}
	err := filepath.WalkDir(dir, func(file string, entry fs.DirEntry, err error) error {
		if err == nil && !entry.IsDir() {
			files[strings.TrimPrefix(file, dir)] = readText(t, file)
		}
		return err
	})
	if err != nil {
		t.Fatal(err)
	}
	return files
}

// runExport returns what would be printed, and the files written.
func runExport(t *testing.T, target, input string) (string, map[string]string) {
	t.Helper()
	printed, err := Run(target, input, "", false)
	if err != nil {
		t.Fatal(err)
	}
	return asJSON(t, printed), readTree(t, target)
}

func TestPlantedSecretReachesNothing(t *testing.T) {
	out := t.TempDir()
	input := filepath.Join(out, "dump.json")
	writePlantedDump(t, input)
	printed, files := runExport(t, filepath.Join(out, "one"), input)
	ctx := loadContext(t, filepath.Join(out, "one"))
	everything := printed + asJSON(t, ctx.Apps) + asJSON(t, ctx.Notes) +
		strings.Join(slices.Collect(maps.Keys(files)), "\n") + strings.Join(slices.Collect(maps.Values(files)), "\n")
	if regexp.MustCompile(`(?i)ghp_PLANTED|pa55word`).MatchString(everything) || strings.Contains(everything, goneMarker) {
		t.Error("a secret or a tombstoned value got out")
	}
	if _, again := runExport(t, filepath.Join(out, "two"), input); !maps.Equal(again, files) {
		t.Error("not byte-identical")
	}
}

func TestTombstonedRecordsAbsentDespiteLiveEdges(t *testing.T) {
	d := load(t)
	for _, id := range []string{"repository:shop", "connector:loki", "party:team", "document:runbook"} {
		byID(d.nodes, id)["tombstoned"] = true
	}
	files, c := exported(t, d)
	if regexp.MustCompile(`/src/shop|Loki|Checkout Team|checkout-team|How to restart`).MatchString(all(files)) {
		t.Error("tombstoned record present")
	}
	expect(t, c.Tombstoned, `6`)
}

// secretForms is text holding a secret, and a pattern for the part that must not survive.
var secretForms = [][2]string{
	{`password="correct horse battery"`, "horse|battery"},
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
}

var harmlessForms = []string{
	"http://orders:8000/users/@me", "see basic authentication", "API_TOKEN=env:ORDERS_TOKEN",
	"Authorization: Bearer env:TOKEN", "git@github.com:team/shop.git",
}

func TestRedactionTakesTheWholeSecret(t *testing.T) {
	for _, form := range secretForms {
		if regexp.MustCompile(form[1]).MatchString(shared.Redact(form[0])) {
			t.Error(form[0])
		}
	}
	for _, text := range harmlessForms {
		if got := shared.Redact(text); got != text {
			t.Errorf("%q became %q", text, got)
		}
	}
}

func TestValueNamedSecretBySibling(t *testing.T) {
	d := load(t)
	byID(d.nodes, "application:orders")["props"].(map[string]any)["env"] =
		[]any{map[string]any{"name": "DB_PASSWORD", "value": "Zq9xx"}}
	files, _ := exported(t, d)
	if strings.Contains(all(files), "Zq9xx") {
		t.Error("secret written")
	}
}

func TestOnlyTheInitScaffoldIsReplacedWithoutForce(t *testing.T) {
	out := t.TempDir()
	files, _ := exported(t, load(t))
	for i, name := range []string{"workspace.yml", "unmapped.yml", "tasks/add-idempotency-keys.md"} {
		dir := filepath.Join(out, string(rune('0'+i)))
		file := filepath.Join(dir, name)
		if err := os.MkdirAll(filepath.Dir(file), 0o700); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(file, []byte("mine"), 0o600); err != nil {
			t.Fatal(err)
		}
		if _, err := writeExport(dir, files, false); err == nil || !strings.Contains(err.Error(), "--force") {
			t.Errorf("%s: %v", name, err)
		}
		if readText(t, file) != "mine" {
			t.Error(name, "overwritten")
		}
		if _, err := os.Stat(filepath.Join(dir, "apps")); !os.IsNotExist(err) {
			t.Error(name, "apps written")
		}
	}
	workspace := filepath.Join(out, "workspace.yml")
	if err := os.WriteFile(workspace, []byte(repo.EmptyWorkspace), 0o600); err != nil {
		t.Fatal(err)
	}
	write(t, out, files, false)
	if !strings.Contains(readText(t, workspace), "shop") {
		t.Error("scaffold kept")
	}
}

func TestForcedReExportNamesAndKeepsLeftovers(t *testing.T) {
	out, _ := written(t)
	d := load(t)
	byID(d.nodes, "application:payments")["tombstoned"] = true
	files, _ := exported(t, d)
	expect(t, write(t, out, files, true), `["apps/payments.md"]`)
	if _, err := os.Stat(filepath.Join(out, "apps/payments.md")); err != nil {
		t.Error(err)
	}
}

func TestTwinsKeepTheirOwnDetails(t *testing.T) {
	d := load(t)
	byID(d.nodes, "document:runbook")["props"] = map[string]any{"title": "README", "kind": "runbook-kind"}
	byID(d.nodes, "document:readme")["props"] = map[string]any{"kind": "readme-kind"}
	byID(d.edges, "e11")["props"].(map[string]any)["note"] = "sender-note"
	byID(d.edges, "e12")["props"] = map[string]any{"note": "receiver-note"}
	byID(d.nodes, "connector:loki")["props"].(map[string]any)["name"] = "other-name"
	files, _ := exported(t, d)
	for _, kept := range []string{"runbook-kind", "readme-kind", "sender-note", "receiver-note"} {
		if !strings.Contains(files.content["apps/orders.md"], kept) {
			t.Error(kept)
		}
	}
	if !strings.Contains(files.content["workspace.yml"], "legacy_name: other-name") {
		t.Error(files.content["workspace.yml"])
	}
}

func TestOnlyPathAndLineBecomesEvidence(t *testing.T) {
	out := t.TempDir()
	d := load(t)
	odd := []string{"http://orders:8000", "app.py:11:5", "see app.py:3", "app.py:0"}
	byID(d.edges, "e09")["props"].(map[string]any)["evidence"] = []any{odd[0], odd[1], odd[2], odd[3]}
	files, _ := exported(t, d)
	write(t, out, files, false)
	expect(t, linkOfType(t, findApp(t, out, "orders"), "depends_on").Evidence, `[]`)
	for _, text := range odd {
		if !strings.Contains(readText(t, filepath.Join(out, "apps/orders.md")), text) {
			t.Error(text)
		}
	}
}

func TestOwnershipKeepsWhoSaidIt(t *testing.T) {
	d := load(t)
	edge := byID(d.edges, "e03")
	edge["source"], edge["confidence"] = "scanner:docs", 0.4
	files, _ := exported(t, d)
	if !regexp.MustCompile(`e03:\s*\n\s*source: scanner:docs\s*\n\s*confidence: 0\.4`).MatchString(files.content["apps/orders.md"]) {
		t.Error(files.content["apps/orders.md"])
	}
}

// Free text from the old graph must read back exactly, however it looks to YAML.
func TestAwkwardStringsReadBack(t *testing.T) {
	awkward := []any{
		"", "null", "true", "1e3", "0x1F", "2024-01-01", "<<", "- x", "a: b #c", " lead", "\tx\ny", "  x\ny\n",
		"\nx", "a\r\nb", "a \nb \n\n", "x\u2028y\nz", strings.Repeat("long words ", 30), "é\x00\x1b",
	}
	yml, err := toYAML(map[string]any{"v": awkward})
	if err != nil {
		t.Fatal(err)
	}
	value, err := repo.ParseYAML(yml, "v")
	if err != nil {
		t.Fatal(err, yml)
	}
	expect(t, value.(map[string]any)["v"], asJSON(t, awkward))
}
