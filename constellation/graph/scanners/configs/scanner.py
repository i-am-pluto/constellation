"""Registry entry point: each config kind is its own scanner and can be removed independently."""

from __future__ import annotations

from constellation.graph.scanners.configs.ci import GitHubActionsScanner, GitLabCIScanner
from constellation.graph.scanners.configs.compose import ComposeScanner
from constellation.graph.scanners.configs.deps import DependencyScanner
from constellation.graph.scanners.configs.dockerfile import DockerfileScanner
from constellation.graph.scanners.configs.terraform import TerraformScanner


def scanners():
    return [DockerfileScanner(), ComposeScanner(), GitLabCIScanner(), GitHubActionsScanner(),
            TerraformScanner(), DependencyScanner()]
