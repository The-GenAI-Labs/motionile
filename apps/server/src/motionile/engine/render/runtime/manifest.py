import hashlib
import json
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

RUNTIME_VERSION = "v1"
RUNTIME_V1_1 = "v1.1"
RUNTIME_V1_2 = "v1.2"
V1_1_DIRECTORY = "v1_1"
V1_2_DIRECTORY = "v1_2"
VERSION_DIRECTORIES: dict[str, str] = {
    RUNTIME_VERSION: RUNTIME_VERSION,
    RUNTIME_V1_1: V1_1_DIRECTORY,
    RUNTIME_V1_2: V1_2_DIRECTORY,
}
LIBRARIES_DIRECTORY = "libraries"
COMPONENTS_DIRECTORY = "components"
COMPONENT_CATALOG = "catalog.json"
MANIFEST_NAME = "manifest.json"
PACKAGE_DIRECTORY = Path(__file__).resolve().parent
SOURCE_DIRECTORY = PACKAGE_DIRECTORY / RUNTIME_VERSION

CSS = "text/css; charset=utf-8"
JAVASCRIPT = "text/javascript; charset=utf-8"
JSON = "application/json; charset=utf-8"
WOFF2 = "font/woff2"
PLAIN_TEXT = "text/plain; charset=utf-8"
MARKDOWN = "text/markdown; charset=utf-8"
GSAP_BANNER_LICENSE = "GSAP Standard No Charge License"
GSAP_LICENSE_URL = "https://gsap.com/standard-license"
OFL = "SIL Open Font License 1.1"
OFL_URL = "https://openfontlicense.org"
APACHE = "Apache License 2.0"
APACHE_URL = "https://www.apache.org/licenses/LICENSE-2.0"
FONTSOURCE_VERSION = "5.3.0"
LATIN_RANGE = (
    "U+0000-00FF, U+0131, U+0152-0153, U+02BB-02BC, U+02C6, U+02DA, U+02DC, U+0304, U+0308, U+0329, "
    "U+2000-206F, U+20AC, U+2122, U+2191, U+2193, U+2212, U+2215, U+FEFF, U+FFFD"
)
DEVANAGARI_RANGE = (
    "U+0900-097F, U+1CD0-1CF9, U+200C-200D, U+20A8, U+20B9, U+20F0, U+25CC, U+A830-A839, U+A8E0-A8FF, U+11B00-11B09"
)
BRAND_FONT_VERIFIED_ON = "2026-11-06"

type FontCategory = Literal["sans", "serif", "display", "mono"]
type FontScript = Literal["latin", "devanagari"]


@dataclass(frozen=True)
class ServedFile:
    path: str
    source: str
    content_type: str


def gsap_file(name: str) -> ServedFile:
    return ServedFile(f"gsap/{name}", f"vendor/gsap/{name}", JAVASCRIPT)


def font_file(name: str) -> ServedFile:
    return ServedFile(f"fonts/{name}", f"vendor/fonts/{name}", WOFF2)


def font_license(name: str) -> ServedFile:
    return ServedFile(f"fonts/{name}", f"vendor/fonts/{name}", PLAIN_TEXT)


SERVED_FILES: tuple[ServedFile, ...] = (
    ServedFile("base.css", "base.css", CSS),
    ServedFile("motionile.js", "motionile.js", JAVASCRIPT),
    ServedFile("fonts/fonts.css", "fonts/fonts.css", CSS),
    font_file("geist-latin-wght-normal.woff2"),
    font_file("geist-mono-latin-wght-normal.woff2"),
    font_file("noto-sans-latin-wght-normal.woff2"),
    font_file("noto-sans-devanagari-devanagari-wght-normal.woff2"),
    font_license("LICENSE-geist.txt"),
    font_license("LICENSE-geist-mono.txt"),
    font_license("LICENSE-noto-sans.txt"),
    font_license("LICENSE-noto-sans-devanagari.txt"),
    gsap_file("gsap.min.js"),
    gsap_file("TextPlugin.min.js"),
    gsap_file("SplitText.min.js"),
    gsap_file("DrawSVGPlugin.min.js"),
    gsap_file("MorphSVGPlugin.min.js"),
    gsap_file("MotionPathPlugin.min.js"),
    gsap_file("CustomEase.min.js"),
    ServedFile("gsap/LICENSE.md", "vendor/gsap/LICENSE.md", MARKDOWN),
)

