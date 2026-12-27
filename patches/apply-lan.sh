#!/bin/sh
# Run from a clean EhViewer submodule to build the LAN preview.
set -eu

git apply ../patches/0005-fix-download-restore.patch
git apply ../patches/0006-nettle-archive-flags.patch
git apply ../patches/0007-download-service-lifecycle.patch
git apply ../patches/0008-reader-job-lifecycle.patch
git apply ../patches/0009-spider-handoff.patch
git apply ../patches/0010-save-page-result.patch
git apply ../patches/0011-android-lan-sharing.patch
git apply ../patches/0012-phone-library.patch
git apply ../patches/0013-ktor-android-r8.patch
git apply ../patches/0014-lan-permission-api.patch
