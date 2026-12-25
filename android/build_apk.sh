#!/usr/bin/env bash
set -euo pipefail

ANDROID_JAR="/opt/android-sdk/platforms/android-35/android.jar"
BUILD_TOOLS="/opt/android-sdk/build-tools/35.0.0"
APP_DIR="/home/antigravity/puku-puku-sona/android"
BUILD_DIR="$APP_DIR/build"
OUT_APK="/home/antigravity/puku-puku-sona/PukuPukuSona-Meha.apk"

rm -rf "$BUILD_DIR"
mkdir -p "$BUILD_DIR/compiled_res" "$BUILD_DIR/gen" "$BUILD_DIR/classes" "$BUILD_DIR/dex" "$APP_DIR/assets"

# 1. Stage self-contained Meha Mobile UI into Android assets
cp /home/antigravity/puku-puku-sona/web/meha.html "$APP_DIR/assets/meha.html"

# 2. Compile resources with aapt2
"$BUILD_TOOLS/aapt2" compile --dir "$APP_DIR/res" -o "$BUILD_DIR/compiled_res/res.zip"

# 3. Link resources + manifest + assets and generate R.java
"$BUILD_TOOLS/aapt2" link \
  -I "$ANDROID_JAR" \
  --manifest "$APP_DIR/AndroidManifest.xml" \
  -A "$APP_DIR/assets" \
  --java "$BUILD_DIR/gen" \
  -o "$BUILD_DIR/unaligned.apk" \
  "$BUILD_DIR/compiled_res/res.zip"

# 4. Compile Java sources
javac -source 11 -target 11 \
  -cp "$ANDROID_JAR" \
  -d "$BUILD_DIR/classes" \
  "$BUILD_DIR/gen/com/meha/pukupukusona/R.java" \
  "$APP_DIR/src/com/meha/pukupukusona/MainActivity.java"

# 5. Convert bytecode to classes.dex with d8
CLASS_FILES=$(find "$BUILD_DIR/classes" -name "*.class")
"$BUILD_TOOLS/d8" --lib "$ANDROID_JAR" --output "$BUILD_DIR/dex" $CLASS_FILES

# 6. Inject classes.dex into unaligned.apk
python3 -c "
import zipfile
with zipfile.ZipFile('$BUILD_DIR/unaligned.apk', 'a', compression=zipfile.ZIP_DEFLATED) as z:
    z.write('$BUILD_DIR/dex/classes.dex', 'classes.dex')
"

# 7. Zipalign APK
"$BUILD_TOOLS/zipalign" -f 4 "$BUILD_DIR/unaligned.apk" "$BUILD_DIR/aligned.apk"

# 8. Generate signing key if missing & sign APK (v1 + v2 + v3)
KEYSTORE="$APP_DIR/puku-release.jks"
if [ ! -f "$KEYSTORE" ]; then
  keytool -genkeypair -v \
    -keystore "$KEYSTORE" \
    -alias pukumeha \
    -keyalg RSA \
    -keysize 2048 \
    -validity 10000 \
    -storepass pukumeha123 \
    -keypass pukumeha123 \
    -dname "CN=Puku Puku Sona, OU=Meha, O=Family, L=Dhaka, ST=Dhaka, C=BD" >/dev/null 2>&1
fi

"$BUILD_TOOLS/apksigner" sign \
  --ks "$KEYSTORE" \
  --ks-key-alias pukumeha \
  --ks-pass pass:pukumeha123 \
  --key-pass pass:pukumeha123 \
  --out "$OUT_APK" \
  "$BUILD_DIR/aligned.apk"

"$BUILD_TOOLS/apksigner" verify --verbose "$OUT_APK"
ls -lh "$OUT_APK"
