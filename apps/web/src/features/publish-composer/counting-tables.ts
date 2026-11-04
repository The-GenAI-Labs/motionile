export const X_MAX_WEIGHTED_LENGTH = 280;
export const X_URL_LENGTH = 23;
export const X_DEFAULT_WEIGHT = 2;
export const X_NARROW_WEIGHT = 1;

export const X_NARROW_RANGES: readonly (readonly [number, number])[] = [
  [0x0000, 0x10ff],
  [0x2000, 0x200d],
  [0x2010, 0x201f],
  [0x2032, 0x2037],
];

export const KEYCAP = 0x20e3;
export const KEYCAP_BASES = "0123456789#*";

export const URL_PATH_ENDING_CHARACTERS = "=#/-+&~@$|*%_";
export const URL_PATH_TRAILING_TRIM = ".,;:!?'\"";

export const URL_PRECEDING_EXCLUDED = "A-Za-z0-9_@$#\\uFF20\\uFF04\\uFF03";
export const URL_PATH_EXCLUDED = "\\u2018-\\u201F\\u3000-\\u303F\\uFF00-\\uFF0F\\uFF1A-\\uFF20";

export const PATH_REQUIRED_TLDS: ReadonlySet<string> = new Set(["co", "tv"]);

export const GENERIC_TLD_PATTERN =
  "academy|actor|aero|agency|app|arpa|asia|bar|bargains|berlin|best|bid|bike|biz|blog|blue|boutique|build|" +
  "builders|buzz|cab|camera|camp|cards|careers|cat|catering|center|ceo|cheap|christmas|church|city|cleaning|" +
  "clothing|cloud|club|codes|coffee|com|community|company|computer|construction|contractors|cool|coop|" +
  "cruises|dating|democrat|dev|diamonds|directory|domains|edu|education|email|enterprises|equipment|estate|" +
  "events|expert|exposed|farm|fish|flights|florist|foundation|futbol|gallery|gift|glass|gov|graphics|" +
  "guitars|guru|holdings|holiday|house|immobilien|industries|info|institute|int|international|jobs|kaufen|" +
  "kim|kitchen|kiwi|land|lighting|limo|link|london|luxury|management|mango|marketing|menu|mil|mobi|moda|" +
  "monash|museum|nagoya|name|net|ninja|online|onl|org|page|partners|parts|photo|photography|photos|pics|" +
  "pink|plumbing|post|pro|productions|properties|pub|qpon|recipes|red|rentals|repair|report|reviews|rich|" +
  "ruhr|sexy|shiksha|shoes|singles|site|social|solar|solutions|store|supplies|supply|support|systems|" +
  "tattoo|tech|technology|tel|tienda|tips|today|tokyo|tools|training|travel|uno|vacations|ventures|viajes|" +
  "villas|vision|vote|voting|voto|voyage|wang|watch|wed|website|wien|wiki|works|xxx|xyz|zone";

export const COUNTRY_TLD_PATTERN =
  "ac|ad|ae|af|ag|ai|al|am|ao|aq|ar|as|at|au|aw|ax|az|ba|bb|bd|be|bf|bg|bh|bi|bj|bm|bn|bo|br|bs|bt|bv|bw|" +
  "by|bz|ca|cc|cd|cf|cg|ch|ci|ck|cl|cm|cn|co|cr|cu|cv|cw|cx|cy|cz|de|dj|dk|dm|do|dz|ec|ee|eg|er|es|et|eu|" +
  "fi|fj|fk|fm|fo|fr|ga|gb|gd|ge|gf|gg|gh|gi|gl|gm|gn|gp|gq|gr|gs|gt|gu|gw|gy|hk|hm|hn|hr|ht|hu|id|ie|il|" +
  "im|in|io|iq|ir|is|it|je|jm|jo|jp|ke|kg|kh|ki|km|kn|kp|kr|kw|ky|kz|la|lb|lc|li|lk|lr|ls|lt|lu|lv|ly|ma|" +
  "mc|md|me|mg|mh|mk|ml|mm|mn|mo|mp|mq|mr|ms|mt|mu|mv|mw|mx|my|mz|na|nc|ne|nf|ng|ni|nl|no|np|nr|nu|nz|om|" +
  "pa|pe|pf|pg|ph|pk|pl|pm|pn|pr|ps|pt|pw|py|qa|re|ro|rs|ru|rw|sa|sb|sc|sd|se|sg|sh|si|sj|sk|sl|sm|sn|so|" +
  "sr|ss|st|su|sv|sx|sy|sz|tc|td|tf|tg|th|tj|tk|tl|tm|tn|to|tr|tt|tv|tw|tz|ua|ug|uk|us|uy|uz|va|vc|ve|vg|" +
  "vi|vn|vu|wf|ws|ye|yt|za|zm|zw";
