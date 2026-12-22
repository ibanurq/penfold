#!/bin/sh
# Install the Liberation fonts among the shared data of MSYS2, in the folder Debian puts them in, where GLib finds them.
#
# Neither Windows nor MSYS2 has them: Penfold draws text boxes and stamps with Liberation Sans and Liberation Mono,
# which come with it (penfold/system/windows/fonts.py), and the tests write their scanned pages with Liberation Serif.
# From their project, the version Debian 13 has, checked against the file read when it was chosen.
set -eu

url=https://github.com/liberationfonts/liberation-fonts/files/7261482/liberation-fonts-ttf-2.1.5.tar.gz
sha256=7191c669bf38899f73a2094ed00f7b800553364f90e2637010a69c0e268f25d0
folder="$MINGW_PREFIX/share/fonts/truetype/liberation"

download=$(mktemp --directory)
curl --fail --location --silent --show-error --retry 3 --output "$download/fonts.tar.gz" "$url"
echo "$sha256  $download/fonts.tar.gz" | sha256sum --check
mkdir --parents "$folder"
tar --extract --file "$download/fonts.tar.gz" --directory "$folder" --strip-components 1 --wildcards '*.ttf' '*/LICENSE'
rm --recursive "$download"
ls "$folder"
