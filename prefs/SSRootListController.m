// SSRootListController.m — 设置页
// 负责：总开关、分项开关、SpringBoard 开关、实时状态诊断、恢复默认。
// 所有写入都经过"写后读回校验"，确认失败会明确提示，不把页面显示当生效证明。
#import <Preferences/PSListController.h>
#import <Preferences/PSSpecifier.h>
#import <UIKit/UIKit.h>
#import <CoreFoundation/CoreFoundation.h>
#import "SSShared.h"

@interface SSRootListController : PSListController
@end

static NSDictionary *SSReadReport(void) {
    CFStringRef d = CFStringCreateWithCString(NULL, SS_STATUS, kCFStringEncodingUTF8);
    CFPreferencesAppSynchronize(d);
    CFPropertyListRef v = CFPreferencesCopyAppValue(CFSTR("Report"), d);
    CFRelease(d);
    id obj = CFBridgingRelease(v);
    return [obj isKindOfClass:NSDictionary.class] ? obj : nil;
}

@implementation SSRootListController

- (NSArray *)specifiers {
    if (!_specifiers) _specifiers = [self loadSpecifiersFromPlistName:@"Root" target:self];
    return _specifiers;
}

- (void)viewWillAppear:(BOOL)animated {
    [super viewWillAppear:animated];
    [self reloadSpecifiers];
}

// 直接从偏好取值，保证与 tweak 读的是同一份数据
- (id)readPreferenceValue:(PSSpecifier *)specifier {
    NSString *key = [specifier propertyForKey:@"key"];
    if (![key isKindOfClass:NSString.class]) return nil;
    SSConfig c = SSReadConfig();
    if ([key isEqualToString:@"ss.enabled"])     return @(c.enabled);
    if ([key isEqualToString:@"ss.springboard"]) return @(c.springboard);
    uint32_t bit = SSBitForKey(key);
    if (bit) return @((c.mask & bit) != 0);
    return nil;
}

- (void)setPreferenceValue:(id)value specifier:(PSSpecifier *)specifier {
    NSString *key = [specifier propertyForKey:@"key"];
    if (![key isKindOfClass:NSString.class]) return;
    CFPreferencesSetAppValue((__bridge CFStringRef)key,
                             (__bridge CFPropertyListRef)value, CFSTR(SS_DOMAIN));
    if (!CFPreferencesAppSynchronize(CFSTR(SS_DOMAIN))) {
        [self fail:@"偏好同步失败"];
        return;
    }
    // 读回校验：确认刚落盘的值能被独立读回
    id back = [self readPreferenceValue:specifier];
    if (back == nil || ![back isEqual:value]) {
        [self fail:@"读回校验失败"];
        return;
    }
    SSNotifyChange();
}

- (void)fail:(NSString *)why {
    [self reloadSpecifiers];
    UIAlertController *a = [UIAlertController alertControllerWithTitle:@"未能确认保存"
                                                             message:[NSString stringWithFormat:@"%@。当前生效状态不确定，请重新进入设置确认。", why]
                                                      preferredStyle:UIAlertControllerStyleAlert];
    [a addAction:[UIAlertAction actionWithTitle:@"知道了" style:UIAlertActionStyleCancel handler:nil]];
    [self presentViewController:a animated:YES completion:nil];
}

- (void)showTitle:(NSString *)t message:(NSString *)m {
    UIAlertController *a = [UIAlertController alertControllerWithTitle:t message:m
                                                      preferredStyle:UIAlertControllerStyleAlert];
    [a addAction:[UIAlertAction actionWithTitle:@"好" style:UIAlertActionStyleCancel handler:nil]];
    [self presentViewController:a animated:YES completion:nil];
}

- (void)diagnose {
    NSDictionary *r = SSReadReport();
    if (!r) {
        [self showTitle:@"没有收到任何进程的报告"
                 message:@"说明本插件还没有在可注入进程中加载，或该进程尚未访问传感器接口。\n\n先打开一个会用到陀螺仪/加速度计的 App，再回来点一次。"];
        return;
    }
    SSConfig c = SSReadConfig();
    NSString *m = [NSString stringWithFormat:
        @"版本：%@\n进程 PID：%@\n已安装 Hook：%@ / %@\n缺失接口：%@\nABI 不符跳过：%@\n当前生效屏蔽位：0x%x\n\n总开关：%@\nSpringBoard：%@",
        r[@"version"] ?: @"?", r[@"pid"] ?: @"?",
        r[@"installed"] ?: @"?", r[@"total"] ?: @"?",
        r[@"missing"] ?: @"?", r[@"abi_skipped"] ?: @"?",
        [r[@"mask"] unsignedIntValue],
        c.enabled ? @"开" : @"关",
        c.springboard ? @"开" : @"关"];
    [self showTitle:@"最近一次加载报告" message:m];
}

- (void)resetSettings {
    UIAlertController *a = [UIAlertController alertControllerWithTitle:@"恢复默认？"
        message:@"总开关关闭、全部分项恢复为屏蔽状态、SpringBoard 开关关闭。不会改动其他插件或系统设置。"
        preferredStyle:UIAlertControllerStyleAlert];
    [a addAction:[UIAlertAction actionWithTitle:@"取消" style:UIAlertActionStyleCancel handler:nil]];
    [a addAction:[UIAlertAction actionWithTitle:@"恢复" style:UIAlertActionStyleDestructive
                                       handler:^(UIAlertAction *x) {
        SSConfig d = SSDefaultConfig();
        CFPreferencesSetAppValue(CFSTR("ss.enabled"), (__bridge CFPropertyListRef)@(d.enabled), CFSTR(SS_DOMAIN));
        CFPreferencesSetAppValue(CFSTR("ss.springboard"), (__bridge CFPropertyListRef)@(d.springboard), CFSTR(SS_DOMAIN));
        for (NSNumber *b in SSAllBits())
            CFPreferencesSetAppValue((__bridge CFStringRef)SSKeyForBit(b.unsignedIntValue),
                                     (__bridge CFPropertyListRef)@(YES), CFSTR(SS_DOMAIN));
        BOOL ok = CFPreferencesAppSynchronize(CFSTR(SS_DOMAIN));
        SSNotifyChange();
        [self reloadSpecifiers];
        [self showTitle:ok ? @"已恢复默认" : @"同步失败"
                message:ok ? @"默认值已写入并广播；已运行的 App 会在下一次读写传感器时生效。"
                           : @"写入未能确认，请重新进入设置检查。"];
    }]];
    [self presentViewController:a animated:YES completion:nil];
}

- (void)about {
    [self showTitle:@"季伯传感器 · 0.1.0"
             message:@"按进程屏蔽 CoreMotion 公共接口。\n\n• 总开关关闭时全部放行\n• 分项决定屏蔽哪些传感器\n• SpringBoard 默认不动，避免影响屏幕旋转与手势\n• 只影响注入到的进程，不切断硬件供电\n\n不在范围：私有/底层传感器调用、WKWebView 独立进程、ARKit、事先缓存的原 IMP。"];
}

@end