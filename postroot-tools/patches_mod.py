#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""取得最高权限后的库补丁 / 后台补丁移植版（适配 2026.26.300.12 INFOZ AMD + toolkit 工具箱）。

来源 tesla-rootssh 的 mcu_mod.py / car_patch.py / tesla_groups.py，但不再照搬
200.11 的硬编码偏移：所有布尔能力函数入口通过车机 ELF 的 .dynsym 动态定位
（car_elf.py），换固件/OTA 后自动重新解析。只收录能在 300.12 上安全按符号定位的：

  autoshift  自动换挡（GUI + VAPI：isSmartShiftEnabled / isSmartShiftAllowed 恒 true）
  tlscc      TLSSC（GUI + VAPI：hasFSDStopsControl / hasFSDFollowCipvOnGreen /
             isFSDStopsControlAllowed / hasFSDStopsMaps / isStopsApprovedCountryCode /
             isStopsLocationApproved 恒 true）
  traction   牵引力控制滑块恒显示（hasTractionControlSlider）
  fsd        FSD 控制权 / 全能力放开（VehicleUtils + DasUtils 共 24 个函数恒 true）
  vent       副驾出风关闭 + 欢迎动画（supportsVentShutoff / supportsVehicleIntro）
  theater    剧场全档位视频 / 挡内全屏（theaterAllowed / allowVideoPlaybackInAllGears /
             fullscreenAppsInGearAllowed；Boombox 的 9 处内部偏移未移植）
  webcam_full 摄像头全能力放开（三库 10+1 个符号 + WebCamSettings::isAvailable）
  live       实时画面（QtCarServer hasWebcamFeature + GUI WebcamSwitch 去 premium 门控
             + hermes-livestream 去 is-factory-gated 门控 + GUI_mobileCameraAccessEnabled）
  dashcam    哨兵远程录像回放（QtCarServer/GUI 的 hasMobileDashcamViewer /
             mobileDashcamViewerEnabled / hasWebcamFeature + WebcamSwitch + 标志文件）
  noflash    开摄像头不闪灯（WebcamCommandHandler::headlightTimerTick 入口 31 c0 c3）
  noelon     禁用后台服务（17 个 sleep 桩）+ 封堵 odin 三个网络脚本

未移植（无法在 300.12 安全按符号定位，硬搬 200.11 偏移风险高）：
  otahide（工具箱自带 OTA 拦截 runtime 功能已覆盖）、summon 1000m float 偏移、
  drivemodes 的加速模式/AP 限速/USS 内部指令、theater 的 Boombox 9 处、
  SR 显示增强 / 路口鸟瞰（参考项目只认 200.11 两种构建 SHA-256）。

工具箱联动：启用模块后自动生成车机侧幂等脚本
/home/tesla/tesla-postroot-boot.sh，并在 tesla.toolbox 的 custom_cards.json 里
写入/更新一张 show_persist+persist_enabled 的自定义卡片，persist_cmd 每轮
reconcile（开机 / S3 唤醒 / 换挡 / QtCar 重启 / 每约 60 秒）都会执行该脚本，
重新 bind-mount 已启用的补丁并拉起 keepalive。

子命令：
  --list
  --status
  --apply id[,id...]
  --revert id[,id...]
  --revert-all
  --autostart           只按当前已启用模块重写启动脚本 + 工具箱卡片
