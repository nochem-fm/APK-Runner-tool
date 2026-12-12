#!/bin/sh
# usage: build_sample.sh <name>   (expects ./<name>/{AndroidManifest.xml,res,src})
set -e
D=${APKRUN_DEPS:-$(cd "$(dirname "$0")/../.." && pwd)/.apkrun/deps}; T=$D/tools; P=$D/android-platforms/android-34.jar
n=$1
mkdir -p $n/build/compiled $n/build/gen $n/build/classes
$T/aapt2dir/aapt2 compile --dir $n/res -o $n/build/compiled
$T/aapt2dir/aapt2 link -I $P --manifest $n/AndroidManifest.xml --java $n/build/gen --min-sdk-version 24 --target-sdk-version 34 -o $n/build/base.apk $n/build/compiled/*.flat
javac -source 8 -target 8 -cp $P -d $n/build/classes $(find $n/src $n/build/gen -name '*.java') 2>&1 | grep -v -e warning -e "Picked up" -e "^Note" || true
if [ -f $n/strip_init.txt ]; then   # imitate R8: drop constructors that only call super (see StripInit.java)
  ASM=$(ls $D/tools-libs/asm-9*.jar | head -1); mkdir -p $n/build/tool
  javac -nowarn -cp $ASM -d $n/build/tool StripInit.java && java -cp $ASM:$n/build/tool StripInit $n/build/classes $n/strip_init.txt
fi
(cd $n/build/classes && jar cf ../app.jar .)
sh $T/dex-tools-2.4.39/d2j-jar2dex.sh -f -o $n/build/classes.dex $n/build/app.jar 2>&1 | grep -v "Picked up" | tail -2 || true
cp $n/build/base.apk $n.apk
zip -q -j $n.apk $n/build/classes.dex
java -jar $T/uber-apk-signer-1.3.0.jar -a $n.apk --allowResign --overwrite 2>&1 | grep -E "VERIFIED|ERROR|SUCCESS" | head -3
