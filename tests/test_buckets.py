from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from src.buckets import provision


def test_private_buckets():
    storage = Mock()
    storage.list_buckets.return_value = []
    provision(storage)
    assert storage.create_bucket.call_count == 2
    for name in ("antt-images", "antt-documents"):
        storage.create_bucket.assert_any_call(name, options={"public": False})


@pytest.mark.parametrize("public", [True, False])
def test_existing(public):
    storage = Mock()
    storage.list_buckets.return_value = [
        SimpleNamespace(id="antt-images", public=public),
        SimpleNamespace(id="antt-documents", public=False)]
    if public:
        with pytest.raises(ValueError):
            provision(storage)
    else:
        provision(storage)
    storage.create_bucket.assert_not_called()
