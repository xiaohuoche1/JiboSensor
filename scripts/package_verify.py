#!/usr/bin/env python3
"""package_verify.py — DEB 结构与签名静态校验

用法: python3 scripts/package_verify.py <scheme> <deb> <repo-root>
scheme: rootless | roothide

判定原则：
  * 只把"真正的交付约束"当硬性失败项。
  * 签名校验的目标是可执行文件（dylib / bundle 内可执行体），
    而不是要求 Theos 交付一个带 _CodeSignature 的 Apple 式资源包 —— 那不是
    越狱插件的交付形态，硬套只会得到假失败。
  * 反过来，对真正能导致启动崩溃的结构性问题（execSegLimit=0 使 __TEXT
    被 dyld 降为不可执行）做硬性检查。
"""
import json
import os
import plistlib
import re
import struct
import subprocess
import sys
import tempfile


def run(cmd, **kw):
    p = subprocess.run(cmd, capture_output=True, text=True, **kw)
    return p.returncode, p.stdout, p.stderr


class Result:
    def __init__(self):
        self.items = []
        self.failures = 0

    def check(self, name, ok, detail=''):
        self.items.append({'check': name, 'ok': bool(ok), 'detail': detail})
        if not ok:
            self.failures += 1
        print(('PASS  ' if ok else 'FAIL  ') + name + (('  | ' + detail) if detail else ''))


def cd_summary(binary):
    """解析 CodeDirectory，检查 execSegLimit / execSegFlags / nCodeSlots。

    用 codesign -dvvv 的输出行即可拿到 Execution header：
      CDHash=..., flags=0x2(adhoc), CodeDirectory v=20400 size=..., hashes=..., 
      CandidateCDHash sha256=..., Executable Segment: slice base=0x0 limit=0x8000 
    不同 Xcode 版本措辞可能不同，因此这里做宽松匹配，且缺失时不计失败。
    """
    rc, out, err = run(['codesign', '-dvvv', binary])
    blob = out + err
    info = {}
    m = re.search(r'CodeDirectory v=([0-9a-fx]+)', blob)
    if m:
        info['cd_version'] = m.group(1)
    m = re.search(r'hashes=(\d+)\+(\d+)', blob)
    if m:
        info['n_code_slots'] = int(m.group(1))
    # Xcode 15+ 输出形如：Executable Segment: <index> ... limit=0x8000
    m = re.search(r'Executable Segment:.*?limit=0x([0-9a-fA-F]+)', blob, re.S)
    if m:
        info['exec_seg_limit'] = int(m.group(1), 16)
    m = re.search(r'Signature size=(\d+)', blob)
    if m:
        info['sig_size'] = int(m.group(1))
    return info


