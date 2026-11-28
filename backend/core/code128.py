"""Minimal, dependency-free Code 128 B encoder used for catalog previews.

The module widths are the published Code 128 patterns. A Code 128 B symbol is:

    quiet zone | Start B | encoded characters | checksum | Stop | quiet zone

The decoder in this module is used by focused tests to read a rendered SVG back
into the exact value stored on the product or variant.
"""
from html import escape
import re

# Bar/space module widths for symbols 0-106. The final entry is the Stop pattern.
_CODE128_WIDTHS = (
    "212222", "222122", "222221", "121223", "121322", "131222", "122213",
    "122312", "132212", "221213", "221312", "231212", "112232", "122132",
    "122231", "113222", "123122", "123221", "223211", "221132", "221231",
    "213212", "223112", "312131", "311222", "321122", "321221", "312212",
    "322112", "322211", "212123", "212321", "232121", "111323", "131123",
    "131321", "112313", "132113", "132311", "211313", "231113", "231311",
    "112133", "112331", "132131", "113123", "113321", "133121", "313121",
    "211331", "231131", "213113", "213311", "213131", "311123", "311321",
    "331121", "312113", "312311", "332111", "314111", "221411", "431111",
    "111224", "111422", "121124", "121421", "141122", "141221", "112214",
    "112412", "122114", "122411", "142112", "142211", "241211", "221114",
    "413111", "241112", "134111", "111242", "121142", "121241", "114212",
    "124112", "124211", "411212", "421112", "421211", "212141", "214121",
    "412121", "111143", "111341", "131141", "114113", "114311", "411113",
    "411311", "113141", "114131", "311141", "411131", "211412", "211214",
    "211232", "2331112",
)
_START_B = 104
_STOP = 106
_QUIET_ZONE = 10


def _modules_for(value):
    widths = _CODE128_WIDTHS[value]
    modules = []
    for index, width in enumerate(widths):
        modules.extend([1 if index % 2 == 0 else 0] * int(width))
    return tuple(modules)


_START_B_MODULES = _modules_for(_START_B)
_STOP_MODULES = _modules_for(_STOP)
_VALUE_MODULES = {_modules_for(value): value for value in range(106)}


def code128_modules(value, quiet_zone=_QUIET_ZONE):
    """Return the bar/space modules for ``value`` encoded as Code 128 B."""
    text = str(value or "")
    if not text:
        raise ValueError("A barcode value is required.")
    if any(ord(character) < 32 or ord(character) > 126 for character in text):
        raise ValueError("Code 128 B supports printable ASCII characters only.")

    values = [ord(character) - 32 for character in text]
    checksum = (_START_B + sum(weight * (index + 1) for index, weight in enumerate(values))) % 103
    modules = list((0,) * quiet_zone)
    modules.extend(_START_B_MODULES)
    for symbol in values:
        modules.extend(_modules_for(symbol))
    modules.extend(_modules_for(checksum))
    modules.extend(_STOP_MODULES)
    modules.extend((0,) * quiet_zone)
    return tuple(modules)


def code128_svg(value, module_width=2, bar_height=34, quiet_zone=_QUIET_ZONE):
    """Render ``value`` as a self-contained, printable Code 128 B SVG."""
    modules = code128_modules(value, quiet_zone=quiet_zone)
    total_width = len(modules) * module_width
    svg_height = bar_height + 14
    bars = []
    index = 0
    while index < len(modules):
        if modules[index] == 0:
            index += 1
            continue
        start = index
        while index < len(modules) and modules[index] == 1:
            index += 1
        bars.append(
            f'<rect x="{start * module_width}" y="0" '
            f'width="{(index - start) * module_width}" height="{bar_height}" fill="#0b1c30"/>'
        )
    label = escape(str(value))
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{total_width}" '
        f'height="{svg_height}" viewBox="0 0 {total_width} {svg_height}" '
        f'role="img" aria-label="Code 128 barcode {label}" '
        f'data-module-width="{module_width}" shape-rendering="crispEdges">'
        f'{"".join(bars)}'
        f'<text x="{total_width / 2}" y="{bar_height + 11}" text-anchor="middle" '
        f'font-family="monospace" font-size="10" fill="#0b1c30">{label}</text>'
        f'</svg>'
    )


def decode_modules(modules):
    """Decode a Code 128 B module sequence; return ``(text, checksum_ok)``."""
    bits = list(modules)
    start = 0
    end = len(bits)
    while start < end and bits[start] == 0:
        start += 1
    while end > start and bits[end - 1] == 0:
        end -= 1
    core = tuple(bits[start:end])
    if len(core) < 11 or core[:11] != _START_B_MODULES:
        return None, False

    index = 11
    values = []
    while index < len(core):
        remaining = len(core) - index
        if remaining == len(_STOP_MODULES) and core[index:] == _STOP_MODULES:
            break
        if remaining < 11:
            return None, False
        symbol = _VALUE_MODULES.get(core[index:index + 11])
        if symbol is None:
            return None, False
        values.append(symbol)
        index += 11
    else:
        return None, False

    if not values:
        return None, False
    *payload, checksum = values
    expected = (_START_B + sum(weight * (position + 1) for position, weight in enumerate(payload))) % 103
    text = "".join(chr(value + 32) for value in payload)
    return text, checksum == expected


def decode_svg(svg):
    """Read the rendered bars of ``code128_svg`` back into its encoded value."""
    module_match = re.search(r'data-module-width="(\d+)"', svg)
    viewbox_match = re.search(r'viewBox="0 0 (\d+) \d+"', svg)
    if not module_match or not viewbox_match:
        return None, False
    module_width = int(module_match.group(1))
    total_modules = int(viewbox_match.group(1)) // module_width
    modules = [0] * total_modules
    for x, width in re.findall(r'<rect x="(\d+)" y="\d+" width="(\d+)" height="\d+"', svg):
        first = int(x) // module_width
        last = min(total_modules, (int(x) + int(width)) // module_width)
        for position in range(first, last):
            modules[position] = 1
    return decode_modules(modules)
