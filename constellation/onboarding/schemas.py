"""Request bodies that start an onboarding."""

from __future__ import annotations

from pydantic import BaseModel, Field, model_validator


class OnboardRequest(BaseModel):
    name: str = Field(min_length=1, max_length=80, pattern=r"^[A-Za-z0-9][A-Za-z0-9._ -]*$")
    path: str | None = None
    repo_url: str | None = None
    user: str = Field(default="local", pattern=r"^[A-Za-z0-9_.@-]+$")

    @model_validator(mode="after")
    def _one_source(self) -> "OnboardRequest":
        if bool(self.path) == bool(self.repo_url):
            raise ValueError("give exactly one of path or repo_url")
        return self


class SessionRequest(BaseModel):
    name: str = Field(min_length=1, max_length=80, pattern=r"^[A-Za-z0-9][A-Za-z0-9._ -]*$")
    path: str = Field(min_length=1)
    private_sources: list[str] = Field(default_factory=list)
    user: str = Field(default="local", pattern=r"^[A-Za-z0-9_.@-]+$")
