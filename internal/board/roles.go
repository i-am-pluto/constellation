package board

// Changing the roles. Connections using a renamed or removed role move with the change.

import (
	"fmt"
	"os"
	"path/filepath"
	"slices"
	"strings"

	"constellation/internal/index"
	"constellation/internal/repo"
	"constellation/internal/shared"
)

type RoleUse struct {
	Name        string              `json:"name"`
	Description string              `json:"description,omitempty"`
	Skills      []repo.LocatedEntry `json:"skills"`
	UsedBy      []string            `json:"used_by"`
	Agents      []repo.LocatedEntry `json:"agents,omitempty"`
	Plugins     []repo.LocatedEntry `json:"plugins,omitempty"`
}

type RoleList struct {
	Roles []RoleUse `json:"roles"`
}

type RoleChange struct {
	Roles []repo.Role `json:"roles"`
	Moved []string    `json:"moved,omitzero"`
}

type appRoles struct {
	file, app string
	roles     []string
}

// readAppRoles leaves unreadable app files alone; `cstl check` reports them.
func readAppRoles(dir string) ([]appRoles, error) {
	files, err := repo.ListContextMarkdown(dir, repo.AppsDir)
	var out []appRoles
	for _, file := range files {
		text, readErr := os.ReadFile(filepath.Join(dir, file))
		if readErr != nil {
			continue
		}
		app, parseErr := repo.ParseApp(file, string(text))
		if parseErr != nil {
			continue
		}
		a := appRoles{file: file, app: app.Name}
		for _, c := range app.Connections {
			a.roles = append(a.roles, c.Role)
		}
		out = append(out, a)
	}
	return out, err
}

func appsUsing(dir, role string) ([]appRoles, error) {
	apps, err := readAppRoles(dir)
	return slices.DeleteFunc(apps, func(a appRoles) bool { return !slices.Contains(a.roles, role) }), err
}

func appNamesOf(apps []appRoles) []string {
	names := []string{}
	for _, a := range apps {
		names = append(names, a.app)
	}
	return names
}

func replaceRole(dir string, apps []appRoles, from, to string) error {
	for _, a := range apps {
		path := filepath.Join(dir, a.file)
		text, err := os.ReadFile(path)
		if err != nil {
			return err
		}
		if err := shared.WriteFileAtomically(path, repo.ReplaceConnectionRole(string(text), from, to)); err != nil {
			return err
		}
	}
	return nil
}

func readRoles(dir string) ([]repo.Role, error) {
	ws, err := repo.ReadWorkspace(dir)
	if err != nil {
		return nil, err
	}
	return repo.ConnectionRoles(ws), nil
}

func roleAt(roles []repo.Role, name string) (int, error) {
	i := slices.IndexFunc(roles, func(r repo.Role) bool { return r.Name == name })
	if i < 0 {
		return i, fmt.Errorf("no role %q. Run: %s roles", name, shared.CLIName)
	}
	return i, nil
}

func assertNewRole(roles []repo.Role, name string) error {
	if err := repo.AssertEntryName(name, "role name"); err != nil {
		return err
	}
	if slices.ContainsFunc(roles, func(r repo.Role) bool { return r.Name == name }) {
		return fmt.Errorf("role %q already exists", name)
	}
	return nil
}

// roleEntry writes a role that says nothing beyond its name as the name.
func roleEntry(r repo.Role) any {
	if r.Description == "" && len(r.Skills)+len(r.Agents)+len(r.Plugins) == 0 {
		return r.Name
	}
	return struct {
		Name             string `yaml:"name"`
		Description      string `yaml:"description,omitempty"`
		repo.Attachments `yaml:",inline"`
	}{r.Name, r.Description, r.Attachments}
}

// editRoles reads the roles, lets change edit them and writes them back, one writer at a time.
func editRoles(x *index.Index, change func([]repo.Role) (RoleChange, error)) (out RoleChange, err error) {
	err = x.Transaction(func() error {
		roles, err := readRoles(x.ContextDir)
		if err != nil {
			return err
		}
		if out, err = change(roles); err != nil {
			return err
		}
		items := make([]any, len(out.Roles))
		for i, r := range out.Roles {
			items[i] = roleEntry(r)
		}
		return writeList(x.ContextDir, "roles", items)
	})
	return out, err
}

// Roles is every role, where what it lists is, and the apps that have a connection for it.
func Roles(x *index.Index) (RoleList, error) {
	out := RoleList{[]RoleUse{}}
	apps, err := readAppRoles(x.ContextDir)
	if err != nil {
		return out, err
	}
	roles, err := readRoles(x.ContextDir)
	if err != nil {
		return out, err
	}
	for _, r := range roles {
		use := RoleUse{Name: r.Name, Description: r.Description, Skills: []repo.LocatedEntry{}, UsedBy: []string{}}
		for _, a := range apps {
			if slices.Contains(a.roles, r.Name) {
				use.UsedBy = append(use.UsedBy, a.app)
			}
		}
		for _, kind := range repo.Kinds {
			var located []repo.LocatedEntry
			for _, e := range *r.List(kind) {
				located = append(located, repo.LocateEntry(x.ContextDir, kind, e))
			}
			switch {
			case kind == "skill":
				use.Skills = append(use.Skills, located...)
			case kind == "agent":
				use.Agents = located
			default:
				use.Plugins = located
			}
		}
		out.Roles = append(out.Roles, use)
	}
	return out, nil
}

