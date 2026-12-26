[app]
title = THANA RTL Mobile
package.name = thanartlmobile
package.domain = org.thana

source.dir = .
source.include_exts = py,png,jpg,kv,atlas,v,sv,html,css,js
source.include_patterns = bin_arm64/*,تحديات/*

version = 1.0
requirements = python3,kivy==2.3.0

orientation = portrait
fullscreen = 0

android.permissions = INTERNET,READ_EXTERNAL_STORAGE,WRITE_EXTERNAL_STORAGE
android.api = 33
android.minapi = 21
android.ndk = 25b
android.archs = arm64-v8a
android.allow_backup = True
android.accept_sdk_license = True

[buildozer]
log_level = 2
warn_on_root = 0
