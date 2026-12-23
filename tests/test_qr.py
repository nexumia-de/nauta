"""The QR code encoder: the join link's code module by module, as the
reference encoder python-qrcode 8 makes it (level M, byte mode, the same
mask), and its limits. Reading codes back with ZXing was done by hand
(docs/connect.md#checked)."""
import pytest

from nauta import qr

JOIN = """
#######.#.###.#...#######
#.....#.##.####...#.....#
#.###.#...#..####.#.###.#
#.###.#.#.####.##.#.###.#
#.###.#..####..#..#.###.#
#.....#..##..##...#.....#
#######.#.#.#.#.#.#######
........####..##.........
#.##.###.#.#.#..#.#..#.##
..###..#....##.##..#...#.
...##.#.....##....#..#...
#.#..#..#####..#########.
#.#..##...#.#.##.##.#.#.#
.##.#..##..##.#.######.##
.#.####...##.#....#.#.##.
#...##..#..#..##.####....
..##..#.###.#.#.#####.#.#
........#.#...#.#...#.#.#
#######.#.#..####.#.#..##
#.....#.####.####...#...#
#.###.#..##..##.######...
#.###.#.##......###.#####
#.###.#.#.#...#####.#.##.
#.....#....####..##.#.#..
#######.#.##...#...######
"""


def test_the_join_link_as_the_reference_encoder_draws_it():
    rows = ["".join("#" if module else "." for module in row)
            for row in qr.encode("nauta://join/ABC234")]
    assert rows == JOIN.split()


@pytest.mark.parametrize("length, side", [(14, 21), (15, 25), (26, 25), (27, 29), (42, 29)])
def test_the_smallest_version_that_fits(length, side):
    modules = qr.encode("a" * length)
    assert len(modules) == side and {len(row) for row in modules} == {side}


def test_a_text_too_long_is_refused():
    with pytest.raises(ValueError):
        qr.encode("a" * 43)