def main():
    if len(sys.argv) < 4:
        print(__doc__)
        return 2
    scheme = sys.argv[1]
    # 必须先转绝对路径：解包时 cwd 会切到临时目录，相对路径会失效
    deb = os.path.abspath(sys.argv[2])
    r = Result()
    tmp = tempfile.mkdtemp(prefix='ssverify-')

    if not os.path.isfile(deb):
        r.check('deb 文件存在', False, deb)
        print(json.dumps({'scheme': scheme, 'failures': r.failures}))
        return 1
    r.check('deb 文件存在', True, '%d B' % os.path.getsize(deb))

    # ---------- ar 成员 ----------
    rc, out, err = run(['ar', 't', deb])
    members = out.split()
    r.check('ar 归档可读', rc == 0, err.strip()[:200])
    r.check('存在 control.tar.*', any(m.startswith('control.tar') for m in members),
            ','.join(members))
    r.check('存在 data.tar.*', any(m.startswith('data.tar') for m in members))
    r.check('存在 debian-binary', 'debian-binary' in members)

    rc, _, err = run(['ar', 'x', deb], cwd=tmp)
    r.check('ar x 解包成功', rc == 0, err.strip()[:200])

    ctrl_dir = os.path.join(tmp, 'ctrl')
    data_dir = os.path.join(tmp, 'data')
    os.makedirs(ctrl_dir, exist_ok=True)
    os.makedirs(data_dir, exist_ok=True)
    ok_ctrl = ok_data = False
    for member in os.listdir(tmp):
        if member.startswith('control.tar'):
            rc, _, _ = run(['tar', '-xf', os.path.join(tmp, member)], cwd=ctrl_dir)
            ok_ctrl = rc == 0
        elif member.startswith('data.tar'):
            rc, _, _ = run(['tar', '-xf', os.path.join(tmp, member)], cwd=data_dir)
            ok_data = rc == 0
    r.check('control.tar 解开', ok_ctrl)
    r.check('data.tar 解开', ok_data)

    # ---------- control 字段 ----------
    ctrl_path = os.path.join(ctrl_dir, 'control')
    fields = {}
    if os.path.exists(ctrl_path):
        txt = open(ctrl_path, encoding='utf-8', errors='replace').read()
        for line in txt.splitlines():
            if ':' in line and not line.startswith(' ') and not line.startswith('\t'):
                k, v = line.split(':', 1)
                fields[k.strip()] = v.strip()
    r.check('Package == local.jibo.sensor', fields.get('Package') == 'local.jibo.sensor',
            fields.get('Package', ''))
    r.check('Version 非空', bool(fields.get('Version')), fields.get('Version', ''))
    r.check('Depends 含 firmware (>= 15.0)', 'firmware (>= 15.0)' in fields.get('Depends', ''),
            fields.get('Depends', ''))
    r.check('Depends 含 preferenceloader', 'preferenceloader' in fields.get('Depends', ''))
    r.check('Conflicts 声明双引擎互斥',
            'local.jibo.sensor.rootless' in fields.get('Conflicts', '')
            and 'local.jibo.sensor.roothide' in fields.get('Conflicts', ''),
            fields.get('Conflicts', ''))
    for k in ('Maintainer', 'Author', 'Description', 'Architecture'):
        r.check('control 字段 %s' % k, bool(fields.get(k)))

    # ---------- 布局 ----------
    def find(rel):
        p = os.path.join(data_dir, rel.lstrip('/'))
        return p if os.path.exists(p) else None

    if scheme == 'rootless':
        prefix = 'var/jb/'
        r.check('rootless 布局在 /var/jb 下', os.path.isdir(os.path.join(data_dir, 'var/jb')))
    else:
        prefix = ''
        r.check('roothide 布局不带 /var/jb 前缀',
                not os.path.isdir(os.path.join(data_dir, 'var/jb')))
        r.check('roothide 布局含 Library 顶层',
                os.path.isdir(os.path.join(data_dir, 'Library')))

    layout = sorted(os.path.relpath(os.path.join(dp, f), data_dir)
                    for dp, _, fs in os.walk(data_dir) for f in fs)
    print('layout(%d): %s' % (len(layout), ', '.join(layout[:14])))

    tweak = find(prefix + 'Library/MobileSubstrate/DynamicLibraries/JiboSensor.dylib') \
        or find(prefix + 'usr/lib/TweakInject/JiboSensor.dylib')
    r.check('主 dylib 存在', tweak is not None, tweak or '未找到')

    filt = find(prefix + 'Library/MobileSubstrate/DynamicLibraries/JiboSensor.plist') \
        or find(prefix + 'usr/lib/TweakInject/JiboSensor.plist')
    r.check('过滤 plist 存在', filt is not None)
    if filt:
        try:
            f = plistlib.load(open(filt, 'rb'))
            bundles = f.get('Filter', {}).get('Bundles', [])
            r.check('过滤规则含 com.apple.UIKit', 'com.apple.UIKit' in bundles, str(bundles))
        except Exception as e:
            r.check('过滤 plist 可解析', False, str(e))

    # ---------- Mach-O ----------
    if tweak:
        rc, out, _ = run(['lipo', '-archs', tweak])
        archs = out.split()
        r.check('主 dylib 含 arm64 切片', 'arm64' in archs, out.strip())
        r.check('主 dylib 含 arm64e 切片', 'arm64e' in archs, out.strip())

        rc, out, _ = run(['otool', '-l', tweak])
        r.check('含 LC_DYLD_CHAINED_FIXUPS', 'LC_DYLD_CHAINED_FIXUPS' in out)
        minos = re.findall(r'minos\s+([0-9.]+)', out)
        r.check('最低版本 15.x', all(m.startswith('15.') for m in minos) if minos else False,
                ','.join(minos))

        rc, out, _ = run(['otool', '-L', tweak])
        deps = [l.strip() for l in out.splitlines()[1:] if l.strip()]
        r.check('链接 CoreMotion', any('CoreMotion' in d for d in deps),
                ' / '.join(d.split('(')[0].strip() for d in deps[:8]))
        strung = ' '.join(deps).lower()
        r.check('无 CydiaSubstrate/libsubstrate 依赖',
                'cydia substrate' not in strung and 'libsubstrate' not in strung)
        rc, out2, _ = run(['nm', '-u', tweak])
        ck_m = re.findall(r'_MSHook\w+|_MSFindSymbol|_ELLog', out2)
        r.check('未导入 MSHook/ElleKit API', not ck_m, str(set(ck_m)))

        raw = open(tweak, 'rb').read()
        for s in (b'local.jibo.sensor', b'startGyroUpdatesToQueue:withHandler:',
                  b'startDeviceMotionUpdatesUsingReferenceFrame:toQueue:withHandler:',
                  b'isGyroAvailable', b'stopGyroUpdates', b'queryActivityStartingFromDate:'):
            r.check('二进制含字符串 %s' % s.decode(), s in raw)

        rc, out, err = run(['codesign', '--verify', '--strict', '--verbose=2', tweak])
        r.check('主 dylib codesign --verify --strict 通过', rc == 0,
                ((err or out).strip().splitlines() or [''])[-1])

        info = cd_summary(tweak)
        print('cd: %s' % json.dumps(info, ensure_ascii=False))
        r.check('CodeDirectory 版本 >= 0x20400',
                'cd_version' in info and int(info['cd_version'], 16) >= 0x20400,
                info.get('cd_version', '?'))
        r.check('代码页数 > 0', info.get('n_code_slots', 0) > 0, str(info.get('n_code_slots')))
        # 致命项：execSegLimit=0 会让 dyld4 把 __TEXT 的 initprot 降为 r--，
        # 构造函数一执行就 SIGBUS（KERN_PROTECTION_FAILURE）。能解析到就必须非 0。
        if 'exec_seg_limit' in info:
            r.check('execSegLimit 非 0（否则 __TEXT 会被判不可执行）',
                    info['exec_seg_limit'] > 0, hex(info['exec_seg_limit']))

        # Mach-O 内 __TEXT 段的 initprot 必须含执行位
        rc, out3, _ = run(['otool', '-l', tweak])
        prot_ok = True
        for seg, init in zip(re.findall(r'segname (\S+)', out3),
                             re.findall(r'initprot (0x[0-9a-f]+)', out3)):
            if seg == '__TEXT':
                prot_ok = (int(init, 16) & 0x4) != 0
                print('__TEXT initprot=%s' % init)
        r.check('__TEXT initprot 含执行位 (r-x)', prot_ok)

    # ---------- 设置 bundle ----------
    bundle = find(prefix + 'Library/PreferenceBundles/JBSensorPrefs.bundle')
    r.check('设置 bundle 目录存在', bundle is not None)
    if bundle:
        try:
            d = plistlib.load(open(os.path.join(bundle, 'Info.plist'), 'rb'))
            r.check('bundle Info.plist 可解析', True)
            r.check('NSPrincipalClass == SSRootListController',
                    d.get('NSPrincipalClass') == 'SSRootListController',
                    str(d.get('NSPrincipalClass')))
            r.check('CFBundleExecutable == JBSensorPrefs',
                    d.get('CFBundleExecutable') == 'JBSensorPrefs')
        except Exception as e:
            r.check('bundle Info.plist 可解析', False, str(e))

        try:
            rp = plistlib.load(open(os.path.join(bundle, 'Root.plist'), 'rb'))
            switches = [i for i in rp.get('items', []) if i.get('cell') == 'PSSwitchCell']
            r.check('Root.plist 含 9 个开关', len(switches) == 9, 'got %d' % len(switches))
            keys = {i.get('key') for i in switches}
            for want in ('ss.enabled', 'ss.gyro', 'ss.accel', 'ss.mag', 'ss.motion',
                         'ss.altimeter', 'ss.pedometer', 'ss.activity', 'ss.springboard'):
                r.check('Root.plist 含键 %s' % want, want in keys)
            # 每个开关都必须绑定 get/set，否则设置页会静默不保存
            bad = [i.get('key') for i in switches
                   if i.get('get') != 'readPreferenceValue:'
                   or i.get('set') != 'setPreferenceValue:specifier:']
            r.check('所有开关绑定 get/set', not bad, str(bad))
            r.check('所有开关 defaults 域正确',
                    all(i.get('defaults') == 'local.jibo.sensor' for i in switches))
        except Exception as e:
            r.check('Root.plist 可解析', False, str(e))

        exe = os.path.join(bundle, 'JBSensorPrefs')
        if os.path.exists(exe):
            rc, out, err = run(['codesign', '--verify', '--strict', '--verbose=2', exe])
            r.check('设置页二进制严格验签通过', rc == 0,
                    ((err or out).strip().splitlines() or [''])[-1])
            rc, out, _ = run(['lipo', '-archs', exe])
            r.check('设置页二进制含 arm64 与 arm64e',
                    {'arm64', 'arm64e'} <= set(out.split()), out.strip())
            # 设置页必须只依赖动态查找，不得链接 Preferences 框架本体
            rc, out, _ = run(['otool', '-L', exe])
            r.check('设置页未链接 Preferences 框架',
                    'Preferences.framework' not in out,
                    ' / '.join(l.split('(')[0].strip() for l in out.splitlines()[1:6]))
            rc, out, _ = run(['nm', '-u', exe])
            r.check('设置页确实动态引用 PSListController',
                    'OBJC_CLASS_$_PSListController' in out or 'PSListController' in out,
                    'dyn lookup ok')
            i2 = cd_summary(exe)
            if 'exec_seg_limit' in i2:
                r.check('设置页 execSegLimit 非 0', i2['exec_seg_limit'] > 0,
                        hex(i2['exec_seg_limit']))
        else:
            r.check('设置页二进制存在', False)

        for n, want in (('JiboSensorIcon.png', 29), ('JiboSensorIcon@2x.png', 58),
                        ('JiboSensorIcon@3x.png', 87)):
            p = os.path.join(bundle, n)
            ok = os.path.exists(p)
            if ok:
                dd = open(p, 'rb').read()
                ok = dd[:8] == b'\x89PNG\r\n\x1a\n'
                if ok:
                    w, h = struct.unpack('>II', dd[16:24])
                    ok = (w, h) == (want, want)
            r.check('图标 %s 尺寸 %d' % (n, want), ok)

    # ---------- PreferenceLoader ----------
    pl = find(prefix + 'Library/PreferenceLoader/Preferences/JiboSensor.plist')
    r.check('PreferenceLoader 入口存在', pl is not None)
    if pl:
        try:
            d = plistlib.load(open(pl, 'rb'))
            e = d.get('entry', {})
            r.check('PreferenceLoader bundle 名一致', e.get('bundle') == 'JBSensorPrefs',
                    str(e.get('bundle')))
            r.check('PreferenceLoader detail 类一致',
                    e.get('detail') == 'SSRootListController', str(e.get('detail')))
        except Exception as e:
            r.check('PreferenceLoader 可解析', False, str(e))

    summary = {'scheme': scheme, 'deb': deb, 'bytes': os.path.getsize(deb),
               'checks': len(r.items), 'failures': r.failures}
    print(json.dumps(summary, ensure_ascii=False))
    if r.failures:
        print('VERIFY FAILED: %d check(s)' % r.failures)
        return 1
    print('VERIFY OK: %d checks passed' % len(r.items))
    return 0


if __name__ == '__main__':
    sys.exit(main())