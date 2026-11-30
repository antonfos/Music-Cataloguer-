from app.fingerprint import fingerprints_match


def test_identical_fingerprints_match():
    assert fingerprints_match([0, 1, 2, 3], [0, 1, 2, 3])


def test_small_transcode_differences_match():
    left = [0b0000, 0b1111, 0b0101, 0b1010]
    right = [0b0001, 0b1110, 0b0101, 0b1010]

    assert fingerprints_match(left, right)


def test_large_differences_do_not_match():
    left = [0, 0, 0, 0]
    right = [0xFFFFFFFF, 0xFFFFFFFF, 0xFFFFFFFF, 0xFFFFFFFF]

    assert not fingerprints_match(left, right)


def test_length_mismatch_does_not_match():
    assert not fingerprints_match([1] * 100, [1] * 50)


def test_empty_fingerprints_do_not_match():
    assert not fingerprints_match([], [1, 2, 3])
    assert not fingerprints_match([1, 2, 3], [])
