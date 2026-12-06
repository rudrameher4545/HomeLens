#!/usr/bin/env bash
# Builds the Rudra Gallery Android app (APK) with the Android SDK on this Mac, no Gradle needed.
# The gallery's local CA *public* certificate is copied in so the app trusts your Mac's HTTPS.
# The CA private key is never read. The signing key is created once and kept outside the project.
set -euo pipefail
cd "$(dirname "$0")"

SDK="${ANDROID_HOME:-$HOME/Library/Android/sdk}"
BT="$SDK/build-tools/$(ls "$SDK/build-tools" | grep -E '^3[4-9]' | sort -V | tail -1)"
PLATFORM="$SDK/platforms/$(ls "$SDK/platforms" | sort -V | tail -1)/android.jar"
JDK="${JAVA_HOME:-/Applications/Android Studio.app/Contents/jbr/Contents/Home}"
DATA="${RG_DATA_DIR:-$HOME/Library/Application Support/RudraGalleryAI}"
CA="$DATA/certs/rootCA.pem"
KEYDIR="$DATA/android"
OUT=build
export JAVA_HOME="$JDK" PATH="$JDK/bin:$PATH"   # d8/apksigner need Java 11+
[ -f "$CA" ] || { echo "No gallery CA at $CA. Generate the certificate in Settings > Network first."; exit 1; }
[ -f "$PLATFORM" ] || { echo "Android platform not found in $SDK"; exit 1; }

PORT=$(python3 -c "import json,sys;print(json.load(open(sys.argv[1])).get('port',8080))" "$DATA/config.json" 2>/dev/null || echo 8080)
IP=$(ipconfig getifaddr en0 2>/dev/null || echo 192.168.1.2)
DEFAULT_URL="https://$IP:$PORT/"

rm -rf "$OUT"; mkdir -p "$OUT/res/raw" "$OUT/res/values" "$OUT/res/mipmap-xxxhdpi" "$OUT/gen" "$OUT/classes" "$OUT/compiled"
cp -R res/. "$OUT/res/"
openssl x509 -in "$CA" -out "$OUT/res/raw/gallery_ca.pem" >/dev/null   # certificate only, re-encoded
mv "$OUT/res/raw/gallery_ca.pem" "$OUT/res/raw/gallery_ca"
cp ../frontend/public/icon-192.png "$OUT/res/mipmap-xxxhdpi/ic_launcher.png"
cat > "$OUT/res/values/strings.xml" <<XML
<?xml version="1.0" encoding="utf-8"?>
<resources><string name="default_url" translatable="false">$DEFAULT_URL</string></resources>
XML

echo "Resources…"
"$BT/aapt2" compile --dir "$OUT/res" -o "$OUT/compiled/res.zip"
"$BT/aapt2" link -I "$PLATFORM" --manifest AndroidManifest.xml -o "$OUT/unsigned.apk" \
  --java "$OUT/gen" --auto-add-overlay "$OUT/compiled/res.zip"

echo "Java…"
"$JDK/bin/javac" -nowarn -source 11 -target 11 -encoding UTF-8 -classpath "$PLATFORM" -d "$OUT/classes" \
  $(find src "$OUT/gen" -name '*.java') 2>&1 | grep -v "bootstrap class path\|^warning\|^1 warning\|source value 11\|target value 11\|To suppress warnings" || true
[ -n "$(find "$OUT/classes" -name 'MainActivity.class')" ] || { echo "javac failed"; exit 1; }
"$BT/d8" --min-api 29 --lib "$PLATFORM" --output "$OUT" $(find "$OUT/classes" -name '*.class')
(cd "$OUT" && zip -q unsigned.apk classes.dex)

echo "Signing…"
mkdir -p "$KEYDIR"; chmod 700 "$KEYDIR"
if [ ! -f "$KEYDIR/signing.keystore" ]; then
  umask 077
  openssl rand -hex 24 > "$KEYDIR/keystore-password.txt"
  "$JDK/bin/keytool" -genkeypair -keystore "$KEYDIR/signing.keystore" -alias gallery -keyalg RSA -keysize 3072 \
    -validity 10000 -dname "CN=Rudra Gallery (personal)" \
    -storepass "$(cat "$KEYDIR/keystore-password.txt")" -keypass "$(cat "$KEYDIR/keystore-password.txt")" >/dev/null 2>&1
fi
"$BT/zipalign" -f -p 4 "$OUT/unsigned.apk" "$OUT/aligned.apk"
"$BT/apksigner" sign --ks "$KEYDIR/signing.keystore" --ks-pass "file:$KEYDIR/keystore-password.txt" \
  --ks-key-alias gallery --out "$OUT/RudraGallery.apk" "$OUT/aligned.apk"
"$BT/apksigner" verify "$OUT/RudraGallery.apk"
rm -f "$OUT/unsigned.apk" "$OUT/aligned.apk" "$OUT"/*.idsig
cp "$OUT/RudraGallery.apk" "$DATA/android/RudraGallery.apk"
echo
echo "Built: $(pwd)/$OUT/RudraGallery.apk ($(du -h "$OUT/RudraGallery.apk" | cut -f1))"
echo "Default address inside the app: $DEFAULT_URL"
