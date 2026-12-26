#!/bin/sh
# Run on a Mac, next to "Sonivo Lyrics.app". Makes a self-contained app in build/dist.
# ARCH=universal2 builds for Intel and Apple Silicon (needs the python.org "universal2" Python).
# To sign and notarize: DEV_ID="Developer ID Application: Name (TEAM)" PROFILE=notary-profile ./build_mac.sh
set -e
cd "$(dirname "$0")"
R="$PWD/Sonivo Lyrics.app/Contents/Resources"
[ -f "$R/server.py" ] || { echo "Sonivo Lyrics.app is missing from this folder. Download the repository again."; exit 1; }
rm -rf build && mkdir build && cd build
cp "$R"/server.py "$R"/*.html "$R"/icon.icns .
"${PYTHON:-python3}" -m venv v && . v/bin/activate
pip install --upgrade pip
pip install --prefer-binary py2app pyobjc-framework-Cocoa pyobjc-framework-Quartz
cat > setup.py <<'P'
import os
from setuptools import setup
arch = {"arch": os.environ["ARCH"]} if os.environ.get("ARCH") else {}
setup(name="Sonivo Lyrics", py_modules=[], app=["server.py"], data_files=["index.html", "home.html", "setup.html"],
      options={"py2app": {**arch, "iconfile": "icon.icns", "includes": ["Quartz", "AppKit"], "plist": {
          "CFBundleIdentifier": "local.sonivolyrics", "LSUIElement": True,
          "LSMinimumSystemVersion": "10.15",
          "NSAppleEventsUsageDescription": "Sonivo reads and controls the song that is playing.",
          "NSAppTransportSecurity": {"NSAllowsArbitraryLoads": True}}}})
P
python setup.py py2app
A="dist/Sonivo Lyrics.app"
make_dmg() {
  mkdir dmg && cp -R "$A" dmg/ && ln -s /Applications dmg/Applications
  hdiutil create -volname "Sonivo Lyrics" -srcfolder dmg -ov -format UDZO dist/SonivoLyrics.dmg
}
if [ -z "$DEV_ID" ]; then
  codesign --force --deep -s - "$A"   # local signature only, not notarized
  make_dmg
  echo "Done. Your files are in build/dist (not signed with a Developer ID)."
  exit 0
fi
cat > e.plist <<'P'
<?xml version="1.0"?><plist version="1.0"><dict>
<key>com.apple.security.automation.apple-events</key><true/>
<key>com.apple.security.cs.allow-unsigned-executable-memory</key><true/>
<key>com.apple.security.cs.disable-library-validation</key><true/>
</dict></plist>
P
# sign the libraries inside first; --deep misses some of them
find "$A/Contents" -type f \( -name "*.so" -o -name "*.dylib" \) -exec codesign --force --options runtime --timestamp -s "$DEV_ID" {} +
codesign --force --deep --options runtime --timestamp --entitlements e.plist -s "$DEV_ID" "$A"
ditto -c -k --keepParent "$A" app.zip
xcrun notarytool submit app.zip --keychain-profile "$PROFILE" --wait
xcrun stapler staple "$A"
make_dmg
codesign --timestamp -s "$DEV_ID" dist/SonivoLyrics.dmg
xcrun notarytool submit dist/SonivoLyrics.dmg --keychain-profile "$PROFILE" --wait
xcrun stapler staple dist/SonivoLyrics.dmg