COMPONENTS: tuple[dict[str, str], ...] = (
    {
        "name": "gsap",
        "package": "gsap",
        "version": "3.15.0",
        "license": GSAP_BANNER_LICENSE,
        "licenseUrl": GSAP_LICENSE_URL,
    },
    {
        "name": "Geist",
        "package": "@fontsource-variable/geist",
        "version": "5.3.0",
        "license": OFL,
        "licenseUrl": "https://openfontlicense.org",
    },
    {
        "name": "Geist Mono",
        "package": "@fontsource-variable/geist-mono",
        "version": "5.3.0",
        "license": OFL,
        "licenseUrl": "https://openfontlicense.org",
    },
    {
        "name": "Noto Sans",
        "package": "@fontsource-variable/noto-sans",
        "version": "5.3.0",
        "license": OFL,
        "licenseUrl": "https://openfontlicense.org",
    },
    {
        "name": "Noto Sans Devanagari",
        "package": "@fontsource-variable/noto-sans-devanagari",
        "version": "5.3.0",
        "license": OFL,
        "licenseUrl": "https://openfontlicense.org",
    },
)


@dataclass(frozen=True)
class FontFace:
    file: str
    script: FontScript
    weight: int | None = None


@dataclass(frozen=True)
class BrandFont:
    key: str
    family: str
    category: FontCategory
    package: str
    version: str
    upstream_url: str
    weight_range: tuple[int, int]
    faces: tuple[FontFace, ...]
    shipped_in: str = V1_1_DIRECTORY
    license_name: str = OFL
    license_url: str = OFL_URL

    @property
    def is_variable(self) -> bool:
        return all(face.weight is None for face in self.faces)

    @property
    def scripts(self) -> tuple[FontScript, ...]:
        return tuple(dict.fromkeys(face.script for face in self.faces))

    @property
    def weights(self) -> tuple[int, ...]:
        if not self.is_variable:
            return tuple(sorted({face.weight for face in self.faces if face.weight is not None}))
        low, high = self.weight_range
        return tuple(weight for weight in range(100, 1000, 100) if low <= weight <= min(high, 900))

    @property
    def license_file(self) -> str:
        return f"LICENSE-{self.key}.txt"


def variable_faces(key: str, *scripts: FontScript) -> tuple[FontFace, ...]:
    return tuple(FontFace(f"{key}-{script}-wght-normal.woff2", script) for script in scripts)


def static_faces(key: str, weights: Sequence[int], *scripts: FontScript) -> tuple[FontFace, ...]:
    return tuple(
        FontFace(f"{key}-{script}-{weight}-normal.woff2", script, weight) for script in scripts for weight in weights
    )


def fontsource(key: str, *, variable: bool = True) -> str:
    return f"@fontsource-variable/{key}" if variable else f"@fontsource/{key}"


