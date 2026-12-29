package board

import (
	"fmt"
	"path/filepath"
	"slices"
	"strings"

	"constellation/internal/model"
	"constellation/internal/service/query"
	"constellation/internal/shared"
	"constellation/internal/store/repo"
)

// readAppRoles leaves unreadable app files alone; `cstl check` reports them.
func readAppRoles(dir string) ([]appRoles, error) {
	files, err := repo.ListContextMarkdown(dir, model.AppsDir)
	var out []appRoles
	for _, file := range files {
		text, readErr := repo.ReadStored(dir, file)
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
		text, err := repo.ReadStored(dir, a.file)
		if err != nil {
			return err
		}
		if err := shared.WriteFileAtomically(filepath.Join(dir, a.file), repo.ReplaceConnectionRole(string(text), from, to)); err != nil {
			return err
		}
	}
	return nil
}

func readRoles(dir string) ([]model.Role, error) {
	ws, err := repo.ReadWorkspace(dir)
	if err != nil {
		return nil, err
	}
	return repo.ConnectionRoles(ws), nil
}

func roleAt(roles []model.Role, name string) (int, error) {
	i := slices.IndexFunc(roles, func(r model.Role) bool { return r.Name == name })
	if i < 0 {
		return i, fmt.Errorf("no role %q. Run: %s roles", name, shared.CLIName)
	}
	return i, nil
}

func assertNewRole(roles []model.Role, name string) error {
	if err := repo.AssertEntryName(name, "role name"); err != nil {
		return err
	}
	if slices.ContainsFunc(roles, func(r model.Role) bool { return r.Name == name }) {
		return fmt.Errorf("role %q already exists", name)
	}
	return nil
}

// roleEntry writes a role that says nothing beyond its name as the name.
func roleEntry(r model.Role) any {
	if r.Description == "" && len(r.Skills)+len(r.Agents)+len(r.Plugins) == 0 {
		return r.Name
	}
	return struct {
		Name              string `yaml:"name"`
		Description       string `yaml:"description,omitempty"`
		model.Attachments `yaml:",inline"`
	}{r.Name, r.Description, r.Attachments}
}

// editRoles reads the roles, lets change edit them and writes them back, one writer at a time.
func editRoles(x *query.Index, change func([]model.Role) (model.RoleChange, error)) (out model.RoleChange, err error) {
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
	for i := range out.Roles {
		redactRole(&out.Roles[i])
	}
	return out, err
}

// redactRole is for the answer only, after the file is written.
func redactRole(r *model.Role) {
	r.Description = shared.Redact(r.Description)
	for _, kind := range model.Kinds {
		for i, e := range *r.List(kind) {
			(*r.List(kind))[i].When = shared.Redact(e.When)
		}
	}
}

