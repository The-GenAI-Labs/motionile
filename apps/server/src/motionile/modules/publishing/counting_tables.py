type CodePointRange = tuple[int, int]

X_NARROW_RANGES: tuple[CodePointRange, ...] = (
    (0x0000, 0x10FF),
    (0x2000, 0x200D),
    (0x2010, 0x201F),
    (0x2032, 0x2037),
)

EXTENDED_PICTOGRAPHIC_RANGES: tuple[CodePointRange, ...] = (
    (0x00A9, 0x00A9),
    (0x00AE, 0x00AE),
    (0x203C, 0x203C),
    (0x2049, 0x2049),
    (0x2122, 0x2122),
    (0x2139, 0x2139),
    (0x2194, 0x2199),
    (0x21A9, 0x21AA),
    (0x231A, 0x231B),
    (0x2328, 0x2328),
    (0x2388, 0x2388),
    (0x23CF, 0x23CF),
    (0x23E9, 0x23F3),
    (0x23F8, 0x23FA),
    (0x24C2, 0x24C2),
    (0x25AA, 0x25AB),
    (0x25B6, 0x25B6),
    (0x25C0, 0x25C0),
    (0x25FB, 0x25FE),
    (0x2600, 0x2605),
    (0x2607, 0x2612),
    (0x2614, 0x2685),
    (0x2690, 0x2705),
    (0x2708, 0x2712),
    (0x2714, 0x2714),
    (0x2716, 0x2716),
    (0x271D, 0x271D),
    (0x2721, 0x2721),
    (0x2728, 0x2728),
    (0x2733, 0x2734),
    (0x2744, 0x2744),
    (0x2747, 0x2747),
    (0x274C, 0x274C),
    (0x274E, 0x274E),
    (0x2753, 0x2755),
    (0x2757, 0x2757),
    (0x2763, 0x2767),
    (0x2795, 0x2797),
    (0x27A1, 0x27A1),
    (0x27B0, 0x27B0),
    (0x27BF, 0x27BF),
    (0x2934, 0x2935),
    (0x2B05, 0x2B07),
    (0x2B1B, 0x2B1C),
    (0x2B50, 0x2B50),
    (0x2B55, 0x2B55),
    (0x3030, 0x3030),
    (0x303D, 0x303D),
    (0x3297, 0x3297),
    (0x3299, 0x3299),
    (0x1F000, 0x1F0FF),
    (0x1F10D, 0x1F10F),
    (0x1F12F, 0x1F12F),
    (0x1F16C, 0x1F171),
    (0x1F17E, 0x1F17F),
    (0x1F18E, 0x1F18E),
    (0x1F191, 0x1F19A),
    (0x1F1AD, 0x1F1E5),
    (0x1F201, 0x1F20F),
    (0x1F21A, 0x1F21A),
    (0x1F22F, 0x1F22F),
    (0x1F232, 0x1F23A),
    (0x1F23C, 0x1F23F),
    (0x1F249, 0x1F3FA),
    (0x1F400, 0x1F53D),
    (0x1F546, 0x1F64F),
    (0x1F680, 0x1F6FF),
    (0x1F774, 0x1F77F),
    (0x1F7D5, 0x1F7FF),
    (0x1F80C, 0x1F80F),
    (0x1F848, 0x1F84F),
    (0x1F85A, 0x1F85F),
    (0x1F888, 0x1F88F),
    (0x1F8AE, 0x1F8FF),
    (0x1F90C, 0x1F93A),
    (0x1F93C, 0x1F945),
    (0x1F947, 0x1FAFF),
    (0x1FC00, 0x1FFFD),
)

HANGUL_LEADING_RANGES: tuple[CodePointRange, ...] = ((0x1100, 0x115F), (0xA960, 0xA97C))
HANGUL_VOWEL_RANGES: tuple[CodePointRange, ...] = ((0x1160, 0x11A7), (0xD7B0, 0xD7C6))
HANGUL_TRAILING_RANGES: tuple[CodePointRange, ...] = ((0x11A8, 0x11FF), (0xD7CB, 0xD7FB))
HANGUL_SYLLABLE_RANGE: CodePointRange = (0xAC00, 0xD7A3)
HANGUL_TRAILING_CYCLE = 28

PREPEND_CODE_POINTS: frozenset[int] = frozenset(
    {*range(0x0600, 0x0606), 0x06DD, 0x070F, 0x0890, 0x0891, 0x08E2, 0x110BD, 0x110CD}
)
SPACING_LETTER_CODE_POINTS: frozenset[int] = frozenset({0x0E33, 0x0EB3})