func AddRole(x *index.Index, name, description string) (RoleChange, error) {
	return editRoles(x, func(roles []repo.Role) (RoleChange, error) {
		if err := assertNewRole(roles, name); err != nil {
			return RoleChange{}, err
		}
		added := repo.Role{Name: name, Description: description, Attachments: repo.Attachments{Skills: []repo.Entry{}}}
		return RoleChange{Roles: append(roles, added)}, nil
	})
}

// DescribeRole: an empty description removes it.
func DescribeRole(x *index.Index, name, description string) (RoleChange, error) {
	return editRoles(x, func(roles []repo.Role) (RoleChange, error) {
		at, err := roleAt(roles, name)
		if err != nil {
			return RoleChange{}, err
		}
		roles[at].Description = description
		return RoleChange{Roles: roles}, nil
	})
}

func RenameRole(x *index.Index, from, to string) (RoleChange, error) {
	return editRoles(x, func(roles []repo.Role) (RoleChange, error) {
		at, err := roleAt(roles, from)
		if err != nil {
			return RoleChange{}, err
		}
		if err := assertNewRole(roles, to); err != nil {
			return RoleChange{}, err
		}
		apps, err := appsUsing(x.ContextDir, from)
		if err != nil {
			return RoleChange{}, err
		}
		if err := replaceRole(x.ContextDir, apps, from, to); err != nil {
			return RoleChange{}, err
		}
		roles[at].Name = to
		return RoleChange{roles, appNamesOf(apps)}, nil
	})
}

// RemoveRole: a role that apps still use needs `to`, the role their connections take.
func RemoveRole(x *index.Index, name string, to *string) (RoleChange, error) {
	return editRoles(x, func(roles []repo.Role) (RoleChange, error) {
		at, err := roleAt(roles, name)
		if err != nil {
			return RoleChange{}, err
		}
		remaining := slices.Delete(slices.Clone(roles), at, at+1)
		apps, err := appsUsing(x.ContextDir, name)
		if err != nil {
			return RoleChange{}, err
		}
		moved := appNamesOf(apps)
		if to != nil {
			if _, err := roleAt(remaining, *to); err != nil {
				return RoleChange{}, err
			}
			if err := replaceRole(x.ContextDir, apps, name, *to); err != nil {
				return RoleChange{}, err
			}
		} else if len(moved) > 0 {
			return RoleChange{}, fmt.Errorf("role %s is used by %s; add --to <role>", name, strings.Join(moved, ", "))
		}
		return RoleChange{remaining, moved}, nil
	})
}

func expectedFile(kind, name string) string {
	switch kind {
	case "skill":
		return filepath.Join(repo.SkillsDir, name, repo.SkillFile)
	case "agent":
		return filepath.Join(repo.AgentsDir, name+repo.MarkdownExt)
	}
	return filepath.Join(repo.PluginsDir, name)
}

// Attach: attaching the same item for the same job again replaces its `when`.
func Attach(x *index.Index, name, kind, item, job, when string) (RoleChange, error) {
	if repo.FindItem(x.ContextDir, kind, item) == nil {
		return RoleChange{}, fmt.Errorf("no %s %q; write %s", kind, item, filepath.Join(x.ContextDir, expectedFile(kind, item)))
	}
	return editRoles(x, func(roles []repo.Role) (RoleChange, error) {
		at, err := roleAt(roles, name)
		if err != nil {
			return RoleChange{}, err
		}
		list := roles[at].List(kind)
		*list = append(slices.DeleteFunc(slices.Clone(*list), func(e repo.Entry) bool { return e.Name(kind) == item && e.Do == job }),
			repo.NewEntry(kind, job, item, when))
		return RoleChange{Roles: roles}, nil
	})
}

// Detach removes the item from a role; without job, every entry of the item goes.
func Detach(x *index.Index, name, kind, item string, job *string) (RoleChange, error) {
	return editRoles(x, func(roles []repo.Role) (RoleChange, error) {
		at, err := roleAt(roles, name)
		if err != nil {
			return RoleChange{}, err
		}
		list := roles[at].List(kind)
		kept := slices.DeleteFunc(slices.Clone(*list), func(e repo.Entry) bool {
			return e.Name(kind) == item && (job == nil || e.Do == *job)
		})
		if len(kept) == len(*list) {
			return RoleChange{}, fmt.Errorf("role %s has no %s %q", name, kind, item)
		}
		*list = kept
		// Only `skills` is kept when empty.
		if len(kept) == 0 && kind != "skill" {
			*list = nil
		}
		return RoleChange{Roles: roles}, nil
	})
}