// Roles is every role, where what it lists is, and the apps that have a connection for it.
func Roles(x *query.Index) (model.RoleList, error) {
	out := model.RoleList{Roles: []model.RoleUse{}}
	apps, err := readAppRoles(x.ContextDir)
	if err != nil {
		return out, err
	}
	roles, err := readRoles(x.ContextDir)
	if err != nil {
		return out, err
	}
	for _, r := range roles {
		use := model.RoleUse{Name: r.Name, Description: shared.Redact(r.Description), Skills: []model.LocatedEntry{}, UsedBy: []string{}}
		for _, a := range apps {
			if slices.Contains(a.roles, r.Name) {
				use.UsedBy = append(use.UsedBy, a.app)
			}
		}
		for _, kind := range model.Kinds {
			var located []model.LocatedEntry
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

func AddRole(x *query.Index, name, description string) (model.RoleChange, error) {
	return editRoles(x, func(roles []model.Role) (model.RoleChange, error) {
		if err := assertNewRole(roles, name); err != nil {
			return model.RoleChange{}, err
		}
		added := model.Role{Name: name, Description: description, Attachments: model.Attachments{Skills: []model.Entry{}}}
		return model.RoleChange{Roles: append(roles, added)}, nil
	})
}

// DescribeRole: an empty description removes it.
func DescribeRole(x *query.Index, name, description string) (model.RoleChange, error) {
	return editRoles(x, func(roles []model.Role) (model.RoleChange, error) {
		at, err := roleAt(roles, name)
		if err != nil {
			return model.RoleChange{}, err
		}
		roles[at].Description = description
		return model.RoleChange{Roles: roles}, nil
	})
}

func RenameRole(x *query.Index, from, to string) (model.RoleChange, error) {
	return editRoles(x, func(roles []model.Role) (model.RoleChange, error) {
		at, err := roleAt(roles, from)
		if err != nil {
			return model.RoleChange{}, err
		}
		if err := assertNewRole(roles, to); err != nil {
			return model.RoleChange{}, err
		}
		apps, err := appsUsing(x.ContextDir, from)
		if err != nil {
			return model.RoleChange{}, err
		}
		if err := replaceRole(x.ContextDir, apps, from, to); err != nil {
			return model.RoleChange{}, err
		}
		roles[at].Name = to
		return model.RoleChange{Roles: roles, Moved: appNamesOf(apps)}, nil
	})
}

// RemoveRole: a role that apps still use needs `to`, the role their connections take.
func RemoveRole(x *query.Index, name string, to *string) (model.RoleChange, error) {
	return editRoles(x, func(roles []model.Role) (model.RoleChange, error) {
		at, err := roleAt(roles, name)
		if err != nil {
			return model.RoleChange{}, err
		}
		remaining := slices.Delete(slices.Clone(roles), at, at+1)
		apps, err := appsUsing(x.ContextDir, name)
		if err != nil {
			return model.RoleChange{}, err
		}
		moved := appNamesOf(apps)
		if to != nil {
			if _, err := roleAt(remaining, *to); err != nil {
				return model.RoleChange{}, err
			}
			if err := replaceRole(x.ContextDir, apps, name, *to); err != nil {
				return model.RoleChange{}, err
			}
		} else if len(moved) > 0 {
			return model.RoleChange{}, fmt.Errorf("role %s is used by %s; add --to <role>", name, strings.Join(moved, ", "))
		}
		return model.RoleChange{Roles: remaining, Moved: moved}, nil
	})
}

func expectedFile(kind, name string) string {
	switch kind {
	case "skill":
		return filepath.Join(model.SkillsDir, name, model.SkillFile)
	case "agent":
		return filepath.Join(model.AgentsDir, name+model.MarkdownExt)
	}
	return filepath.Join(model.PluginsDir, name)
}

// Attach: attaching the same item for the same job again replaces its `when`.
func Attach(x *query.Index, name, kind, item, job, when string) (model.RoleChange, error) {
	if repo.FindItem(x.ContextDir, kind, item) == nil {
		return model.RoleChange{}, fmt.Errorf("no %s %q; write %s", kind, item, filepath.Join(x.ContextDir, expectedFile(kind, item)))
	}
	return editRoles(x, func(roles []model.Role) (model.RoleChange, error) {
		at, err := roleAt(roles, name)
		if err != nil {
			return model.RoleChange{}, err
		}
		list := roles[at].List(kind)
		*list = append(slices.DeleteFunc(slices.Clone(*list), func(e model.Entry) bool { return e.Name(kind) == item && e.Do == job }),
			model.NewEntry(kind, job, item, when))
		return model.RoleChange{Roles: roles}, nil
	})
}

// Detach removes the item from a role; without job, every entry of the item goes.
func Detach(x *query.Index, name, kind, item string, job *string) (model.RoleChange, error) {
	return editRoles(x, func(roles []model.Role) (model.RoleChange, error) {
		at, err := roleAt(roles, name)
		if err != nil {
			return model.RoleChange{}, err
		}
		list := roles[at].List(kind)
		kept := slices.DeleteFunc(slices.Clone(*list), func(e model.Entry) bool {
			return e.Name(kind) == item && (job == nil || e.Do == *job)
		})
		if len(kept) == len(*list) {
			return model.RoleChange{}, fmt.Errorf("role %s has no %s %q", name, kind, item)
		}
		*list = kept
		// Only `skills` is kept when empty.
		if len(kept) == 0 && kind != "skill" {
			*list = nil
		}
		return model.RoleChange{Roles: roles}, nil
	})
}
