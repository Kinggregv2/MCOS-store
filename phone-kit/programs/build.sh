#!/usr/bin/env bash
# Builds programs for phones, for apps that name them in app.json ("programs": ["ffmpeg", "quickjs", "java"]):
#   programs/build.sh OUT_FOLDER ffmpeg quickjs ...      -> OUT_FOLDER/ABI/libffmpeg.so ...
# (Android only starts programs that are called lib*.so and come with the app.)
# ffmpeg and x264 are GPL, LAME is LGPL, QuickJS-ng is MIT, OpenJDK is GPL with
# the classpath exception; the versions below are the sources used.
set -euo pipefail
FFMPEG=n8.1.4 LAME=3.100 QUICKJS=v0.19.0
API=29
out=$1; shift
mkdir -p "$out"; out=$(cd "$out" && pwd)
ndk=${ANDROID_NDK_LATEST_HOME:-$ANDROID_NDK_HOME}
bin=$ndk/toolchains/llvm/prebuilt/linux-x86_64/bin
work=$(mktemp -d)
page="-Wl,-z,max-page-size=16384"        # phones with 16 KB memory pages

get() { git clone -q --depth 1 --branch "$2" "$1" "$3"; }

ffmpeg() {
  command -v nasm >/dev/null || { sudo apt-get -qq update; sudo apt-get -qq install -y nasm >/dev/null; }
  get https://github.com/FFmpeg/FFmpeg "$FFMPEG" "$work/ffmpeg"
  git clone -q --depth 1 --branch stable https://code.videolan.org/videolan/x264.git "$work/x264" ||
    git clone -q --depth 1 --branch stable https://github.com/mirror/x264 "$work/x264"
  curl -sSfL --retry 5 "https://downloads.sourceforge.net/project/lame/lame/$LAME/lame-$LAME.tar.gz" | tar xz -C "$work"
  cp /usr/share/misc/config.{sub,guess} "$work/lame-$LAME/" 2>/dev/null || true
  for abi in arm64-v8a x86_64; do
    host=aarch64-linux-android; arch=aarch64; [ $abi = x86_64 ] && host=x86_64-linux-android arch=x86_64
    cc=$bin/$host$API-clang; as=$cc; [ $abi = x86_64 ] && as=nasm
    pre=$work/$abi; mkdir -p "$pre" "$work/b-$abi" "$out/$abi"
    (cp -r "$work/x264" "$work/x264-$abi"; cd "$work/x264-$abi"
     CC=$cc AS=$as ./configure --host=$arch-linux-android --cross-prefix="$bin/llvm-" --sysroot="$ndk/toolchains/llvm/prebuilt/linux-x86_64/sysroot" \
       --prefix="$pre" --enable-static --enable-pic --disable-cli --disable-opencl
     make -s -j"$(nproc)" install) >"$work/log-$abi" 2>&1 || { tail -40 "$work/log-$abi"; exit 1; }
    (cp -r "$work/lame-$LAME" "$work/lame-$abi"; cd "$work/lame-$abi"
     CC=$cc AR=$bin/llvm-ar RANLIB=$bin/llvm-ranlib CFLAGS="-O2 -fPIC -Wno-implicit-function-declaration" ./configure --host=$arch-linux-gnu --prefix="$pre" \
       --enable-static --disable-shared --disable-frontend --disable-gtktest
     make -s -j"$(nproc)" install) >"$work/log-$abi" 2>&1 || { tail -40 "$work/log-$abi"; exit 1; }
    (cd "$work/b-$abi"
     PKG_CONFIG_LIBDIR=$pre/lib/pkgconfig "$work/ffmpeg/configure" --target-os=android --arch=$arch --enable-cross-compile \
       --cc="$cc" --cxx="$cc++" --ar="$bin/llvm-ar" --nm="$bin/llvm-nm" --ranlib="$bin/llvm-ranlib" --strip="$bin/llvm-strip" \
       --pkg-config=pkg-config --pkg-config-flags=--static --extra-cflags="-I$pre/include" --extra-ldflags="-L$pre/lib $page" \
       --enable-gpl --enable-libx264 --enable-libmp3lame --enable-pic --enable-static --disable-shared --enable-jni --enable-mediacodec \
       --disable-doc --disable-ffplay --disable-avdevice --disable-debug --disable-vulkan
     make -s -j"$(nproc)" ffmpeg ffprobe) >"$work/log-$abi" 2>&1 || { tail -60 "$work/log-$abi"; tail -30 "$work/b-$abi/ffbuild/config.log"; exit 1; }
    cp "$work/b-$abi/ffmpeg" "$out/$abi/libffmpeg.so"; cp "$work/b-$abi/ffprobe" "$out/$abi/libffprobe.so"
  done
}

quickjs() {
  get https://github.com/quickjs-ng/quickjs "$QUICKJS" "$work/quickjs"
  for abi in arm64-v8a x86_64; do
    mkdir -p "$out/$abi"
    (cmake -S "$work/quickjs" -B "$work/q-$abi" -DCMAKE_TOOLCHAIN_FILE="$ndk/build/cmake/android.toolchain.cmake" -DANDROID_ABI=$abi \
      -DANDROID_PLATFORM=android-$API -DCMAKE_BUILD_TYPE=Release -DCMAKE_EXE_LINKER_FLAGS="$page"
     cmake --build "$work/q-$abi" --target qjs_exe -j"$(nproc)") >"$work/log-$abi" 2>&1 || { tail -40 "$work/log-$abi"; exit 1; }
    "$bin/llvm-strip" -o "$out/$abi/libqjs.so" "$work/q-$abi/qjs"
  done
}

# OpenJDK 17 for Android, as built by the makers of the Amethyst launcher (github.com/AngelAuraMC/angelauramc-openjdk-build);
# phone.java(...) in phone.py unpacks and starts it
java() {
  here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
  for abi in arm64-v8a x86_64; do
    arch=aarch64; [ $abi = x86_64 ] && arch=x86_64
    mkdir -p "$out/$abi" "$work/java-$abi"
    curl -sSfL --retry 5 -o "$work/java.tar.xz" "https://github.com/AngelAuraMC/angelauramc-openjdk-build/releases/download/download_jre17/jre17-android-${arch/aarch/arm}.tar.xz"
    tar xJf "$work/java.tar.xz" -C "$work/java-$abi"
    home=$(dirname "$(dirname "$(find "$work/java-$abi" -name release -o -name modules | grep /lib/modules)")")
    (cd "$home"; cat release; du -sh .; ls lib lib/server; for l in lib/server/libjvm.so lib/libjava.so lib/libawt.so; do "$bin/llvm-readelf" -d $l | grep NEEDED; done
     rm -rf bin man legal demo sample include lib/server/classes*.jsa lib/src.zip
     find . -name '*.so' -exec "$bin/llvm-strip" --strip-unneeded {} +
     du -sh .)
    # (called .so because only those are put on the phone for its own kind of processor)
    tar cf - -C "$home" . | xz -6 -T0 > "$out/$abi/libjre.so"
    "$bin/$arch-linux-android$API-clang" -O2 -Wall "$page" -o "$out/$abi/libjavarun.so" "$here/javarun.c" -ldl
  done
}

for program in "$@"; do "$program"; done
ls -l "$out"/*
