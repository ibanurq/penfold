#!/bin/sh
# Build Penfold's installer for Windows, in a terminal of MSYS2 (UCRT64) with the packages of msys2-packages.txt and the
# fonts of install-fonts.sh. Everything goes into a folder, _windows if none is given: penfold-VERSION-setup.exe, and
# Penfold, the folder it carries.
set -eu

cd "$(dirname "$0")/../.."
tools=build-aux/windows
# As Windows writes it, which the programs that are not MSYS2's own need, with "/", which all of them take.
build_dir=$(cygpath --mixed --absolute "${1:-_windows}")
stage="$build_dir/stage"
prepared="$build_dir/prepared"
folder="$build_dir/Penfold"

# MSYSTEM empty: Python writes paths as Windows does, as in the tests (.github/workflows/windows.yml).
if [ ! -d "$build_dir/meson" ]; then
    MSYSTEM= meson setup "$build_dir/meson" --prefix="$stage"
fi
MSYSTEM= meson install -C "$build_dir/meson" --quiet
# The settings of GTK and Penfold together: GTK looks for them in one file.
cp "$MINGW_PREFIX"/share/glib-2.0/schemas/*.xml "$stage/share/glib-2.0/schemas/"
glib-compile-schemas "$stage/share/glib-2.0/schemas"

python "$tools/prepare.py" "$prepared"
pyinstaller --noconfirm --clean --distpath "$build_dir" --workpath "$build_dir/pyinstaller" "$tools/penfold.spec" \
    -- --stage "$stage" --prepared "$prepared"
python "$tools/licenses.py" "$prepared/taken.json" "$(cygpath --mixed /var/lib/pacman/local)" "$folder/licenses"

version=$(sed --quiet 's/^!define VERSION "\(.*\)"$/\1/p' "$prepared/values.nsh")
# Its options start with "/": MSYS2 would take them for paths, and change them.
MSYS2_ARG_CONV_EXCL='*' makensis /V3 /INPUTCHARSET UTF8 \
    "/DFOLDER=$(cygpath --windows "$folder")" \
    "/DPREPARED=$(cygpath --windows "$prepared")" \
    "/DOUTPUT=$(cygpath --windows "$build_dir/penfold-$version-setup.exe")" \
    "$(cygpath --windows --absolute "$tools/installer.nsi")"
