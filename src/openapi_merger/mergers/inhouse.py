from __future__ import annotations

from openapi_merger.merger import merge_specs


class InhouseMerger:
    key = "inhouse"
    display_name = "in-house"

    def __init__(self, always_prefix_operation_ids: bool = False):
        self._always_prefix_operation_ids = always_prefix_operation_ids

    def merge(self, sources: list[tuple[str, str, dict]], title: str, version: str) -> dict:
        return merge_specs(
            sources,
            title=title,
            version=version,
            always_prefix_operation_ids=self._always_prefix_operation_ids,
        )

    @classmethod
    def is_available(cls) -> bool:
        return True
