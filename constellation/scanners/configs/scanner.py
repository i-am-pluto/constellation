"""Registry entry point: each config kind is its own scanner and can be removed independently."""

from __future__ import annotations

from constellation.scanners.configs.ci import GitHubActionsScanner, GitLabCIScanner
from constellation.scanners.configs.compose import ComposeScanner
from constellation.scanners.configs.deps import DependencyScanner
from constellation.scanners.configs.dockerfile import DockerfileScanner
from constellation.scanners.configs.terraform import TerraformScanner


def scanners():
    return [DockerfileScanner(), ComposeScanner(), GitLabCIScanner(), GitHubActionsScanner(),
            TerraformScanner(), DependencyScanner()]
