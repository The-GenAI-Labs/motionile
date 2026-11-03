from uuid import UUID

from tests.fakes.publications import PublicationsWorld

from motionile.modules.publishing.models import ConnectedAccount, Publication, PublicationTarget

HOLDING_STATUSES = {"pending", "uploading", "publishing", "unknown"}


class AccountStillReferencedError(Exception):
    pass


class InMemoryUserDataStore:
    def __init__(self, world: PublicationsWorld) -> None:
        self._w = world
        self.calls: list[str] = []

    async def accounts_of(self, user_id: UUID) -> list[ConnectedAccount]:
        rows = [account for account in self._w.accounts.values() if account.user_id == user_id]
        return sorted(rows, key=lambda row: (row.created_at, row.id))

    async def publications_of(self, user_id: UUID) -> list[Publication]:
        rows = [publication for publication in self._w.publications.values() if publication.user_id == user_id]
        return sorted(rows, key=lambda row: (row.created_at, row.id))

    async def targets_of(self, user_id: UUID) -> list[PublicationTarget]:
        owned = {publication.id for publication in await self.publications_of(user_id)}
        rows = [target for target in self._w.targets.values() if target.publication_id in owned]
        return sorted(rows, key=lambda row: (row.created_at, row.id))

    async def targets_holding_credits(self, user_id: UUID) -> list[PublicationTarget]:
        return [
            target
            for target in await self.targets_of(user_id)
            if target.credits_reserved > 0 and (target.reservation_id is not None or target.status in HOLDING_STATUSES)
        ]

    async def delete_publications(self, user_id: UUID) -> None:
        self.calls.append("delete_publications")
        for publication in await self.publications_of(user_id):
            for target_id in [t.id for t in self._w.targets.values() if t.publication_id == publication.id]:
                del self._w.targets[target_id]
            del self._w.publications[publication.id]

    async def delete_accounts(self, user_id: UUID) -> None:
        self.calls.append("delete_accounts")
        for account in await self.accounts_of(user_id):
            if any(target.connected_account_id == account.id for target in self._w.targets.values()):
                raise AccountStillReferencedError(str(account.id))
            del self._w.accounts[account.id]
            self._w.credentials.pop(account.id, None)
