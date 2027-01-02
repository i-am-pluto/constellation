package board

type appRoles struct {
	file, app string
	roles     []string
	// excused is the roles the app gives a `not_applicable` reason for.
	excused []string
}
