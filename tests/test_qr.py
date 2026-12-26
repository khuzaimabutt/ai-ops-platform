"""The code for the phone's camera, compared with the same codes made by another program (qrcode-terminal), for all eight masks and every size."""
import hashlib

import pytest

from aiops.qr import rows

OTHER = {  # text: the first 16 letters of the fingerprint of its eight codes
    "hi": "8295452453aaf783",
    "http://192.168.100.123:8131/pair#AbCdEfGhIjKlMnOpQrStUv": "6259e7d2efee5028",
    "http://10.0.0.7:8131/pair#0123456789_-abcdefghi": "5ce2803083814487",
    "x" * 14: "146aa90cbb341c69",
    "y" * 26: "5902bab780fd1bb2",
    "z" * 42: "5fc8b6931639ed46",
    "a" * 62: "51164587bc0ab0eb",
    "b" * 84: "7ebb9a256ebaf1c9",
    "c" * 106: "dd97f14b2b3331bc",
    "Zoë naïve": "fb2175045fd76e3c",
}


@pytest.mark.parametrize("text", OTHER)
def test_the_codes_are_the_same_as_another_programs(text):
    eight = [rows(text, mask) for mask in range(8)]
    assert hashlib.sha256("\n".join("".join(c) for c in eight).encode()).hexdigest()[:16] == OTHER[text]
    assert rows(text) in eight and all(len(line) == len(eight[0]) for line in eight[0])


def test_a_text_that_does_not_fit_is_refused():
    with pytest.raises(ValueError):
        rows("a" * 107)
