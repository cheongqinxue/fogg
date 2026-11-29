"""Layout sync service (integration with Postgres)."""

from __future__ import annotations


import pytest
from backend.database import init_database, shutdown_database
from layout import (
    LayoutDocument,
    LayoutSyncRequest,
    ProposedDelta,
    get_or_create_user_layout,
    sync_layout,
)


class TestLayoutSync:
    @pytest.mark.integration
    @pytest.mark.asyncio
    async def test_proposed_delta_increments_revision(
        self, isolated_storage_account, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        await init_database()
        try:
            row = await get_or_create_user_layout()
            assert row.revision == 0

            response = await sync_layout(
                LayoutSyncRequest(
                    client_revision=0,
                    proposed_delta=ProposedDelta(
                        op="map.set_viewport",
                        source="user",
                        payload={
                            "center": {"lat": 35.68, "lng": 139.76},
                            "zoom": 10,
                        },
                    ),
                ),
            )
            assert response.accepted is True
            assert response.revision == 1
            assert response.layout["map"]["viewport"]["center"]["lat"] == 35.68

            stale = await sync_layout(
                LayoutSyncRequest(
                    client_revision=0,
                    proposed_delta=ProposedDelta(
                        op="map.set_viewport",
                        source="user",
                        payload={"center": {"lat": 0, "lng": 0}, "zoom": 1},
                    ),
                ),
            )
            assert stale.accepted is False
            assert stale.reject_reason == "stale_revision"
        finally:
            await shutdown_database()

    @pytest.mark.integration
    @pytest.mark.asyncio
    async def test_pending_deltas_rejected(self, isolated_storage_account) -> None:
        """Non-empty pending_deltas is not supported yet."""
        await init_database()
        try:
            await get_or_create_user_layout()
            result = await sync_layout(
                LayoutSyncRequest(
                    client_revision=0,
                    sync_mode="full",
                    layout=LayoutDocument.default_singapore().to_storage_dict(),
                    pending_deltas=[{"op": "map.set_viewport"}],
                ),
            )
            assert result.accepted is False
            assert result.reject_reason == "pending_deltas_not_supported"
        finally:
            await shutdown_database()