"""
import os
import sys
import json
import base64
import argparse
from datetime import datetime

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
import car_ssh  # noqa: E402
import car_elf  # noqa: E402
import trs_state  # noqa: E402

CAR_MENU = "/home/tesla/car-menu"
STATE_FILE = "/home/tesla/.postroot_state.json"
BOOT_SH = "/home/tesla/tesla-postroot-boot.sh"
BOOT_LOG = "/home/tesla/.postroot-boot.log"
CUSTOM_CARDS = "/opt/games/var/WebApp.tesla.toolbox/custom_cards.json"
CUSTOM_CARD_ID = "postroot_toolkit"
XPIN = "/sys/kernel/security/xpin/enforce"
FLAG_DASHCAM = "/tmp/dashcam/remote_dashcam_enabled"
FLAG_PHOTO = "/tmp/dashcam/remote_photobooth_enabled"
HERMES_RUN = "/etc/sv/hermes-livestream/run"
HERMES_COPY = CAR_MENU + "/hermes-livestream.run"
HERMES_ORIG = CAR_MENU + "/hermes-livestream.run.orig"

LIBS = {
    "QCS": {"path": "/usr/tesla/UI/bin/QtCarServer",
            "copy": CAR_MENU + "/QtCarServer.patch", "mode": "755",
            "svc": "qtcar-carserver"},
    "GUI": {"path": "/usr/tesla/UI/lib/libQtCarGUI.so.1.0.0",
            "copy": CAR_MENU + "/libGUI.patch", "mode": "644",
            "svc": "qtcar"},
    "VAPI": {"path": "/usr/tesla/UI/lib/libQtCarVAPI.so.1.0.0",
             "copy": CAR_MENU + "/libVAPI.patch", "mode": "644",
             "svc": "qtcar-vehicle"},
}

TRUE5 = "b001c39090"   # mov al,1; ret; nop; nop
FALSE5 = "b000c39090"  # mov al,0; ret; nop; nop
HEADLIGHT_NEW = "31c0c3"  # xor eax,eax; ret

# 工具箱 Runtime EAP 卡片里的 自动换挡 / 摄像头 DataValue 参数：保留下来，
# 统一由 5 秒 keepalive 维护（写入 eap-keepalive.sh 读取的 keepalive-extra.conf）。
AUTOSTART_SDV = {
    "FEATURE_autoshiftDREnabled": "true",
    "GUI_autoshiftDR": "true",
    "FEATURE_CamViewerServiceEnabled": "true",
    "FEATURE_webcamEnabled": "true",
    "FEATURE_cameraEnabled": "true",
    "GUI_CamViewerServiceEnabled": "true",
    "GUI_mobileAccessEnabled": "true",
    "GUI_mobileCameraAccessEnabled": "true",
}
KEEPALIVE_DIR = "/home/thirdparty/eap-patch"
KEEPALIVE_SH = KEEPALIVE_DIR + "/eap-keepalive.sh"
KEEPALIVE_EXTRA = KEEPALIVE_DIR + "/keepalive-extra.conf"

WEBCAM_SYMS = [
    ("hasWebcamCapabilities", "_ZN12VehicleUtils21hasWebcamCapabilitiesEv"),
    ("hasWebcamFeature", "_ZN12VehicleUtils16hasWebcamFeatureEv"),
    ("hasMobileDashcamViewer", "_ZN12VehicleUtils22hasMobileDashcamViewerEv"),
    ("mobileDashcamViewerEnabled", "_ZN12VehicleUtils26mobileDashcamViewerEnabledEv"),
    ("webcamSupportsSummon", "_ZN12VehicleUtils20webcamSupportsSummonEv"),
    ("hasSentryPreviewsFeature", "_ZN12VehicleUtils24hasSentryPreviewsFeatureEv"),
    ("hasSentryPreviewsEnabled", "_ZN12VehicleUtils24hasSentryPreviewsEnabledEv"),
    ("webcamSupportsSelfie", "_ZN12VehicleUtils20webcamSupportsSelfieEv"),
    ("isCabinCameraEnabled", "_ZN12VehicleUtils20isCabinCameraEnabledEv"),
    ("remotePhotoboothEnabled", "_ZN12VehicleUtils23remotePhotoboothEnabledEv"),
]
WEBCAM_INT_ONLY = ("webcamInteriorOnlyMode", "_ZN12VehicleUtils22webcamInteriorOnlyModeEv")
GUI_WEBCAM_EXTRA = ("WebCamSettings::isAvailable", "_ZN14WebCamSettings11isAvailableEv")

FSD_UTILS_SYMS = [
    ("hasFSDControl", "_ZN12VehicleUtils13hasFSDControlEv"),
    ("isCarLocalizedToFsdApprovedRegion", "_ZN12VehicleUtils33isCarLocalizedToFsdApprovedRegionEv"),
    ("hasFsdApp", "_ZN12VehicleUtils9hasFsdAppEv"),
    ("allowFSDControl", "_ZN12VehicleUtils15allowFSDControlEv"),
    ("allowAutoEnableFsd", "_ZN12VehicleUtils18allowAutoEnableFsdEv"),
    ("hasStartFsdFromPark", "_ZN12VehicleUtils19hasStartFsdFromParkEv"),
    ("startFsdFromFsdPanelEnabled", "_ZN12VehicleUtils27startFsdFromFsdPanelEnabledEv"),
    ("enableStartFsdFromParkPreference", "_ZN12VehicleUtils32enableStartFsdFromParkPreferenceEv"),
    ("hasFsdDestinationBehavior", "_ZN12VehicleUtils25hasFsdDestinationBehaviorEv"),
]
FSD_DAS_SYMS = [
    ("startFsdFromParkEnabled", "_ZN8DasUtils23startFsdFromParkEnabledEv"),
    ("hasFullSelfDriving", "_ZN8DasUtils18hasFullSelfDrivingEv"),
    ("fullSelfDrivingEnabled", "_ZN8DasUtils22fullSelfDrivingEnabledEv"),
]
TLSCC_SYMS = [
    ("hasFSDStopsControl", "_ZN12VehicleUtils18hasFSDStopsControlEv"),
    ("hasFSDFollowCipvOnGreen", "_ZN12VehicleUtils23hasFSDFollowCipvOnGreenEv"),
    ("isFSDStopsControlAllowed", "_ZN12VehicleUtils24isFSDStopsControlAllowedEv"),
    ("hasFSDStopsMaps", "_ZN12VehicleUtils15hasFSDStopsMapsEv"),
    ("isStopsLocationApproved", "_ZN12VehicleUtils23isStopsLocationApprovedEv"),
    ("isStopsApprovedCountryCode", "_ZN12VehicleUtils26isStopsApprovedCountryCodeEv"),
]

MODULES = {
    "autoshift": {
        "title": "自动换挡（GUI+VAPI 4 处符号）",
        "patches": {
            "GUI": [("isSmartShiftEnabled", "_ZN12VehicleUtils19isSmartShiftEnabledEv", TRUE5),
                    ("isSmartShiftAllowed", "_ZN12VehicleUtils19isSmartShiftAllowedEv", TRUE5)],
            "VAPI": [("isSmartShiftEnabled", "_ZN12VehicleUtils19isSmartShiftEnabledEv", TRUE5),
                     ("isSmartShiftAllowed", "_ZN12VehicleUtils19isSmartShiftAllowedEv", TRUE5)],
        },
        "sdv": {"FEATURE_autoshiftDREnabled": "true", "GUI_autoshiftDR": "true"},
    },
    "tlscc": {
        "title": "TLSSC（GUI+VAPI 符号）",
        "patches": {
            "GUI": [(n, s, TRUE5) for n, s in TLSCC_SYMS],
            "VAPI": [(n, s, TRUE5) for n, s in TLSCC_SYMS],
        },
    },
    "traction": {
        "title": "牵引力控制滑块恒显示",
        "patches": {
            "GUI": [("hasTractionControlSlider", "_ZN12VehicleUtils24hasTractionControlSliderEv", TRUE5, True)],
            "VAPI": [("hasTractionControlSlider", "_ZN12VehicleUtils24hasTractionControlSliderEv", TRUE5, True)],
        },
    },
    "fsd": {
        "title": "FSD 控制权 / 全能力放开（24 个符号）",
        "patches": {
            "GUI": [(n, s, TRUE5) for n, s in FSD_UTILS_SYMS + FSD_DAS_SYMS],
            "VAPI": [(n, s, TRUE5) for n, s in FSD_UTILS_SYMS + FSD_DAS_SYMS],
        },
    },
    "vent": {
        "title": "副驾出风关闭 + 欢迎动画",
        "patches": {
            "GUI": [("supportsVentShutoff", "_ZN12VehicleUtils19supportsVentShutoffEv", TRUE5),
                    ("supportsVehicleIntro", "_ZN12VehicleUtils20supportsVehicleIntroEv", TRUE5)],
            "VAPI": [("supportsVentShutoff", "_ZN12VehicleUtils19supportsVentShutoffEv", TRUE5, True)],
        },
    },
    "theater": {
        "title": "剧场全档位视频 / 挡内全屏",
        "patches": {
            "GUI": [("TheaterManager::theaterAllowed", "_ZN14TheaterManager14theaterAllowedEi", TRUE5),
                    ("VideoManager::allowVideoPlaybackInAllGears",
                     "_ZN12VideoManager28allowVideoPlaybackInAllGearsEv", TRUE5),
                    ("fullscreenAppsInGearAllowed",
                     "_ZN12VehicleUtils27fullscreenAppsInGearAllowedEv", TRUE5)],
        },
    },
    "webcam_full": {
        "title": "摄像头全能力放开（三库符号）",
        "patches": {
            "QCS": [(n, s, TRUE5, True) for n, s in WEBCAM_SYMS],
            "GUI": [(n, s, TRUE5, True) for n, s in WEBCAM_SYMS] +
                   [("WebCamSettings::isAvailable", "_ZN14WebCamSettings11isAvailableEv", TRUE5, True)],
            "VAPI": [(n, s, TRUE5, True) for n, s in WEBCAM_SYMS] +
                    [(WEBCAM_INT_ONLY[0], WEBCAM_INT_ONLY[1], FALSE5, True)],
        },
        "flags": [FLAG_DASHCAM, FLAG_PHOTO],
        "sdv": {"FEATURE_CamViewerServiceEnabled": "true",
                "GUI_CamViewerServiceEnabled": "true"},
    },
    "live": {
        "title": "实时画面（hermes-livestream 去门控 + WebcamSwitch）",
        "patches": {
            "QCS": [("hasWebcamFeature", "_ZN12VehicleUtils16hasWebcamFeatureEv", TRUE5, True)],
            "GUI": [("__WEBCAM_SWITCH_JE__", "_ZN12WebcamSwitch12updateSwitchEv", "")],
        },
        "hermes": True,
        "sdv": {"GUI_mobileCameraAccessEnabled": "true"},
    },
    "dashcam": {
        "title": "哨兵远程录像回放（三入口 + GUI 守卫）",
        "patches": {
            "QCS": [("hasMobileDashcamViewer", "_ZN12VehicleUtils22hasMobileDashcamViewerEv", TRUE5, True),
                    ("mobileDashcamViewerEnabled", "_ZN12VehicleUtils26mobileDashcamViewerEnabledEv", TRUE5, True),
                    ("hasWebcamFeature", "_ZN12VehicleUtils16hasWebcamFeatureEv", TRUE5, True)],
            "GUI": [("hasMobileDashcamViewer", "_ZN12VehicleUtils22hasMobileDashcamViewerEv", TRUE5, True),
                    ("mobileDashcamViewerEnabled", "_ZN12VehicleUtils26mobileDashcamViewerEnabledEv", TRUE5, True),
                    ("__WEBCAM_SWITCH_JE__", "_ZN12WebcamSwitch12updateSwitchEv", "")],
        },
        "flags": [FLAG_DASHCAM],
        "sdv": {"FEATURE_CamViewerServiceEnabled": "true",
                "GUI_CamViewerServiceEnabled": "true"},
    },
    "noflash": {
        "title": "开摄像头不闪灯（headlightTimerTick 短路）",
        "patches": {
            "QCS": [("headlightTimerTick", "_ZN20WebcamCommandHandler18headlightTimerTickEv",
                     HEADLIGHT_NEW, True)],
        },
    },
    "autopark": {
        "title": "自动泊车能力门控（hasAutoPark/hasSelfPark/hasEasySelfPark/hasTeslaAutopark 恒 true）",
        "patches": {
            "QCS": [
                ("hasAutoPark", "_ZN12VehicleUtils11hasAutoParkEv", TRUE5, True),
                ("hasSelfPark", "_ZN12VehicleUtils11hasSelfParkEv", TRUE5, True),
                ("hasEasySelfPark", "_ZN12VehicleUtils15hasEasySelfParkEv", TRUE5, True),
                ("hasTeslaAutopark", "_ZN12VehicleUtils16hasTeslaAutoparkEv", TRUE5, True),
            ],
            "GUI": [
                ("hasAutoPark", "_ZN12VehicleUtils11hasAutoParkEv", TRUE5, True),
                ("hasSelfPark", "_ZN12VehicleUtils11hasSelfParkEv", TRUE5, True),
                ("hasEasySelfPark", "_ZN12VehicleUtils15hasEasySelfParkEv", TRUE5, True),
                ("hasTeslaAutopark", "_ZN12VehicleUtils16hasTeslaAutoparkEv", TRUE5, True),
            ],
            "VAPI": [
                ("hasAutoPark", "_ZN12VehicleUtils11hasAutoParkEv", TRUE5, True),
                ("hasSelfPark", "_ZN12VehicleUtils11hasSelfParkEv", TRUE5, True),
                ("hasEasySelfPark", "_ZN12VehicleUtils15hasEasySelfParkEv", TRUE5, True),
                ("hasTeslaAutopark", "_ZN12VehicleUtils16hasTeslaAutoparkEv", TRUE5, True),
            ],
        },
    },
    "autopark_ui": {
        "title": "自动泊车 UI 模式（useTeslaAutopark/useTeslaAutopark3/useFsdPanelForAutopark 恒 true）",
        "patches": {
            "QCS": [
                ("useTeslaAutopark", "_ZN12VehicleUtils16useTeslaAutoparkEv", TRUE5, True),
                ("useTeslaAutopark3", "_ZN12VehicleUtils17useTeslaAutopark3Ev", TRUE5, True),
                ("useFsdPanelForAutopark", "_ZN12VehicleUtils22useFsdPanelForAutoparkEv", TRUE5, True),
            ],
            "GUI": [
                ("useTeslaAutopark", "_ZN12VehicleUtils16useTeslaAutoparkEv", TRUE5, True),
                ("useTeslaAutopark3", "_ZN12VehicleUtils17useTeslaAutopark3Ev", TRUE5, True),
                ("useFsdPanelForAutopark", "_ZN12VehicleUtils22useFsdPanelForAutoparkEv", TRUE5, True),
            ],
            "VAPI": [
                ("useTeslaAutopark", "_ZN12VehicleUtils16useTeslaAutoparkEv", TRUE5, True),
                ("useTeslaAutopark3", "_ZN12VehicleUtils17useTeslaAutopark3Ev", TRUE5, True),
                ("useFsdPanelForAutopark", "_ZN12VehicleUtils22useFsdPanelForAutoparkEv", TRUE5, True),
            ],
        },
    },
    "summon": {
        "title": "智能召唤距离限值 1000m（GUI 2 处浮点）",
        "summon": True,
    },
    "noelon": {
        "title": "禁用后台服务 + 封堵 odin 远程执行面",
        "noelon": True,
    },
}

NOELON_SVCS = [
    "hermes-teleforce", "service-shell", "screenshare", "hermes-grablogs",
    "hermes-eventlogs", "hermes-historylogs", "hermes-livestream",
    "hermes-dynamic-triggers", "data-upload-manager", "canlogs",
    "urgent-canlogs", "gtw-logger", "drmlognotify", "paniclognotify",
    "crashlognotify", "shell-history-monitor", "bwlogger",
]
NE_STUB = CAR_MENU + "/no_elon/disabled.run"
NE_MARK = "#__no_elon_stub__"
ODIN_W = CAR_MENU + "/odin"
ODIN_FILES = [
    ("/opt/odin/odin_bundle/odin_bundle/networks/Common/lib/ICE_INFO_EXECUTE-SCRIPT.py",
     "ICE_INFO_EXECUTE-SCRIPT.py", "inputScript.value", "inputScriptX.value"),
    ("/opt/odin/odin_bundle/odin_bundle/networks/Common/lib/ICE_INFO_SV-COMMAND.py",
     "ICE_INFO_SV-COMMAND.py", "inputAction.value", "inputActionX.value"),
    ("/opt/odin/odin_bundle/odin_bundle/networks/Gen3/lib/CID_EXEC.py",
     "CID_EXEC.py", "path.value", "pathX.value"),
]


def shq(s):
    return "'" + str(s).replace("'", "'\\''") + "'"


def b64(s):
    if isinstance(s, str):
        s = s.encode("utf-8")
    return base64.b64encode(s).decode("ascii")


def hex_to_printf(hexstr):
    raw = bytes.fromhex(hexstr)
    return "".join("\\%03o" % b for b in raw)


def dd_cmd(path, off, hexstr):
    return "printf %s | dd of=%s bs=1 seek=%d conv=notrunc 2>/dev/null" % (
        shq(hex_to_printf(hexstr)), shq(path), int(off))


def _out(o, e):
    return (o or e or "").strip()


def get_state():
    ok, o, e = car_ssh.ssh_ok("cat %s 2>/dev/null" % STATE_FILE, timeout=30)
    if ok and (o or "").strip():
        try:
            d = json.loads(o)
            if isinstance(d, dict):
                d.setdefault("enabled", [])
                return d
        except Exception:
            pass
    return {"enabled": []}


def put_state(d):
    data = json.dumps(d, ensure_ascii=False, separators=(",", ":"))
    cmd = "printf '%%s' %s | base64 -d > %s && chmod 600 %s && echo ok" % (
        shq(b64(data)), STATE_FILE, STATE_FILE)
    ok, o, e = car_ssh.ssh_ok(cmd, timeout=30)
    return ok and "ok" in (o or "")


def _ws_je_patch(path, sym_info):
    """WebcamSwitch::updateSwitch 里「没 premium 就禁用开关」的 je：74 xx → 90 90。"""
    off = sym_info["offset"]
    size = sym_info.get("size") or 0
    n = min((size or 0x100) + 16, 256)
    b = car_elf.read_at(path, off, n)
    for i in range(5, len(b) - 4):
        if b[i] == 0x84 and b[i + 1] == 0xC0 and b[i + 2] == 0x74 and b[i - 5] == 0xE8:
            return {"off": off + i + 2, "old": b[i + 2:i + 4].hex(), "new": "9090"}
    # 已经打过（je 已被抹成 90 90）：返回 no-op，避免重复 apply 时找不到模板
    for i in range(5, len(b) - 4):
        if b[i] == 0x84 and b[i + 1] == 0xC0 and b[i + 2] == 0x90 and b[i + 3] == 0x90 and b[i - 5] == 0xE8:
            return {"off": off + i + 2, "old": "9090", "new": "9090"}
    for i in range(len(b) - 4):
        if b[i] == 0x84 and b[i + 1] == 0xC0 and b[i + 2] == 0x90 and b[i + 3] == 0x90 and b[i - 5] == 0xE8:
            return {"off": off + i + 2, "old": "9090", "new": "9090"}
    for i in range(len(b) - 4):
        if b[i] in (0x84, 0x85) and b[i + 1] >= 0xC0 and b[i + 2] == 0x74:
            rel = b[i + 3] if b[i + 3] < 0x80 else b[i + 3] - 0x100
            if rel <= -0x10:
                return {"off": off + i + 2, "old": b[i + 2:i + 4].hex(), "new": "9090"}
    raise RuntimeError("WebcamSwitch::updateSwitch 中未找到 call+test+je 模式（固件重构？）")


def _find_hex_pattern_exact(path, pat_hex, window=8192):
    """在车机文件里找字节模板的精确文件偏移（用 GNU grep 粗定位 + 读附近窗口精确验证）。

    车机 GNU grep 2.5.1 的 -b 偏移偶有偏差（疑似按行/字符计），所以必须回读窗口再
    用 Python 精确定位，不能直接拿 grep 输出的偏移打补丁。
    """
    pat = bytes.fromhex(pat_hex)
    shell_pat = "".join("\\%03o" % b for b in pat)
    cmd = ('LC_ALL=C /usr/bin/grep -aobF "$(printf \'' + shell_pat + '\')" ' + shq(path) +
           " 2>/dev/null | cut -d: -f1 | tr -cd '0-9\n' | head -32")
    ok, o, e = car_ssh.ssh_ok(cmd, timeout=240)
    cands = []
    for line in (o or "").splitlines():
        if line.strip().isdigit():
            cands.append(int(line.strip()))
    found = []
    for c in cands:
        start = max(0, c - window)
        try:
            buf = car_elf.read_at(path, start, window * 2)
        except Exception:
            continue
        i = 0
        while True:
            i = buf.find(pat, i)
            if i < 0:
                break
            off = start + i
            if off not in found:
                found.append(off)
            i += 1
    return sorted(found)


def _summon_patches(path, resolved_entry):
    """定位 300.12 libQtCarGUI 里召唤限值 1000.0f 的两处浮点赋值（+0x18 / +0x1c）。

    参考项目 200.11 的模板：
      c5f857c0 6685c9 0f85.... c5fa1143 18  ->  c74318 00007a44 + nops  (1000.0f)
      c5f857c0 6685c9 0f85.... c5fa1143 1c  ->  c7431c 00007a44 + nops
    300.12 里还可能多出 +0x20 的第三处，只按参考项目改 0x18/0x1c，不多动。
    """
    offs = _find_hex_pattern_exact(path, "c5f857c06685c9")
    got = {}
    for off in offs:
        b = car_elf.read_at(path, off, 18)
        if len(b) < 18:
            continue
        if b[:4] != bytes.fromhex("c5f857c0") or b[4:7] != bytes.fromhex("6685c9"):
            continue
        if b[7] != 0x0F or b[8] != 0x85:
            continue
        if b[13:17] != bytes.fromhex("c5fa1143"):
            continue
        disp = b[17]
        if disp not in (0x18, 0x1C):
            continue
        new = ("c743%02x00007a44" % disp) + "90" * (18 - 7)
        got[disp] = {"off": off, "old": b.hex(), "new": new, "disp": disp}
    # 已打过补丁时（当前 /usr 路径是 bind-mount 的副本），模板变成 c743xx00007a44 + 11 nop。
    # 注意不能用带 NUL 的字节做 grep 模式（shell 命令替换会截断 NUL），改搜不含 NUL 的
    # 尾部 7a44 90*11，再回推 5 字节读 18 字节验证完整模板。
    tail_hex = "7a44" + "90" * 11
    for off in _find_hex_pattern_exact(path, tail_hex):
        base = off - 5
        if base < 0:
            continue
        b = car_elf.read_at(path, base, 18)
        if len(b) != 18 or b[7:] != b"\x90" * 11:
            continue
        for disp in (0x18, 0x1C):
            if disp in got:
                continue
            patched_hex = "c743%02x00007a44" % disp
            if b.hex().startswith(patched_hex):
                got[disp] = {"off": base, "old": b.hex(), "new": patched_hex + "90" * 11, "disp": disp}
    if 0x18 not in got or 0x1C not in got:
        raise RuntimeError("未找到召唤 1000m 两处浮点模板（找到 disp=%s）" % sorted(hex(k) for k in got))
    # 注意：300.12 新构建里 +0x20 不是距离限值（实测会写 GUI_smartSummonTimeUntilReady），
    # 不能按 1000.0f 补，保持原厂不动；只修改参考项目确认的 Travel/Proximity 两处。
    return [got[0x18], got[0x1C]]


def resolve_modules(enabled):
    """把已启用模块解析为对每个库的具体字节补丁（符号动态解析）。"""
    plan = {k: {"patches": [], "symbols": {}} for k in LIBS}
    missing = []
    want = {k: {} for k in LIBS}  # lib -> {sym_name: (display, new, optional)}
    for mod_id in enabled:
        mod = MODULES.get(mod_id)
        if not mod:
            continue
        for lib, plist in (mod.get("patches") or {}).items():
            for item in plist:
                name, sym, new = item[0], item[1], item[2]
                optional = len(item) > 3 and bool(item[3])
                if sym not in want[lib]:
                    want[lib][sym] = (name, new, optional, mod_id)
                elif not optional:
                    # 已有条目若为 optional 而新的是必需，升级为必需
                    old = want[lib][sym]
                    want[lib][sym] = (name, new, False, old[3])

    resolved = {}
    for lib_key, syms in want.items():
        if not syms:
            continue
        path = LIBS[lib_key]["path"]
        try:
            fp = car_elf.fingerprint(path)
            res = car_elf.lookup(path, list(syms.keys()), fp=fp)
        except Exception as e:
            raise RuntimeError("解析 %s 符号失败: %s" % (lib_key, e))
        resolved[lib_key] = {"fp": fp, "symbols": res}
        for sym, (disp, new, optional, mod_id) in syms.items():
            info = res.get(sym)
            if not info:
                if optional:
                    missing.append("%s:%s(%s)" % (lib_key, disp, sym))
                    continue
                raise RuntimeError("%s 缺少必需符号 %s (%s)" % (lib_key, disp, sym))
            if disp == "__WEBCAM_SWITCH_JE__":
                try:
                    wj = _ws_je_patch(path, info)
                except Exception as e:
                    if optional:
                        missing.append("%s:%s" % (lib_key, disp))
                        continue
                    raise
                plan[lib_key]["patches"].append({
                    "id": "%s:%s@0x%X" % (mod_id, disp, wj["off"]),
                    "off": wj["off"], "old": wj["old"], "new": wj["new"],
                    "symbol": sym, "what": disp})
            else:
                plan[lib_key]["patches"].append({
                    "id": "%s:%s@0x%X" % (mod_id, disp, info["offset"]),
                    "off": info["offset"], "old": None, "new": new,
                    "symbol": sym, "what": disp})
    # 智能召唤距离限值（GUI 内部浮点指令，无符号名，按字节模板动态定位）
    if "summon" in enabled:
        gui_path = LIBS["GUI"]["path"]
        fp = (resolved.get("GUI") or {}).get("fp") or car_elf.fingerprint(gui_path)
        resolved.setdefault("GUI", {"fp": fp})
        for sp in _summon_patches(gui_path, resolved.get("GUI")):
            plan["GUI"]["patches"].append({
                "id": "summon:limit1000_%02x@0x%X" % (sp["disp"], sp["off"]),
                "off": sp["off"], "old": sp["old"], "new": sp["new"],
                "symbol": None, "what": "Summon distance 1000m (+0x%02x)" % sp["disp"]})

    # 去重（同 offset 同 new）
    for lib_key in list(plan.keys()):
        seen = {}
        uniq = []
        for p in plan[lib_key]["patches"]:
            k = (p["off"], p["new"])
            if k in seen:
                continue
            # 同 offset 不同 new 视为冲突
            for pp in uniq:
                if pp["off"] == p["off"] and pp["new"] != p["new"]:
                    raise RuntimeError("%s 补丁冲突 @0x%X: %s vs %s" % (
                        lib_key, p["off"], pp["new"], p["new"]))
            seen[k] = True
            uniq.append(p)
        plan[lib_key]["patches"] = uniq
    return plan, resolved, missing


def _module_features(enabled):
    flags = []
    sdv = {}
    hermes = False
    noelon = False
    for m in enabled:
        mod = MODULES.get(m) or {}
        for f in mod.get("flags") or []:
            if f not in flags:
                flags.append(f)
        for k, v in (mod.get("sdv") or {}).items():
            sdv[k] = v
        if mod.get("hermes"):
            hermes = True
        if mod.get("noelon"):
            noelon = True
    return flags, sdv, hermes, noelon


def install_autostart(enabled, plan, resolved):
    """写车机侧幂等启动脚本 + 在 tesla.toolbox 的 custom_cards.json 里挂持久卡片。"""
    flags, sdv, hermes, noelon = _module_features(enabled)
    lines = [
        "#!/bin/sh",
        "# 由 postroot-tools/patches_mod.py 自动生成（勿手改；模块变化会重写）",
        "# 幂等：已挂载就跳过；仅在补丁/挂载有变化时重启 QtCar 相关服务",
        "M=%s" % CAR_MENU,
        "changed=0",
        "mkdir -p \"$M\" /tmp/dashcam 2>/dev/null",
        "if [ -e %s ]; then echo 0 > %s 2>/dev/null || true; fi" % (XPIN, XPIN),
    ]

    def mount_fn(target, copy, body):
        return [
            "if awk -v t=%s '$2==t{found=1} END{exit !found}' /proc/mounts 2>/dev/null; then :; else" % shq(target),
            body,
            "fi",
        ]

    for lib_key, info in plan.items():
        patches = info["patches"]
        if not patches:
            continue
        lib = LIBS[lib_key]
        body = ["  fp=$(stat -c '%%s:%%Y' %s 2>/dev/null)" % shq(lib["path"]),
                "  if [ \"$fp\" != %s ]; then echo \"STALE %s $fp\" >> %s; else" % (
                    shq(resolved[lib_key]["fp"]), lib["path"], BOOT_LOG),
                "    cp -f %s %s && chmod %s %s" % (shq(lib["path"]), shq(lib["copy"]),
                                                    lib["mode"], shq(lib["copy"]))]
        for p in patches:
            body.append("    " + dd_cmd(lib["copy"], p["off"], p["new"]))
        body.append("    touch -r %s %s 2>/dev/null || true" % (shq(lib["path"]), shq(lib["copy"])))
        body.append("    if mount --bind %s %s; then mount -o remount,bind,exec,nosuid,nodev %s 2>/dev/null || true; changed=1; fi" % (shq(lib["copy"]), shq(lib["path"]), shq(lib["path"])))
        body.append("  fi")
        for ln in mount_fn(lib["path"], lib["copy"], "\n".join(body)):
            lines.append(ln)

    if hermes:
        awk = (r"'BEGIN{st=0} /^if \/usr\/bin\/is-factory-gated/ {st=1; next} "
               r"st==1 && /^fi$/ {st=2; next} st==1 {next} "
               r"st==2 && /^[[:space:]]*$/ {st=0; next} st==2 {st=0} {print}'")
        body = [
            "  [ -f %s ] || cp -f %s %s" % (shq(HERMES_ORIG), shq(HERMES_RUN), shq(HERMES_ORIG)),
            "  awk %s %s > %s 2>/dev/null && chmod 755 %s" % (awk, shq(HERMES_ORIG), shq(HERMES_COPY), shq(HERMES_COPY)),
            "  if [ \"$(grep -c 'is-factory-gated' %s 2>/dev/null)\" = \"0\" ] && grep -q 'RunSandbox' %s 2>/dev/null; then if mount --bind %s %s; then mount -o remount,bind,exec %s 2>/dev/null || true; changed=1; fi; fi" % (
                shq(HERMES_COPY), shq(HERMES_COPY), shq(HERMES_COPY), shq(HERMES_RUN), shq(HERMES_RUN)),
        ]
        for ln in mount_fn(HERMES_RUN, HERMES_COPY, "\n".join(body)):
            lines.append(ln)

    if flags:
        lines.append("mkdir -p /tmp/dashcam 2>/dev/null")
        for f in flags:
            lines.append("touch %s 2>/dev/null; chown tesla:tesla %s 2>/dev/null; chmod 770 %s 2>/dev/null" % (
                shq(f), shq(f), shq(f)))

    # EAP：若存在已补的 libUtils.eap.patch，重启后也自动挂回
    eap_copy = CAR_MENU + "/libUtils.eap.patch"
    eap_lib = "/usr/tesla/UI/lib/libQtCarUtils.so.1.0.0"
    lines += [
        "if [ -f %s ] && [ -e %s ]; then" % (shq(eap_copy), XPIN),
        "  echo 0 > %s 2>/dev/null || true" % XPIN,
        "  if ! awk -v t=%s '$2==t{found=1} END{exit !found}' /proc/mounts 2>/dev/null; then" % shq(eap_lib),
        "    h=$(sha256sum %s 2>/dev/null | awk '{print $1}')" % eap_lib,
        "    if [ \"$h\" = \"0f23fb29509982e93ddf5154e62deef08fbb36fe612ca1d5972e29c869e6d849\" ]; then",
        "      if mount --bind %s %s; then mount -o remount,bind,exec,nosuid,nodev %s 2>/dev/null || true; changed=1; fi" % (shq(eap_copy), shq(eap_lib), shq(eap_lib)),
        "    fi",
        "  fi",
        "fi",
        # 统一 5 秒 keepalive：EAP 未 disabled 或存在扩展参数（自动换挡/摄像头）时拉起
        "if [ -f %s ]; then" % KEEPALIVE_SH,
        "  if [ ! -f %s/disabled ] || [ -s %s ]; then" % (KEEPALIVE_DIR, KEEPALIVE_EXTRA),
        "    PID=$(cat /tmp/eap-keepalive.pid 2>/dev/null)",
        "    if [ -z \"$PID\" ] || ! kill -0 \"$PID\" 2>/dev/null; then",
        "      setsid /bin/sh %s >>%s/eap.log 2>&1 </dev/null &" % (KEEPALIVE_SH, KEEPALIVE_DIR),
        "    fi",
        "  fi",
        "fi",
    ]

    if noelon:
        lines += [
            "[ -f %s ] && for s in %s; do" % (shq(NE_STUB), " ".join(NOELON_SVCS)),
            "  [ -f /etc/sv/$s/run ] || continue",
            "  grep -q %s /etc/sv/$s/run 2>/dev/null || { mount --bind %s /etc/sv/$s/run && mount -o remount,bind,exec /etc/sv/$s/run; }" % (
                shq(NE_MARK), shq(NE_STUB)),
            "done",
        ]
        for orig, base, old, new in ODIN_FILES:
            lines += [
                "[ -f %s ] && [ -f %s ] && ! awk -v t=%s '$2==t{found=1} END{exit !found}' /proc/mounts 2>/dev/null && mount --bind %s %s && mount -o remount,bind %s 2>/dev/null" % (
                    shq(orig), shq(ODIN_W + "/" + base), shq(orig),
                    shq(ODIN_W + "/" + base), shq(orig), shq(orig)),
            ]

    lines += [
        "if [ \"$changed\" = \"1\" ]; then",
        "  for s in qtcar-carserver qtcar-vehicle qtcar; do sv restart $s >/dev/null 2>&1; done",
    ]
    if hermes:
        lines.append("  sv restart hermes-livestream >/dev/null 2>&1")
    lines += [
        "fi",
        "exit 0",
    ]
    script = "\n".join(lines) + "\n"

    # 写统一 keepalive 脚本（含扩展参数支持）与扩展参数文件（自动换挡/摄像头 DataValue）
    import eap_mod  # noqa: E402
    ka_script = eap_mod._keepalive_rendered()
    extra_vals = dict(AUTOSTART_SDV)
    for m in enabled:
        for k, v in ((MODULES.get(m) or {}).get("sdv") or {}).items():
            extra_vals.setdefault(k, v)
    extra_txt = "".join("%s=%s\n" % (k, v) for k, v in sorted(extra_vals.items()))
    cmd = (
        "mkdir -p %s && chmod 755 %s; "
        "printf '%%s' %s | base64 -d > %s.new && chmod 755 %s.new && mv -f %s.new %s; "
        "printf '%%s' %s | base64 -d > %s.new && chmod 644 %s.new && mv -f %s.new %s; "
        "printf '%%s' %s | base64 -d > %s.new && chmod 755 %s.new && mv -f %s.new %s && echo ok"
        % (KEEPALIVE_DIR, KEEPALIVE_DIR,
           shq(b64(ka_script)), KEEPALIVE_SH, KEEPALIVE_SH, KEEPALIVE_SH, KEEPALIVE_SH,
           shq(b64(extra_txt)), KEEPALIVE_EXTRA, KEEPALIVE_EXTRA, KEEPALIVE_EXTRA, KEEPALIVE_EXTRA,
           shq(b64(script)), BOOT_SH, BOOT_SH, BOOT_SH, BOOT_SH))
    ok, o, e = car_ssh.ssh_ok(cmd, timeout=120)
    if not (ok and "ok" in (o or "")):
        raise RuntimeError("写启动脚本/keepalive 失败: %s" % _out(o, e))
    # 立即跑一次幂等脚本：拉起 keepalive、挂回 EAP 补丁等。
    # 先重启旧 keepalive（旧进程内存里还是旧脚本，不重启不会加载新增的 apply_extras）
    car_ssh.ssh_ok(
        "P=$(cat /tmp/eap-keepalive.pid 2>/dev/null); "
        "[ -n \"$P\" ] && kill \"$P\" 2>/dev/null; sleep 0.3; rm -f /tmp/eap-keepalive.pid; "
        "/bin/sh %s >>%s 2>&1; echo boot_ran" % (shq(BOOT_SH), BOOT_LOG), timeout=180)

    # EAP 是否启用（eap-keepalive.sh 存在且未 disabled）——仅 EAP 启用时也要让卡片持久执行
    ok_e, o_e, _ = car_ssh.ssh_ok(
        "if [ -f %s ] && [ ! -f %s/disabled ]; then echo eap_on; else echo eap_off; fi"
        % (shq(KEEPALIVE_SH), KEEPALIVE_DIR), timeout=30)
    eap_active = "eap_on" in (o_e or "")
    # 写入/更新工具箱自定义卡片
    _upsert_toolbox_card(enabled, persist_on=bool(enabled) or eap_active)
    return {"boot_sh": BOOT_SH, "bytes": len(script), "eap_active": eap_active}


def _upsert_toolbox_card(enabled, persist_on=None):
    if persist_on is None:
        persist_on = bool(enabled)
    ok, o, e = car_ssh.ssh_ok("cat %s 2>/dev/null" % CUSTOM_CARDS, timeout=90)
    if not ok or not (o or "").strip():
        raise RuntimeError("读取 toolbox custom_cards.json 失败: %s" % _out(o, e))
    try:
        d = json.loads(o)
    except Exception as ex:
        raise RuntimeError("custom_cards.json 解析失败: %s" % ex)
    cards = d.setdefault("cards", [])
    persist_cmd = "/bin/sh %s >>%s 2>&1" % (BOOT_SH, BOOT_LOG)
    status_cmd = ("if [ -f %s ] && grep -q 'changed=0' %s 2>/dev/null; then echo 'green|postroot 自动恢复在线|persist_cmd 已挂到工具箱 tick'; "
                  "else echo 'amber|未启用|等待 --apply'; fi" % (BOOT_SH, BOOT_SH))
    card = None
    for c in cards:
        if isinstance(c, dict) and c.get("id") == CUSTOM_CARD_ID:
            card = c
            break
    if card is None:
        card = {
            "id": CUSTOM_CARD_ID,
            "title": "Postroot 补丁自动恢复",
            "group": "系统与服务",
            "description": "postroot-tools 生成：开机 / S3 唤醒 / 换挡 / QtCar 重启时自动重新挂载已启用的库补丁，并维持每 5 秒 keepalive（EAP + 自动换挡 + 摄像头 DataValue）。",
            "require_park": True,
            "show_persist": True,
            "persist_enabled": bool(persist_on),
            "persist_cmd": persist_cmd,
            "pin_topbar_switch": False,
            "switch_state": bool(persist_on),
            "switch_on_cmd": "",
            "switch_off_cmd": "",
            "status_cmd": status_cmd,
            "params": [],
            "param_values": {},
            "actions": [],
        }
        cards.append(card)
    else:
        card["show_persist"] = True
        card["persist_enabled"] = bool(persist_on)
        card["persist_cmd"] = persist_cmd
        card["status_cmd"] = status_cmd
        card["switch_state"] = bool(persist_on)
    new_txt = json.dumps(d, ensure_ascii=False, separators=(",", ":"))
    ts = datetime.now().strftime("%Y%m%dT%H%M%S")
    cmd = ("cp -p %s %s.bak-postroot-%s 2>/dev/null; printf '%%s' %s | base64 -d > %s.new && chmod 644 %s.new && mv -f %s.new %s && echo ok"
           % (CUSTOM_CARDS, CUSTOM_CARDS, ts, shq(b64(new_txt)),
              CUSTOM_CARDS, CUSTOM_CARDS, CUSTOM_CARDS, CUSTOM_CARDS))
    ok, o, e = car_ssh.ssh_ok(cmd, timeout=90)
    if not (ok and "ok" in (o or "")):
        raise RuntimeError("写 toolbox custom_cards.json 失败: %s" % _out(o, e))


def _apply_lib_plan(plan, resolved):
    """把 plan 里每个库按当前 /usr 原版重建副本 → 打补丁 → 回读校验。"""
    touched_libs = [k for k, v in plan.items() if v["patches"]]
    if not touched_libs:
        return []
    steps = []
    # 1) 停服务 + 卸旧挂载 + 重建 + 打补丁
    cmds = ["mkdir -p %s && chmod 755 %s" % (CAR_MENU, CAR_MENU),
            "echo 0 > %s 2>/dev/null || true" % XPIN]
    svcs = sorted({LIBS[k]["svc"] for k in touched_libs})
    for s in svcs:
        cmds.append("sv stop %s >/dev/null 2>&1 || true" % s)
    for k in touched_libs:
        lib = LIBS[k]
        cmds.append("n=0; while awk -v t=%s '$2==t{found=1} END{exit !found}' /proc/mounts 2>/dev/null; do "
                    "umount %s 2>/dev/null || umount -l %s 2>/dev/null || break; n=$((n+1)); [ $n -gt 8 ] && break; done"
                    % (shq(lib["path"]), shq(lib["path"]), shq(lib["path"])))
        cmds.append("cp -f %s %s && chmod %s %s" % (
            shq(lib["path"]), shq(lib["copy"]), lib["mode"], shq(lib["copy"])))
        for p in plan[k]["patches"]:
            cmds.append(dd_cmd(lib["copy"], p["off"], p["new"]))
        # 保留原厂 mtime/size，保证挂载后 stat /usr 路径的指纹与未挂载时一致
        cmds.append("touch -r %s %s 2>/dev/null || true" % (shq(lib["path"]), shq(lib["copy"])))
    ok, o, e = car_ssh.ssh_ok("; ".join(cmds), timeout=300)
    if not ok:
        raise RuntimeError("重建补丁副本失败: %s" % _out(o, e))

    # 2) 回读校验（一次 ssh 读多个片段）
    for k in touched_libs:
        lib = LIBS[k]
        ranges = [(p["off"], len(p["new"]) // 2) for p in plan[k]["patches"]]
        got = car_elf._read_ranges_remote(lib["copy"], ranges)
        for p, g in zip(plan[k]["patches"], got):
            if g.hex() != p["new"].lower():
                raise RuntimeError("补丁回读不符 %s @0x%X: 期望 %s 实得 %s" % (
                    k, p["off"], p["new"], g.hex()))
        steps.append("%s: %d 处补丁校验通过" % (k, len(plan[k]["patches"])))
    # 3) bind-mount + 起服务
    mcmds = []
    for k in touched_libs:
        lib = LIBS[k]
        mcmds.append("if ! awk -v t=%s '$2==t{found=1} END{exit !found}' /proc/mounts 2>/dev/null; then "
                     "mount --bind %s %s && mount -o remount,bind,exec,nosuid,nodev %s 2>/dev/null || true; fi"
                     % (shq(lib["path"]), shq(lib["copy"]), shq(lib["path"]), shq(lib["path"])))
    for s in svcs:
        mcmds.append("sv start %s >/dev/null 2>&1 || sv restart %s >/dev/null 2>&1" % (s, s))
    ok, o, e = car_ssh.ssh_ok("; ".join(mcmds), timeout=180)
    if not ok:
        raise RuntimeError("挂载/启动服务失败: %s" % _out(o, e))
    steps.append("挂载并重启服务: %s" % ", ".join(svcs))
    return steps


def _apply_hermes():
    awk = (r"'BEGIN{st=0} /^if \/usr\/bin\/is-factory-gated/ {st=1; next} "
           r"st==1 && /^fi$/ {st=2; next} st==1 {next} "
           r"st==2 && /^[[:space:]]*$/ {st=0; next} st==2 {st=0} {print}'")
    cmd = (
        "mkdir -p %s; "
        "if awk -v t=%s '$2==t{found=1} END{exit !found}' /proc/mounts 2>/dev/null; then umount %s 2>/dev/null || umount -l %s 2>/dev/null; fi; "
        "if [ ! -f %s ]; then cp -f %s %s; fi; "
        "awk %s %s > %s 2>/dev/null && chmod 755 %s; "
        "a=$(grep -c 'is-factory-gated' %s 2>/dev/null); b=$(grep -c 'RunSandbox' %s 2>/dev/null); "
        "if [ \"$a\" = \"0\" ] && [ \"$b\" -ge 1 ]; then "
        "if mount --bind %s %s; then mount -o remount,bind,exec %s 2>/dev/null || true; echo hermes_ok; sv restart hermes-livestream >/dev/null 2>&1 || true; "
        "else echo hermes_mount_fail; fi; "
        "else echo hermes_bad:$a:$b; fi"
        % (CAR_MENU, shq(HERMES_RUN), shq(HERMES_RUN), shq(HERMES_RUN),
           shq(HERMES_ORIG), shq(HERMES_RUN), shq(HERMES_ORIG),
           awk, shq(HERMES_ORIG), shq(HERMES_COPY), shq(HERMES_COPY),
           shq(HERMES_COPY), shq(HERMES_COPY), shq(HERMES_COPY), shq(HERMES_RUN), shq(HERMES_RUN))
    )
    ok, o, e = car_ssh.ssh_ok(cmd, timeout=120)
    if not (ok and "hermes_ok" in (o or "")):
        raise RuntimeError("hermes-livestream 去门控失败: %s" % _out(o, e))


def _revert_hermes():
    cmd = ("if awk -v t=%s '$2==t{found=1} END{exit !found}' /proc/mounts 2>/dev/null; then "
           "umount %s 2>/dev/null || umount -l %s 2>/dev/null; fi; "
           "rm -f %s %s; sv restart hermes-livestream >/dev/null 2>&1; echo ok"
           % (shq(HERMES_RUN), shq(HERMES_RUN), shq(HERMES_RUN), shq(HERMES_COPY), shq(HERMES_ORIG)))
    ok, o, e = car_ssh.ssh_ok(cmd, timeout=90)
    return ok


def _apply_sdv(sdv_map, verify_keys=None):
    if not sdv_map:
        return {}
    parts = []
    for k, v in sdv_map.items():
        parts.append("/usr/local/bin/sdv %s %s >/dev/null 2>&1" % (shq(k), shq(v)))
    cmd = "; ".join(parts) + "; echo sdv_done"
    ok, o, e = car_ssh.ssh_ok(cmd, timeout=60)
    return {"ok": ok, "detail": _out(o, e)[-200:]}


def _apply_flags(flags):
    if not flags:
        return
    parts = ["mkdir -p /tmp/dashcam"]
    for f in flags:
        parts.append("printf '\\n' > %s" % shq(f))
    cmd = "; ".join(parts) + "; chown tesla:tesla /tmp/dashcam/* 2>/dev/null; chmod 770 %s 2>/dev/null; echo ok" % " ".join(shq(f) for f in flags)
    ok, o, e = car_ssh.ssh_ok(cmd, timeout=40)
    if not (ok and "ok" in (o or "")):
        raise RuntimeError("创建标志文件失败: %s" % _out(o, e))


def _remove_flags(flags):
    if not flags:
        return
    car_ssh.ssh_ok("rm -f %s" % " ".join(shq(f) for f in flags), timeout=30)


def apply_noelon():
    stub_lines = ["#!/bin/sh", NE_MARK, "exec 2>&1",
                  'echo "no_elon: this service is disabled"',
                  "exec /bin/sleep 2147483647"]
    stub_b64 = b64("\n".join(stub_lines) + "\n")
    svcs = " ".join(NOELON_SVCS)
    script = (
        "mkdir -p %s/no_elon %s; printf '%%s' %s | base64 -d > %s; chmod 755 %s; "
        "for s in %s; do [ -f /etc/sv/$s/run ] && ( grep -q %s /etc/sv/$s/run || { mount --bind %s /etc/sv/$s/run && mount -o remount,bind,exec /etc/sv/$s/run; } ); done; "
        "for s in %s; do sv restart $s >/dev/null 2>&1; done; "
        "exp=$(for s in %s; do [ -f /etc/sv/$s/run ] && echo x; done | wc -l | tr -d ' '); "
        "stub=$(grep -l %s /etc/sv/*/run 2>/dev/null | wc -l | tr -d ' '); "
        "echo __NE__ $exp $stub"
        % (CAR_MENU, ODIN_W, shq(stub_b64), shq(NE_STUB), shq(NE_STUB),
           svcs, shq(NE_MARK), shq(NE_STUB), svcs, svcs, shq(NE_MARK))
    )
    ok, o, e = car_ssh.ssh_ok(script, timeout=180)
    exp = stub = 0
    for line in reversed((o or "").strip().splitlines()):
        parts = line.split()
        if len(parts) >= 3 and parts[0] == "__NE__":
            try:
                exp, stub = int(parts[1]), int(parts[2])
            except Exception:
                pass
            break
    if not (ok and exp > 0 and stub == exp):
        raise RuntimeError("noelon 后台服务桩化失败 exp=%s stub=%s: %s" % (exp, stub, _out(o, e)))
    ens = ["mkdir -p %s" % ODIN_W]
    for orig, base, old, new in ODIN_FILES:
        copy = "%s/%s" % (ODIN_W, base)
        ens.append("if [ -f %s ]; then cp -f %s %s && chmod 644 %s && sed -i %s %s; fi" % (
            shq(orig), shq(orig), shq(copy), shq(copy),
            shq("s/%s/%s/" % (old.replace(".", "\\."), new)), shq(copy)))
    ok, o, e = car_ssh.ssh_ok("; ".join(ens) + "; echo odin_ok", timeout=120)
    if not (ok and "odin_ok" in (o or "")):
        raise RuntimeError("改写 odin 脚本失败: %s" % _out(o, e))
    mounts = []
    for orig, base, old, new in ODIN_FILES:
        copy = "%s/%s" % (ODIN_W, base)
        mounts.append("if [ -f %s ] && [ -f %s ] && ! awk -v t=%s '$2==t{found=1} END{exit !found}' /proc/mounts 2>/dev/null; then mount --bind %s %s && mount -o remount,bind %s 2>/dev/null; fi" % (
            shq(orig), shq(copy), shq(orig), shq(copy), shq(orig), shq(orig)))
    car_ssh.ssh_ok("; ".join(mounts) + "; sv restart odin-engine >/dev/null 2>&1; echo ok", timeout=120)
    return {"svc_total": exp, "svc_stubbed": stub}


def revert_noelon():
    svcs = " ".join(NOELON_SVCS)
    cmds = []
    for s in NOELON_SVCS:
        cmds.append("if awk -v t=/etc/sv/%s/run '$2==t{found=1} END{exit !found}' /proc/mounts 2>/dev/null; then "
                    "umount /etc/sv/%s/run 2>/dev/null || umount -l /etc/sv/%s/run 2>/dev/null; fi; "
                    "sv restart %s >/dev/null 2>&1 || true" % (s, s, s, s))
    for orig, base, old, new in ODIN_FILES:
        cmds.append("if awk -v t=%s '$2==t{found=1} END{exit !found}' /proc/mounts 2>/dev/null; then "
                    "umount %s 2>/dev/null || umount -l %s 2>/dev/null; fi" % (shq(orig), shq(orig), shq(orig)))
    cmds.append("rm -f %s %s/* 2>/dev/null; sv restart odin-engine >/dev/null 2>&1 || true; echo ok" % (shq(NE_STUB), ODIN_W))
    ok, o, e = car_ssh.ssh_ok("; ".join(cmds), timeout=180)
    return ok and "ok" in (o or "")


def _unmount_and_clean_libs(libs):
    cmds = ["echo 0 > %s 2>/dev/null || true" % XPIN]
    svcs = sorted({LIBS[k]["svc"] for k in libs})
    for s in svcs:
        cmds.append("sv stop %s >/dev/null 2>&1 || true" % s)
    for k in libs:
        lib = LIBS[k]
        cmds.append("n=0; while awk -v t=%s '$2==t{found=1} END{exit !found}' /proc/mounts 2>/dev/null; do "
                    "umount %s 2>/dev/null || umount -l %s 2>/dev/null || break; n=$((n+1)); [ $n -gt 8 ] && break; done; rm -f %s"
                    % (shq(lib["path"]), shq(lib["path"]), shq(lib["path"]), shq(lib["copy"])))
    for s in svcs:
        cmds.append("sv start %s >/dev/null 2>&1 || sv restart %s >/dev/null 2>&1" % (s, s))
    ok, o, e = car_ssh.ssh_ok("; ".join(cmds), timeout=180)
    return ok, _out(o, e)


def emit(obj):
    print(json.dumps(obj, ensure_ascii=False))


def cmd_list():
    def _feat(v):
        out = []
        for x in ("hermes", "noelon", "flags", "sdv"):
            if v.get(x):
                out.append(x)
        return out
    emit({k: {"title": v["title"],
              "symbol_patches": sum(len(x) for x in (v.get("patches") or {}).values()),
              "features": _feat(v)}
          for k, v in MODULES.items()})


def cmd_status():
    if not car_ssh.tunnel_up():
        emit({"ok": False, "msg": "SSH 不可达"})
        return
    st = get_state()
    enabled = st.get("enabled", [])
    mounts = {}
    ok, o, e = car_ssh.ssh_ok(
        "grep -E 'QtCarServer$|libQtCarGUI|libQtCarVAPI|hermes-livestream/run|libQtCarUtils' /proc/mounts 2>/dev/null; "
        "echo '--'; ls -la /tmp/dashcam 2>/dev/null; ls -la %s 2>/dev/null | head -20; "
        "echo '--'; cat %s 2>/dev/null" % (CAR_MENU, STATE_FILE), timeout=60)
    emit({"ok": bool(ok), "enabled": enabled, "state_file": st, "raw": _out(o, e)})


def cmd_apply(names):
    if not car_ssh.tunnel_up():
        emit({"ok": False, "msg": "SSH 不可达"})
        return
    bad = [n for n in names if n not in MODULES]
    if bad:
        emit({"ok": False, "msg": "未知模块: %s；可用: %s" % (",".join(bad), ",".join(MODULES))})
        return
    st = get_state()
    enabled = list(st.get("enabled") or [])
    for n in names:
        if n not in enabled:
            enabled.append(n)
    steps = []
    result = {"ok": False, "enabled": enabled, "steps": steps}
    try:
        # noelon 独立（不参与库补丁）
        lib_enabled = [n for n in enabled if n != "noelon"]
        plan, resolved, missing = resolve_modules(lib_enabled)
        changed_libs = [k for k, v in plan.items() if v["patches"]]
        if changed_libs:
            steps.extend(_apply_lib_plan(plan, resolved))
        if missing:
            result["missing_optional_symbols"] = missing
        flags, sdv, hermes, noelon = _module_features(enabled)
        if hermes or (not changed_libs):
            # 即便只有 hermes 也要重建一次
            if not changed_libs:
                # 没有库改动时仍卸掉/挂回 hermes（幂等）
                pass
        if hermes:
            _apply_hermes()
            steps.append("hermes-livestream: 去 factory 门控并挂载")
        if flags:
            _apply_flags(flags)
            steps.append("标志文件: %s" % ", ".join(flags))
        all_sdv = dict(AUTOSTART_SDV)
        all_sdv.update(sdv)
        r = _apply_sdv(all_sdv)
        steps.append("sdv 写入（5 秒 keepalive 持续保持）: %s" % ", ".join(sorted(all_sdv.keys())))
        if noelon:
            ne = apply_noelon()
            steps.append("noelon: 已桩化 %d/%d 服务" % (ne["svc_stubbed"], ne["svc_total"]))
        # 状态 + 工具箱自动恢复
        if not put_state({"enabled": enabled}):
            raise RuntimeError("写状态文件失败")
        asr = install_autostart(enabled, plan, resolved)
        steps.append("已生成启动脚本并挂到 toolbox 持久卡片（%d 字节）" % asr["bytes"])
        # 同步 trs_state 供原 restore 兼容
        for m in names:
            trs_state.set_flag(m, True)
        result["ok"] = True
        result["msg"] = "已启用: %s" % ", ".join(names)
    except Exception as ex:
        result["msg"] = str(ex)
    emit(result)


def _rebuild_after_remove(enabled, removed):
    """按剩余 enabled 重新生成补丁；返回结果 dict。"""
    steps = []
    lib_enabled = [n for n in enabled if n != "noelon"]
    old_plan, _, _ = (None, None, None)
    plan, resolved, missing = resolve_modules(lib_enabled)
    # 找出不再需要的库 → 卸载清理
    stale = []
    for k, lib in LIBS.items():
        if not plan[k]["patches"]:
            ok, o, e = car_ssh.ssh_ok("if awk -v t=%s '$2==t{found=1} END{exit !found}' /proc/mounts 2>/dev/null; then echo mounted; else echo nomount; fi" % shq(lib["path"]), timeout=30)
            if "mounted" in (o or ""):
                stale.append(k)
    if stale:
        ok, det = _unmount_and_clean_libs(stale)
        steps.append("卸载并清理: %s (%s)" % (",".join(stale), det[-100:]))
    if any(plan[k]["patches"] for k in LIBS):
        steps.extend(_apply_lib_plan(plan, resolved))
    flags, sdv, hermes, noelon = _module_features(enabled)
    # 回滚仅由被移除模块使用的 sdv 键（置 false）；EAP 等共用的不动
    old_sdv = {}
    for m in removed:
        old_sdv.update((MODULES.get(m) or {}).get("sdv") or {})
    drop = {k: v for k, v in old_sdv.items() if k not in sdv and k not in AUTOSTART_SDV}
    if drop:
        _apply_sdv({k: ("false" if str(v).lower() == "true" else "true") for k, v in drop.items()})
        steps.append("回滚 sdv: %s" % ", ".join(sorted(drop.keys())))
    # hermes
    if hermes:
        _apply_hermes()
        steps.append("hermes-livestream: 已挂载")
    else:
        _revert_hermes()
        steps.append("hermes-livestream: 已还原")
    # flags
    all_flags = {FLAG_DASHCAM, FLAG_PHOTO}
    _remove_flags(sorted(all_flags - set(flags)))
    if flags:
        _apply_flags(flags)
    if not noelon and ("noelon" in removed):
        revert_noelon()
        steps.append("noelon: 已还原")
    elif noelon and ("noelon" in removed):
        # 其他模块删除时 noelon 仍保留，保持现状
        pass
    if not put_state({"enabled": enabled}):
        raise RuntimeError("写状态文件失败")
    asr = install_autostart(enabled, plan, resolved)
    steps.append("启动脚本/工具箱卡片已更新（persist=%s）" % bool(enabled))
    for m in removed:
        trs_state.set_flag(m, False)
    return {"steps": steps, "missing": missing}


def cmd_revert(names=None, revert_all=False):
    if not car_ssh.tunnel_up():
        emit({"ok": False, "msg": "SSH 不可达"})
        return
    if not revert_all:
        bad = [n for n in names if n not in MODULES]
        if bad:
            emit({"ok": False, "msg": "未知模块: %s" % ",".join(bad)})
            return
    st = get_state()
    enabled = list(st.get("enabled") or [])
    if revert_all:
        removed = list(enabled)
        enabled = []
    else:
        removed = [n for n in names if n in enabled]
        enabled = [n for n in enabled if n not in names]
    try:
        if revert_all:
            # 全部清理
            libs = list(LIBS.keys())
            ok, det = _unmount_and_clean_libs(libs)
            _revert_hermes()
            _remove_flags([FLAG_DASHCAM, FLAG_PHOTO])
            if "noelon" in removed:
                revert_noelon()
            if not put_state({"enabled": []}):
                raise RuntimeError("写状态文件失败")
            plan, resolved, missing = resolve_modules([])
            asr = install_autostart([], plan, resolved)
            for m in removed:
                trs_state.set_flag(m, False)
            emit({"ok": True, "msg": "已回滚全部模块（EAP 单独用 eap_mod.py --revert）",
                  "steps": [det], "boot_sh_bytes": asr["bytes"]})
            return
        r = _rebuild_after_remove(enabled, removed)
        emit({"ok": True, "msg": "已回滚: %s" % ", ".join(removed), "enabled": enabled,
              "steps": r["steps"], "missing_optional_symbols": r["missing"]})
    except Exception as ex:
        emit({"ok": False, "msg": str(ex), "enabled": enabled, "removed": removed})


def cmd_autostart():
    if not car_ssh.tunnel_up():
        emit({"ok": False, "msg": "SSH 不可达"})
        return
    st = get_state()
    enabled = st.get("enabled") or []
    try:
        lib_enabled = [n for n in enabled if n != "noelon"]
        plan, resolved, missing = resolve_modules(lib_enabled)
        asr = install_autostart(enabled, plan, resolved)
        ok_e, o_e, _ = car_ssh.ssh_ok(
            "if [ -f %s ] && [ ! -f %s/disabled ]; then echo eap_on; else echo eap_off; fi"
            % (shq(KEEPALIVE_SH), KEEPALIVE_DIR), timeout=30)
        eap_active = "eap_on" in (o_e or "")
        emit({"ok": True, "enabled": enabled, "boot_sh": asr["boot_sh"], "bytes": asr["bytes"],
              "card_id": CUSTOM_CARD_ID, "persist_enabled": bool(enabled) or eap_active,
              "eap_active": eap_active})
    except Exception as ex:
        emit({"ok": False, "msg": str(ex)})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--apply", metavar="IDS")
    ap.add_argument("--revert", metavar="IDS")
    ap.add_argument("--revert-all", action="store_true")
    ap.add_argument("--autostart", action="store_true")
    a = ap.parse_args()
    if a.list:
        cmd_list()
    elif a.status:
        cmd_status()
    elif a.apply:
        cmd_apply([x.strip() for x in a.apply.split(",") if x.strip()])
    elif a.revert:
        cmd_revert([x.strip() for x in a.revert.split(",") if x.strip()])
    elif a.revert_all:
        cmd_revert(revert_all=True)
    elif a.autostart:
        cmd_autostart()
    else:
        ap.print_help()


if __name__ == "__main__":
    main()
