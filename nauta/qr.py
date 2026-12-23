"""A small QR code encoder (ISO/IEC 18004) for short links: byte mode,
error correction level M, versions 1 to 3, so up to 42 bytes and one
block of codewords (docs/connect.md#the-join-link). No GTK."""

# version: (data codewords, error correction codewords, alignment centre)
VERSIONS = {1: (16, 10, None), 2: (28, 16, 18), 3: (44, 26, 22)}
LEVEL_M = 0b00
MASKS = (
    lambda x, y: (x + y) % 2 == 0,
    lambda x, y: y % 2 == 0,
    lambda x, y: x % 3 == 0,
    lambda x, y: (x + y) % 3 == 0,
    lambda x, y: (x // 3 + y // 2) % 2 == 0,
    lambda x, y: x * y % 2 + x * y % 3 == 0,
    lambda x, y: (x * y % 2 + x * y % 3) % 2 == 0,
    lambda x, y: ((x + y) % 2 + x * y % 3) % 2 == 0,
)
# Looks like a finder pattern with its light margin: 40 penalty points.
FINDER_LIKE = ((1, 0, 1, 1, 1, 0, 1, 0, 0, 0, 0), (0, 0, 0, 0, 1, 0, 1, 1, 1, 0, 1))


def encode(text):
    """The code as rows of modules, True is dark, without the light
    margin of four modules it needs around it."""
    data = text.encode()
    version = next((v for v, (size, _, _) in VERSIONS.items()
                    if len(data) + 2 <= size), None)
    if version is None:
        raise ValueError(f"{len(data)} bytes are too many for this QR code")
    size, correction, centre = VERSIONS[version]
    words = _data_words(data, size)
    words += _correction_words(words, correction)
    drawn = [_draw(version * 4 + 17, centre, words, mask) for mask in range(len(MASKS))]
    return [[bool(module) for module in row] for row in min(drawn, key=_penalty)]


# --- codewords ---------------------------------------------------------


def _data_words(data, size):
    # Mode 0100 (bytes), the length in 8 bits, the data, the terminator
    # 0000: together whole codewords; then the two pad codewords in turn.
    number = 0b0100 << 8 | len(data)
    number = (number << 8 * len(data) | int.from_bytes(data, "big")) << 4
    words = list(number.to_bytes(len(data) + 2, "big"))
    return words + [(0xEC, 0x11)[i % 2] for i in range(size - len(words))]


def _multiply(a, b):
    """In GF(256) with the polynomial 0x11D."""
    product = 0
    while b:
        if b & 1:
            product ^= a
        a = a << 1 ^ (0x11D if a & 0x80 else 0)
        b >>= 1
    return product


def _correction_words(words, count):
    """Reed-Solomon: the remainder of the data by (x - 1)(x - 2)…"""
    generator, root = [1], 1
    for _ in range(count):
        generator = [a ^ _multiply(b, root)
                     for a, b in zip(generator + [0], [0] + generator)]
        root = _multiply(root, 2)
    rest = list(words) + [0] * count
    for i in range(len(words)):
        factor = rest[i]
        for j, term in enumerate(generator):
            rest[i + j] ^= _multiply(term, factor)
    return rest[len(words):]


# --- modules -------------------------------------------------------------


def _draw(size, centre, words, mask):
    grid = [[None] * size for _ in range(size)]
    _draw_patterns(grid, size, centre)
    _draw_format(grid, size, mask)
    _draw_words(grid, size, words, MASKS[mask])
    return grid


def _draw_patterns(grid, size, centre):
    for x0, y0 in ((3, 3), (size - 4, 3), (3, size - 4)):       # finders
        for y in range(max(0, y0 - 4), min(size, y0 + 5)):
            for x in range(max(0, x0 - 4), min(size, x0 + 5)):
                grid[y][x] = int(max(abs(x - x0), abs(y - y0)) not in (2, 4))
    if centre is not None:                                      # alignment
        for y in range(centre - 2, centre + 3):
            for x in range(centre - 2, centre + 3):
                grid[y][x] = int(max(abs(x - centre), abs(y - centre)) != 1)
    for i in range(8, size - 8):                                # timing
        grid[6][i] = grid[i][6] = int(i % 2 == 0)


def _draw_format(grid, size, mask):
    """Level and mask with their own error correction, twice."""
    value = LEVEL_M << 3 | mask
    rest = value
    for _ in range(10):
        rest = rest << 1 ^ (rest >> 9) * 0x537
    bits = (value << 10 | rest) ^ 0x5412
    # Bit 0 first: around the upper left finder ...
    places = [(8, y) for y in (0, 1, 2, 3, 4, 5, 7, 8)] \
        + [(x, 8) for x in (7, 5, 4, 3, 2, 1, 0)]
    # ... and split between the other two.
    copies = [(size - 1 - i, 8) for i in range(8)] \
        + [(8, size - 7 + i) for i in range(7)]
    for i in range(15):
        for x, y in (places[i], copies[i]):
            grid[y][x] = bits >> i & 1
    grid[size - 8][8] = 1       # always dark


def _draw_words(grid, size, words, masked):
    """In columns two wide from the right, up and down in turn; what is
    left over after the last codeword counts as 0."""
    bits = (word >> i & 1 for word in words for i in range(7, -1, -1))
    upwards = True
    for right in [*range(size - 1, 6, -2), 5, 3, 1]:        # not column 6
        for y in range(size - 1, -1, -1) if upwards else range(size):
            for x in (right, right - 1):
                if grid[y][x] is None:
                    grid[y][x] = next(bits, 0) ^ masked(x, y)
        upwards = not upwards


def _penalty(grid):
    """How hard the code is to read; the mask with the least is used."""
    size, points = len(grid), 0
    for line in [*grid, *zip(*grid)]:
        run = 0
        for i, module in enumerate(line):
            run = run + 1 if i and module == line[i - 1] else 1
            points += 3 if run == 5 else run > 5
        points += 40 * sum(tuple(line[i:i + 11]) in FINDER_LIKE
                           for i in range(size - 10))
    points += 3 * sum(
        grid[y][x] == grid[y][x + 1] == grid[y + 1][x] == grid[y + 1][x + 1]
        for y in range(size - 1) for x in range(size - 1))
    dark = sum(map(sum, grid)) * 100 / size ** 2
    return points + 10 * int(abs(dark - 50) / 5)