BRAND_FONTS: tuple[BrandFont, ...] = (
    BrandFont(
        "geist",
        "Geist",
        "sans",
        fontsource("geist"),
        FONTSOURCE_VERSION,
        "https://github.com/vercel/geist-font",
        (100, 900),
        (FontFace("geist-latin-wght-normal.woff2", "latin"),),
        shipped_in=RUNTIME_VERSION,
    ),
    BrandFont(
        "inter",
        "Inter",
        "sans",
        fontsource("inter"),
        FONTSOURCE_VERSION,
        "https://github.com/rsms/inter",
        (100, 900),
        variable_faces("inter", "latin"),
    ),
    BrandFont(
        "dm-sans",
        "DM Sans",
        "sans",
        fontsource("dm-sans"),
        FONTSOURCE_VERSION,
        "https://github.com/googlefonts/dm-fonts",
        (100, 1000),
        variable_faces("dm-sans", "latin"),
    ),
    BrandFont(
        "montserrat",
        "Montserrat",
        "sans",
        fontsource("montserrat"),
        FONTSOURCE_VERSION,
        "https://github.com/JulietaUla/Montserrat",
        (100, 900),
        variable_faces("montserrat", "latin"),
    ),
    BrandFont(
        "poppins",
        "Poppins",
        "sans",
        fontsource("poppins", variable=False),
        FONTSOURCE_VERSION,
        "https://github.com/itfoundry/Poppins",
        (400, 700),
        static_faces("poppins", (400, 500, 600, 700), "latin", "devanagari"),
    ),
    BrandFont(
        "space-grotesk",
        "Space Grotesk",
        "sans",
        fontsource("space-grotesk"),
        FONTSOURCE_VERSION,
        "https://github.com/floriankarsten/space-grotesk",
        (300, 700),
        variable_faces("space-grotesk", "latin"),
    ),
    BrandFont(
        "mukta",
        "Mukta",
        "sans",
        fontsource("mukta", variable=False),
        FONTSOURCE_VERSION,
        "https://github.com/EkType/Mukta",
        (400, 700),
        static_faces("mukta", (400, 600, 700), "latin", "devanagari"),
    ),
    BrandFont(
        "hind",
        "Hind",
        "sans",
        fontsource("hind", variable=False),
        FONTSOURCE_VERSION,
        "https://github.com/itfoundry/hind",
        (400, 700),
        static_faces("hind", (400, 600, 700), "latin", "devanagari"),
    ),
    BrandFont(
        "anek-devanagari",
        "Anek Devanagari",
        "sans",
        fontsource("anek-devanagari"),
        FONTSOURCE_VERSION,
        "https://github.com/EkType/Anek",
        (100, 800),
        variable_faces("anek-devanagari", "latin", "devanagari"),
    ),
    BrandFont(
        "noto-sans",
        "Noto Sans",
        "sans",
        fontsource("noto-sans"),
        FONTSOURCE_VERSION,
        "https://github.com/notofonts/latin-greek-cyrillic",
        (100, 900),
        (FontFace("noto-sans-latin-wght-normal.woff2", "latin"),),
        shipped_in=RUNTIME_VERSION,
    ),
    BrandFont(
        "noto-sans-devanagari",
        "Noto Sans Devanagari",
        "sans",
        fontsource("noto-sans-devanagari"),
        FONTSOURCE_VERSION,
        "https://github.com/notofonts/devanagari",
        (100, 900),
        (FontFace("noto-sans-devanagari-devanagari-wght-normal.woff2", "devanagari"),),
        shipped_in=RUNTIME_VERSION,
    ),
    BrandFont(
        "baloo-2",
        "Baloo 2",
        "display",
        fontsource("baloo-2"),
        FONTSOURCE_VERSION,
        "https://github.com/EkType/Baloo2",
        (400, 800),
        variable_faces("baloo-2", "latin", "devanagari"),
    ),
    BrandFont(
        "teko",
        "Teko",
        "display",
        fontsource("teko"),
        FONTSOURCE_VERSION,
        "https://github.com/googlefonts/teko",
        (300, 700),
        variable_faces("teko", "latin", "devanagari"),
    ),
    BrandFont(
        "oswald",
        "Oswald",
        "display",
        fontsource("oswald"),
        FONTSOURCE_VERSION,
        "https://github.com/googlefonts/OswaldFont",
        (200, 700),
        variable_faces("oswald", "latin"),
    ),
    BrandFont(
        "bebas-neue",
        "Bebas Neue",
        "display",
        fontsource("bebas-neue", variable=False),
        FONTSOURCE_VERSION,
        "https://github.com/dharmatype/Bebas-Neue",
        (400, 400),
        static_faces("bebas-neue", (400,), "latin"),
    ),
    BrandFont(
        "fraunces",
        "Fraunces",
        "serif",
        fontsource("fraunces"),
        FONTSOURCE_VERSION,
        "https://github.com/undercasetype/Fraunces",
        (100, 900),
        variable_faces("fraunces", "latin"),
    ),
    BrandFont(
        "noto-serif",
        "Noto Serif",
        "serif",
        fontsource("noto-serif"),
        FONTSOURCE_VERSION,
        "https://github.com/notofonts/latin-greek-cyrillic",
        (100, 900),
        variable_faces("noto-serif", "latin"),
    ),
    BrandFont(
        "noto-serif-devanagari",
        "Noto Serif Devanagari",
        "serif",
        fontsource("noto-serif-devanagari"),
        FONTSOURCE_VERSION,
        "https://github.com/notofonts/devanagari",
        (100, 900),
        variable_faces("noto-serif-devanagari", "latin", "devanagari"),
    ),
    BrandFont(
        "roboto-slab",
        "Roboto Slab",
        "serif",
        fontsource("roboto-slab"),
        FONTSOURCE_VERSION,
        "https://github.com/googlefonts/robotoslab",
        (100, 900),
        variable_faces("roboto-slab", "latin"),
        license_name=APACHE,
        license_url=APACHE_URL,
    ),
    BrandFont(
        "geist-mono",
        "Geist Mono",
        "mono",
        fontsource("geist-mono"),
        FONTSOURCE_VERSION,
        "https://github.com/vercel/geist-font",
        (100, 900),
        (FontFace("geist-mono-latin-wght-normal.woff2", "latin"),),
        shipped_in=RUNTIME_VERSION,
    ),
)


BRAND_FONTS_BY_KEY: dict[str, BrandFont] = {font.key: font for font in BRAND_FONTS}
BRAND_FONTS_BY_FAMILY: dict[str, BrandFont] = {font.family: font for font in BRAND_FONTS}


