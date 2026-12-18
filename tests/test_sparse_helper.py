"""Guard for tests/sparse.py: a test file extended by extend_sparse must not occupy its logical size on disk."""

from tests.sparse import allocated_bytes, extend_sparse


def test_extend_sparse_allocates_almost_nothing(tmp_path):
    size = 64 * 1024 * 1024  # small enough that a failure costs 64 MB, not gigabytes
    path = tmp_path / "hole.bin"
    with path.open("wb") as handle:
        handle.write(b"\x00\x00\x00\x10ftypisom")
        extend_sparse(handle, size)
    assert path.stat().st_size == size
    # Right after creation the hole is unallocated. (Some Windows machines fill holes later in the background;
    # tmp_path_retention_policy = failed in pytest.ini removes the files at session end.)
    assert allocated_bytes(path) < size // 4
