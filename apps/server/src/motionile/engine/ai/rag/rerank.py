from collections.abc import Callable, Hashable, Sequence


def apply_rerank[T, K: Hashable](items: Sequence[T], order: Sequence[K], *, key: Callable[[T], K]) -> list[T]:
    by_key: dict[K, T] = {}
    for item in items:
        by_key.setdefault(key(item), item)
    placed: list[T] = []
    used: set[K] = set()
    for wanted in order:
        if wanted in by_key and wanted not in used:
            used.add(wanted)
            placed.append(by_key[wanted])
    placed.extend(item for item in items if key(item) not in used)
    return placed
