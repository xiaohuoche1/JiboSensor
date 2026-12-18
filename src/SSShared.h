// SSShared.h — 季伯传感器 共享定义
// 目标 iOS 15.0–17.3.1；rootless / roothide 双引擎
#ifndef SS_SHARED_H
#define SS_SHARED_H

#import <Foundation/Foundation.h>
#include <stdint.h>

#define SS_VERSION  @"0.1.0"
#define SS_DOMAIN   "local.jibo.sensor"
#define SS_STATUS   "local.jibo.sensor.status"
#define SS_CHANGED  "local.jibo.sensor/changed"

// 传感器位掩码：置位 = 屏蔽该类传感器
enum {
    SS_GYRO      = 1u << 0,   // 陀螺仪（CMMotionManager gyro + CMGyroData）
    SS_ACCEL     = 1u << 1,   // 加速度计
    SS_MAG       = 1u << 2,   // 磁力计
    SS_MOTION    = 1u << 3,   // 设备运动 / 姿态 / 耳机运动
    SS_ALTIMETER = 1u << 4,   // 气压计
    SS_PEDOMETER = 1u << 5,   // 计步
    SS_ACTIVITY  = 1u << 6,   // 运动状态识别
    SS_ALL_BITS  = 0x7fu
};

typedef struct {
    BOOL     enabled;
    BOOL     springboard;
    uint32_t mask;
} SSConfig;

SSConfig  SSDefaultConfig(void);
SSConfig  SSReadConfig(void);
void      SSNotifyChange(void);

NSString *SSKeyForBit(uint32_t bit);
uint32_t  SSBitForKey(NSString *key);
NSArray  *SSAllBits(void);

#endif