from dataclasses import dataclass
from typing import Protocol, Iterable


@dataclass(frozen=True)
class AuthorizedSource:
    streamer_id: str
    permission_id: str
    platform: str
    external_id: str
    source_url: str


class SourceProvider(Protocol):
    """Future providers must use authorized APIs and respect platform access limits."""
    def discover(self, streamer_id: str) -> Iterable[AuthorizedSource]: ...


class CredentialStore(Protocol):
    """Reference names only in SQLite; secrets belong in Windows Credential Manager."""
    def read(self, reference: str) -> str | None: ...
    def write(self, reference: str, secret: str) -> None: ...
    def delete(self, reference: str) -> None: ...


class WindowsCredentialStore:
    """Explicit fail-closed adapter boundary. Native storage is not wired in Step 1."""
    def read(self, reference: str) -> str | None:
        raise NotImplementedError('Windows Credential Manager adapter is reserved for authorized integrations')

    def write(self, reference: str, secret: str) -> None:
        raise NotImplementedError('No credentials are accepted in Step 1')

    def delete(self, reference: str) -> None:
        raise NotImplementedError('Windows Credential Manager adapter is not configured')
