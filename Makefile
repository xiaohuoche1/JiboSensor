TARGET = iphone:clang:latest:15.0
ARCHS = arm64 arm64e
THEOS_PACKAGE_SCHEME ?= rootless
INSTALL_TARGET_PROCESSES = SpringBoard

ifeq ($(THEOS_PACKAGE_DEBUG),0)
FINALPACKAGE = 1
DEBUG = 0
endif

-include .local.mk

ADDITIONAL_CFLAGS += -Isrc

ifneq ($(shell command -v xcrun 2>/dev/null),)
TARGET_CODESIGN = /usr/bin/codesign
TARGET_CODESIGN_FLAGS = --force --sign - --timestamp=none --identifier local.jibo.sensor
JBSensorPrefs_CODESIGN_FLAGS = --force --sign - --timestamp=none --identifier local.jibo.sensor.prefs
endif

include $(THEOS)/makefiles/common.mk

TWEAK_NAME = JiboSensor
JiboSensor_FILES = src/SSTweak.m src/SSConfig.m
JiboSensor_CFLAGS = -fobjc-arc -Wall -Wextra -Wno-unused-parameter -Wno-deprecated-declarations
JiboSensor_OBJCFLAGS = -fobjc-arc -fblocks
JiboSensor_FRAMEWORKS = Foundation CoreFoundation CoreMotion UIKit
JiboSensor_LDFLAGS = -Wl,-install_name,JiboSensor.dylib

ifeq ($(THEOS_PACKAGE_SCHEME),roothide)
JiboSensor_LIBRARIES += roothide
endif

include $(THEOS_MAKE_PATH)/tweak.mk

# 设置 bundle。注意：不设 PRIVATE_FRAMEWORKS = Preferences。
# RootHide Theos 没有 Preferences.framework 的 stub，链接会报
# `ld: framework 'Preferences' not found`。PSListController 运行时在
# Preferences 进程内，动态查找即可解析，故用 dynamic_lookup。
BUNDLE_NAME = JBSensorPrefs
JBSensorPrefs_FILES = prefs/SSRootListController.m src/SSConfig.m
JBSensorPrefs_CFLAGS = -fobjc-arc -Wall -Wextra -Wno-unused-parameter -Wno-deprecated-declarations
JBSensorPrefs_OBJCFLAGS = -fobjc-arc -fblocks
JBSensorPrefs_FRAMEWORKS = Foundation UIKit CoreFoundation CoreMotion
JBSensorPrefs_INSTALL_PATH = /Library/PreferenceBundles
JBSensorPrefs_RESOURCE_DIRS = prefs/Resources
JBSensorPrefs_LDFLAGS = -Wl,-install_name,JBSensorPrefs -Wl,-undefined,dynamic_lookup

ifeq ($(THEOS_PACKAGE_SCHEME),roothide)
JBSensorPrefs_LIBRARIES += roothide
endif

include $(THEOS_MAKE_PATH)/bundle.mk

# 图标必须在 make 之前生成（见 resources.py 说明）
before-all::
	python3 resources.py

# Theos 只给 bundle 里的可执行文件签名，不生成 _CodeSignature/CodeResources。
# 这会让 `codesign --verify --strict <bundle>` 报
#   "code has no resources but signature indicates they must be present"
# 因此这里在 stage 之后对整个 bundle 目录重新做一次 adhoc 封印，
# 让资源清单真实存在、严格验签真的能通过（不是改校验标准，而是补上封印动作）。
after-stage::
	@if command -v codesign >/dev/null 2>&1; then \
	  for b in "$(THEOS_STAGING_DIR)"/Library/PreferenceBundles/*.bundle; do \
	    [ -d "$$b" ] || continue; \
	    echo "==> Seal bundle $$(basename "$$b")"; \
	    codesign --force --sign - --timestamp=none \
	             --identifier local.jibo.sensor.prefs "$$b" || exit 1; \
	  done; \
	fi