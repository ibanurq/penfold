#!/bin/sh
# Install the fonts that come with Penfold on Windows among the shared data of MSYS2, where GLib finds them: neither
# Windows nor MSYS2 has them (penfold/system/windows/fonts.py). Each, from its project, and checked to be the same file
# as when it was chosen:
#
# - Liberation, the version Debian 13 has, in the folder Debian puts it in. Penfold draws text boxes and stamps with
#   Liberation Sans and Liberation Mono, and the tests write their scanned pages with Liberation Serif.
# - Adwaita Sans, GNOME's font, for the interface.
set -eu

fonts="$MINGW_PREFIX/share/fonts/truetype"
download=$(mktemp --directory)

# fetch URL SHA256 ARCHIVE: download an archive to a file, and check it.
fetch() {
    curl --fail --location --silent --show-error --retry 3 --output "$3" "$1"
    echo "$2  $3" | sha256sum --check
}

fetch https://github.com/liberationfonts/liberation-fonts/files/7261482/liberation-fonts-ttf-2.1.5.tar.gz \
    7191c669bf38899f73a2094ed00f7b800553364f90e2637010a69c0e268f25d0 "$download/liberation.tar.gz"
mkdir --parents "$fonts/liberation"
tar --extract --file "$download/liberation.tar.gz" --directory "$fonts/liberation" --strip-components 1 \
    --wildcards '*.ttf' '*/LICENSE'

fetch https://download.gnome.org/sources/adwaita-fonts/51/adwaita-fonts-51.0.tar.xz \
    fa104ae2c1b96580d322f563ffe8b2dfca5296b0eca4971efd2d8011405123d2 "$download/adwaita.tar.xz"
mkdir --parents "$fonts/adwaita"
tar --extract --file "$download/adwaita.tar.xz" --directory "$fonts/adwaita" --strip-components 1 \
    --transform 's,/sans/,/,' --wildcards '*/sans/*.ttf' '*/LICENSE'

rm --recursive "$download"
ls "$fonts/liberation" "$fonts/adwaita"