def brand_font(key: str) -> BrandFont | None:
    return BRAND_FONTS_BY_KEY.get(key)


def brand_font_sources(font: BrandFont) -> list[ServedFile]:
    prefix = f"{font.shipped_in}/vendor/fonts"
    served = [ServedFile(f"fonts/{face.file}", f"{prefix}/{face.file}", WOFF2) for face in font.faces]
    served.append(ServedFile(f"fonts/{font.license_file}", f"{prefix}/{font.license_file}", PLAIN_TEXT))
    return served


def v1_1_gsap_file(name: str) -> ServedFile:
    return ServedFile(f"gsap/{name}", f"{RUNTIME_VERSION}/vendor/gsap/{name}", JAVASCRIPT)


V1_1_SERVED_FILES: tuple[ServedFile, ...] = (
    ServedFile("base.css", f"{V1_1_DIRECTORY}/base.css", CSS),
    ServedFile("motionile.js", f"{V1_1_DIRECTORY}/motionile.js", JAVASCRIPT),
    ServedFile("fonts/fonts.css", f"{V1_1_DIRECTORY}/fonts/fonts.css", CSS),
    *(served for font in BRAND_FONTS for served in brand_font_sources(font)),
    v1_1_gsap_file("gsap.min.js"),
    v1_1_gsap_file("TextPlugin.min.js"),
    v1_1_gsap_file("SplitText.min.js"),
    v1_1_gsap_file("DrawSVGPlugin.min.js"),
    v1_1_gsap_file("MorphSVGPlugin.min.js"),
    v1_1_gsap_file("MotionPathPlugin.min.js"),
    v1_1_gsap_file("CustomEase.min.js"),
    ServedFile("gsap/LICENSE.md", f"{RUNTIME_VERSION}/vendor/gsap/LICENSE.md", MARKDOWN),
)

V1_1_COMPONENTS: tuple[dict[str, str], ...] = (
    COMPONENTS[0],
    *(
        {
            "name": font.family,
            "package": font.package,
            "version": font.version,
            "license": font.license_name,
            "licenseUrl": font.license_url,
        }
        for font in BRAND_FONTS
    ),
)


V1_2_AUTHORED_FILES: tuple[ServedFile, ...] = (
    ServedFile("base.css", f"{V1_2_DIRECTORY}/base.css", CSS),
    ServedFile("motionile.js", f"{V1_2_DIRECTORY}/motionile.js", JAVASCRIPT),
)

V1_2_SHARED_FILES: tuple[ServedFile, ...] = (
    ServedFile("fonts/fonts.css", f"{V1_1_DIRECTORY}/fonts/fonts.css", CSS),
    *(served for font in BRAND_FONTS for served in brand_font_sources(font)),
)


def v1_2_component_files(directory: Path = PACKAGE_DIRECTORY) -> list[ServedFile]:
    components = directory / V1_2_DIRECTORY / COMPONENTS_DIRECTORY
    if not components.is_dir():
        return []
    prefix = f"{V1_2_DIRECTORY}/{COMPONENTS_DIRECTORY}"
    served = [
        ServedFile(f"{COMPONENTS_DIRECTORY}/{script.name}", f"{prefix}/{script.name}", JAVASCRIPT)
        for script in sorted(components.glob("*.js"))
    ]
    if (components / COMPONENT_CATALOG).is_file():
        served.append(ServedFile(f"{COMPONENTS_DIRECTORY}/{COMPONENT_CATALOG}", f"{prefix}/{COMPONENT_CATALOG}", JSON))
    return served


def v1_2_served_files(directory: Path = PACKAGE_DIRECTORY) -> tuple[ServedFile, ...]:
    authored = [served for served in V1_2_AUTHORED_FILES if (directory / served.source).is_file()]
    return (*authored, *V1_2_SHARED_FILES, *v1_2_component_files(directory))


def library_manifest_paths(directory: Path = PACKAGE_DIRECTORY) -> list[Path]:
    return sorted((directory / LIBRARIES_DIRECTORY).glob(f"*@*/{MANIFEST_NAME}"))


def library_entries(directory: Path = PACKAGE_DIRECTORY) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    for path in library_manifest_paths(directory):
        manifest = json.loads(path.read_text(encoding="utf-8"))
        entries.append(
            {
                "name": manifest["name"],
                "version": manifest["version"],
                "manifest": path.relative_to(directory).as_posix(),
                "sha256": sha256_hex(path.read_bytes()),
            }
        )
    return entries


