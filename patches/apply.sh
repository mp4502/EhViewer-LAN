#!/bin/bash
# $ bash ../patches/apply.sh
set -e

git apply ../patches/0001-anti-dpi.patch
source ../patches/0002-disable-cronet.sh
#source ../patches/0003-disable-autoupdate.sh
source ../patches/0004-increase-request-timeout.sh
sh ../patches/apply-lan.sh
sed -i -e 's/applicationId = "moe.tarsin.ehviewer"/applicationId = "moe.tarsin.ehviewer.cc"/' app/build.gradle.kts
