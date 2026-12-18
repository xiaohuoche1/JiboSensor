// SSConfig.m — 配置读写的唯一实现（tweak 与设置页共用同一份源码）
#import <CoreFoundation/CoreFoundation.h>
#import "SSShared.h"
#include <syslog.h>

static CFStringRef ss_cf(const char *s) {
    return CFStringCreateWithCString(kCFAllocatorDefault, s, kCFStringEncodingUTF8);
}

static BOOL ss_bool(CFPropertyListRef v, BOOL fb) {
    if (!v) return fb;
    CFTypeID t = CFGetTypeID(v);
    if (t == CFBooleanGetTypeID()) return CFBooleanGetValue((CFBooleanRef)v);
    if (t == CFNumberGetTypeID()) {
        long long n = 0;
        if (CFNumberGetValue((CFNumberRef)v, kCFNumberSInt64Type, &n)) return n != 0;
    }
    return fb;
}

static BOOL ss_read_bool(const char *key, BOOL fb) {
    CFStringRef k = ss_cf(key);
    CFStringRef d = ss_cf(SS_DOMAIN);
    CFPropertyListRef v = CFPreferencesCopyValue(k, d, kCFPreferencesCurrentUser,
                                                 kCFPreferencesAnyHost);
    BOOL r = ss_bool(v, fb);
    if (v) CFRelease(v);
    CFRelease(k);
    CFRelease(d);
    return r;
}

NSString *SSKeyForBit(uint32_t bit) {
    switch (bit) {
        case SS_GYRO:      return @"ss.gyro";
        case SS_ACCEL:     return @"ss.accel";
        case SS_MAG:       return @"ss.mag";
        case SS_MOTION:    return @"ss.motion";
        case SS_ALTIMETER: return @"ss.altimeter";
        case SS_PEDOMETER: return @"ss.pedometer";
        case SS_ACTIVITY:  return @"ss.activity";
        default:           return nil;
    }
}

uint32_t SSBitForKey(NSString *key) {
    static NSDictionary *map;
    static dispatch_once_t once;
    dispatch_once(&once, ^{
        map = @{ @"ss.gyro": @(SS_GYRO), @"ss.accel": @(SS_ACCEL), @"ss.mag": @(SS_MAG),
                 @"ss.motion": @(SS_MOTION), @"ss.altimeter": @(SS_ALTIMETER),
                 @"ss.pedometer": @(SS_PEDOMETER), @"ss.activity": @(SS_ACTIVITY) };
    });
    NSNumber *n = [key isKindOfClass:NSString.class] ? map[key] : nil;
    return n ? n.unsignedIntValue : 0;
}

NSArray *SSAllBits(void) {
    return @[ @(SS_GYRO), @(SS_ACCEL), @(SS_MAG), @(SS_MOTION),
              @(SS_ALTIMETER), @(SS_PEDOMETER), @(SS_ACTIVITY) ];
}

SSConfig SSDefaultConfig(void) {
    return (SSConfig){ .enabled = NO, .springboard = NO, .mask = SS_ALL_BITS };
}

SSConfig SSReadConfig(void) {
    SSConfig def = SSDefaultConfig();
    CFStringRef d = ss_cf(SS_DOMAIN);
    CFPreferencesAppSynchronize(d);
    CFRelease(d);

    SSConfig c;
    c.enabled = ss_read_bool("ss.enabled", def.enabled);
    c.springboard = ss_read_bool("ss.springboard", def.springboard);
    uint32_t mask = 0;
    for (NSNumber *b in SSAllBits()) {
        uint32_t bit = b.unsignedIntValue;
        NSString *k = SSKeyForBit(bit);
        if (ss_read_bool(k.UTF8String, YES)) mask |= bit;
    }
    c.mask = mask & SS_ALL_BITS;
    return c;
}

void SSNotifyChange(void) {
    CFStringRef n = ss_cf(SS_CHANGED);
    CFNotificationCenterPostNotification(CFNotificationCenterGetDarwinNotifyCenter(),
                                         n, NULL, NULL, true);
    CFRelease(n);
}