def library_components(directory: Path = PACKAGE_DIRECTORY) -> list[dict[str, str]]:
    known = {component["package"] for component in V1_1_COMPONENTS}
    components: dict[str, dict[str, str]] = {}
    for path in library_manifest_paths(directory):
        manifest = json.loads(path.read_text(encoding="utf-8"))
        for package in manifest["packages"]:
            name = str(package["name"])
            if name in known:
                continue
            components[name] = {
                "name": name,
                "package": name,
                "version": str(package["version"]),
                "license": str(package["license"]),
                "licenseUrl": str(package["licenseUrl"]),
            }
    return [components[name] for name in sorted(components)]


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def file_entries(served_files: Sequence[ServedFile], directory: Path) -> list[dict[str, Any]]:
    files: list[dict[str, Any]] = []
    for served in sorted(served_files, key=lambda item: item.path):
        data = (directory / served.source).read_bytes()
        files.append(
            {
                "path": served.path,
                "source": served.source,
                "contentType": served.content_type,
                "size": len(data),
                "sha256": sha256_hex(data),
            }
        )
    return files


def build_manifest(directory: Path = SOURCE_DIRECTORY) -> dict[str, Any]:
    return {
        "runtime": RUNTIME_VERSION,
        "components": list(COMPONENTS),
        "files": file_entries(SERVED_FILES, directory),
    }


def face_entry(face: FontFace, font: BrandFont, hashes: dict[str, str]) -> dict[str, Any]:
    path = f"fonts/{face.file}"
    weight = f"{font.weight_range[0]} {font.weight_range[1]}" if face.weight is None else str(face.weight)
    return {"path": path, "script": face.script, "weight": weight, "sha256": hashes[path]}


def font_entry(font: BrandFont, position: int, hashes: dict[str, str]) -> dict[str, Any]:
    return {
        "key": font.key,
        "family": font.family,
        "category": font.category,
        "scripts": list(font.scripts),
        "weights": list(font.weights),
        "isVariable": font.is_variable,
        "license": font.license_name,
        "licenseUrl": font.license_url,
        "licensePath": f"fonts/{font.license_file}",
        "upstreamUrl": font.upstream_url,
        "package": font.package,
        "version": font.version,
        "reservedFontName": None,
        "sortOrder": position,
        "files": [face_entry(face, font, hashes) for face in font.faces],
    }


def build_manifest_v1_1(directory: Path = PACKAGE_DIRECTORY) -> dict[str, Any]:
    files = file_entries(V1_1_SERVED_FILES, directory)
    hashes = {str(entry["path"]): str(entry["sha256"]) for entry in files}
    return {
        "runtime": RUNTIME_V1_1,
        "components": list(V1_1_COMPONENTS),
        "fonts": {
            "verifiedOn": BRAND_FONT_VERIFIED_ON,
            "subsets": {"latin": LATIN_RANGE, "devanagari": DEVANAGARI_RANGE},
            "families": [font_entry(font, position, hashes) for position, font in enumerate(BRAND_FONTS)],
        },
        "files": files,
    }


def build_manifest_v1_2(directory: Path = PACKAGE_DIRECTORY) -> dict[str, Any]:
    return {
        "runtime": RUNTIME_V1_2,
        "components": [*V1_1_COMPONENTS, *library_components(directory)],
        "libraries": library_entries(directory),
        "files": file_entries(v1_2_served_files(directory), directory),
    }


def dump(manifest: dict[str, Any]) -> str:
    return json.dumps(manifest, indent=2, ensure_ascii=False) + "\n"


def write_json_if_changed(target: Path, content: dict[str, Any]) -> Path:
    if target.is_file() and json.loads(target.read_text(encoding="utf-8")) == content:
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(dump(content), encoding="utf-8", newline="\n")
    return target


def write_manifest(directory: Path = SOURCE_DIRECTORY) -> Path:
    return write_json_if_changed(directory / MANIFEST_NAME, build_manifest(directory))


def write_manifest_v1_1(directory: Path = PACKAGE_DIRECTORY) -> Path:
    return write_json_if_changed(directory / V1_1_DIRECTORY / MANIFEST_NAME, build_manifest_v1_1(directory))


def write_manifest_v1_2(directory: Path = PACKAGE_DIRECTORY) -> Path:
    return write_json_if_changed(directory / V1_2_DIRECTORY / MANIFEST_NAME, build_manifest_v1_2(directory))


def write_runtime_manifests(arguments: Sequence[str]) -> list[Path]:
    if arguments:
        return [write_manifest(Path(arguments[0]).resolve())]
    return [write_manifest(), write_manifest_v1_1(), write_manifest_v1_2()]


def main(argv: Sequence[str] | None = None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    written = write_runtime_manifests(arguments)
    sys.stdout.write("".join(f"{target}\n" for target in written))
    return 0