REGIONAL_INDICATOR_RANGE: CodePointRange = (0x1F1E6, 0x1F1FF)
EMOJI_MODIFIER_RANGE: CodePointRange = (0x1F3FB, 0x1F3FF)
TAG_RANGE: CodePointRange = (0xE0020, 0xE007F)

URL_PRECEDING_EXCLUDED = "A-Za-z0-9_@$#" + "".join(chr(code_point) for code_point in (0xFF20, 0xFF04, 0xFF03))
URL_PATH_EXCLUDED_RANGES: tuple[CodePointRange, ...] = (
    (0x2018, 0x201F),
    (0x3000, 0x303F),
    (0xFF00, 0xFF0F),
    (0xFF1A, 0xFF20),
)

GENERIC_TLD_PATTERN = (
    "academy|actor|aero|agency|app|arpa|asia|bar|bargains|berlin|best|bid|bike|biz|blog|blue|boutique|build|"
    "builders|buzz|cab|camera|camp|cards|careers|cat|catering|center|ceo|cheap|christmas|church|city|cleaning|"
    "clothing|cloud|club|codes|coffee|com|community|company|computer|construction|contractors|cool|coop|"
    "cruises|dating|democrat|dev|diamonds|directory|domains|edu|education|email|enterprises|equipment|estate|"
    "events|expert|exposed|farm|fish|flights|florist|foundation|futbol|gallery|gift|glass|gov|graphics|"
    "guitars|guru|holdings|holiday|house|immobilien|industries|info|institute|int|international|jobs|kaufen|"
    "kim|kitchen|kiwi|land|lighting|limo|link|london|luxury|management|mango|marketing|menu|mil|mobi|moda|"
    "monash|museum|nagoya|name|net|ninja|online|onl|org|page|partners|parts|photo|photography|photos|pics|"
    "pink|plumbing|post|pro|productions|properties|pub|qpon|recipes|red|rentals|repair|report|reviews|rich|"
    "ruhr|sexy|shiksha|shoes|singles|site|social|solar|solutions|store|supplies|supply|support|systems|"
    "tattoo|tech|technology|tel|tienda|tips|today|tokyo|tools|training|travel|uno|vacations|ventures|viajes|"
    "villas|vision|vote|voting|voto|voyage|wang|watch|wed|website|wien|wiki|works|xxx|xyz|zone"
)

COUNTRY_TLD_PATTERN = (
    "ac|ad|ae|af|ag|ai|al|am|ao|aq|ar|as|at|au|aw|ax|az|ba|bb|bd|be|bf|bg|bh|bi|bj|bm|bn|bo|br|bs|bt|bv|bw|"
    "by|bz|ca|cc|cd|cf|cg|ch|ci|ck|cl|cm|cn|co|cr|cu|cv|cw|cx|cy|cz|de|dj|dk|dm|do|dz|ec|ee|eg|er|es|et|eu|"
    "fi|fj|fk|fm|fo|fr|ga|gb|gd|ge|gf|gg|gh|gi|gl|gm|gn|gp|gq|gr|gs|gt|gu|gw|gy|hk|hm|hn|hr|ht|hu|id|ie|il|"
    "im|in|io|iq|ir|is|it|je|jm|jo|jp|ke|kg|kh|ki|km|kn|kp|kr|kw|ky|kz|la|lb|lc|li|lk|lr|ls|lt|lu|lv|ly|ma|"
    "mc|md|me|mg|mh|mk|ml|mm|mn|mo|mp|mq|mr|ms|mt|mu|mv|mw|mx|my|mz|na|nc|ne|nf|ng|ni|nl|no|np|nr|nu|nz|om|"
    "pa|pe|pf|pg|ph|pk|pl|pm|pn|pr|ps|pt|pw|py|qa|re|ro|rs|ru|rw|sa|sb|sc|sd|se|sg|sh|si|sj|sk|sl|sm|sn|so|"
    "sr|ss|st|su|sv|sx|sy|sz|tc|td|tf|tg|th|tj|tk|tl|tm|tn|to|tr|tt|tv|tw|tz|ua|ug|uk|us|uy|uz|va|vc|ve|vg|"
    "vi|vn|vu|wf|ws|ye|yt|za|zm|zw"
)

PATH_REQUIRED_TLDS: frozenset[str] = frozenset({"co", "tv"})
