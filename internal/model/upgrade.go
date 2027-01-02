package model

// UpgradeResult answers `cstl upgrade`: what runs, what is released, and for which coding agents.
type UpgradeResult struct {
	Current string   `json:"current"`
	Latest  string   `json:"latest"`
	Newer   bool     `json:"newer"`
	Status  string   `json:"status"`
	For     []string `json:"for,omitempty"`
}
