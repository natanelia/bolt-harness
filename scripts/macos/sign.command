#!/bin/bash
# Run only on the release Mac with the two Developer ID identities in Keychain.
set -euo pipefail
export PATH=/usr/bin:/bin:/usr/sbin:/sbin LC_ALL=C
cd "$(dirname "$0")"
[[ $(uname -s) == Darwin ]] || { echo "Apple signing requires macOS."; exit 1; }
team=${1:-}
if [[ -z $team ]]; then
    team=$(security find-identity -v | sed -nE 's/.*"Developer ID Application: .*[(]([A-Z0-9]{10})[)]".*/\1/p' | sort -u)
fi
profile=${2:-NymCodeNotary}
[[ $team =~ ^[A-Z0-9]{10}$ && $profile =~ ^[A-Za-z0-9_.-]+$ ]] || {
    echo "Usage: bash sign.command TEAMID1234 [notarytool-profile]"; exit 2;
}
version=5.0.0-alpha.@BUILD@
pkg=NymCode-$version-macos-universal.pkg
[[ ! -e $pkg && ! -L $pkg ]] || { echo "Move the existing package before signing again."; exit 1; }
shasum -a 256 -c --quiet SHA256SUMS
identity() {
    security find-identity -v | awk -v kind="$1" -v team="$team" '
      index($0, "\"Developer ID " kind ": ") && index($0, "(" team ")\"") {print $2}'
}
app=$(identity Application)
installer=$(identity Installer)
[[ $app =~ ^[A-Fa-f0-9]{40}$ && $installer =~ ^[A-Fa-f0-9]{40}$ ]] || {
    echo "Select one valid Developer ID Application and one Developer ID Installer identity for $team in Keychain."; exit 1;
}
work=$(mktemp -d /private/tmp/nymcode-sign.XXXXXXXX)
trap 'rm -rf "$work"' EXIT
root="$work/root"
tools="$root/Library/Application Support/NymCode/$version"
bin="$root/usr/local/bin/nymcode"
mkdir -p "$root/usr/local/bin" "$tools" "$work/scripts"
cp nymcode "$bin"
cp -R licenses THIRD_PARTY_NOTICES.txt "$tools/"
for tool in install update; do sed "s/@TEAM@/$team/g" "$tool" > "$tools/$tool"; done
sed "s/@TEAM@/$team/g" preinstall > "$work/scripts/preinstall"
find "$root" -type d -exec chmod 755 {} +
find "$root" -type f -exec chmod 644 {} +
chmod 755 "$bin" "$tools/install" "$tools/update" "$work/scripts/preinstall"
lipo "$bin" -verify_arch arm64 x86_64
codesign --force --timestamp --options runtime --identifier org.nymcode.harness.cli --sign "$app" "$bin"
codesign --verify --strict --all-architectures -R="anchor apple generic and identifier \"org.nymcode.harness.cli\" and certificate leaf[subject.OU] = \"$team\"" "$bin"
pkgbuild --root "$root" --install-location / --ownership recommended --scripts "$work/scripts" \
    --identifier org.nymcode.harness.cli --version 5.0.0.@BUILD@ --timestamp --sign "$installer" "$work/$pkg"
pkgutil --check-signature "$work/$pkg"
echo "Submitting $pkg to Apple for notarization."
xcrun notarytool submit "$work/$pkg" --keychain-profile "$profile" --wait --output-format plist > "$work/result.plist"
status=$(/usr/libexec/PlistBuddy -c 'Print :status' "$work/result.plist")
if [[ $status != Accepted ]]; then
    id=$(/usr/libexec/PlistBuddy -c 'Print :id' "$work/result.plist")
    echo "Apple returned $status for $id. No installer was published."
    xcrun notarytool log "$id" --keychain-profile "$profile"
    exit 1
fi
xcrun stapler staple "$work/$pkg"
xcrun stapler validate "$work/$pkg"
spctl --assess --type install --verbose "$work/$pkg"
pkgutil --check-signature "$work/$pkg"
cp -n "$work/$pkg" "$pkg"
cmp "$work/$pkg" "$pkg"
shasum -a 256 "$pkg"

# Stage locally only after successful stapling and Gatekeeper assessment.
dir="$HOME/Library/Application Support/NymCode/Updates"
umask 077
[[ ! -L "${dir%/*}" && ! -L "$dir" ]]
mkdir -p "$dir"
stage=$(mktemp "$dir/.installer.XXXXXXXX")
trap 'rm -rf "$work"; rm -f "$stage"' EXIT
cp "$pkg" "$stage"
cmp "$work/$pkg" "$stage"
ln "$stage" "$dir/$pkg"
echo "Ready in $dir. Open $pkg for your first installation. For later updates, open NymCode and choose /update install."
