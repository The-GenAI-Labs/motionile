import warnings

from motionile.models import metadata


def test_every_table_sorts_without_a_foreign_key_cycle() -> None:
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        tables = metadata.sorted_tables

    assert len(tables) == len(metadata.tables)
